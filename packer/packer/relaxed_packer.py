"""
Prototype, NON-production packer mode: out-of-order list scheduling within
a configurable lookahead window, to measure whether SPEC.md's own flagged
Phase-1.5 experiment ("re-run the benchmark suite with larger windows (8,
16, unbounded-within-basic-block) and measure whether bundle
utilization/IPC improves") pays off in practice.

packer.py's `pack()` showed that simply raising LOOKAHEAD_WINDOW is a
no-op there: its scan is a hard "strict oldest-in-program-order, never
reach past a blocker" rule (SPEC.md "Packer candidate-selection priority"),
so a wider window is never actually consulted beyond the 4 instructions
needed to fill a bundle. To get a *real* effect from a wider window, the
scheduler has to be willing to skip a blocked instruction and pull in a
later, independent one to fill the bundle instead -- true out-of-order
list scheduling, not just a bigger slice.

This module does that, bounded to one basic block at a time (a block ends
at, and includes, a branch/jump -- control-flow instructions are never
reordered relative to anything, exactly as in the strict packer: they are
always the sole occupant of their own bundle). Within a block, each round:

  1. Take the next `window` not-yet-scheduled instructions, in program
     order (the actual pending list, not a fixed index slice -- so the
     window always starts at the true oldest-still-pending instruction,
     even after earlier rounds skipped some of it out of order).
  2. Scan the window oldest-first. For each candidate:
       - A branch/jump instruction appearing in the window (not as the
         very first pending instruction) ends the scan outright -- it and
         everything after it stay pending; see `pack()`'s identical rule.
       - A branch *target* landing anywhere but bundle-slot 0 is skipped
         (deferred, not scheduled now) -- it always re-emerges as the
         oldest pending instruction, with a fresh empty bundle, in some
         later round, which is the only way it can land in slot 0.
       - Otherwise: the candidate may join the bundle only if it has no
         register/memory-aliasing conflict (`hazards.has_bundle_conflict`)
         and no cross-bundle latency violation (`hazards.violates_latency`)
         against *both* what's already chosen for this bundle *and*
         everything already skipped this round. That second check is the
         one piece strict list scheduling doesn't need and this does: a
         later candidate must not be allowed to jump ahead of an earlier,
         still-pending instruction it actually depends on (RAW/WAR/WAW or
         aliasing) -- `has_register_conflict`'s doc note that the check is
         "flat, symmetric, direction-agnostic" is exactly what makes
         checking it against a skipped-but-not-yet-scheduled instruction
         as sound as checking it against an already-scheduled one.
       - A store additionally never jumps ahead of any *other* store still
         pending (skipped) this round, even a provably-disjoint one. This
         is stricter than hazards.py's own may_alias (which allows two
         disjoint stores to co-bundle) -- found necessary the hard way: a
         benchmark kernel's completion-flag store has no register/address
         conflict with the result stores it's meant to be reported after,
         so a purely hazard-driven scheduler is free to retire it a bundle
         early, racing the test harness that polls for it. Real compilers
         solve this with an explicit fence/volatile annotation around a
         completion flag; this prototype instead keeps *all* stores in
         relative program order (a conservative, standard total-store-
         order policy) -- loads and ALU ops are unaffected and still
         reorder freely, which is where nearly all of the measured ILP
         gain actually comes from anyway.
       - A conflicting or misaligned candidate is recorded as skipped
         (so later candidates in this round correctly see it as a
         blocker too) and left pending; everything else fills the bundle.
  3. If the window's oldest instruction itself can't be placed (the same
     forward-progress case `pack()` handles), emit one all-NOP stall
     bundle and retry -- identical rationale: the deepest latency
     requirement only ever needs one extra bundle of delay.

This file is intentionally kept separate from packer.py: it is an
experiment to measure against the spec-resolved window=4 baseline, not a
replacement for it. Nothing imports this by default.
"""

from __future__ import annotations

from typing import Dict, List, Tuple

from .bundle import Bundle
from .hazards import has_bundle_conflict, violates_latency
from .instruction import Instruction, make_nop
from .packer import PackerError, SLOTS_PER_BUNDLE, _build_label_info

DEFAULT_WINDOW = 8


def pack_relaxed(instructions: List[Instruction], window: int = DEFAULT_WINDOW) -> List[Bundle]:
    instructions = list(instructions)
    _build_label_info(instructions)

    bundles: List[Bundle] = []
    last_writer: Dict[int, Tuple[int, Instruction]] = {}
    pending: List[Instruction] = instructions
    bundle_idx = 0

    while pending:
        look = pending[:window]
        first = look[0]

        if violates_latency(first, last_writer, bundle_idx):
            bundles.append(Bundle(bundle_idx, [make_nop() for _ in range(SLOTS_PER_BUNDLE)]))
            bundle_idx += 1
            continue

        if first.is_branch_or_jump:
            chosen = [first]
        else:
            chosen = []
            skipped: List[Instruction] = []
            for candidate in look:
                if candidate.is_branch_or_jump:
                    break  # never joins/jumps ahead of anything; ends this round
                if len(chosen) >= SLOTS_PER_BUNDLE:
                    break

                blocked = (
                    (candidate.is_branch_target and len(chosen) > 0)
                    or has_bundle_conflict(candidate, chosen)
                    or has_bundle_conflict(candidate, skipped)
                    or violates_latency(candidate, last_writer, bundle_idx)
                    or (candidate.is_store and any(s.is_store for s in skipped))
                )
                if blocked:
                    skipped.append(candidate)
                    continue
                chosen.append(candidate)

            if not chosen:
                raise PackerError(
                    f"relaxed packer made no progress at pending[0]={pending[0]!r}")

        slots = list(chosen) + [make_nop() for _ in range(SLOTS_PER_BUNDLE - len(chosen))]
        bundle = Bundle(bundle_idx, slots)
        bundle.validate_shape()
        bundles.append(bundle)

        for slot_idx, instr in enumerate(chosen):
            instr.bundle_index = bundle_idx
            instr.slot_index = slot_idx
            for r in instr.def_regs():
                last_writer[r] = (bundle_idx, instr)

        chosen_ids = {id(c) for c in chosen}
        pending = [p for p in pending if id(p) not in chosen_ids]
        bundle_idx += 1

    for b in bundles:
        for slot_idx, instr in enumerate(b.slots):
            if instr.bundle_index is None:
                instr.bundle_index = b.index
                instr.slot_index = slot_idx

    return bundles


def assemble_relaxed(
    instructions: List[Instruction], window: int = DEFAULT_WINDOW
) -> Tuple[List[Bundle], List[int]]:
    from .packer import resolve_addresses_and_immediates

    bundles = pack_relaxed(instructions, window=window)
    resolve_addresses_and_immediates(bundles)
    words: List[int] = []
    for b in bundles:
        words.extend(b.encode_words())
    return bundles, words
