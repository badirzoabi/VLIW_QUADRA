"""
ID-stage directed tests, from SPEC.md section 3.

Covers:
  - the 8 RF read ports bound per slot (slot i -> R(2i)=rs1, R(2i+1)=rs2)
  - the WB -> D bypass, for a consumer exactly 3 bundles behind its
    producer (the same-cycle RF write/read collision)

Correctness is observed externally (per verif/DUT_INTERFACE.md strategy 1)
by routing every value under test through a register that gets stored to
data memory, then checking the stored word -- no internal RF visibility is
assumed.
"""

import cocotb
from cocotb.triggers import RisingEdge, ReadOnly

import isa
from harness import Harness

BASE = 0x1000  # scratch data memory region for this file's SW targets
BASE_REG = 28   # dedicated pointer register, materialized via LUI+ADDI
                # (SW/LW immediates are only 12 bits -- BASE itself does not
                # fit, so every dump in this file stores through BASE_REG
                # with a small offset, never as a raw immediate off x0).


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
async def test_rf_read_port_binding_per_slot(dut):
    """slot i must read R(2i) for rs1 and R(2i+1) for rs2, per SPEC.md
    section 0/3. Seed x1..x8 with distinct known values, far enough back
    that no forwarding is needed (plain RF array read), then issue one
    bundle whose 4 slots each add a *different* pair of those registers,
    and verify each slot's result lands in the register SPEC.md's binding
    predicts -- a wrong port mapping would swap/mix the sums."""
    h = await _setup(dut)
    seed = [
        isa.bundle(isa.addi(1, 0, 10)),
        isa.bundle(isa.addi(2, 0, 20)),
        isa.bundle(isa.addi(3, 0, 30)),
        isa.bundle(isa.addi(4, 0, 40)),
        isa.bundle(isa.addi(5, 0, 50)),
        isa.bundle(isa.addi(6, 0, 60)),
        isa.bundle(isa.addi(7, 0, 70)),
        isa.bundle(isa.addi(8, 0, 80)),
    ]
    # Plenty of independent filler so none of the ADDI->ADD pairs needs
    # forwarding -- we are testing RF-array reads, not the forward network.
    filler = [isa.bundle() for _ in range(6)]

    compute = isa.bundle(
        slot0=isa.add(11, 1, 2),   # x11 = x1+x2  = 30
        slot1=isa.add(12, 3, 4),   # x12 = x3+x4  = 70
        slot2=isa.add(13, 5, 6),   # x13 = x5+x6  = 110
        slot3=isa.add(14, 7, 8),   # x14 = x7+x8  = 150
    )
    dump = isa.bundle(
        slot0=isa.sw(BASE_REG, 11, 0),
        slot1=isa.sw(BASE_REG, 12, 4),
        slot2=isa.sw(BASE_REG, 13, 8),
        slot3=isa.sw(BASE_REG, 14, 12),
    )
    prog = _li_base() + seed + filler + [compute] + [isa.bundle() for _ in range(4)] + [dump]
    await _run_and_drain(h, prog, drain_cycles=8)

    assert h.get_dmem_word(BASE + 0) == 30
    assert h.get_dmem_word(BASE + 4) == 70
    assert h.get_dmem_word(BASE + 8) == 110
    assert h.get_dmem_word(BASE + 12) == 150


@cocotb.test()
async def test_wb_to_d_bypass_3_bundles_behind(dut):
    """A consumer exactly 3 bundles behind its producer lands in ID the
    same cycle the producer commits in WB (ID@N -> EX@N+1 -> MEM@N+2 ->
    WB@N+3). The combinational RF read can't see that same-cycle write,
    so the WB->D bypass (SPEC.md section 3) must supply it instead. If the
    bypass is missing, the consumer reads the stale (pre-write) RF value."""
    h = await _setup(dut)
    producer = isa.bundle(isa.addi(9, 0, 0x55))  # bundle 0: x9 = 0x55
    b1 = isa.bundle(isa.addi(10, 0, 1))          # bundle 1 (filler, ID@1..)
    b2 = isa.bundle(isa.addi(10, 10, 1))         # bundle 2 (filler)
    consumer = isa.bundle(isa.add(20, 9, 0))     # bundle 3: x20 = x9 (+0)
    dump = isa.bundle(isa.sw(BASE_REG, 20, 0x40))
    prog = _li_base() + [producer, b1, b2, consumer] + [isa.bundle() for _ in range(3)] + [dump]
    await _run_and_drain(h, prog, drain_cycles=6)

    val = h.get_dmem_word(BASE + 0x40)
    assert val == 0x55, (
        f"WB->D bypass failed: consumer 3 bundles behind got {val:#x}, "
        f"expected 0x55 (producer's bypassed value, not a stale RF read)"
    )


@cocotb.test()
async def test_wb_to_d_bypass_two_ports_same_register(dut):
    """Two different read ports in the *same* consumer bundle requesting
    the *same* 3-bundles-back register must both get the bypassed value
    (SPEC.md section 3 explicitly says no priority arbitration is needed
    across WB ports -- this checks the ID-side consumer fan-out, a
    distinct question from which WB port supplies it)."""
    h = await _setup(dut)
    producer = isa.bundle(isa.addi(9, 0, 0x77))
    b1 = isa.bundle()
    b2 = isa.bundle()
    # slot0: x21 = x9 + x9 ; slot1: x22 = x9 + 0  -- both read x9.
    consumer = isa.bundle(slot0=isa.add(21, 9, 9), slot1=isa.add(22, 9, 0))
    dump = isa.bundle(slot0=isa.sw(BASE_REG, 21, 0x50), slot1=isa.sw(BASE_REG, 22, 0x54))
    prog = _li_base() + [producer, b1, b2, consumer] + [isa.bundle() for _ in range(3)] + [dump]
    await _run_and_drain(h, prog, drain_cycles=6)

    assert h.get_dmem_word(BASE + 0x50) == 0x77 * 2
    assert h.get_dmem_word(BASE + 0x54) == 0x77
