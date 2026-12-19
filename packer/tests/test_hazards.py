"""Unit tests for packer.hazards: register-dependency and memory-aliasing
checks in isolation (SPEC.md Section 7 invariants 1 and 6).

has_register_conflict(earlier, later) is directional since the 2026-12-19
invariant-1 relaxation: only RAW (earlier produces, later consumes) is
still a hazard; WAR and WAW within a bundle are hardware-resolved and no
longer flagged (see hazards.py's module docstring and SPEC.md Section 7)."""

from packer.instruction import Instruction
from packer.hazards import has_bundle_conflict, has_register_conflict, may_alias, violates_latency


def alu(rd, rs1, rs2):
    return Instruction("ADD", rd=rd, rs1=rs1, rs2=rs2)


def addi(rd, rs1, imm):
    return Instruction("ADDI", rd=rd, rs1=rs1, imm=imm)


def lw(rd, rs1, imm):
    return Instruction("LW", rd=rd, rs1=rs1, imm=imm)


def sw(rs2, rs1, imm):
    return Instruction("SW", rs1=rs1, rs2=rs2, imm=imm)


class TestRegisterConflict:
    def test_independent_alu_ops_no_conflict(self):
        a, b = alu(1, 2, 3), alu(4, 5, 6)
        assert not has_register_conflict(a, b)

    def test_raw_producer_then_consumer(self):
        # a (earlier) produces x1, b (later) consumes it -- genuine RAW,
        # still forbidden.
        a, b = alu(1, 2, 3), alu(4, 1, 5)
        assert has_register_conflict(a, b)
        # Not symmetric: swapped (b earlier, a later), b doesn't produce
        # anything a uses -- no conflict.
        assert not has_register_conflict(b, a)

    def test_war_same_bundle_now_allowed(self):
        # a (earlier) reads x1, b (later, same bundle) writes x1. Safe:
        # all 4 slots' ID-stage reads happen in one cycle, 3 stages before
        # this bundle's own writes land in WB -- a can never observe b's
        # not-yet-computed result.
        a, b = alu(9, 1, 2), alu(1, 3, 4)
        assert not has_register_conflict(a, b)

    def test_waw_same_dest_now_allowed(self):
        # a and b (same bundle) both write x1. Safe: the regfile write
        # port loop and the WB->D bypass mux both resolve same-cycle
        # same-register collisions by highest-slot-index (= later, b)
        # wins.
        a, b = alu(1, 2, 3), alu(1, 4, 5)
        assert not has_register_conflict(a, b)

    def test_x0_writes_never_conflict(self):
        a, b = alu(0, 2, 3), alu(0, 4, 5)
        assert not has_register_conflict(a, b)

    def test_x0_read_never_conflicts(self):
        a, b = alu(1, 0, 0), alu(0, 5, 6)
        assert not has_register_conflict(a, b)

    def test_store_data_register_counts_as_use(self):
        # SW x5, 0(x1): x5 is the store-DATA register (a use), x1 is base (a use)
        store = sw(rs2=5, rs1=1, imm=0)
        producer = alu(5, 2, 3)  # writes x5
        assert has_register_conflict(producer, store)

    def test_branch_reads_both_operands(self):
        br = Instruction("BEQ", rs1=1, rs2=2, target_label="L")
        producer = alu(2, 3, 4)
        assert has_register_conflict(producer, br)

    def test_jal_writes_link_reg_no_reads(self):
        jal = Instruction("JAL", rd=1, target_label="L")
        unrelated = alu(5, 6, 7)
        assert not has_register_conflict(jal, unrelated)
        # Both write x1 (WAW, not RAW) -- hardware-resolved, no longer a
        # conflict.
        same_dest = alu(1, 6, 7)
        assert not has_register_conflict(jal, same_dest)
        # A genuine RAW: this one reads x1, which jal produces.
        consumer = alu(5, 1, 7)
        assert has_register_conflict(jal, consumer)

    def test_jalr_reads_base_reg(self):
        jalr = Instruction("JALR", rd=1, rs1=2, imm=0)
        producer = alu(2, 3, 4)
        assert has_register_conflict(producer, jalr)


