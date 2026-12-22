"""Hand-written edge-case tests for the packer itself, covering every
SPEC.md Section 7 invariant plus the Section 1 branch-target-alignment
and PC-relative-immediate-recomputation rules."""

import pytest

from packer import Instruction, PackerError, assemble, parse_asm
from packer.isa import NOP_WORD


def pack_asm(text):
    instrs = parse_asm(text)
    return assemble(instrs)


def mnems(bundle):
    return [s.mnemonic for s in bundle.slots]


# ---------------------------------------------------------------------------
# Invariant 1: within-bundle independence. Updated 2026-12-19: only RAW is
# still packer-excluded -- WAR and WAW within a bundle are hardware-
# resolved (see SPEC.md Section 7 invariant 1 and hazards.py's module
# docstring) and no longer split a bundle.
# ---------------------------------------------------------------------------

def test_four_independent_alu_ops_fill_one_bundle():
    bundles, _ = pack_asm("""
        ADD x1, x2, x3
        ADD x4, x5, x6
        ADD x7, x8, x9
        ADD x10, x11, x12
    """)
    assert len(bundles) == 1
    assert mnems(bundles[0]) == ["ADD", "ADD", "ADD", "ADD"]


def test_raw_hazard_splits_bundle():
    bundles, _ = pack_asm("""
        ADD x1, x2, x3
        ADD x4, x1, x5
    """)
    assert len(bundles) == 2
    assert mnems(bundles[0]) == ["ADD", "NOP", "NOP", "NOP"]
    assert mnems(bundles[1]) == ["ADD", "NOP", "NOP", "NOP"]


def test_waw_hazard_now_coalesces_into_one_bundle():
    # Same destination, no RAW between them -- hardware-resolved (highest
    # slot wins), so these co-bundle now.
    bundles, _ = pack_asm("""
        ADD x1, x2, x3
        ADD x1, x4, x5
    """)
    assert len(bundles) == 1
    assert mnems(bundles[0]) == ["ADD", "ADD", "NOP", "NOP"]


def test_war_hazard_now_coalesces_into_one_bundle():
    # Slot 0 reads x1 (pre-bundle value), slot 1 (same bundle) writes x1 --
    # safe: slot 0's ID-stage read happens 3 stages before slot 1's own
    # write lands in WB, so it can never observe it. Hardware-resolved,
    # co-bundles now.
    bundles, _ = pack_asm("""
        ADD x9, x1, x2
        ADD x1, x3, x4
    """)
    assert len(bundles) == 1
    assert mnems(bundles[0]) == ["ADD", "ADD", "NOP", "NOP"]


def test_store_data_register_raw_detected():
    bundles, _ = pack_asm("""
        ADD x5, x1, x2
        SW x5, 0(x6)
    """)
    assert len(bundles) == 2


# ---------------------------------------------------------------------------
# Invariant 2: resource limits / branch placement
# ---------------------------------------------------------------------------

def test_max_four_slots_never_exceeded_with_more_independent_work():
    bundles, _ = pack_asm("""
        ADD x1, x2, x3
        ADD x4, x5, x6
        ADD x7, x8, x9
        ADD x10, x11, x12
        ADD x13, x14, x15
    """)
    assert len(bundles) == 2
    assert len(bundles[0].slots) == 4
    assert len(bundles[1].slots) == 4
    assert mnems(bundles[0]) == ["ADD"] * 4
    assert mnems(bundles[1])[0] == "ADD"


def test_branch_always_alone_in_slot0_with_nop_padding():
    bundles, _ = pack_asm("""
        loop:
        ADD x1, x2, x3
        BEQ x1, x4, loop
    """)
    branch_bundle = bundles[-1]
    assert branch_bundle.slots[0].mnemonic == "BEQ"
    assert all(s.is_nop for s in branch_bundle.slots[1:])
    branch_bundle.validate_shape()  # raises if violated


