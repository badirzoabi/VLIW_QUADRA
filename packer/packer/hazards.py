"""
Dependency / resource-hazard checks, implementing SPEC.md Section 7's
packer-trusted invariants #1 (within-bundle independence), #3
(cross-bundle latency) and #6 (memory ordering).

Invariant #6 update (LOG.md 2026-12-14/18, relaxed fully 2026-12-21):
rtl/quadra_mem.sv now has a byte-range-aware store-to-load forwarding
network plus per-byte WAW priority, so the packer no longer has to prove
two memory-class slots in a bundle can't alias in order to co-bundle
them -- hardware resolves store-then-store (WAW) and store-then-load
(RAW) correctly regardless of address, including partial sub-word
overlap. has_bundle_conflict used to also keep one directional,
purely-syntactic memory check: a candidate STORE could not join a bundle
that already had an EARLIER-slot LOAD to a possibly-overlapping address
(the WAR direction). That check is now REMOVED (2026-12-21): all 16
possible same-bundle load/store slot patterns (every assignment of
load/store across the 4 slots) were enumerated and verified correct
through the real MEM/WB pipeline register (verif/cocotb/
test_mem_bundle_matrix.py, superseding the narrower test_same_bundle_war_*
set in test_mem.py), for every degree of address aliasing (all 4 slots to
one address, 3-of-4, 2-of-4, none). The governing rule, confirmed by
every case: a load forwards from its nearest preceding (lower-slot-index)
same-address store if one exists in the bundle, else it reads memory
unaffected by ANY later-slot store, regardless of how many later stores
exist or what they write -- because quadra_mem's own store-commit
always_ff and the downstream MEM/WB register's always_ff are both
triggered by the same posedge and both compute their next value from
pre-edge signals, before mem[]'s NBA write ever applies. There is now no
packer-side memory-ordering restriction left at all: every same-bundle
memory pairing (store-store, store-then-load, load-then-store,
load-load) is unconditionally allowed (register conflicts, checked
separately, still apply as always).

Invariant #1 update (SPEC.md Section 7, 2026-12-19): only RAW is still a
packer-trusted exclusion. WAR and WAW within a bundle are both now
hardware-resolved, not packer-excluded -- see SPEC.md Section 3 and
rtl/quadra_regfile.sv / rtl/quadra_id.sv:
  - WAR (an earlier-in-program-order instruction reading a register a
    later one in the same bundle writes): all 4 slots share one ID-stage
    register read, three pipeline stages before that same bundle's own
    writes land in WB. A bundle's own writes don't exist yet, at any
    point, while it is still being read -- there is no same-cycle race to
    resolve, unlike the analogous (and genuinely unresolvable) memory WAR
    case in invariant #6, where a load and a store execute in the very
    same stage.
  - WAW (two slots in the same bundle writing the same register): both
    quadra_regfile.sv's write-port loop and quadra_id.sv's WB->D bypass
    mux resolve a same-cycle same-address multi-write collision by
    picking the highest-slot-index (= latest-in-program-order) writer --
    the same fixed-slot-order-loop-with-overwrite trick quadra_mem.sv's
    own store loop already uses for its own (already-trusted, Section 5)
    WAW resolution. Since this is a fixed-depth, non-stalling pipeline
    with no out-of-order completion (Section 3), every slot of a bundle
    always commits at WB on the identical cycle, so "highest slot wins"
    always means "latest in program order wins" -- no risk of two writers
    racing out of slot order.
  - RAW (an earlier-in-program-order instruction's result consumed by a
    later one in the same bundle) remains forbidden: the later
    instruction's ID-stage read happens at the exact same cycle as (and
    therefore strictly before) the earlier instruction's own result is
    even computed in EX. No forwarding path is fast enough to cover this
    -- the fastest one, MEM->EX, only reaches a consumer one bundle
    behind, not the same bundle.

has_register_conflict below is therefore directional: given (earlier,
later) in program order, it reports only whether `earlier` produces
something `later` consumes.
"""

from __future__ import annotations

from typing import Dict, Optional, Tuple

from .instruction import Instruction
from .isa import OpClass

# bytes accessed by each load/store mnemonic
_MEM_SIZE = {
    "LB": 1, "LBU": 1, "SB": 1,
    "LH": 2, "LHU": 2, "SH": 2,
    "LW": 4, "SW": 4,
}


def has_register_conflict(earlier: Instruction, later: Instruction) -> bool:
    """True if `earlier` and `later` (in that program-order relationship --
    `earlier` strictly precedes `later`) may not share a bundle due to a
    RAW register dependency (SPEC.md Section 7 invariant 1, 2026-12-19
    update). WAR and WAW are hardware-resolved now (see module docstring)
    and are no longer checked here. Not symmetric: swapping the arguments
    changes the answer (RAW only forbids one direction)."""
    return bool(earlier.def_regs() & later.use_regs())


