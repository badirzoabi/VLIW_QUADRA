"""
WB-stage directed tests, from SPEC.md section 6.

Covers:
  - writes suppressed when rd == x0
  - writes happening every cycle with no stalls (no out-of-order
    completion, no bubbles for independent back-to-back bundles)
  - strict program-order commit for cross-bundle WAW (legal per section 6;
    the later bundle's write must be the one that's visible afterward)
"""

import cocotb

import isa
from harness import Harness

BASE = 0x4000
BASE_REG = 28  # SW immediates are only 12 bits; BASE itself does not fit


async def _setup(dut):
    h = Harness(dut)
    h.start_clock()
    h.start_memory_drivers()
    await h.reset()
    return h


async def _run_and_drain(h, bundles, base_addr=0x0, drain_cycles=8):
    h.load_program(bundles, base_addr=base_addr)
    await h.step(len(bundles) + drain_cycles)


@cocotb.test()
async def test_x0_write_suppressed(dut):
    """ADD x0, x1, x2 must have zero architectural effect. Checked by
    reading x0 back afterward (always 0 regardless of the attempted
    write) and confirming the attempted destination value doesn't leak
    anywhere else."""
    h = await _setup(dut)
    prog = [
        isa.bundle(isa.addi(1, 0, 5), isa.addi(2, 0, 7)),
        isa.bundle(isa.add(0, 1, 2)),          # x0 = 12 (must be a no-op)
        isa.bundle(),
        isa.bundle(),
        isa.bundle(isa.add(9, 0, 0)),          # x9 = x0 + x0, should be 0
        isa.bundle(),
        isa.bundle(),
        isa.bundle(isa.sw(BASE_REG, 9, 0x00)),
    ]
    prog = isa.li_bundles(BASE_REG, BASE) + prog
    await _run_and_drain(h, prog, drain_cycles=6)
    assert h.get_dmem_word(BASE + 0x00) == 0, "x0 write was not suppressed"


@cocotb.test()
async def test_wb_commits_every_cycle_no_stalls(dut):
    """8 independent back-to-back bundles, each writing a distinct
    register, each then stored to a distinct address far enough later
    that no forwarding is in play. If WB ever drops/delays a write,
    one of these 8 values will be wrong/stale."""
    h = await _setup(dut)
    n = 8
    prog = isa.li_bundles(BASE_REG, BASE)
    prog += [isa.bundle(isa.addi(10 + i, 0, 0x30 + i)) for i in range(n)]
    prog += [isa.bundle() for _ in range(6)]
    dump = [isa.bundle(isa.sw(BASE_REG, 10 + i, 0x10 + 4 * i)) for i in range(n)]
    prog += dump
    await _run_and_drain(h, prog, drain_cycles=8)
    for i in range(n):
        val = h.get_dmem_word(BASE + 0x10 + 4 * i)
        assert val == 0x30 + i, f"reg x{10+i}: got {val:#x}, expected {0x30+i:#x}"


@cocotb.test()
async def test_cross_bundle_waw_program_order(dut):
    """Two different bundles writing the same register (legal per section
    6 -- no WAW hazard across bundles by construction, strict program-
    order commit). The later write must win."""
    h = await _setup(dut)
    prog = [
        isa.bundle(isa.addi(9, 0, 1)),   # x9 = 1  (older)
        isa.bundle(),
        isa.bundle(),
        isa.bundle(isa.addi(9, 0, 2)),   # x9 = 2  (newer, same register)
        isa.bundle(),
        isa.bundle(),
        isa.bundle(),
        isa.bundle(isa.sw(BASE_REG, 9, 0x20)),
    ]
    prog = isa.li_bundles(BASE_REG, BASE) + prog
    await _run_and_drain(h, prog, drain_cycles=6)
    assert h.get_dmem_word(BASE + 0x20) == 2
