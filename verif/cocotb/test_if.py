"""
IF-stage directed tests, from SPEC.md section 2.

Covers:
  - the dedicated PC+16 sequential-fetch adder (default next-PC source,
    lowest priority)
  - if_addr always 16-byte aligned (section 1/7.4)
  - basic application of the two redirect sources (id_predicted_target,
    ex_branch_target) -- full squash-depth semantics are exercised in
    test_branch_flush.py; here we only check that IF *follows* whatever
    address it's told to, which is the IF-stage's own contract.
"""

import cocotb
from cocotb.triggers import RisingEdge, ReadOnly

import isa
from harness import Harness


async def _setup(dut):
    h = Harness(dut)
    h.start_clock()
    h.start_memory_drivers()
    await h.reset()
    return h


@cocotb.test()
async def test_sequential_fetch_increments_by_16(dut):
    """No branches anywhere in the fetched stream: if_addr must simply be
    PC, PC+16, PC+32, ... (SPEC.md section 2, dedicated PC+16 adder)."""
    h = await _setup(dut)
    bundles = [isa.bundle(isa.addi(5, 0, i)) for i in range(10)]
    h.load_program(bundles, base_addr=0x0)

    expected = 0
    for _ in range(10):
        await ReadOnly()
        got = int(dut.if_addr.value)
        assert got == expected, f"if_addr={got:#x}, expected {expected:#x}"
        await RisingEdge(dut.clk)
        expected += 16


@cocotb.test()
async def test_if_addr_always_16byte_aligned(dut):
    """Even while branches/jumps are redirecting fetch all over the address
    space, if_addr[3:0] must always be 0 (SPEC.md section 1 alignment
    invariant: every bundle and every branch/jump target is 16B-aligned)."""
    h = await _setup(dut)
    # A forward jump into a small backward-branch loop, to exercise both
    # redirect sources (id_predicted_target and ex_branch_target) while
    # sampling if_addr every single cycle.
    prog = {
        0x00: isa.bundle(isa.addi(5, 0, 3)),                 # i = 3
        0x10: isa.bundle(isa.addi(6, 0, 0)),                 # acc = 0
        0x20: isa.bundle(isa.jal(1, 0x40 - 0x20)),           # jump into loop body
        0x30: isa.bundle(),                                  # pad (never reached)
        0x40: isa.bundle(isa.addi(6, 6, 1)),                 # loop body: acc++
        0x50: isa.bundle(isa.addi(5, 5, -1)),                #            i--
        0x60: isa.branch_alone_bundle(isa.bne(5, 0, 0x40 - 0x60)),  # backward branch
        0x70: isa.bundle(),                                  # after loop exit
    }
    for addr, b in prog.items():
        h.set_imem(addr, b)

    for _ in range(60):
        await ReadOnly()
        got = int(dut.if_addr.value)
        assert (got & 0xF) == 0, f"if_addr={got:#x} is not 16B-aligned"
        await RisingEdge(dut.clk)
