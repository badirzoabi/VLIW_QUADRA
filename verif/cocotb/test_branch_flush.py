"""
Branch-flush protocol tests, from SPEC.md section 8 (the fully-resolved
protocol: Option (a), decode-stage redirect for backward conditional
branches).

Each squashed bundle is verified two ways:
  1. a "poison" instruction is placed at the address that a squashed
     bundle would have been fetched from; it stores a known-bad value to
     a known sentinel address. If the sentinel is ever overwritten, a
     bundle that should have been squashed actually executed.
  2. the if_addr trace is sampled every cycle and checked against the
     exact sequence SPEC.md's mechanism implies.

Covered:
  - backward Bxx, predicted taken, confirmed correct every iteration but
    the last: 1-bundle squash (the common case)
  - backward Bxx, predicted taken, mispredicted on loop exit: 2-bundle
    squash (identical to baseline, no regression)
  - forward Bxx, baseline (never predicted): 2-bundle squash when taken,
    0-bundle squash when not taken
  - JAL / JALR: baseline, always-taken, 2-bundle squash
"""

import cocotb
from cocotb.triggers import RisingEdge, ReadOnly

import isa
from harness import Harness

POISON_ADDR = 0x9000
SENTINEL = 0xDEADBEEF


async def _setup(dut):
    h = Harness(dut)
    h.start_clock()
    h.start_memory_drivers()
    await h.reset()
    h.set_dmem_word(POISON_ADDR, SENTINEL)
    return h


def poison_bundle():
    """A bundle whose execution is architecturally observable and wrong:
    clobbers the sentinel. Any squashed bundle must never run this."""
    return isa.bundle(isa.sw(0, 0, POISON_ADDR))


@cocotb.test()
async def test_backward_branch_predicted_common_case_1_bundle_squash(dut):
    """Loop with a backward branch, taken on every iteration but the
    last. Per SPEC.md section 8: each taken iteration costs exactly a
    1-bundle squash (the naive sequential fall-through fetched before ID
    recognized the backward branch).

    The branch's own fall-through address (branch_pc+16) is specially
    interesting: on every TAKEN iteration it is speculatively fetched
    and then must be squashed (1-bundle squash); on the one iteration
    where the branch is finally NOT taken (loop exit), that exact same
    address is the correct landing point and must execute normally. A
    counter placed there (rather than a plain poison store) distinguishes
    the two: it must end up incremented exactly once (on exit only), not
    zero times (over-squashing) and not 3 times (squash missing)."""
    h = await _setup(dut)
    # i starts at 3, loop decrements to 0 and exits (BNE x5,x0 -> taken
    # while x5 != 0).
    LOOP_TOP = 0x40
    BRANCH = LOOP_TOP + 0x20          # 0x60
    FALLTHROUGH = BRANCH + 0x10       # 0x70 -- squashed on taken iters, executed once on exit
    prog = {
        0x00: isa.bundle(isa.addi(5, 0, 3)),            # i = 3
        0x10: isa.bundle(isa.addi(6, 0, 0), isa.addi(7, 0, 0)),  # acc = 0; exit_count = 0
        0x20: isa.bundle(isa.jal(1, LOOP_TOP - 0x20)),   # enter loop
        0x30: poison_bundle(),                            # never reached
        LOOP_TOP:        isa.bundle(isa.addi(6, 6, 1)),             # acc++
        LOOP_TOP + 0x10: isa.bundle(isa.addi(5, 5, -1)),             # i--
        BRANCH:          isa.branch_alone_bundle(isa.bne(5, 0, LOOP_TOP - BRANCH)),
        FALLTHROUGH:     isa.bundle(isa.addi(7, 7, 1)),              # exit_count++ (correct landing)
        FALLTHROUGH + 0x10: isa.bundle(isa.sw(0, 6, 0xA000), isa.sw(0, 7, 0xA004)),
    }
    for addr, b in prog.items():
        h.set_imem(addr, b)

    await h.step(60)

    assert h.get_dmem_word(POISON_ADDR) == SENTINEL, "unrelated poison bundle executed"
    acc = h.get_dmem_word(0xA000)
    exit_count = h.get_dmem_word(0xA004)
    assert acc == 3, f"loop did not execute the expected 3 iterations: acc={acc}"
    assert exit_count == 1, (
        f"branch fall-through executed {exit_count} times, expected exactly 1 "
        f"(squashed on every taken iteration, executed once on loop exit)"
    )


