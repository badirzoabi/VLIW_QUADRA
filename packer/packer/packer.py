"""
The QUADRA packer: greedy, independence-based list scheduling of a
sequential RV32I instruction stream into 4-wide VLIW bundles, per
SPEC.md Section 7 (packer-trusted invariants) and the "Resolved" notes
(oldest-in-program-order priority, window=4).

Algorithm (SPEC.md-faithful greedy list scheduling):
  Maintain a cursor `i` into the instruction stream. Each step looks at
  a window of exactly the next 4 not-yet-scheduled instructions
  (SPEC.md "Packer lookahead window size" resolution). Instructions are
  offered to the bundle being built strictly oldest-first:

    - A branch/jump instruction may join the bundle being built, as its
      LAST occupant (SPEC.md Section 1/7 invariant 2, relaxed
      2026-12-22, LOG.md -- rtl/quadra_ex.sv no longer needs to steal
      ALU1-3 from a neighboring branch, since each slot computes its own
      result, including a branch/jump slot's own target address). It
      joins iff: the bundle isn't already full, it isn't itself a branch
      target (a target must land at slot 0 of its own bundle, so it
      can't join a non-empty bundle), it has no RAW register conflict
      against anything already chosen (same has_bundle_conflict check
      below), and it doesn't violate the cross-bundle latency constraint
      against its own most recent producers (merging it one bundle
      earlier can shrink a gap that was previously sufficient). Once a
      branch/jump is placed -- alone or joined -- scanning stops; nothing
      can ever follow it in the same bundle.
    - An ALU/MEM-class candidate joins the bundle being built iff: the
      bundle isn't already full (<=4 slots), it has no RAW/WAR/WAW
      register conflict against anything already placed in this bundle
      (hazards.has_bundle_conflict; SPEC.md Section 7 invariant 6 --
      as of 2026-12-21 the packer places no memory-ordering restriction
      at all, since hardware resolves every same-bundle load/store
      pairing regardless of slot order or address; see
      reports/mem_war_relaxation_study.html), the
      cross-bundle latency constraint holds against the most recent
      writer of each register it reads (hazards.violates_latency), and
      -- if it is a branch/jump *target* -- it would land in slot 0 (a
      target that would otherwise land at slot index > 0 forces the
      bundle to close early instead, re-aligning the target to the next
      bundle's slot 0; SPEC.md Section 1: "the packer/assembler pads
      with NOPs before any label that is a branch target").
    - On the first candidate that fails any of the above, scanning
      stops (no reaching past a blocker to cherry-pick a later
      instruction -- SPEC.md "Packer candidate-selection priority").
      The bundle closes with whatever was placed, remaining slots
      padded NOP.

  Special case -- forward progress: if the *first* candidate of a new
  window itself fails the cross-bundle latency check (e.g. it directly
  consumes a load's result only 1 bundle later, needing 2), no
  instruction can be placed yet; the packer emits one all-NOP "stall"
  bundle and retries the same window, which is always sufficient since
  the deepest latency requirement (LOAD, gap >= 2) only ever needs one
  extra bundle of delay beyond the normal 1-bundle minimum.

After scheduling, `resolve_addresses_and_immediates` assigns each
instruction its final (bundle_index, slot_index) and recomputes every
PC-relative immediate (SPEC.md Section 1 / invariant 5) against those
final addresses.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Tuple

from . import isa
from .bundle import Bundle
from .hazards import has_bundle_conflict, violates_latency
from .instruction import Instruction, make_nop
from .isa import OpClass, SLOTS_PER_BUNDLE  # re-exported: isa.py is the single source of truth

LOOKAHEAD_WINDOW = 4  # SPEC.md "Resolved" section: fixed at 4, not unbounded.


class PackerError(Exception):
    pass


def _build_label_info(instructions: List[Instruction]) -> None:
    """Resolve labels and mark every instruction that is some branch/jump's
    target (mutates `is_branch_target` in place); raises on duplicate or
    undefined labels."""
    label_owner: Dict[str, Instruction] = {}
    for instr in instructions:
        for lbl in instr.labels:
            if lbl in label_owner:
                raise PackerError(f"duplicate label definition: {lbl!r}")
            label_owner[lbl] = instr

    referenced = set()
    for instr in instructions:
        if instr.target_label is not None:
            referenced.add(instr.target_label)
            if instr.target_label not in label_owner:
                raise PackerError(f"undefined label referenced: {instr.target_label!r}")

    for instr in instructions:
        if instr.labels & referenced:
            instr.is_branch_target = True


def pack(instructions: List[Instruction]) -> List[Bundle]:
    """Greedy, independence-based list scheduler. Returns bundles with
    slots assigned but WITHOUT final addresses/immediates resolved yet
    (call resolve_addresses_and_immediates next, or use assemble())."""
    instructions = list(instructions)
    _build_label_info(instructions)

    bundles: List[Bundle] = []
    last_writer: Dict[int, Tuple[int, Instruction]] = {}  # reg -> (bundle_idx, producer)

    n = len(instructions)
    i = 0
    bundle_idx = 0
    while i < n:
        window = instructions[i:i + LOOKAHEAD_WINDOW]

        # Forward-progress guard: if even the oldest pending instruction
        # can't legally land in the bundle we're about to build, no
        # amount of scanning helps (we never skip ahead) -- insert a
        # stall bundle (all NOP) and retry.
        if violates_latency(window[0], last_writer, bundle_idx):
            bundles.append(Bundle(bundle_idx, [make_nop() for _ in range(SLOTS_PER_BUNDLE)]))
            bundle_idx += 1
            continue

        chosen: List[Instruction] = []
        for candidate in window:
            if candidate.is_branch_or_jump:
                if candidate.is_branch_target:
                    if chosen:
                        break  # must land in slot 0 -> close this bundle first, try again next window
                    chosen.append(candidate)
                    break
                if len(chosen) >= SLOTS_PER_BUNDLE:
                    break
                if has_bundle_conflict(candidate, chosen):
                    break
                if violates_latency(candidate, last_writer, bundle_idx):
                    break
                chosen.append(candidate)
                break  # nothing may ever follow a branch/jump in its own bundle
            # ALU/MEM-class candidate
            if len(chosen) >= SLOTS_PER_BUNDLE:
                break
            if candidate.is_branch_target and len(chosen) > 0:
                break  # must land in slot 0 -> close this bundle first
            if has_bundle_conflict(candidate, chosen):
                break
            if violates_latency(candidate, last_writer, bundle_idx):
                break
            chosen.append(candidate)

        if not chosen:
            # Should be unreachable given the forward-progress guard above,
            # but fail loudly rather than infinite-loop if it ever is.
            raise PackerError(
                f"packer made no progress at instruction index {i} ({instructions[i]!r})")

        slots = list(chosen) + [make_nop() for _ in range(SLOTS_PER_BUNDLE - len(chosen))]
        bundle = Bundle(bundle_idx, slots)
        bundle.validate_shape()
        bundles.append(bundle)

        for slot_idx, instr in enumerate(chosen):
            instr.bundle_index = bundle_idx
            instr.slot_index = slot_idx
            for r in instr.def_regs():
                last_writer[r] = (bundle_idx, instr)

        i += len(chosen)
        bundle_idx += 1

    # NOP padding slots also get addresses, for completeness/debugging.
    for b in bundles:
        for slot_idx, instr in enumerate(b.slots):
            if instr.bundle_index is None:
                instr.bundle_index = b.index
                instr.slot_index = slot_idx

    return bundles


def resolve_addresses_and_immediates(bundles: List[Bundle]) -> None:
    """SPEC.md Section 1 / invariant 5: recompute every PC-relative
    immediate against each instruction's *final*, post-packing address.
    Addresses themselves (bundle_index*16 + slot_index*4) were already
    assigned by pack(); this pass only fixes up BRANCH/JAL (and
    optionally AUIPC) immediates now that every instruction's final slot
    is known.

    JALR is intentionally left untouched: its immediate is a constant
    offset added to a *register* value at runtime (rs1 + imm), not a
    function of this instruction's own address -- SPEC.md Section 4:
    "operand mux overridden to (rs1, jalr.immediate)". There is nothing
    for the packer to recompute there.
    """
    label_owner: Dict[str, Instruction] = {}
    for b in bundles:
        for instr in b.slots:
            for lbl in instr.labels:
                label_owner[lbl] = instr

    for b in bundles:
        for instr in b.slots:
            if instr.target_label is None:
                continue
            target = label_owner[instr.target_label]
            delta = target.final_address - instr.final_address

            if instr.op_class is OpClass.BRANCH:
                if delta % 2 != 0 or not isa.fits_signed(delta, isa.B_IMM_BITS):
                    raise PackerError(
                        f"{instr.mnemonic} target delta {delta} out of B-type range")
                instr.imm = delta
            elif instr.mnemonic == "JAL":
                if delta % 2 != 0 or not isa.fits_signed(delta, isa.J_IMM_BITS):
                    raise PackerError(f"JAL target delta {delta} out of J-type range")
                instr.imm = delta
            elif instr.mnemonic == "AUIPC":
                # Standard %pcrel_hi convention (hi20 only; see packer.py
                # module docstring / final report for the documented
                # limitation around a paired low-immediate instruction).
                lo12 = isa.sign_extend(delta & 0xFFF, 12)
                hi20 = (delta - lo12) >> 12
                if not isa.fits_signed(hi20, 20):
                    raise PackerError(f"AUIPC target delta {delta} out of U-type hi20 range")
                instr.imm = hi20 & 0xFFFFF
            else:
                raise PackerError(
                    f"instruction {instr.mnemonic} has a target_label but is not a "
                    f"recognized PC-relative mnemonic")


def assemble(instructions: List[Instruction]) -> Tuple[List[Bundle], List[int]]:
    """Convenience wrapper: pack + resolve + flatten to 32-bit words."""
    bundles = pack(instructions)
    resolve_addresses_and_immediates(bundles)
    words: List[int] = []
    for b in bundles:
        words.extend(b.encode_words())
    return bundles, words


def assemble_prepacked(instructions: List[Instruction]) -> Tuple[List[Bundle], List[int]]:
    """Counterpart to assemble() for a program that has ALREADY been
    scheduled (e.g. parsed back from pack_cli.py's packed output via
    disasm.render_packed): instead of running pack()'s scheduler, trusts
    the input's own flat order as the final bundle/slot grouping, 4
    instructions at a time. Only resolve_addresses_and_immediates runs
    (branch/jump deltas still need recomputing against whatever addresses
    this particular grouping produces). Raises PackerError if the length
    isn't a multiple of SLOTS_PER_BUNDLE."""
    instructions = list(instructions)
    if len(instructions) % SLOTS_PER_BUNDLE != 0:
        raise PackerError(
            f"assemble_prepacked: {len(instructions)} instructions is not a "
            f"multiple of {SLOTS_PER_BUNDLE} -- not a valid prepacked program "
            f"(every bundle must have exactly {SLOTS_PER_BUNDLE} slots, NOP-padded)")
    _build_label_info(instructions)

    bundles: List[Bundle] = []
    for bundle_idx in range(len(instructions) // SLOTS_PER_BUNDLE):
        slots = instructions[bundle_idx * SLOTS_PER_BUNDLE:(bundle_idx + 1) * SLOTS_PER_BUNDLE]
        for slot_idx, instr in enumerate(slots):
            instr.bundle_index = bundle_idx
            instr.slot_index = slot_idx
        bundle = Bundle(bundle_idx, slots)
        bundle.validate_shape()
        bundles.append(bundle)

    resolve_addresses_and_immediates(bundles)
    words: List[int] = []
    for b in bundles:
        words.extend(b.encode_words())
    return bundles, words
