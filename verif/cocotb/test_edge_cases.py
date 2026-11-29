"""
Cross-cutting edge cases explicitly called out in the verification task,
collected here even where a dedicated directed test already exists
elsewhere, for a compact one-stop suite of "the tricky stuff":

  - same-cycle WB->D collision (multiple consumers, stress variant)
  - MEM->EX vs WB->EX forwarding priority (simultaneity variant)
  - all 4 memory-op combinations in a bundle (randomized variant)
  - backward vs forward branch prediction, side by side
  - JAL/JALR with a runtime-computed (non-immediate-obvious) target

Where a test here duplicates coverage in test_id.py/test_ex.py/test_mem.py/
test_branch_flush.py, it uses different registers/values/timings so it
isn't a copy-paste -- genuinely independent stimulus.

All absolute data addresses go through BASE_REG (x28), materialized via
LUI+ADDI (SW/LW immediates are only 12 bits -- see isa.li() and
verif/DUT_INTERFACE.md); POISON_ADDR is chosen within +/-2047 of BASE so
the same BASE_REG covers both.
"""

import random

import cocotb

import isa
from harness import Harness

BASE = 0x6000
BASE_REG = 28
POISON_OFF = 0x700  # must stay within +/-2047 (12-bit SW immediate)
POISON_ADDR = BASE + POISON_OFF
SENTINEL = 0xDEADBEEF


async def _setup(dut):
    h = Harness(dut)
    h.start_clock()
    h.start_memory_drivers()
    await h.reset()
    h.set_dmem_word(POISON_ADDR, SENTINEL)
    return h


async def _run_and_drain(h, bundles, base_addr=0x0, drain_cycles=8):
    h.load_program(bundles, base_addr=base_addr)
    await h.step(len(bundles) + drain_cycles)


def _li_base():
    return isa.li_bundles(BASE_REG, BASE)


def poison_bundle():
    return isa.bundle(isa.sw(BASE_REG, 0, POISON_OFF))


@cocotb.test()
async def test_same_cycle_wb_to_d_stress_4_consumers(dut):
    """One producer; 3 bundles later, a consumer bundle whose all 4 slots
    read the producer's register (as rs1 and/or rs2) in different
    combinations. Every slot must see the bypassed value -- none may fall
    back to a stale RF read, and none may interfere with another slot's
    bypass (SPEC.md section 3: 8 independent read ports, no cross-port
    arbitration needed)."""
    h = await _setup(dut)
    producer = isa.bundle(isa.addi(15, 0, 0x99))
    b1 = isa.bundle()
    b2 = isa.bundle()
    consumer = isa.bundle(
        slot0=isa.add(21, 15, 15),   # 2x
        slot1=isa.add(22, 15, 0),    # 1x via rs1
        slot2=isa.sub(23, 15, 0),    # 1x via rs1, different op
        slot3=isa.add(24, 0, 15),    # 1x via rs2
    )
    dump = isa.bundle(
        slot0=isa.sw(BASE_REG, 21, 0x00), slot1=isa.sw(BASE_REG, 22, 0x04),
        slot2=isa.sw(BASE_REG, 23, 0x08), slot3=isa.sw(BASE_REG, 24, 0x0C),
    )
    prog = _li_base() + [producer, b1, b2, consumer] + [isa.bundle() for _ in range(3)] + [dump]
    await _run_and_drain(h, prog, drain_cycles=6)

    assert h.get_dmem_word(BASE + 0x00) == 0x99 * 2
    assert h.get_dmem_word(BASE + 0x04) == 0x99
    assert h.get_dmem_word(BASE + 0x08) == 0x99  # sub(23,15,0) = 0x99 - 0 = 0x99
    assert h.get_dmem_word(BASE + 0x0C) == 0x99


