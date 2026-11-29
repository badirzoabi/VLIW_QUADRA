"""
MEM-stage directed tests, from SPEC.md section 5.

Covers:
  - all 4 generic R/W ports (M0-M3) independently configured per slot
  - the 4 memory-op combinations within one bundle: all-load, all-store,
    load/store pairs, store/load pairs
  - load latency: a load's result is only usable 2 bundles later (via
    WB->EX), never 1 (MEM->EX never carries load data -- see
    DUT_INTERFACE.md's derivation of why dmem reads are combinational)
"""

import cocotb

import isa
from harness import Harness

BASE = 0x3000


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
async def test_all_load_bundle(dut):
    """4 loads in one bundle, 4 disjoint addresses, one per port."""
    h = await _setup(dut)
    for i in range(4):
        h.set_dmem_word(BASE + 0x00 + 4 * i, 0xA0 + i)
    setup_base = isa.bundle(isa.addi(1, 0, BASE))
    loads = isa.bundle(
        slot0=isa.lw(11, 1, 0x00),
        slot1=isa.lw(12, 1, 0x04),
        slot2=isa.lw(13, 1, 0x08),
        slot3=isa.lw(14, 1, 0x0C),
    )
    dump = isa.bundle(
        slot0=isa.sw(0, 11, BASE + 0x100),
        slot1=isa.sw(0, 12, BASE + 0x104),
        slot2=isa.sw(0, 13, BASE + 0x108),
        slot3=isa.sw(0, 14, BASE + 0x10C),
    )
    prog = [setup_base, isa.bundle(), loads] + [isa.bundle() for _ in range(3)] + [dump]
    await _run_and_drain(h, prog, drain_cycles=6)
    for i in range(4):
        assert h.get_dmem_word(BASE + 0x100 + 4 * i) == 0xA0 + i


@cocotb.test()
async def test_all_store_bundle(dut):
    """4 stores in one bundle, 4 disjoint addresses, one per port."""
    h = await _setup(dut)
    setup_base = isa.bundle(isa.addi(1, 0, BASE))
    setup_vals = isa.bundle(
        slot0=isa.addi(11, 0, 0xB0),
        slot1=isa.addi(12, 0, 0xB1),
        slot2=isa.addi(13, 0, 0xB2),
        slot3=isa.addi(14, 0, 0xB3),
    )
    stores = isa.bundle(
        slot0=isa.sw(1, 11, 0x200),
        slot1=isa.sw(1, 12, 0x204),
        slot2=isa.sw(1, 13, 0x208),
        slot3=isa.sw(1, 14, 0x20C),
    )
    prog = [setup_base, setup_vals, isa.bundle(), stores] + [isa.bundle() for _ in range(4)]
    await _run_and_drain(h, prog, drain_cycles=4)
    for i in range(4):
        assert h.get_dmem_word(BASE + 0x200 + 4 * i) == 0xB0 + i


@cocotb.test()
async def test_load_store_pairs_bundle(dut):
    """2 loads + 2 stores in one bundle (slot0,1 = load; slot2,3 = store),
    all to addresses the packer could prove disjoint."""
    h = await _setup(dut)
    h.set_dmem_word(BASE + 0x300, 0xC0)
    h.set_dmem_word(BASE + 0x304, 0xC1)
    setup_base = isa.bundle(isa.addi(1, 0, BASE), isa.addi(2, 0, 0x55))
    mixed = isa.bundle(
        slot0=isa.lw(11, 1, 0x300),
        slot1=isa.lw(12, 1, 0x304),
        slot2=isa.sw(1, 2, 0x310),
        slot3=isa.sw(1, 2, 0x314),
    )
    dump = isa.bundle(slot0=isa.sw(0, 11, BASE + 0x320), slot1=isa.sw(0, 12, BASE + 0x324))
    prog = [setup_base, isa.bundle(), mixed] + [isa.bundle() for _ in range(3)] + [dump]
    await _run_and_drain(h, prog, drain_cycles=6)
    assert h.get_dmem_word(BASE + 0x320) == 0xC0
    assert h.get_dmem_word(BASE + 0x324) == 0xC1
    assert h.get_dmem_word(BASE + 0x310) == 0x55
    assert h.get_dmem_word(BASE + 0x314) == 0x55


@cocotb.test()
async def test_store_load_pairs_bundle(dut):
    """2 stores + 2 loads in one bundle (slot0,1 = store; slot2,3 = load),
    the mirror arrangement of the previous test."""
    h = await _setup(dut)
    h.set_dmem_word(BASE + 0x400, 0xD0)
    h.set_dmem_word(BASE + 0x404, 0xD1)
    setup_base = isa.bundle(isa.addi(1, 0, BASE), isa.addi(2, 0, 0x66))
    mixed = isa.bundle(
        slot0=isa.sw(1, 2, 0x410),
        slot1=isa.sw(1, 2, 0x414),
        slot2=isa.lw(13, 1, 0x400),
        slot3=isa.lw(14, 1, 0x404),
    )
    dump = isa.bundle(slot0=isa.sw(0, 13, BASE + 0x420), slot1=isa.sw(0, 14, BASE + 0x424))
    prog = [setup_base, isa.bundle(), mixed] + [isa.bundle() for _ in range(3)] + [dump]
    await _run_and_drain(h, prog, drain_cycles=6)
    assert h.get_dmem_word(BASE + 0x410) == 0x66
    assert h.get_dmem_word(BASE + 0x414) == 0x66
    assert h.get_dmem_word(BASE + 0x420) == 0xD0
    assert h.get_dmem_word(BASE + 0x424) == 0xD1


@cocotb.test()
async def test_load_latency_wb_fwd_two_bundles_behind(dut):
    """A load's result is only ready at the end of MEM (SPEC.md section 5):
    a consumer 2 bundles behind must get it via WB_FWD. (A 1-bundle-behind
    consumer would need MEM_FWD, which never carries load data -- that
    scheduling is a packer-trusted-invariant violation per section 7.3 and
    is deliberately not exercised here, since its result is undefined by
    design.)"""
    h = await _setup(dut)
    h.set_dmem_word(BASE + 0x500, 0x12345678)
    setup_base = isa.bundle(isa.addi(1, 0, BASE))
    load = isa.bundle(isa.lw(9, 1, 0x500))
    filler = isa.bundle(isa.addi(20, 0, 1))
    consumer = isa.bundle(isa.addi(10, 9, 0))  # x10 = x9, 2 bundles behind the load
    dump = isa.bundle(isa.sw(0, 10, BASE + 0x510))
    prog = [setup_base, load, filler, consumer] + [isa.bundle() for _ in range(2)] + [dump]
    await _run_and_drain(h, prog, drain_cycles=6)
    assert h.get_dmem_word(BASE + 0x510) == 0x12345678