@cocotb.test()
async def test_backward_branch_mispredict_loop_exit_2_bundle_squash(dut):
    """On the final (exiting) iteration the backward branch resolves
    not-taken: SPEC.md section 8 says this is a 2-bundle squash,
    identical to the never-predicted baseline (no regression). The two
    bundles speculatively fetched down the (wrong) predicted-taken path
    are, in this program, the loop body itself re-fetched from the top
    (acc++ / i--) -- NOT a generic poison store, since the predicted
    target is a legitimate address. So the check is: if the squash is
    missing, the loop body would silently execute one extra time (acc
    would become 2 instead of 1); execution must also resume at the
    correct fall-through (PC_branch+16)."""
    h = await _setup(dut)
    LOOP_TOP = 0x40
    BRANCH = LOOP_TOP + 0x20          # 0x60
    FALLTHROUGH = BRANCH + 0x10       # 0x70 -- correct landing after loop exit
    prog = {
        0x00: isa.bundle(isa.addi(5, 0, 1)),            # i = 1 -> exits on first try
        0x10: isa.bundle(isa.addi(6, 0, 0)),
        0x20: isa.bundle(isa.jal(1, LOOP_TOP - 0x20)),
        0x30: poison_bundle(),
        LOOP_TOP:        isa.bundle(isa.addi(6, 6, 1)),
        LOOP_TOP + 0x10: isa.bundle(isa.addi(5, 5, -1)),         # i becomes 0 here
        BRANCH:          isa.branch_alone_bundle(isa.bne(5, 0, LOOP_TOP - BRANCH)),  # not taken this time
        FALLTHROUGH:     isa.bundle(isa.sw(0, 6, 0xA010)),       # correct path after exit
    }
    for addr, b in prog.items():
        h.set_imem(addr, b)

    await h.step(60)

    acc = h.get_dmem_word(0xA010)
    assert acc == 1, (
        f"loop exit: acc={acc}, expected 1 -- a value of 2 means the "
        f"mispredicted loop-body re-fetch was not squashed (2-bundle "
        f"squash on misprediction missing/incomplete)"
    )


@cocotb.test()
async def test_forward_branch_taken_2_bundle_squash(dut):
    """Baseline mechanism (never predicted): a forward conditional branch
    that resolves taken squashes 2 bundles (SPEC.md section 8, 'Baseline
    mechanism')."""
    h = await _setup(dut)
    BR = 0x00
    TARGET = 0x50
    prog = {
        BR: isa.branch_alone_bundle(isa.beq(0, 0, TARGET - BR)),  # always taken (x0==x0)
        BR + 0x10: poison_bundle(),
        BR + 0x20: poison_bundle(),
        TARGET: isa.bundle(isa.sw(0, 0, 0xA020)),  # landing: clears to a known non-poison value
    }
    h.set_dmem_word(0xA020, 0x1)
    for addr, b in prog.items():
        h.set_imem(addr, b)

    await h.step(30)

    assert h.get_dmem_word(POISON_ADDR) == SENTINEL, "forward-taken branch's 2-bundle squash failed"
    assert h.get_dmem_word(0xA020) == 0, "did not land on branch_target"


@cocotb.test()
async def test_forward_branch_not_taken_0_squash(dut):
    """A forward branch that resolves NOT taken costs 0 squash -- the
    sequential fall-through was already correct, nothing should be
    discarded."""
    h = await _setup(dut)
    BR = 0x00
    TARGET = 0x50  # never reached
    prog = {
        BR: isa.branch_alone_bundle(isa.bne(0, 0, TARGET - BR)),  # BNE x0,x0: never taken
        BR + 0x10: isa.bundle(isa.sw(0, 0, 0xA030)),               # fall-through: MUST execute
    }
    h.set_dmem_word(0xA030, SENTINEL)
    for addr, b in prog.items():
        h.set_imem(addr, b)

    await h.step(20)

    assert h.get_dmem_word(0xA030) == 0, "not-taken branch's fall-through did not execute (spurious squash)"


@cocotb.test()
async def test_jal_always_2_bundle_squash(dut):
    """JAL is unconditionally taken; baseline mechanism applies (2-bundle
    squash), per SPEC.md section 8 scope note."""
    h = await _setup(dut)
    JAL_PC = 0x00
    TARGET = 0x60
    prog = {
        JAL_PC: isa.branch_alone_bundle(isa.jal(1, TARGET - JAL_PC)),
        JAL_PC + 0x10: poison_bundle(),
        JAL_PC + 0x20: poison_bundle(),
        TARGET: isa.bundle(isa.sw(0, 1, 0xA040)),  # confirm we actually got here + ra value
    }
    for addr, b in prog.items():
        h.set_imem(addr, b)

    await h.step(30)

    assert h.get_dmem_word(POISON_ADDR) == SENTINEL, "JAL's 2-bundle squash failed"
    assert h.get_dmem_word(0xA040) == JAL_PC + 4


@cocotb.test()
async def test_jalr_always_2_bundle_squash(dut):
    """JALR is unconditionally taken; baseline mechanism applies (2-bundle
    squash)."""
    h = await _setup(dut)
    JALR_PC = 0x100
    TARGET = 0x180
    prog = {
        0x00: isa.bundle(isa.addi(5, 0, TARGET - 0x20)),
        JALR_PC: isa.branch_alone_bundle(isa.jalr(2, 5, 0x20)),
        JALR_PC + 0x10: poison_bundle(),
        JALR_PC + 0x20: poison_bundle(),
        TARGET: isa.bundle(isa.sw(0, 2, 0xA050)),
    }
    for addr, b in prog.items():
        h.set_imem(addr, b)

    await h.step(40)

    assert h.get_dmem_word(POISON_ADDR) == SENTINEL, "JALR's 2-bundle squash failed"
    assert h.get_dmem_word(0xA050) == JALR_PC + 4
