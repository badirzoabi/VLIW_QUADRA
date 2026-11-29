"""
EX-stage directed tests, from SPEC.md section 4.

Covers:
  - MEM->EX forward (1 bundle behind producer, highest priority)
  - WB->EX forward (2 bundles behind producer, used only when MEM_FWD
    doesn't match)
  - MEM_FWD > WB_FWD priority when BOTH would match the same register for
    the same consumer (two different producers, one 1-bundle-back, one
    2-bundles-back, both targeting the same architectural register --
    legal, since cross-bundle WAW is explicitly allowed per section 6)
  - lone branch/jump bundle ALU-reuse table (ALU1/ALU2/ALU3 overrides):
    JAL/JALR return-address computation (PC+4) and target computation.
"""

import cocotb
from cocotb.triggers import RisingEdge

import isa
from harness import Harness

BASE = 0x2000
BASE_REG = 28  # dedicated pointer register (SW/LW immediates are only 12
               # bits -- BASE itself does not fit as a raw offset off x0)


async def _setup(dut):
    h = Harness(dut)
    h.start_clock()
    h.start_memory_drivers()
    await h.reset()
    return h


def _li_base():
    return isa.li_bundles(BASE_REG, BASE)


async def _run_and_drain(h, bundles, base_addr=0x0, drain_cycles=8):
    h.load_program(bundles, base_addr=base_addr)
    await h.step(len(bundles) + drain_cycles)


@cocotb.test()
async def test_mem_fwd_one_bundle_behind(dut):
    """Consumer immediately after its producer (1 bundle behind): the
    producer's result is only in the EX/MEM latch, not committed -- must
    use MEM_FWD. ALU/MUL/BRANCH latency = 1 cycle per SPEC.md section 4/7.3."""
    h = await _setup(dut)
    producer = isa.bundle(isa.addi(9, 0, 0x11))
    consumer = isa.bundle(isa.addi(10, 9, 1))   # x10 = x9 + 1, 1 bundle behind
    dump = isa.bundle(isa.sw(BASE_REG, 10, 0x00))
    prog = _li_base() + [producer, consumer] + [isa.bundle() for _ in range(2)] + [dump]
    await _run_and_drain(h, prog, drain_cycles=6)
    assert h.get_dmem_word(BASE + 0x00) == 0x12


@cocotb.test()
async def test_wb_fwd_two_bundles_behind(dut):
    """Consumer 2 bundles behind its producer: must use WB_FWD (the
    producer's result is only in the MEM/WB latch by then, since MEM_FWD's
    source -- EX/MEM -- has already moved on to the next bundle)."""
    h = await _setup(dut)
    producer = isa.bundle(isa.addi(9, 0, 0x20))
    filler = isa.bundle(isa.addi(11, 0, 1))
    consumer = isa.bundle(isa.addi(10, 9, 1))   # x10 = x9+1, 2 bundles behind
    dump = isa.bundle(isa.sw(BASE_REG, 10, 0x10))
    prog = _li_base() + [producer, filler, consumer] + [isa.bundle() for _ in range(2)] + [dump]
    await _run_and_drain(h, prog, drain_cycles=6)
    assert h.get_dmem_word(BASE + 0x10) == 0x21


@cocotb.test()
async def test_mem_fwd_priority_over_wb_fwd(dut):
    """Two producers target the SAME register: producer A, 2 bundles
    behind the consumer (a WB_FWD candidate, value 100), and producer B,
    1 bundle behind the consumer (a MEM_FWD candidate, value 200). This is
    legal (cross-bundle WAW is allowed per section 6 -- writes commit in
    program order). SPEC.md section 4's strict priority (MEM_FWD > WB_FWD
    > RF) means the consumer must see B's value (200), not A's (100)."""
    h = await _setup(dut)
    prod_a = isa.bundle(isa.addi(9, 0, 100))   # x9 = 100 (oldest)
    prod_b = isa.bundle(isa.addi(9, 0, 200))   # x9 = 200 (1 bundle before consumer)
    consumer = isa.bundle(isa.addi(10, 9, 0))  # x10 = x9
    dump = isa.bundle(isa.sw(BASE_REG, 10, 0x20))
    prog = _li_base() + [prod_a, prod_b, consumer] + [isa.bundle() for _ in range(2)] + [dump]
    await _run_and_drain(h, prog, drain_cycles=6)
    val = h.get_dmem_word(BASE + 0x20)
    assert val == 200, f"MEM_FWD should win over WB_FWD: got {val}, expected 200"


