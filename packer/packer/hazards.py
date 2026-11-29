"""
Dependency / resource-hazard checks, implementing SPEC.md Section 7's
packer-trusted invariants #1 (within-bundle independence), #3
(cross-bundle latency) and #6 (memory non-aliasing).

Design note on invariant #1 (RAW/WAR/WAW): all 4 slots of a bundle share
one ID-stage register read and one WB-stage register write (SPEC.md
Sections 3, 6) -- every slot's read happens in the same cycle, three
cycles before any of that same bundle's writes land. So, strictly by
hardware timing, a same-bundle WAR pair (an earlier-in-program-order
instruction reading a register a later one writes) would in fact still
read the correct pre-bundle value. SPEC.md Section 7 invariant 1 and the
task brief both nonetheless list RAW/WAR/WAW as a flat, symmetric,
direction-agnostic "no dependency of any kind" rule, which is also what
Section 3 says explicitly for WAW ("no priority arbitration is needed
... the packer's within-bundle WAW check guarantees at most one WB port
targets any given register"). We implement the literal, conservative,
direction-agnostic contract rather than the more permissive timing
argument: this is the documented, defensible, spec-literal reading and
avoids inventing hardware behavior (e.g. read-before-write ordering
guarantees) the spec does not actually commit to.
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


def has_register_conflict(a: Instruction, b: Instruction) -> bool:
    """True if `a` and `b` may not share a bundle due to a register
    dependency (RAW, WAR, or WAW -- SPEC.md Section 7 invariant 1)."""
    a_def, b_def = a.def_regs(), b.def_regs()
    if a_def & b_def:
        return True  # WAW
    if a_def & b.use_regs():
        return True  # RAW (a produces, b consumes)
    if b_def & a.use_regs():
        return True  # WAR / RAW the other direction
    return False


def _mem_range(instr: Instruction) -> Optional[Tuple[int, int]]:
    """Return (base_reg, offset) for a load/store with a statically-known
    constant offset, or None if not statically analyzable (shouldn't
    happen for well-formed loads/stores, but defensive)."""
    if instr.rs1 is None or instr.imm is None:
        return None
    return instr.rs1, instr.imm


def may_alias(a: Instruction, b: Instruction) -> bool:
    """Conservative memory-aliasing check (SPEC.md Section 5 / invariant 6).

    Only applies when at least one of the pair is a STORE -- Section 5 is
    explicit that the forbidden case is "two ... ports addressing the same
    location ... one or more being a write". Two loads to a provably- or
    possibly-aliasing address are *not* a hazard (redundant reads are
    harmless), so they are always allowed to co-bundle.

    When a write is involved: the only case the packer can *prove*
    disjoint without real alias analysis is "same base register, disjoint
    constant-offset byte ranges" (the offsets are relative to the exact
    same runtime value, so the ranges either overlap or they provably
    don't). Any other combination -- different base registers, or an
    unanalyzable offset -- is conservatively treated as aliasing, per
    Section 5's "pointers it can't statically disambiguate" wording.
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
    instruction currently in `already_in_bundle` (register hazard or
    unprovable memory aliasing)."""
    for other in already_in_bundle:
        if has_register_conflict(candidate, other):
            return True
        if candidate.is_mem and other.is_mem and may_alias(candidate, other):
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