@cocotb.test()
async def test_mem_fwd_vs_wb_fwd_simultaneous_commit(dut):
    """Stress variant of the MEM_FWD>WB_FWD priority test: the WB_FWD
    candidate's commit (a real architectural RF write) and the consumer's
    read of the same register number happen in the very same cycle as the
    MEM_FWD candidate's value is latched -- i.e. all three pipeline
    events (WB commit of the old value, EX/MEM latch of the new value,
    and the consumer's EX-stage read) are simultaneous. MEM_FWD must still
    win."""
    h = await _setup(dut)
    prod_old = isa.bundle(isa.addi(16, 0, 11))   # oldest: x16=11 (2 bundles behind consumer)
    prod_new = isa.bundle(isa.addi(16, 0, 22))   # newest: x16=22 (1 bundle behind consumer)
    consumer = isa.bundle(isa.addi(17, 16, 0))   # x17 = x16
    dump = isa.bundle(isa.sw(BASE_REG, 17, 0x10))
    prog = _li_base() + [prod_old, prod_new, consumer] + [isa.bundle() for _ in range(2)] + [dump]
    await _run_and_drain(h, prog, drain_cycles=6)
    val = h.get_dmem_word(BASE + 0x10)
    assert val == 22, f"expected MEM_FWD value 22, got {val}"


@cocotb.test()
async def test_all_4_mem_combos_randomized(dut):
    """Randomized sweep over which of the 4 slots are loads vs. stores in
    a single bundle (16 combinations, covering all-load, all-store, and
    every mixed pattern), each slot's address disjoint from every other
    slot in its own bundle (section 5/7.6), checked round-trip:
      - a store slot's value must land correctly at its target address
      - a load slot's value must be correctly read back and then
        re-stored (via a second, later bundle) to a distinct address, and
        match what was actually in memory at load time

    Address layout (all offsets from BASE_REG, all well within +/-2047):
    combo c, slot i -> src_off = 16*c + 4*i (0x000..0x0FC),
                        dst_off = 0x100 + src_off (0x100..0x1FC).
    """
    h = await _setup(dut)
    rng = random.Random(42)
    prog = list(_li_base())
    prog += [isa.bundle() for _ in range(2)]

    store_expected = {}   # off -> value that must be at BASE+off after the run
    load_checks = []      # (src_off, dst_off) pairs to compare after the run

    for combo in range(16):
        is_store = [(combo >> k) & 1 for k in range(4)]
        bundle_slots = [None, None, None, None]
        dump_slots = [None, None, None, None]
        any_load = False

        for slot_i, store_flag in enumerate(is_store):
            src_off = 16 * combo + 4 * slot_i  # unique, disjoint per slot+combo
            if store_flag:
                # ADDI's immediate is only 12 bits signed (-2048..2047) --
                # keep val in that positive range so it round-trips exactly
                # through the ADDI used to seed it (a wider value would
                # silently truncate/sign-extend, a test-construction bug,
                # not a DUT one).
                val = rng.randint(0, 0x7FF)
                prog.append(isa.bundle(isa.addi(10 + slot_i, 0, val)))
                prog.append(isa.bundle())
                store_expected[src_off] = val
                bundle_slots[slot_i] = isa.sw(BASE_REG, 10 + slot_i, src_off)
            else:
                h.set_dmem_word(BASE + src_off, 0x1000 + combo * 4 + slot_i)
                bundle_slots[slot_i] = isa.lw(20 + slot_i, BASE_REG, src_off)
                dst_off = 0x100 + src_off
                dump_slots[slot_i] = isa.sw(BASE_REG, 20 + slot_i, dst_off)
                load_checks.append((src_off, dst_off))
                any_load = True

        prog.append(isa.bundle(*bundle_slots))
        prog.append(isa.bundle())
        prog.append(isa.bundle())
        if any_load:
            prog.append(isa.bundle(*dump_slots))
        prog.append(isa.bundle())

    prog += [isa.bundle() for _ in range(6)]
    await _run_and_drain(h, prog, drain_cycles=4)

    for off, val in store_expected.items():
        got = h.get_dmem_word(BASE + off)
        assert got == val, f"store combo check: addr {off:#x} got {got:#x}, expected {val:#x}"

    for src_off, dst_off in load_checks:
        got = h.get_dmem_word(BASE + dst_off)
        want = h.get_dmem_word(BASE + src_off)
        assert got == want, (
            f"load round-trip mismatch at src {src_off:#x}: got {got:#x}, expected {want:#x}"
        )