@cocotb.test()
async def test_jal_return_address_and_target(dut):
    """JAL: ALU1 computes return address PC+16 (-> W1, BUG-001: PC+4 would
    land in this call's own NOP-padded slot 1), ALU3 computes the
    jump target PC+imm (SPEC.md section 4 table). Verify the return
    address lands in rd correctly (checked via a later store -- see
    verif/DUT_INTERFACE.md strategy 1) and that execution actually
    resumes at the target (checked via a poison probe at the
    fall-through, matching test_branch_flush.py's technique)."""
    h = await _setup(dut)
    jal_pc = 0x100
    target = 0x140
    lui_w, addi_w = isa.li(BASE_REG, BASE)
    prog = {
        0x00: isa.bundle(lui_w),
        0x10: isa.bundle(addi_w),
        jal_pc: isa.branch_alone_bundle(isa.jal(1, target - jal_pc)),
        jal_pc + 0x10: isa.bundle(isa.sw(BASE_REG, 0, 0x700)),  # poison: must be squashed
        jal_pc + 0x20: isa.bundle(isa.sw(BASE_REG, 0, 0x700)),  # poison: must be squashed
        target: isa.bundle(isa.sw(BASE_REG, 1, 0x30)),           # store ra (x1) for checking
    }
    for addr, b in prog.items():
        h.set_imem(addr, b)
    h.set_dmem_word(BASE + 0x700, 0xDEADBEEF)  # sentinel: poison stores would clobber this with 0
    await h.step(30)

    assert h.get_dmem_word(BASE + 0x700) == 0xDEADBEEF, "poison fall-through bundle executed (squash missing)"
    ra = h.get_dmem_word(BASE + 0x30)
    assert ra == jal_pc + 16, f"JAL return address wrong: got {ra:#x}, expected {jal_pc+16:#x}"


@cocotb.test()
async def test_jalr_computed_target_and_return_address(dut):
    """JALR: target = rs1 + imm (ALU3 override, table row 'JALR'), return
    address PC+16 via ALU1 (-> W1, BUG-001), same as JAL."""
    h = await _setup(dut)
    jalr_pc = 0x200
    target = 0x280
    lui_w, addi_w = isa.li(BASE_REG, BASE)
    prog = {
        0x00: isa.bundle(lui_w),
        0x10: isa.bundle(addi_w),
        0x20: isa.bundle(isa.addi(5, 0, target - 0x40)),  # x5 = target - 0x40 (base)
        jalr_pc: isa.branch_alone_bundle(isa.jalr(2, 5, 0x40)),  # jump to x5+0x40 = target
        jalr_pc + 0x10: isa.bundle(isa.sw(BASE_REG, 0, 0x710)),  # poison
        jalr_pc + 0x20: isa.bundle(isa.sw(BASE_REG, 0, 0x710)),  # poison
        target: isa.bundle(isa.sw(BASE_REG, 2, 0x38)),
    }
    for addr, b in prog.items():
        h.set_imem(addr, b)
    h.set_dmem_word(BASE + 0x710, 0xDEADBEEF)
    await h.step(40)

    assert h.get_dmem_word(BASE + 0x710) == 0xDEADBEEF, "poison fall-through executed (JALR squash missing)"
    ra = h.get_dmem_word(BASE + 0x38)
    assert ra == jalr_pc + 16, f"JALR return address wrong: got {ra:#x}, expected {jalr_pc+16:#x}"