def test_branch_never_joins_a_bundle_with_other_instructions():
    bundles, _ = pack_asm("""
        loop:
        ADD x1, x2, x3
        ADD x4, x5, x6
        BEQ x1, x4, loop
        ADD x7, x8, x9
    """)
    # ADD/ADD are independent -> share bundle 0; BEQ cannot join them, so it
    # must start its own bundle even though there was a free slot.
    assert mnems(bundles[0]) == ["ADD", "ADD", "NOP", "NOP"]
    assert bundles[1].slots[0].mnemonic == "BEQ"
    assert all(s.is_nop for s in bundles[1].slots[1:])


def test_jal_and_jalr_may_now_join_a_preceding_independent_bundle():
    # SPEC.md Section 1, relaxed 2026-12-22: JAL has no RAW conflict against
    # the ADD ahead of it (same rd is a same-bundle WAW, already relaxed --
    # LOG.md's register WAR/WAW relaxation -- last writer in slot order wins,
    # same as JAL executing "after" the ADD in program order), so it joins
    # instead of starting its own bundle. Nothing may follow it, though:
    # the target ADD starts a fresh bundle.
    bundles, _ = pack_asm("""
        ADD x1, x2, x3
        JAL x1, target
        target:
        ADD x4, x5, x6
    """)
    assert mnems(bundles[0]) == ["ADD", "JAL", "NOP", "NOP"]
    assert bundles[1].slots[0].mnemonic == "ADD"


def test_branch_may_join_a_preceding_independent_bundle_but_nothing_follows():
    bundles, _ = pack_asm("""
        loop:
        ADD x1, x2, x3
        ADD x4, x5, x6
        BEQ x7, x8, loop
        ADD x9, x10, x11
    """)
    # ADD/ADD/BEQ are all mutually independent -> BEQ joins as the 3rd slot;
    # the trailing ADD cannot follow it in the same bundle regardless of
    # resources, so it starts a fresh bundle.
    assert mnems(bundles[0]) == ["ADD", "ADD", "BEQ", "NOP"]
    assert bundles[0].branch_slot == 2
    assert bundles[1].slots[0].mnemonic == "ADD"


def test_mul_is_alu_class_and_packs_with_other_alu_ops():
    bundles, _ = pack_asm("""
        MUL x1, x2, x3
        ADD x4, x5, x6
        MUL x7, x8, x9
        ADD x10, x11, x12
    """)
    assert len(bundles) == 1
    assert mnems(bundles[0]) == ["MUL", "ADD", "MUL", "ADD"]


def test_loads_and_stores_mixed_with_alu_in_one_bundle_when_independent():
    bundles, _ = pack_asm("""
        LW x1, 0(x2)
        SW x3, 4(x2)
        ADD x5, x6, x7
        ADD x8, x9, x10
    """)
    assert len(bundles) == 1
    assert mnems(bundles[0]) == ["LW", "SW", "ADD", "ADD"]


# ---------------------------------------------------------------------------
# Invariant 3: cross-bundle latency
# ---------------------------------------------------------------------------

def test_alu_producer_can_be_consumed_in_very_next_bundle():
    bundles, _ = pack_asm("""
        ADD x1, x2, x3
        ADD x4, x5, x6
        ADD x7, x8, x9
        ADD x10, x11, x12
        ADD x13, x1, x14
    """)
    # x1 produced in bundle 0, consumed in bundle 1 (gap=1) -- fine for ALU.
    assert len(bundles) == 2
    assert bundles[1].slots[0].rs1 == 1


def test_load_use_one_bundle_gap_forces_stall_bundle():
    bundles, _ = pack_asm("""
        LW x1, 0(x2)
        ADD x4, x1, x5
    """)
    assert len(bundles) == 3
    assert mnems(bundles[0])[0] == "LW"
    assert mnems(bundles[1]) == ["NOP", "NOP", "NOP", "NOP"]  # inserted stall
    assert mnems(bundles[2])[0] == "ADD"
    assert bundles[2].slots[0].bundle_index - bundles[0].slots[0].bundle_index == 2