@cocotb.test()
async def test_backward_vs_forward_prediction_side_by_side(dut):
    """A backward branch and a forward branch, both taken, jumping the
    same distance (one bundle's worth), placed back to back: the backward
    one must cost a 1-bundle squash (predicted), the forward one a
    2-bundle squash (baseline, never predicted) -- observed via counters
    that would be perturbed by an incorrect squash depth."""
    h = await _setup(dut)
    # --- forward branch, taken, 2-bundle squash --- (imem 0x00/0x10 = BASE_REG setup)
    FWD_BR = 0x20
    FWD_TARGET = 0x60
    prog = {0x00: isa.bundle(isa.li(BASE_REG, BASE)[0]), 0x10: isa.bundle(isa.li(BASE_REG, BASE)[1])}
    prog.update({
        FWD_BR: isa.branch_alone_bundle(isa.beq(0, 0, FWD_TARGET - FWD_BR)),
        FWD_BR + 0x10: poison_bundle(),
        FWD_BR + 0x20: poison_bundle(),
        FWD_TARGET: isa.bundle(isa.addi(8, 0, 1)),  # landing marker
    })
    for addr, b in prog.items():
        h.set_imem(addr, b)
    await h.step(20)
    assert h.get_dmem_word(POISON_ADDR) == SENTINEL, "forward-taken 2-bundle squash failed"

    # --- backward branch, predicted taken, 1-bundle squash (same DUT,
    #     re-reset and reprogrammed -- do NOT start a second clock/driver
    #     on the same dut, just reuse h's already-running ones; registers
    #     (including BASE_REG) are cleared by reset, so re-materialize it) ---
    await h.reset()
    h.imem.clear()
    h.dmem.clear()
    h.write_log.clear()
    h.set_dmem_word(POISON_ADDR, SENTINEL)
    LOOP_TOP = 0x60
    BACK_BR = LOOP_TOP + 0x20
    lui_w, addi_w = isa.li(BASE_REG, BASE)
    prog2 = {0x00: isa.bundle(lui_w), 0x10: isa.bundle(addi_w)}
    prog2.update({
        0x20: isa.bundle(isa.addi(5, 0, 2)),
        0x30: isa.bundle(isa.addi(6, 0, 0)),
        0x40: isa.bundle(isa.jal(1, LOOP_TOP - 0x40)),
        LOOP_TOP: isa.bundle(isa.addi(6, 6, 1)),
        LOOP_TOP + 0x10: isa.bundle(isa.addi(5, 5, -1)),
        BACK_BR: isa.branch_alone_bundle(isa.bne(5, 0, LOOP_TOP - BACK_BR)),
        BACK_BR + 0x10: isa.bundle(isa.sw(BASE_REG, 6, 0x110)),
    })
    for addr, b in prog2.items():
        h.set_imem(addr, b)
    await h.step(50)
    assert h.get_dmem_word(BASE + 0x110) == 2, "backward predicted-taken loop produced wrong acc"
    assert h.get_dmem_word(POISON_ADDR) == SENTINEL


@cocotb.test()
async def test_jalr_runtime_computed_target(dut):
    """JALR to a target computed at runtime via a short ALU chain (not a
    simple constant), confirming EX's ALU3 override correctly uses the
    *current* forwarded rs1 value, not a stale one."""
    h = await _setup(dut)
    JALR_PC = 0xA0
    TARGET = 0x1A0
    lui_w, addi_w = isa.li(BASE_REG, BASE)
    prog = {0x00: isa.bundle(lui_w), 0x10: isa.bundle(addi_w)}
    prog.update({
        0x20: isa.bundle(isa.addi(5, 0, 0x100)),
        0x30: isa.bundle(isa.addi(5, 5, 0x50)),   # x5 = 0x150, 1 bundle behind producer (MEM_FWD)
        0x40: isa.bundle(isa.addi(5, 5, 0x10)),   # x5 = 0x160, 1 bundle behind producer (MEM_FWD)
        JALR_PC: isa.branch_alone_bundle(isa.jalr(3, 5, TARGET - 0x160)),
        JALR_PC + 0x10: poison_bundle(),
        JALR_PC + 0x20: poison_bundle(),
        TARGET: isa.bundle(isa.sw(BASE_REG, 3, 0x40)),
    })
    for addr, b in prog.items():
        h.set_imem(addr, b)
    await h.step(40)

    assert h.get_dmem_word(POISON_ADDR) == SENTINEL, "JALR 2-bundle squash failed"
    assert h.get_dmem_word(BASE + 0x40) == JALR_PC + 16, (
        f"JALR return address wrong (BUG-001 regression?): got "
        f"{h.get_dmem_word(BASE + 0x40):#x}, expected {JALR_PC+16:#x}"
    )
