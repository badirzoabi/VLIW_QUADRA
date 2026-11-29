"""
Unit-level tests for the REAL rtl/quadra_mem.sv, driven directly through
verif/adapter/quadra_mem_adapter.sv (no IF/ID/EX/WB, no instruction stream --
just raw per-slot MEM-stage stimulus each cycle).

Closes the coverage gap flagged in quadra_top_adapter.sv's header and
LOG.md: every other test in this suite exercises a *reimplementation* of
quadra_mem.sv's documented load_word semantics (the top-level adapter has
no way to tap the real module, since it has no port-level memory interface
at all). This file is the first to exercise quadra_mem.sv's own Verilog --
its internal byte array, its synchronous per-byte store write, and its
combinational load read -- directly.

Timing contract exercised here (matches rtl/quadra_mem.sv exactly): stores
are synchronous (always_ff @(posedge clk)) and only become visible to a
load on a LATER cycle; loads are combinational within their own cycle.
Same-cycle store+load to the *same* address (i.e. within one bundle) is
explicitly don't-care per SPEC.md section 5/7 invariant 6 (the packer
guarantees no intra-bundle memory aliasing) and is deliberately not tested
here -- only the realistic, in-scope "store commits, a later cycle's load
sees it" ordering is.
"""

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import RisingEdge, ReadOnly, NextTimeStep

CLK_PERIOD_NS = 10

FUNCT3_LB, FUNCT3_LH, FUNCT3_LW, FUNCT3_LBU, FUNCT3_LHU = 0b000, 0b001, 0b010, 0b100, 0b101
FUNCT3_SB, FUNCT3_SH, FUNCT3_SW = 0b000, 0b001, 0b010


def _idle_inputs(dut):
    for i in range(4):
        getattr(dut, f"e_valid_{i}").value = 0
        getattr(dut, f"e_rd_addr_{i}").value = 0
        getattr(dut, f"e_reg_write_{i}").value = 0
        getattr(dut, f"e_result_{i}").value = 0
        getattr(dut, f"e_is_load_{i}").value = 0
        getattr(dut, f"e_is_store_{i}").value = 0
        getattr(dut, f"e_store_data_{i}").value = 0
        getattr(dut, f"e_funct3_{i}").value = 0


def _drive_slot(dut, i, *, valid=1, rd_addr=0, reg_write=0, result=0,
                 is_load=0, is_store=0, store_data=0, funct3=0):
    getattr(dut, f"e_valid_{i}").value = valid
    getattr(dut, f"e_rd_addr_{i}").value = rd_addr
    getattr(dut, f"e_reg_write_{i}").value = reg_write
    getattr(dut, f"e_result_{i}").value = result & 0xFFFFFFFF
    getattr(dut, f"e_is_load_{i}").value = is_load
    getattr(dut, f"e_is_store_{i}").value = is_store
    getattr(dut, f"e_store_data_{i}").value = store_data & 0xFFFFFFFF
    getattr(dut, f"e_funct3_{i}").value = funct3


async def _setup(dut):
    cocotb.start_soon(Clock(dut.clk, CLK_PERIOD_NS, units="ns").start())
    _idle_inputs(dut)
    dut.rst_n.value = 0
    for _ in range(2):
        await RisingEdge(dut.clk)
    dut.rst_n.value = 1
    await RisingEdge(dut.clk)
    await NextTimeStep()


async def _tick_and_sample(dut):
    """Advance one clock edge (commits any pending stores), then sample
    this cycle's combinational outputs in the ReadOnly region."""
    await RisingEdge(dut.clk)
    await ReadOnly()
    out = [
        (int(getattr(dut, f"w_valid_{i}").value),
         int(getattr(dut, f"w_rd_addr_{i}").value),
         int(getattr(dut, f"w_reg_write_{i}").value),
         int(getattr(dut, f"w_data_{i}").value))
        for i in range(4)
    ]
    await NextTimeStep()
    return out