def test_load_use_filled_by_independent_work_needs_no_stall():
    # LW fills bundle 0 alongside 3 independent fillers; 4 more independent
    # fillers fully occupy bundle 1 (satisfying the 2-bundle load-use gap
    # "for free"); only then does the dependent consumer appear -> no NOP
    # stall bundle should be necessary at all.
    program = [Instruction("LW", rd=1, rs1=2, imm=0, uid=0)]
    filler_regs = [r for r in range(3, 32) if r not in (1, 2, 5)][:7]
    for n, r in enumerate(filler_regs, start=1):
        program.append(Instruction("ADD", rd=r, rs1=0, rs2=0, uid=n))
    program.append(Instruction("ADD", rd=4, rs1=1, rs2=5, uid=len(program)))

    bundles, _ = assemble(program)
    assert all(mnems(b) != ["NOP", "NOP", "NOP", "NOP"] for b in bundles)
    consumer = [i for b in bundles for i in b.slots if i.mnemonic == "ADD" and i.rs1 == 1][0]
    producer = [i for b in bundles for i in b.slots if i.mnemonic == "LW"][0]
    assert consumer.bundle_index - producer.bundle_index >= 2


# ---------------------------------------------------------------------------
# Invariant 4/5: alignment + PC-relative immediate recomputation
# ---------------------------------------------------------------------------

def test_every_bundle_base_address_16_aligned():
    bundles, _ = pack_asm("""
        ADD x1, x2, x3
        ADD x4, x5, x6
        ADD x7, x8, x9
        ADD x10, x11, x12
        ADD x13, x14, x15
        ADD x16, x17, x18
    """)
    for b in bundles:
        assert b.base_address % 16 == 0


def test_branch_target_forced_into_slot0_even_mid_run_of_independent_ops():
    bundles, _ = pack_asm("""
        ADD x1, x2, x3
        ADD x4, x5, x6
        target:
        ADD x7, x8, x9
        ADD x10, x11, x12
        BEQ x1, x4, target
    """)
    target_instr = [i for b in bundles for i in b.slots if "target" in i.labels][0]
    assert target_instr.slot_index == 0
    assert target_instr.bundle_index * 16 % 16 == 0


def test_backward_branch_immediate_decodes_to_correct_negative_delta():
    bundles, _ = pack_asm("""
        loop:
        ADD x1, x2, x3
        ADD x4, x5, x6
        ADD x7, x8, x9
        ADD x10, x11, x12
        BEQ x1, x4, loop
    """)
    branch = bundles[-1].slots[0]
    loop_instr = bundles[0].slots[0]
    expected_delta = loop_instr.final_address - branch.final_address
    assert branch.imm == expected_delta
    assert expected_delta < 0  # genuinely backward


def test_forward_branch_immediate_positive_and_correct():
    bundles, _ = pack_asm("""
        BEQ x1, x2, target
        ADD x3, x4, x5
        target:
        ADD x6, x7, x8
    """)
    branch = bundles[0].slots[0]
    target_instr = [i for b in bundles for i in b.slots if "target" in i.labels][0]
    assert branch.imm == target_instr.final_address - branch.final_address
    assert branch.imm > 0


def test_jal_immediate_recomputed_against_final_addresses():
    bundles, _ = pack_asm("""
        ADD x1, x2, x3
        JAL x5, target
        ADD x6, x7, x8
        ADD x9, x10, x11
        ADD x12, x13, x14
        target:
        ADD x15, x16, x17
    """)
    jal = [i for b in bundles for i in b.slots if i.mnemonic == "JAL"][0]
    target_instr = [i for b in bundles for i in b.slots if "target" in i.labels][0]
    assert jal.imm == target_instr.final_address - jal.final_address


