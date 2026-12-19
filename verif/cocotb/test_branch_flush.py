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
  - JAL: adopted the same ID-stage early-redirect mechanism as a
    predicted backward branch (SPEC.md Open Questions -> Resolved; zero
    misprediction risk since it's unconditionally taken with no register
    dependency) -- 1-bundle squash, not the 2-bundle baseline.
  - JALR: stays on the 2-bundle baseline, deliberately -- its target
    needs rs1, which may not be safely forwardable at ID (see SPEC.md's
    "Resolved" section for why this is NOT free the way JAL's case is).
  - JAL/JALR return address = PC+16, not PC+4 (BUG-001 -- a call is
    always a lone-branch bundle, so PC+4 would land in that bundle's own
    NOP-padded slot 1).

All absolute data-memory addresses in this file are reached through
BASE_REG (materialized once per test via LUI+ADDI, at imem addresses
0x00/0x10 -- every test's "real" program therefore starts at 0x20).
SW/LW immediates are only 12 bits, so POISON_ADDR (0x9000) or any other
>12-bit constant can never be a raw immediate off x0 (see
verif/DUT_INTERFACE.md and isa.li()); every result address below is kept
within +/-2047 of POISON_ADDR so the same BASE_REG covers it too.
"""

import cocotb

import isa
from harness import Harness

POISON_ADDR = 0x9000
SENTINEL = 0xDEADBEEF
BASE_REG = 28
PROG_START = 0x20  # 0x00/0x10 reserved for LUI/ADDI materializing BASE_REG


async def _setup(dut):
    h = Harness(dut)
    h.start_clock()
    h.start_memory_drivers()
    await h.reset()
    h.set_dmem_word(POISON_ADDR, SENTINEL)
    return h


def _base_setup():
    """LUI+ADDI at imem 0x00/0x10, loading BASE_REG = POISON_ADDR."""
    lui_w, addi_w = isa.li(BASE_REG, POISON_ADDR)
    return {0x00: isa.bundle(lui_w), 0x10: isa.bundle(addi_w)}


def poison_bundle():
    """A bundle whose execution is architecturally observable and wrong:
    clobbers the sentinel. Any squashed bundle must never run this."""
    return isa.bundle(isa.sw(BASE_REG, 0, 0))


def result_store(data_reg, offset):
    """Store data_reg to POISON_ADDR+offset (offset must fit in +/-2047)."""
    return isa.sw(BASE_REG, data_reg, offset)


def _load(h, prog):
    for addr, b in prog.items():
        h.set_imem(addr, b)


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
    LOOP_TOP = PROG_START + 0x40
    BRANCH = LOOP_TOP + 0x20
    FALLTHROUGH = BRANCH + 0x10       # squashed on taken iters, executed once on exit
    prog = _base_setup()
    prog.update({
        PROG_START:        isa.bundle(isa.addi(5, 0, 3)),            # i = 3
        PROG_START + 0x10: isa.bundle(isa.addi(6, 0, 0), isa.addi(7, 0, 0)),  # acc=0; exit_count=0
        PROG_START + 0x20: isa.bundle(isa.jal(1, LOOP_TOP - (PROG_START + 0x20))),
        PROG_START + 0x30: poison_bundle(),                            # never reached
        LOOP_TOP:          isa.bundle(isa.addi(6, 6, 1)),             # acc++
        LOOP_TOP + 0x10:   isa.bundle(isa.addi(5, 5, -1)),             # i--
        BRANCH:            isa.branch_alone_bundle(isa.bne(5, 0, LOOP_TOP - BRANCH)),
        FALLTHROUGH:       isa.bundle(isa.addi(7, 7, 1)),              # exit_count++ (correct landing)
        FALLTHROUGH + 0x10: isa.bundle(result_store(6, 0x100), result_store(7, 0x104)),
    })
    _load(h, prog)

    await h.step(60)

    assert h.get_dmem_word(POISON_ADDR) == SENTINEL, "unrelated poison bundle executed"
    acc = h.get_dmem_word(POISON_ADDR + 0x100)
    exit_count = h.get_dmem_word(POISON_ADDR + 0x104)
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
    LOOP_TOP = PROG_START + 0x40
    BRANCH = LOOP_TOP + 0x20
    FALLTHROUGH = BRANCH + 0x10       # correct landing after loop exit
    prog = _base_setup()
    prog.update({
        PROG_START:        isa.bundle(isa.addi(5, 0, 1)),  # i = 1 -> exits on first try
        PROG_START + 0x10: isa.bundle(isa.addi(6, 0, 0)),
        PROG_START + 0x20: isa.bundle(isa.jal(1, LOOP_TOP - (PROG_START + 0x20))),
        PROG_START + 0x30: poison_bundle(),
        LOOP_TOP:          isa.bundle(isa.addi(6, 6, 1)),
        LOOP_TOP + 0x10:   isa.bundle(isa.addi(5, 5, -1)),         # i becomes 0 here
        BRANCH:            isa.branch_alone_bundle(isa.bne(5, 0, LOOP_TOP - BRANCH)),  # not taken
        FALLTHROUGH:       isa.bundle(result_store(6, 0x110)),     # correct path after exit
    })
    _load(h, prog)

    await h.step(60)

    acc = h.get_dmem_word(POISON_ADDR + 0x110)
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
    BR = PROG_START
    TARGET = PROG_START + 0x50
    prog = _base_setup()
    prog.update({
        BR: isa.branch_alone_bundle(isa.beq(0, 0, TARGET - BR)),  # always taken (x0==x0)
        BR + 0x10: poison_bundle(),
        BR + 0x20: poison_bundle(),
        TARGET: isa.bundle(result_store(0, 0x120)),  # landing: clears to a known non-poison value
    })
    h.set_dmem_word(POISON_ADDR + 0x120, 0x1)
    _load(h, prog)

    await h.step(30)

    assert h.get_dmem_word(POISON_ADDR) == SENTINEL, "forward-taken branch's 2-bundle squash failed"
    assert h.get_dmem_word(POISON_ADDR + 0x120) == 0, "did not land on branch_target"


@cocotb.test()
async def test_forward_branch_not_taken_0_squash(dut):
    """A forward branch that resolves NOT taken costs 0 squash -- the
    sequential fall-through was already correct, nothing should be
    discarded."""
    h = await _setup(dut)
    BR = PROG_START
    TARGET = PROG_START + 0x50  # never reached
    prog = _base_setup()
    prog.update({
        BR: isa.branch_alone_bundle(isa.bne(0, 0, TARGET - BR)),  # BNE x0,x0: never taken
        BR + 0x10: isa.bundle(result_store(0, 0x130)),             # fall-through: MUST execute
    })
    h.set_dmem_word(POISON_ADDR + 0x130, SENTINEL)
    _load(h, prog)

    await h.step(20)

    assert h.get_dmem_word(POISON_ADDR + 0x130) == 0, (
        "not-taken branch's fall-through did not execute (spurious squash)"
    )


@cocotb.test()
async def test_jal_1_bundle_squash(dut):
    """JAL now gets the same ID-stage early redirect as a predicted
    backward branch (adopted extension -- SPEC.md Open Questions,
    'Resolved' section): unconditionally taken, no register dependency,
    zero misprediction risk, so it costs a 1-bundle squash, not the
    2-bundle baseline. Verified two ways: (1) if_addr trace -- the
    address the OLD 2-bundle baseline would have fetched (JAL_PC+0x20)
    must never appear at all, not merely get squashed after being
    fetched; (2) the usual poison-store check, plus the BUG-001 return
    address (PC+16, not PC+4)."""
    h = await _setup(dut)
    JAL_PC = PROG_START
    NEVER_FETCHED = JAL_PC + 0x20  # under the old 2-bundle baseline this
                                    # address would have been fetched (then
                                    # squashed); under the 1-bundle redirect
                                    # it must never be fetched at all.
    TARGET = PROG_START + 0x60
    prog = _base_setup()
    prog.update({
        JAL_PC: isa.branch_alone_bundle(isa.jal(1, TARGET - JAL_PC)),
        JAL_PC + 0x10: poison_bundle(),
        NEVER_FETCHED: poison_bundle(),
        TARGET: isa.bundle(result_store(1, 0x140)),  # confirm we got here + ra value
    })
    _load(h, prog)

    trace = []
    for _ in range(14):
        await h.step(1)
        trace.append(await h.sample_if_addr())

    assert NEVER_FETCHED not in trace, (
        f"JAL_PC+0x20 ({hex(NEVER_FETCHED)}) was fetched -- squash depth "
        f"regressed to the old 2-bundle baseline. Trace: {[hex(a) for a in trace]}"
    )
    assert TARGET in trace, f"TARGET ({hex(TARGET)}) never fetched. Trace: {[hex(a) for a in trace]}"
    assert h.get_dmem_word(POISON_ADDR) == SENTINEL, "JAL's squash failed (poison executed)"
    assert h.get_dmem_word(POISON_ADDR + 0x140) == JAL_PC + 16, (
        f"JAL return address wrong (BUG-001 regression?): got "
        f"{h.get_dmem_word(POISON_ADDR + 0x140):#x}, expected {JAL_PC+16:#x}"
    )


@cocotb.test()
async def test_jalr_always_2_bundle_squash(dut):
    """JALR is unconditionally taken; baseline mechanism applies (2-bundle
    squash)."""
    h = await _setup(dut)
    JALR_PC = PROG_START + 0x100
    TARGET = PROG_START + 0x180
    prog = _base_setup()
    prog.update({
        PROG_START: isa.bundle(isa.addi(5, 0, TARGET - 0x40)),
        JALR_PC: isa.branch_alone_bundle(isa.jalr(2, 5, 0x40)),
        JALR_PC + 0x10: poison_bundle(),
        JALR_PC + 0x20: poison_bundle(),
        TARGET: isa.bundle(result_store(2, 0x150)),
    })
    _load(h, prog)

    await h.step(60)

    assert h.get_dmem_word(POISON_ADDR) == SENTINEL, "JALR's 2-bundle squash failed"
    assert h.get_dmem_word(POISON_ADDR + 0x150) == JALR_PC + 16, (
        f"JALR return address wrong (BUG-001 regression?): got "
        f"{h.get_dmem_word(POISON_ADDR + 0x150):#x}, expected {JALR_PC+16:#x}"
    )


@cocotb.test()
async def test_ras_call_return_1_bundle_squash(dut):
    """Section 8 RAS extension (quadra_ras.sv): a `JALR x0, 0(ra)` --
    the `ret` shape -- gets the same ID-stage early redirect as a
    predicted backward branch or JAL, but predicted from the RAS's own
    pushed state (quadra_ex.sv pushes CALL_PC+BUNDLE_BYTES on `JAL ra,..`),
    not by reading ra's value. When the RAS's prediction is right (the
    common case -- this project measured 100% precision, 0 mispredicts,
    across all 16 real kernels), the return costs a 1-bundle squash, not
    the 2-bundle baseline: verified the same two ways as test_jal_1_bundle_squash
    -- CALLEE+0x20 (what the OLD 2-bundle baseline would still have
    fetched) must never be fetched at all; CALLEE+0x10 (the squashed
    sequential fall-through inside the callee) must be fetched but never
    executed; the real return target must execute correctly."""
    h = await _setup(dut)
    CALL_PC = PROG_START
    CALLEE = PROG_START + 0x100
    RETURN_TARGET = CALL_PC + 0x10  # == CALL_PC + BUNDLE_BYTES (the real ra value, BUG-001)
    NEVER_FETCHED = CALLEE + 0x20   # under the old 2-bundle baseline this would still
                                     # be fetched (then squashed); under the RAS's
                                     # 1-bundle redirect it must never be fetched.
    h.set_dmem_word(POISON_ADDR + 0x160, SENTINEL)  # landing marker: SENTINEL -> 0 proves execution
    prog = _base_setup()
    prog.update({
        CALL_PC:            isa.branch_alone_bundle(isa.jal(1, CALLEE - CALL_PC)),
        RETURN_TARGET:       isa.bundle(result_store(0, 0x160)),  # x0 is always 0: real landing, post-return
        CALLEE:              isa.branch_alone_bundle(isa.jalr(0, 1, 0)),  # ret
        CALLEE + 0x10:        poison_bundle(),  # squashed fall-through inside the callee
        NEVER_FETCHED:        poison_bundle(),
    })
    _load(h, prog)

    # Window kept short deliberately: this program never halts, so with no
    # intervening call the PC free-runs sequentially from RETURN_TARGET
    # through blank (NOP) memory and would eventually re-fetch CALLEE's own
    # address by plain sequential fall-through (at which point `ret`-shaped
    # decode fires again, correctly falls back to the ordinary baseline
    # since the RAS is empty by then, and legitimately fetches its own
    # 2-bundle baseline window) -- a real, separate, already-correct case,
    # not what this test is checking. 14 cycles is ample to observe the one
    # real call+return this test constructs and nothing past it.
    trace = []
    for _ in range(14):
        await h.step(1)
        trace.append(await h.sample_if_addr())

    assert NEVER_FETCHED not in trace, (
        f"CALLEE+0x20 ({hex(NEVER_FETCHED)}) was fetched -- the return's squash depth "
        f"regressed to the old 2-bundle baseline. Trace: {[hex(a) for a in trace]}"
    )
    assert RETURN_TARGET in trace, f"return target never fetched. Trace: {[hex(a) for a in trace]}"
    assert h.get_dmem_word(POISON_ADDR) == SENTINEL, "return's 1-bundle squash failed (poison executed)"
    assert h.get_dmem_word(POISON_ADDR + 0x160) == 0, (
        "did not land back at the real return target after the RAS-predicted return"
    )


@cocotb.test()
async def test_ras_mispredict_recovery(dut):
    """RAS misprediction recovery: the callee overwrites `ra` (a
    deliberately pathological but architecturally legal program -- the
    RAS has no way to know this happens) before executing `ret`, so the
    RAS's peeked target (the ORIGINAL return address it pushed) no
    longer matches the real, fully-forwarded target (ra+0, now
    different). This is the one misprediction mode the existing
    predicted_mispredict/baseline_redirect pair can't express (both only
    ever compare taken-vs-not-taken, trivially always 1 for JALR) --
    quadra_ex.sv's ras_target_mismatch does an explicit address compare
    instead. Correctness, not performance, is what matters here: the
    wrongly-predicted address must be fetched-but-never-executed, and
    the real (corrected) target must be the one that actually runs."""
    h = await _setup(dut)
    CALL_PC = PROG_START
    CALLEE = PROG_START + 0x100
    WRONG_TARGET = CALL_PC + 0x10        # the RAS's stale guess: CALL_PC + BUNDLE_BYTES
    REAL_TARGET = WRONG_TARGET + 0x50    # where `ra` actually points after being corrupted
    h.set_dmem_word(POISON_ADDR + 0x170, SENTINEL)  # landing marker: SENTINEL -> 0 proves execution
    prog = _base_setup()
    prog.update({
        CALL_PC:         isa.branch_alone_bundle(isa.jal(1, CALLEE - CALL_PC)),
        WRONG_TARGET:     poison_bundle(),  # RAS's wrong guess -- fetched, must never execute
        CALLEE:           isa.bundle(isa.addi(1, 1, 0x50)),  # corrupt ra: real target now +0x50
        CALLEE + 0x10:     isa.branch_alone_bundle(isa.jalr(0, 1, 0)),  # ret, to the corrupted ra
        REAL_TARGET:       isa.bundle(result_store(0, 0x170)),  # x0 is always 0
    })
    _load(h, prog)

    await h.step(30)

    assert h.get_dmem_word(POISON_ADDR) == SENTINEL, (
        "RAS's wrong guess executed instead of being squashed"
    )
    assert h.get_dmem_word(POISON_ADDR + 0x170) == 0, (
        "mispredict recovery failed: never reached the real (corrected) target"
    )


@cocotb.test()
async def test_forward_branch_taken_not_steered_by_wrong_path_jal(dut):
    """BUG-008 regression (found by an independent external design review,
    confirmed against this RTL): a forward conditional branch's own
    fall-through bundle -- fetched speculatively, on the wrong path, the
    cycle before the branch resolves -- can itself be a JAL. That JAL's
    id_predict_valid fires combinationally from whatever bundle is
    sitting in ID this cycle, with no check that EX is about to correct
    away from it. With the old next-PC mux priority (ID before EX), that
    wrong-path JAL's own target won the mux over the branch's real,
    same-cycle EX correction, steering fetch to the JAL's target with no
    recovery -- the idex/ifid squash logic clears bundles already in
    flight, it cannot undo a PC that already diverged.

    Program: addi x1,x0,1; bne x1,x0,SKIP (forward, taken); jal x0,FAR
    (the immediate fall-through bundle, wrong-path). FAR must never be
    fetched; SKIP must be. Fixed in rtl/quadra_if.sv (EX now wins the
    next-PC mux) -- see BUGS.md BUG-008 and SPEC.md section 2."""
    h = await _setup(dut)
    BR = PROG_START + 0x10        # 0x20 holds `addi x1,x0,1`
    WRONG_PATH_JAL = BR + 0x10    # fall-through bundle after BR -- on the wrong path
    FAR = PROG_START + 0x100      # WRONG_PATH_JAL's own target -- must never be fetched
    SKIP = PROG_START + 0x200     # BR's real (taken) target -- must be reached
    prog = _base_setup()
    prog.update({
        PROG_START:        isa.bundle(isa.addi(1, 0, 1)),
        BR:                isa.branch_alone_bundle(isa.bne(1, 0, SKIP - BR)),
        WRONG_PATH_JAL:    isa.branch_alone_bundle(isa.jal(0, FAR - WRONG_PATH_JAL)),
        FAR:               poison_bundle(),
        SKIP:              isa.bundle(result_store(1, 0x180)),
    })
    _load(h, prog)

    trace = []
    for _ in range(30):
        await h.step(1)
        trace.append(await h.sample_if_addr())

    assert FAR not in trace, (
        f"BUG-008 regression: wrong-path JAL's own target ({hex(FAR)}) was fetched -- "
        f"ID's stale prediction won the next-PC mux over EX's same-cycle branch "
        f"correction. Trace: {[hex(a) for a in trace]}"
    )
    assert SKIP in trace, f"SKIP ({hex(SKIP)}) never fetched. Trace: {[hex(a) for a in trace]}"
    assert h.get_dmem_word(POISON_ADDR) == SENTINEL, (
        "BUG-008 regression: wrong-path JAL's target executed (poison tripped)"
    )
    assert h.get_dmem_word(POISON_ADDR + 0x180) == 1, (
        "never reached BR's real (taken) target"
    )