class TestMemoryAliasing:
    """Pure overlap-detection math (may_alias itself hasn't changed --
    what changed is WHEN has_bundle_conflict consults it; see
    TestBundleConflictMemoryOrdering below)."""

    def test_two_loads_same_address_never_alias(self):
        assert not may_alias(lw(1, 2, 0), lw(3, 2, 0))

    def test_two_loads_same_base_different_offset_never_alias(self):
        assert not may_alias(lw(1, 2, 0), lw(3, 2, 100))

    def test_store_store_same_base_overlapping_aliases(self):
        assert may_alias(sw(1, 2, 0), sw(3, 2, 2))  # [0,4) and [2,6) overlap

    def test_store_store_same_base_disjoint_no_alias(self):
        assert not may_alias(sw(1, 2, 0), sw(3, 2, 4))  # [0,4) and [4,8) disjoint

    def test_store_load_same_base_overlapping_aliases(self):
        assert may_alias(sw(1, 2, 0), lw(3, 2, 0))

    def test_store_load_same_base_disjoint_no_alias(self):
        assert not may_alias(sw(1, 2, 0), lw(3, 2, 8))

    def test_different_base_registers_conservatively_alias(self):
        # Packer has no points-to info -> must assume aliasing even though
        # these *could* be disjoint at runtime.
        assert may_alias(sw(1, 2, 0), lw(3, 4, 0))

    def test_non_mem_instructions_never_alias(self):
        assert not may_alias(alu(1, 2, 3), lw(4, 5, 0))

    def test_byte_vs_word_overlap_at_boundary(self):
        # SB at offset 3 occupies [3,4); LW at offset 0 occupies [0,4) -> overlap
        sb = Instruction("SB", rs1=2, rs2=1, imm=3)
        assert may_alias(sb, lw(3, 2, 0))
        # SB at offset 4 occupies [4,5); LW at offset 0 occupies [0,4) -> disjoint
        sb2 = Instruction("SB", rs1=2, rs2=1, imm=4)
        assert not may_alias(sb2, lw(3, 2, 0))


class TestBundleConflictMemoryOrdering:
    """has_bundle_conflict's directional memory-ordering rule (SPEC.md
    Section 7 invariant 6, updated 2026-12-18): hardware
    (rtl/quadra_mem.sv) now resolves store-then-store (WAW) and
    store-then-load (RAW) regardless of address; the packer only still
    has to block a STORE candidate from joining a bundle that already has
    an EARLIER-slot LOAD to a possibly-overlapping address (WAR -- the one
    ordering this write-first memory model can't give correct results
    for). `already_in_bundle` is slot-ordered oldest-first, same as
    packer.py's `chosen`."""

    def test_store_after_store_same_address_now_allowed(self):
        # Previously blocked (two stores, overlapping, no provable
        # disjointness) -- now fine, hardware resolves WAW regardless.
        assert not has_bundle_conflict(sw(1, 2, 0), [sw(3, 2, 0)])

    def test_store_after_store_different_base_registers_now_allowed(self):
        # The original motivating case: 4 independent pointers. Hardware
        # resolves WAW/RAW regardless of what the packer can prove, so
        # store-store no longer needs any address reasoning at all.
        assert not has_bundle_conflict(sw(1, 2, 0), [sw(3, 4, 0)])

    def test_load_after_store_same_address_now_allowed(self):
        # Store then load, same address -- hardware forwards (RAW), so
        # this is safe regardless of provability.
        assert not has_bundle_conflict(lw(1, 2, 0), [sw(3, 2, 0)])

    def test_load_after_store_different_base_registers_now_allowed(self):
        assert not has_bundle_conflict(lw(1, 2, 0), [sw(3, 4, 0)])

    def test_load_after_load_always_allowed(self):
        assert not has_bundle_conflict(lw(1, 2, 0), [lw(3, 2, 0)])

    def test_store_after_earlier_load_overlapping_still_blocked(self):
        # The one direction hardware can't resolve: a store joining a
        # bundle that already has an earlier-slot load to the same (or
        # overlapping) address -- that load would need the pre-bundle
        # value, which this write-first memory can't give it.
        assert has_bundle_conflict(sw(1, 2, 0), [lw(3, 2, 0)])

    def test_store_after_earlier_load_disjoint_allowed(self):
        assert not has_bundle_conflict(sw(1, 2, 8), [lw(3, 2, 0)])

    def test_store_after_earlier_load_unprovable_different_base_still_blocked(self):
        # No points-to info -> conservatively assume aliasing, same as
        # before, but now ONLY for this one direction.
        assert has_bundle_conflict(sw(1, 2, 0), [lw(3, 4, 0)])

    def test_store_blocked_by_any_earlier_overlapping_load_among_several(self):
        # A store candidate is checked against every already-placed
        # instruction, not just the nearest one -- an overlapping load
        # anywhere earlier in the bundle still blocks it.
        assert has_bundle_conflict(sw(1, 2, 0), [alu(9, 10, 11), lw(3, 2, 0)])


class TestLatency:
    def test_no_prior_writer_never_violates(self):
        assert not violates_latency(alu(1, 2, 3), {}, 0)

    def test_alu_producer_one_bundle_gap_is_sufficient(self):
        producer = alu(1, 2, 3)
        last_writer = {1: (0, producer)}
        consumer = alu(4, 1, 5)
        assert not violates_latency(consumer, last_writer, 1)

    def test_load_producer_one_bundle_gap_insufficient(self):
        producer = lw(1, 2, 0)
        last_writer = {1: (0, producer)}
        consumer = alu(4, 1, 5)
        assert violates_latency(consumer, last_writer, 1)

    def test_load_producer_two_bundle_gap_sufficient(self):
        producer = lw(1, 2, 0)
        last_writer = {1: (0, producer)}
        consumer = alu(4, 1, 5)
        assert not violates_latency(consumer, last_writer, 2)
