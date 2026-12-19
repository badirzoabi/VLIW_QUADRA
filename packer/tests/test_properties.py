"""Property-based tests (hypothesis): generate random RV32I-subset
instruction streams (straight-line and with simple backward/forward
branches) and assert every SPEC.md Section 7 packer-trusted invariant
holds on the packed output, independent of any particular hand-picked
example.
"""

from hypothesis import given, settings, HealthCheck
from hypothesis import strategies as st

from packer import Instruction, assemble, pack, resolve_addresses_and_immediates
from packer.hazards import has_bundle_conflict, has_register_conflict, may_alias, min_gap_for_producer

REGS = list(range(1, 16))  # avoid x0; keep the register pool small so hazards are common
BASE_REGS = list(range(1, 6))  # small base-register pool so aliasing is common too
OFFSETS = [0, 4, 8, 12, -4, -8]

alu_mnem = st.sampled_from(["ADD", "SUB", "AND", "OR", "XOR", "SLL", "SLT", "MUL"])
load_mnem = st.sampled_from(["LW", "LH", "LB"])
store_mnem = st.sampled_from(["SW", "SH", "SB"])


@st.composite
def alu_instr(draw, uid):
    m = draw(alu_mnem)
    rd, rs1, rs2 = draw(st.sampled_from(REGS)), draw(st.sampled_from(REGS)), draw(st.sampled_from(REGS))
    return Instruction(m, rd=rd, rs1=rs1, rs2=rs2, uid=uid)


@st.composite
def mem_instr(draw, uid):
    is_load = draw(st.booleans())
    base = draw(st.sampled_from(BASE_REGS))
    off = draw(st.sampled_from(OFFSETS))
    if is_load:
        m = draw(load_mnem)
        rd = draw(st.sampled_from(REGS))
        return Instruction(m, rd=rd, rs1=base, imm=off, uid=uid)
    else:
        m = draw(store_mnem)
        rs2 = draw(st.sampled_from(REGS))
        return Instruction(m, rs1=base, rs2=rs2, imm=off, uid=uid)


@st.composite
def straight_line_program(draw, min_size=1, max_size=20):
    n = draw(st.integers(min_value=min_size, max_value=max_size))
    instrs = []
    for uid in range(n):
        kind = draw(st.sampled_from(["alu", "alu", "alu", "mem"]))  # bias toward ALU
        if kind == "alu":
            instrs.append(draw(alu_instr(uid)))
        else:
            instrs.append(draw(mem_instr(uid)))
    return instrs


def all_scheduled_pairs_per_bundle(bundles):
    for b in bundles:
        real = [s for s in b.slots if not s.is_nop]
        yield b, real


# ---------------------------------------------------------------------------
# Core invariants over random straight-line programs (no control flow)
# ---------------------------------------------------------------------------

@settings(max_examples=200, suppress_health_check=[HealthCheck.too_slow])
@given(instrs=straight_line_program())
def test_no_within_bundle_raw_hazard(instrs):
    # Updated 2026-12-19: only RAW is still packer-excluded (WAR/WAW are
    # hardware-resolved). real[] is slot-ordered oldest-first, so
    # real[i] (i < j) is earlier in program order than real[j] --
    # exactly has_register_conflict's (earlier, later) parameter order.
    bundles = pack([Instruction(**vars(i)) for i in instrs])
    for b, real in all_scheduled_pairs_per_bundle(bundles):
        for i in range(len(real)):
            for j in range(i + 1, len(real)):
                assert not has_register_conflict(real[i], real[j]), (
                    f"bundle {b.index} has a RAW hazard between "
                    f"{real[i]} (slot {i}) and {real[j]} (slot {j})")


@settings(max_examples=200, suppress_health_check=[HealthCheck.too_slow])
@given(instrs=straight_line_program())
def test_no_load_before_possibly_aliasing_later_store(instrs):
    # SPEC.md Section 7 invariant 6, updated 2026-12-18: hardware
    # (rtl/quadra_mem.sv's store-to-load forwarding + per-byte WAW
    # priority) now resolves store-then-store and store-then-load
    # regardless of address -- the ONE ordering it can't give correct
    # results for is an earlier-slot load against a later-slot store to a
    # possibly-overlapping address (this memory model is write-first, so
    # the load would need the pre-bundle value, which isn't preserved).
    # That's the only thing the packer still has to prevent.
    bundles = pack([Instruction(**vars(i)) for i in instrs])
    for b, real in all_scheduled_pairs_per_bundle(bundles):
        for i in range(len(real)):
            for j in range(i + 1, len(real)):
                if real[i].is_load and real[j].is_store:
                    assert not may_alias(real[i], real[j]), (
                        f"bundle {b.index} schedules load {real[i]} (slot {i}) "
                        f"before possibly-aliasing store {real[j]} (slot {j})")


@settings(max_examples=200, suppress_health_check=[HealthCheck.too_slow])
@given(a=mem_instr(0), b=mem_instr(1))
def test_memory_ordering_never_blocks_except_store_after_earlier_load(a, b):
    # Direct property on has_bundle_conflict itself: with no register
    # conflict, the only way it can return True for a memory-class pair is
    # candidate=a, other=b, and they may alias. b is "already_in_bundle"
    # (earlier), a is the candidate (later) -- has_register_conflict's
    # (earlier, later) order is (b, a), matching has_bundle_conflict's own
    # internal call.
    if has_register_conflict(b, a):
        return
    blocked = has_bundle_conflict(a, [b])
    expected = a.is_store and b.is_load and may_alias(a, b)
    assert blocked == expected, (
        f"has_bundle_conflict({a}, [{b}]) = {blocked}, expected {expected}")


