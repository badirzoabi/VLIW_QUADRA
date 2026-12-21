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

Same-cycle store+load to the *same* (or overlapping) address, i.e. within
one bundle, is resolved in hardware now (updated 2026-12-20, LOG.md):
quadra_mem.sv has a byte-range-aware store-to-load forwarding network, so
this file also directly exercises that network -- a load forwards from
the nearest *older* same-bundle store that overlaps its address (program
order = slot index, Section 1), including partial sub-word overlap; two
same-bundle stores to overlapping bytes resolve WAW via the highest slot
index, already free (NBA last-write-wins).

The remaining direction -- a load at a *lower* slot index than a
colliding store -- is NOT forwarded (resolve_byte only scans *older*
slots), and this module's own `slot_w` output WIRE does show the same-
cycle store's new data if probed directly with no downstream register
(test_load_then_store_same_bundle_is_write_through_not_stale below is a
real, correct characterization of that wire). But that is a same-cycle
comb-settle artifact, not what the real pipeline latches: verified
through the actual MEM/WB pipeline register in
verif/cocotb/test_mem.py's test_same_bundle_war_* tests (exact-address,
partial-byte-overlap, and WAR-combined-with-WAW cases, all passing), the
value an earlier-slot load actually gets committed to the register file
is the PRE-bundle value -- correct, not a hazard. The packer
(has_bundle_conflict in packer/packer/hazards.py) still forbids scheduling
this ordering as of this writing; whether to relax that restriction (the
same shape as the 2026-12-19 register WAR/WAW relaxation) is a separate,
not-yet-made decision -- see LOG.md, 2026-12-20.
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


@cocotb.test()
async def test_store_then_load_same_bundle_forwards(dut):
    """SW in slot0, LW in slot1, SAME cycle, same address -- the load must
    see the store's data this cycle via forwarding, not whatever was
    already in mem[] -- the new store-to-load forwarding network
    (quadra_mem.sv's resolve_byte(), LOG.md 2026-12-18)."""
    await _setup(dut)
    addr = 0x600
    _drive_slot(dut, 0, is_store=1, result=addr, store_data=0xDEADBEEF, funct3=FUNCT3_SW)
    _drive_slot(dut, 1, is_load=1, result=addr, funct3=FUNCT3_LW)
    out = await _tick_and_sample(dut)
    assert out[1][3] == 0xDEADBEEF, f"load did not see same-bundle forwarded store: {hex(out[1][3])}"


@cocotb.test()
async def test_load_then_store_same_bundle_is_write_through_not_stale(dut):
    """LW in slot0, SW in slot1, SAME cycle, same address, probed on
    quadra_mem's own slot_w OUTPUT WIRE with no downstream register
    (this is a unit-level, no-IF/ID/EX/WB adapter). At THIS probe point,
    the wire does show the same-cycle store's new data, not the
    pre-bundle value a naive "older slot = sees old data" assumption
    would expect -- mem[] is a plain write-first/write-through array
    (synchronous write, combinational read of the same storage), and
    this wire settles to reflect the store's NBA write in a later
    delta-cycle, after cocotb's ReadOnly() sample.

    IMPORTANT (2026-12-20, LOG.md): this is NOT what the real pipeline
    ends up latching. The real MEM/WB pipeline register's own always_ff
    computes its next value from this SAME posedge's PRE-edge signals,
    before mem[]'s NBA write applies -- so it never observes the later-
    settled value this wire-level test is probing. Driven through the
    real register instead (verif/cocotb/test_mem.py's
    test_same_bundle_war_* tests), the load's value as actually
    committed to the register file is the PRE-bundle value, which is
    correct. This test is still true and still worth keeping -- it pins
    down the real, narrow fact that quadra_mem.sv's bare output wire is
    write-through -- but do not generalize it to "the hardware is wrong
    if a load precedes a colliding store." The packer still forbids
    scheduling that ordering as of this writing; see hazards.py's
    docstring for whether/why that may still change."""
    await _setup(dut)
    addr = 0x610
    _drive_slot(dut, 0, is_store=1, result=addr, store_data=0x11111111, funct3=FUNCT3_SW)
    await _tick_and_sample(dut)

    _drive_slot(dut, 0, is_load=1, result=addr, funct3=FUNCT3_LW)
    _drive_slot(dut, 1, is_store=1, result=addr, store_data=0x22222222, funct3=FUNCT3_SW)
    out = await _tick_and_sample(dut)
    assert out[0][3] == 0x22222222, (
        f"documents write-through behavior: slot0's load sees slot1's SAME-cycle "
        f"store, got {hex(out[0][3])} -- if this ever changes, hazards.py's "
        f"directional check may need revisiting"
    )