def _mem_range(instr: Instruction) -> Optional[Tuple[int, int]]:
    """Return (base_reg, offset) for a load/store with a statically-known
    constant offset, or None if not statically analyzable (shouldn't
    happen for well-formed loads/stores, but defensive)."""
    if instr.rs1 is None or instr.imm is None:
        return None
    return instr.rs1, instr.imm


def may_alias(a: Instruction, b: Instruction) -> bool:
    """Conservative memory-range-overlap check: True if `a` and `b` might
    address overlapping bytes and the packer can't prove otherwise.

    Pure overlap detection, independent of load/store role or ordering --
    has_bundle_conflict below is what decides *when* this matters (only
    for a candidate store against an already-placed earlier-slot load;
    SPEC.md Section 7 invariant 6, see this module's docstring). Two loads
    are never flagged here either way (redundant reads are harmless), but
    the caller never asks about a load/load pair in the first place.

    The only case this function can *prove* disjoint without real alias
    analysis is "same base register, disjoint constant-offset byte ranges"
    (the offsets are relative to the exact same runtime value, so the
    ranges either overlap or they provably don't). Any other combination
    -- different base registers, or an unanalyzable offset -- is
    conservatively treated as aliasing, per SPEC.md Section 5's "pointers
    it can't statically disambiguate" wording.
    """
    if not (a.is_mem and b.is_mem):
        return False
    if a.is_load and b.is_load:
        return False  # read/read: never a hazard, regardless of address

    ra, rb = _mem_range(a), _mem_range(b)
    if ra is None or rb is None:
        return True  # can't analyze -> conservative
    (base_a, off_a), (base_b, off_b) = ra, rb
    size_a = _MEM_SIZE.get(a.mnemonic, 4)
    size_b = _MEM_SIZE.get(b.mnemonic, 4)

    if base_a == base_b:
        # Same runtime base value for both accesses -> ranges are exactly
        # comparable; disjoint constant ranges are provably disjoint.
        lo_a, hi_a = off_a, off_a + size_a
        lo_b, hi_b = off_b, off_b + size_b
        disjoint = hi_a <= lo_b or hi_b <= lo_a
        return not disjoint

    # Different base registers: no points-to information available ->
    # cannot prove disjointness -> conservatively assume aliasing.
    return True


def has_bundle_conflict(candidate: Instruction, already_in_bundle) -> bool:
    """True if `candidate` cannot join a bundle alongside every
    instruction currently in `already_in_bundle` (register hazard only --
    see module docstring's 2026-12-21 update: there is no packer-owned
    memory-ordering restriction left; every same-bundle load/store
    pairing is hardware-resolved regardless of slot order or address).

    `already_in_bundle` must be in slot order (oldest/lowest-slot first --
    true of `chosen` in packer.py, which builds it by appending accepted
    candidates in scan order), matching has_register_conflict's
    (earlier, later) parameter order below.
    """
    for other in already_in_bundle:
        if has_register_conflict(other, candidate):
            return True
    return False


# Cross-bundle latency (SPEC.md Section 3 / Section 7 invariant 3):
#   ALU / MUL / BRANCH(JAL,JALR link-reg write) producer -> 1 bundle via MEM->EX
#   LOAD producer                                          -> 2 bundles via WB->EX
# A dependency can never be scheduled *closer* than this, i.e. the
# minimum (consumer_bundle - producer_bundle) gap is 1 for the former and
# 2 for the latter. A gap of 0 (same bundle) is always a same-bundle RAW,
# already forbidden by has_register_conflict above.
MIN_GAP = {
    OpClass.LOAD: 2,
}
_DEFAULT_MIN_GAP = 1


def min_gap_for_producer(producer: Instruction) -> int:
    return MIN_GAP.get(producer.op_class, _DEFAULT_MIN_GAP)


def violates_latency(candidate: Instruction, last_writer: Dict[int, Tuple[int, Instruction]],
                      target_bundle_index: int) -> bool:
    """True if placing `candidate` into bundle `target_bundle_index` would
    read a register before its most recent producer's result is
    guaranteed forwarded (SPEC.md Section 7 invariant 3)."""
    for r in candidate.use_regs():
        entry = last_writer.get(r)
        if entry is None:
            continue
        producer_bundle_idx, producer_instr = entry
        gap = target_bundle_index - producer_bundle_idx
        if gap < min_gap_for_producer(producer_instr):
            return True
    return False