@settings(max_examples=200, suppress_health_check=[HealthCheck.too_slow])
@given(a=alu_instr(0), b=alu_instr(1))
def test_register_war_waw_never_blocks_bundling(a, b):
    # Updated 2026-12-19: a same-bundle WAR or WAW is hardware-resolved,
    # no longer packer-excluded. b is earlier, a is the candidate (later)
    # -- has_bundle_conflict must not block solely on a WAR/WAW relation
    # between them (it may still block on a genuine RAW, which this skips).
    if has_register_conflict(b, a):
        return
    assert not has_bundle_conflict(a, [b]), (
        f"has_bundle_conflict({a}, [{b}]) blocked a non-RAW register "
        f"relationship (WAR/WAW should be hardware-resolved)")


@settings(max_examples=200, suppress_health_check=[HealthCheck.too_slow])
@given(instrs=straight_line_program())
def test_bundle_never_exceeds_four_slots_and_is_exactly_four_wide(instrs):
    bundles = pack([Instruction(**vars(i)) for i in instrs])
    for b in bundles:
        assert len(b.slots) == 4


@settings(max_examples=200, suppress_health_check=[HealthCheck.too_slow])
@given(instrs=straight_line_program())
def test_cross_bundle_latency_respected(instrs):
    bundles = pack([Instruction(**vars(i)) for i in instrs])
    last_write = {}
    for b in bundles:
        for s in b.slots:
            if s.is_nop:
                continue
            for r in s.use_regs():
                if r in last_write:
                    prod_bundle, prod_instr = last_write[r]
                    gap = b.index - prod_bundle
                    assert gap >= min_gap_for_producer(prod_instr), (
                        f"consumer {s} in bundle {b.index} reads x{r} too "
                        f"soon after producer {prod_instr} in bundle {prod_bundle}")
            for r in s.def_regs():
                last_write[r] = (b.index, s)


@settings(max_examples=200, suppress_health_check=[HealthCheck.too_slow])
@given(instrs=straight_line_program())
def test_program_order_and_conservation(instrs):
    fresh = [Instruction(**vars(i)) for i in instrs]
    bundles = pack(fresh)
    scheduled = [s for b in bundles for s in b.slots if not s.is_nop]
    assert len(scheduled) == len(fresh)
    assert [s.uid for s in scheduled] == sorted(s.uid for s in scheduled)


@settings(max_examples=200, suppress_health_check=[HealthCheck.too_slow])
@given(instrs=straight_line_program())
def test_all_bundle_addresses_16_byte_aligned(instrs):
    bundles = pack([Instruction(**vars(i)) for i in instrs])
    for b in bundles:
        assert b.base_address % 16 == 0
        for idx, s in enumerate(b.slots):
            assert s.final_address == b.base_address + 4 * idx


@settings(max_examples=100, suppress_health_check=[HealthCheck.too_slow])
@given(instrs=straight_line_program(min_size=1, max_size=12))
def test_no_branch_in_straight_line_means_no_lone_branch_bundles(instrs):
    bundles = pack([Instruction(**vars(i)) for i in instrs])
    for b in bundles:
        assert not b.is_branch_alone


# ---------------------------------------------------------------------------
# Programs with control flow: branch-alone-in-slot0 + target alignment +
# immediate recomputation round-trip.
# ---------------------------------------------------------------------------

@st.composite
def program_with_one_backward_branch(draw):
    body = draw(straight_line_program(min_size=2, max_size=10))
    for idx, instr in enumerate(body):
        instr.uid = idx
    body[0].labels = frozenset({"loop"})
    branch_rs1 = draw(st.sampled_from(REGS))
    branch_rs2 = draw(st.sampled_from(REGS))
    branch = Instruction("BEQ", rs1=branch_rs1, rs2=branch_rs2, target_label="loop",
                          uid=len(body))
    return body + [branch]


@settings(max_examples=100, suppress_health_check=[HealthCheck.too_slow])
@given(instrs=program_with_one_backward_branch())
def test_backward_branch_program_invariants(instrs):
    bundles, words = assemble([Instruction(**vars(i)) for i in instrs])

    branch_bundles = [b for b in bundles if b.is_branch_alone]
    assert len(branch_bundles) == 1
    bb = branch_bundles[0]
    bb.validate_shape()
    assert all(s.is_nop for s in bb.slots[1:])

    target = [s for b in bundles for s in b.slots if "loop" in s.labels][0]
    assert target.slot_index == 0  # branch target forced to slot 0

    branch_instr = bb.slots[0]
    assert branch_instr.imm == target.final_address - branch_instr.final_address
    assert branch_instr.imm % 2 == 0

    # no non-branch instruction anywhere outside slot 0 is a branch/jump
    for b in bundles:
        for idx, s in enumerate(b.slots):
            if s.is_branch_or_jump:
                assert idx == 0


@settings(max_examples=50, suppress_health_check=[HealthCheck.too_slow])
@given(instrs=straight_line_program(min_size=3, max_size=15))
def test_resolve_is_idempotent_on_already_resolved_bundles(instrs):
    # Calling resolve twice must not change anything (no hidden mutation
    # bugs from re-deriving addresses that were already final).
    bundles = pack([Instruction(**vars(i)) for i in instrs])
    resolve_addresses_and_immediates(bundles)
    snapshot = [(s.bundle_index, s.slot_index, s.imm)
                for b in bundles for s in b.slots]
    resolve_addresses_and_immediates(bundles)
    snapshot2 = [(s.bundle_index, s.slot_index, s.imm)
                 for b in bundles for s in b.slots]
    assert snapshot == snapshot2