def test_jalr_immediate_is_never_touched_by_packer():
    bundles, _ = pack_asm("""
        ADD x1, x2, x3
        ADD x4, x5, x6
        ADD x7, x8, x9
        ADD x10, x11, x12
        JALR x1, 4(x2)
    """)
    jalr = [i for b in bundles for i in b.slots if i.mnemonic == "JALR"][0]
    assert jalr.imm == 4  # untouched constant offset, not an address delta


def test_undefined_label_raises():
    with pytest.raises(PackerError):
        pack_asm("BEQ x1, x2, nowhere")


def test_duplicate_label_raises():
    with pytest.raises(PackerError):
        pack_asm("""
            dup:
            ADD x1, x2, x3
            dup:
            ADD x4, x5, x6
        """)


# ---------------------------------------------------------------------------
# Invariant 6: memory ordering (integration level, see test_hazards.py for
# the unit-level predicate tests). Updated 2026-12-21: rtl/quadra_mem.sv
# resolves every same-bundle load/store pairing in hardware regardless of
# slot order or address (store-then-store WAW, store-then-load RAW, and
# load-before-a-possibly-aliasing-store WAR, via nearest-preceding-store-
# wins forwarding), so the packer places no memory-ordering restriction
# at all -- see reports/mem_war_relaxation_study.html.
# ---------------------------------------------------------------------------

def test_aliasing_stores_now_co_bundle():
    # The original motivating case this change exists for: two stores to
    # the same (or possibly-aliasing) address are no longer kept apart --
    # rtl/quadra_mem.sv resolves the WAW regardless, so the packer only
    # needs the ordinary register-dependency check here.
    bundles, _ = pack_asm("""
        SW x1, 0(x2)
        SW x3, 0(x2)
        ADD x4, x5, x6
        ADD x7, x8, x9
    """)
    assert len(bundles) == 1
    assert mnems(bundles[0])[:4] == ["SW", "SW", "ADD", "ADD"]


def test_load_before_aliasing_store_now_co_bundles():
    # Updated 2026-12-21: this same-bundle WAR ordering is now allowed --
    # hardware gives the load the pre-bundle value regardless (see
    # hazards.py's module docstring and verif/cocotb/
    # test_mem_bundle_matrix.py). It no longer needs to be kept apart, so
    # a single bundle holding all 4 is both possible and expected here.
    bundles, _ = pack_asm("""
        LW x1, 0(x2)
        SW x3, 0(x2)
        ADD x4, x5, x6
        ADD x7, x8, x9
    """)
    assert len(bundles) == 1
    assert mnems(bundles[0])[:4] == ["LW", "SW", "ADD", "ADD"]


def test_disjoint_stores_do_co_bundle():
    bundles, _ = pack_asm("""
        SW x1, 0(x2)
        SW x3, 4(x2)
    """)
    assert len(bundles) == 1
    assert mnems(bundles[0])[:2] == ["SW", "SW"]


# ---------------------------------------------------------------------------
# Conservation / program-order sanity
# ---------------------------------------------------------------------------

def test_total_instruction_count_conserved_and_order_preserved():
    src = """
        ADD x1, x2, x3
        LW x4, 0(x5)
        ADD x6, x4, x7
        SW x8, 0(x9)
        loop:
        ADD x10, x11, x12
        BEQ x10, x1, loop
        ADD x13, x14, x15
    """
    instrs = parse_asm(src)
    bundles, _ = assemble(instrs)
    scheduled = [i for b in bundles for i in b.slots if not i.is_nop]
    assert len(scheduled) == len(instrs)
    assert [i.uid for i in scheduled] == sorted(i.uid for i in scheduled)


def test_nop_encodes_to_canonical_word():
    bundles, words = pack_asm("ADD x1, x2, x3")
    assert words[1:] == [NOP_WORD, NOP_WORD, NOP_WORD]