@cocotb.test()
async def test_two_stores_same_address_last_slot_wins(dut):
    """Two SW to the same address in one bundle: the higher-slot-index
    (later in program order) store's value is what commits -- already
    free via NBA last-write-wins, now a documented, tested guarantee."""
    await _setup(dut)
    addr = 0x620
    _drive_slot(dut, 0, is_store=1, result=addr, store_data=0x11111111, funct3=FUNCT3_SW)
    _drive_slot(dut, 2, is_store=1, result=addr, store_data=0x33333333, funct3=FUNCT3_SW)
    await _tick_and_sample(dut)

    _drive_slot(dut, 0, is_load=1, result=addr, funct3=FUNCT3_LW)
    out = await _tick_and_sample(dut)
    assert out[0][3] == 0x33333333, f"higher-slot store should win WAW, got {hex(out[0][3])}"


@cocotb.test()
async def test_nearest_preceding_store_wins_not_just_any(dut):
    """S@0, L@1, S@2, L@3, all the same address, same bundle: slot3's load
    must forward from slot2 (the *nearest* preceding store), not slot0 --
    the sharpest case distinguishing a real priority network from a naive
    "any earlier matching store forwards" rule."""
    await _setup(dut)
    addr = 0x630
    _drive_slot(dut, 0, is_store=1, result=addr, store_data=0xAAAAAAAA, funct3=FUNCT3_SW)
    _drive_slot(dut, 1, is_load=1, result=addr, funct3=FUNCT3_LW)
    _drive_slot(dut, 2, is_store=1, result=addr, store_data=0xBBBBBBBB, funct3=FUNCT3_SW)
    _drive_slot(dut, 3, is_load=1, result=addr, funct3=FUNCT3_LW)
    out = await _tick_and_sample(dut)
    assert out[1][3] == 0xAAAAAAAA, f"slot1 should forward from slot0: {hex(out[1][3])}"
    assert out[3][3] == 0xBBBBBBBB, (
        f"slot3 should forward from the NEAREST store (slot2), not slot0: {hex(out[3][3])}"
    )


@cocotb.test()
async def test_partial_overlap_byte_merge_forwarding(dut):
    """SW (word) in slot0, then SB (one overlapping byte) in slot1, then
    LW in slot2 reading the whole word -- all in ONE bundle: the load must
    see a correct per-byte merge (slot1's byte where they overlap,
    slot0's bytes everywhere else), not just an all-or-nothing forward.
    This is the general byte-range-overlap case the exact-address-only
    design would have missed."""
    await _setup(dut)
    addr = 0x640
    _drive_slot(dut, 0, is_store=1, result=addr, store_data=0xAABBCCDD, funct3=FUNCT3_SW)
    _drive_slot(dut, 1, is_store=1, result=addr + 2, store_data=0xFF, funct3=FUNCT3_SB)
    _drive_slot(dut, 2, is_load=1, result=addr, funct3=FUNCT3_LW)
    out = await _tick_and_sample(dut)
    # byte(addr+0)=DD, byte(addr+1)=CC, byte(addr+2)=FF (slot1 overrides), byte(addr+3)=AA
    assert out[2][3] == 0xAAFFCCDD, f"partial-overlap byte merge wrong: {hex(out[2][3])}"