@cocotb.test()
async def test_store_then_load_roundtrip_all_widths(dut):
    """SB/SH/SW each: store a known value, then (a later cycle) load it
    back with the matching width, checking LB vs LBU and LH vs LHU
    sign/zero extension on a value whose top bit is set."""
    await _setup(dut)

    # SB 0xAB at 0x10 -- top bit of the byte is set, so LB must sign-extend
    # (0xFFFFFFAB) while LBU must zero-extend (0x000000AB).
    _drive_slot(dut, 0, is_store=1, result=0x10, store_data=0xAB, funct3=FUNCT3_SB)
    await _tick_and_sample(dut)

    _drive_slot(dut, 0, is_load=1, result=0x10, funct3=FUNCT3_LB)
    _drive_slot(dut, 1, is_load=1, result=0x10, funct3=FUNCT3_LBU)
    out = await _tick_and_sample(dut)
    assert out[0][3] == 0xFFFFFFAB, f"LB should sign-extend 0xAB, got {hex(out[0][3])}"
    assert out[1][3] == 0x000000AB, f"LBU should zero-extend 0xAB, got {hex(out[1][3])}"

    # SH 0x8CDE at 0x20 -- top bit of the halfword is set.
    _drive_slot(dut, 0, is_store=1, result=0x20, store_data=0x8CDE, funct3=FUNCT3_SH)
    await _tick_and_sample(dut)

    _drive_slot(dut, 0, is_load=1, result=0x20, funct3=FUNCT3_LH)
    _drive_slot(dut, 1, is_load=1, result=0x20, funct3=FUNCT3_LHU)
    out = await _tick_and_sample(dut)
    assert out[0][3] == 0xFFFF8CDE, f"LH should sign-extend 0x8CDE, got {hex(out[0][3])}"
    assert out[1][3] == 0x00008CDE, f"LHU should zero-extend 0x8CDE, got {hex(out[1][3])}"

    # SW a full word at 0x30, LW it back unchanged.
    _drive_slot(dut, 0, is_store=1, result=0x30, store_data=0xDEADBEEF, funct3=FUNCT3_SW)
    await _tick_and_sample(dut)

    _drive_slot(dut, 0, is_load=1, result=0x30, funct3=FUNCT3_LW)
    out = await _tick_and_sample(dut)
    assert out[0][3] == 0xDEADBEEF, f"LW mismatch: {hex(out[0][3])}"


@cocotb.test()
async def test_all_4_ports_independent_same_cycle(dut):
    """4 simultaneous stores to 4 disjoint addresses (one per port), then
    4 simultaneous loads back (deliberately permuted across ports) --
    confirms no cross-port interference in either direction."""
    await _setup(dut)

    addrs = [0x100, 0x200, 0x300, 0x400]
    vals = [0x11111111, 0x22222222, 0x33333333, 0x44444444]
    for i in range(4):
        _drive_slot(dut, i, is_store=1, result=addrs[i], store_data=vals[i], funct3=FUNCT3_SW)
    await _tick_and_sample(dut)

    # Permute: port i loads addrs[(i+1) % 4].
    perm = [(i + 1) % 4 for i in range(4)]
    for i in range(4):
        _drive_slot(dut, i, is_load=1, result=addrs[perm[i]], funct3=FUNCT3_LW)
    out = await _tick_and_sample(dut)

    for i in range(4):
        assert out[i][3] == vals[perm[i]], (
            f"port {i} loading addr {hex(addrs[perm[i]])}: "
            f"expected {hex(vals[perm[i]])}, got {hex(out[i][3])}"
        )


@cocotb.test()
async def test_sb_sh_partial_write_preserves_adjacent_bytes(dut):
    """SB/SH must only touch their own byte(s) -- never clobber the rest
    of the word they fall inside."""
    await _setup(dut)

    addr = 0x500
    _drive_slot(dut, 0, is_store=1, result=addr, store_data=0xAABBCCDD, funct3=FUNCT3_SW)
    await _tick_and_sample(dut)

    # SB 0xFF at addr+0 (the DD byte) -- expect 0xAABBCCFF.
    _drive_slot(dut, 0, is_store=1, result=addr, store_data=0xFF, funct3=FUNCT3_SB)
    await _tick_and_sample(dut)
    _drive_slot(dut, 0, is_load=1, result=addr, funct3=FUNCT3_LW)
    out = await _tick_and_sample(dut)
    assert out[0][3] == 0xAABBCCFF, f"SB clobbered adjacent bytes: {hex(out[0][3])}"

    # SH 0x9999 at addr+2 (the AABB halfword) -- expect 0x9999CCFF.
    _drive_slot(dut, 0, is_store=1, result=addr + 2, store_data=0x9999, funct3=FUNCT3_SH)
    await _tick_and_sample(dut)
    _drive_slot(dut, 0, is_load=1, result=addr, funct3=FUNCT3_LW)
    out = await _tick_and_sample(dut)
    assert out[0][3] == 0x9999CCFF, f"SH clobbered adjacent bytes: {hex(out[0][3])}"


@cocotb.test()
async def test_alu_passthrough_slot_not_touched_by_mem(dut):
    """A slot with is_load=is_store=0 (an ALU-class result just riding
    through the MEM stage) must have its result/valid/rd_addr/reg_write
    pass through completely unchanged, on all 4 ports at once."""
    await _setup(dut)

    for i in range(4):
        _drive_slot(dut, i, valid=1, rd_addr=5 + i, reg_write=1,
                    result=0xCAFE0000 + i, is_load=0, is_store=0)
    out = await _tick_and_sample(dut)

    for i in range(4):
        valid, rd_addr, reg_write, data = out[i]
        assert valid == 1 and rd_addr == 5 + i and reg_write == 1, (
            f"port {i}: passthrough control fields mismatch: {out[i]}"
        )
        assert data == 0xCAFE0000 + i, f"port {i}: ALU result not passed through: {hex(data)}"
