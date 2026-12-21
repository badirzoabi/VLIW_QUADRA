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
    setup_base = isa.li_bundles(1, BASE)  # x1 = BASE (SW/LW offsets are 12-bit only)
    loads = isa.bundle(
        slot0=isa.lw(11, 1, 0x00),
        slot1=isa.lw(12, 1, 0x04),
        slot2=isa.lw(13, 1, 0x08),
        slot3=isa.lw(14, 1, 0x0C),
    )
    dump = isa.bundle(
        slot0=isa.sw(1, 11, 0x100),
        slot1=isa.sw(1, 12, 0x104),
        slot2=isa.sw(1, 13, 0x108),
        slot3=isa.sw(1, 14, 0x10C),
    )
    prog = setup_base + [isa.bundle(), loads] + [isa.bundle() for _ in range(3)] + [dump]
    await _run_and_drain(h, prog, drain_cycles=6)
    for i in range(4):
        assert h.get_dmem_word(BASE + 0x100 + 4 * i) == 0xA0 + i


@cocotb.test()
async def test_all_store_bundle(dut):
    """4 stores in one bundle, 4 disjoint addresses, one per port."""
    h = await _setup(dut)
    setup_base = isa.li_bundles(1, BASE)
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
    prog = setup_base + [setup_vals, isa.bundle(), stores] + [isa.bundle() for _ in range(4)]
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
    setup_base = isa.li_bundles(1, BASE) + [isa.bundle(isa.addi(2, 0, 0x55))]
    mixed = isa.bundle(
        slot0=isa.lw(11, 1, 0x300),
        slot1=isa.lw(12, 1, 0x304),
        slot2=isa.sw(1, 2, 0x310),
        slot3=isa.sw(1, 2, 0x314),
    )
    dump = isa.bundle(slot0=isa.sw(1, 11, 0x320), slot1=isa.sw(1, 12, 0x324))
    prog = setup_base + [isa.bundle(), mixed] + [isa.bundle() for _ in range(3)] + [dump]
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
    setup_base = isa.li_bundles(1, BASE) + [isa.bundle(isa.addi(2, 0, 0x66))]
    mixed = isa.bundle(
        slot0=isa.sw(1, 2, 0x410),
        slot1=isa.sw(1, 2, 0x414),
        slot2=isa.lw(13, 1, 0x400),
        slot3=isa.lw(14, 1, 0x404),
    )
    dump = isa.bundle(slot0=isa.sw(1, 13, 0x420), slot1=isa.sw(1, 14, 0x424))
    prog = setup_base + [isa.bundle(), mixed] + [isa.bundle() for _ in range(3)] + [dump]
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
    setup_base = isa.li_bundles(1, BASE)
    load = isa.bundle(isa.lw(9, 1, 0x500))
    filler = isa.bundle(isa.addi(20, 0, 1))
    consumer = isa.bundle(isa.addi(10, 9, 0))  # x10 = x9, 2 bundles behind the load
    dump = isa.bundle(isa.sw(1, 10, 0x510))
    prog = setup_base + [load, filler, consumer] + [isa.bundle() for _ in range(2)] + [dump]
    await _run_and_drain(h, prog, drain_cycles=6)
    assert h.get_dmem_word(BASE + 0x510) == 0x12345678


@cocotb.test()
async def test_same_bundle_war_reads_pre_bundle_value_full_pipeline(dut):
    """2026-12-20 finding: quadra_mem.sv's own header, hazards.py's
    docstring, SPEC.md and test_mem_adapter.py's unit-level
    test_load_then_store_same_bundle_is_write_through_not_stale all claim
    an earlier-slot load sharing a bundle with a later-slot store to the
    same address sees the store's NEW data (write-through), and that this
    is why the packer must still forbid that ordering. That claim was
    checked only by probing quadra_mem's slot_w OUTPUT WIRE directly, with
    no downstream register -- a same-cycle comb-settle artifact, not what
    the real pipeline latches. Driven through the real MEM/WB pipeline
    register (quadra_top_adapter.sv's memwb_q, an always_ff @(posedge
    clk) fed by quadra_mem's slot_w), via a hand-built bundle that bypasses
    the packer (isa.bundle() directly, since the packer still refuses to
    schedule this pairing): the load's value, AS ACTUALLY LATCHED into the
    register file, is the PRE-bundle value, not the same-cycle store's.
    Verilog NBA semantics explain why: quadra_mem's own store-commit
    always_ff and the downstream memwb_q always_ff are both triggered by
    the SAME posedge and both compute their next value from PRE-edge
    signals (slot_e / slot_w), before mem[]'s NBA write ever applies --
    the write-through behavior the wire-level test sees only shows up in
    a LATER delta-cycle, after this edge's register captures already
    happened, so no real downstream register ever observes it. This
    means the packer's same-bundle load-before-store restriction (the
    directional has_bundle_conflict check in hazards.py) may be
    unnecessarily conservative, the same way the register WAR/WAW
    restriction was before the 2026-12-19 relaxation -- see LOG.md. Not
    yet acted on: pinning the finding here, not changing hazards.py."""
    h = await _setup(dut)
    addr = 0x700
    h.set_dmem_word(BASE + addr, 0x11111111)
    setup_base = isa.li_bundles(1, BASE)
    setup_val = isa.bundle(isa.addi(3, 0, 0x22))  # x3 = 0x22, slot1's store data
    war = isa.bundle(
        slot0=isa.lw(20, 1, addr),   # earlier slot: load from addr (pre-bundle = 0x11111111)
        slot1=isa.sw(1, 3, addr),    # later slot: store 0x22 to the same addr
    )
    dump = isa.bundle(isa.sw(1, 20, addr + 0x10))
    prog = setup_base + [setup_val, isa.bundle(), war] + [isa.bundle() for _ in range(3)] + [dump]
    await _run_and_drain(h, prog, drain_cycles=6)
    loaded = h.get_dmem_word(BASE + addr + 0x10)
    stored = h.get_dmem_word(BASE + addr)
    assert loaded == 0x11111111, (
        f"expected the load to see the pre-bundle value, got {hex(loaded)}"
    )
    assert stored == 0x22, f"expected the store to still commit, got {hex(stored)}"


@cocotb.test()
async def test_same_bundle_war_partial_overlap_full_pipeline(dut):
    """Closes gap #1 from the 2026-12-20 WAR finding above: the earlier
    test only covered exact-address, full-word-vs-full-word. Here slot0
    is a full-word LW and slot1 is a single-byte SB landing INSIDE that
    word's range (addr+2 of 4), a partial overlap. resolve_byte()'s
    default fallback (mem[] directly, no forwarding for a *later* slot)
    applies per byte regardless of width, so the pre-bundle full word
    should come through unmodified by the later partial store, same as
    the exact-overlap case."""
    h = await _setup(dut)
    addr = 0x710
    h.set_dmem_word(BASE + addr, 0x11223344)
    setup_base = isa.li_bundles(1, BASE)
    setup_val = isa.bundle(isa.addi(3, 0, 0x99))  # x3 = 0x99, slot1's store byte
    war = isa.bundle(
        slot0=isa.lw(20, 1, addr),       # earlier slot: full-word load
        slot1=isa.sb(1, 3, addr + 2),    # later slot: single byte, inside the word
    )
    dump = isa.bundle(isa.sw(1, 20, addr + 0x10))
    prog = setup_base + [setup_val, isa.bundle(), war] + [isa.bundle() for _ in range(3)] + [dump]
    await _run_and_drain(h, prog, drain_cycles=6)
    loaded = h.get_dmem_word(BASE + addr + 0x10)
    stored = h.get_dmem_word(BASE + addr)
    assert loaded == 0x11223344, (
        f"expected the load to see the pre-bundle word untouched by the "
        f"later partial-byte store, got {hex(loaded)}"
    )
    # addr+2's byte (0x22) is replaced by 0x99: 0x11_22_33_44 -> 0x11_99_33_44.
    assert stored == 0x11993344, f"expected the byte store to still commit, got {hex(stored)}"


@cocotb.test()
async def test_same_bundle_war_plus_waw_full_pipeline(dut):
    """Closes gap #2 from the 2026-12-20 WAR finding above: an earlier
    load with TWO later-slot stores to the same address (the WAW
    direction, already independently proven to resolve via highest-
    slot-index-wins) -- does the load still see the pre-bundle value
    with two conflicting later writers present, not just one."""
    h = await _setup(dut)
    addr = 0x720
    h.set_dmem_word(BASE + addr, 0x11111111)
    setup_base = isa.li_bundles(1, BASE)
    setup_vals = isa.bundle(isa.addi(3, 0, 0x22), isa.addi(4, 0, 0x33))
    war_waw = isa.bundle(
        slot0=isa.lw(20, 1, addr),   # earlier slot: load (pre-bundle = 0x11111111)
        slot1=isa.sw(1, 3, addr),    # later slot: store 0x22
        slot2=isa.sw(1, 4, addr),    # later-still slot: store 0x33 (wins the WAW over slot1)
    )
    dump = isa.bundle(isa.sw(1, 20, addr + 0x10))
    prog = setup_base + [setup_vals, isa.bundle(), war_waw] + [isa.bundle() for _ in range(3)] + [dump]
    await _run_and_drain(h, prog, drain_cycles=6)
    loaded = h.get_dmem_word(BASE + addr + 0x10)
    stored = h.get_dmem_word(BASE + addr)
    assert loaded == 0x11111111, (
        f"expected the load to see the pre-bundle value despite two later "
        f"conflicting stores, got {hex(loaded)}"
    )
    assert stored == 0x33, f"expected the higher-slot store to win the WAW, got {hex(stored)}"


@cocotb.test()
async def test_same_bundle_forward_across_mem_boundary_wrap(dut):
    """Boundary-wraparound check (2026-12-21, LOG.md; fixes a corner case
    flagged by external review and confirmed by direct code reading, two
    separate bugs in quadra_mem.sv):

    1. resolve_byte()'s same-bundle store-to-load forwarding compared an
       unwrapped load byte address against an only-once-wrapped store
       base address + size, so a load whose *own* wrapped byte addresses
       land near the bottom of the address space could never match a
       store whose *unwrapped* base sits near MEM_BYTES-1, even when
       they are the same physical bytes.
    2. the store-commit always_ff computed mem[a+1]/mem[a+2]/mem[a+3] at
       (at least) 32-bit width without re-truncating to AW bits, so the
       extra bytes of a boundary-straddling multi-byte store were
       silently dropped (out-of-range array index into mem[MEM_BYTES])
       instead of wrapping.

    A word STORE at MEM_BYTES-2 touches physical bytes MEM_BYTES-2,
    MEM_BYTES-1, 0, 1 (the last two wrapped). A word LOAD from address
    0, in the SAME bundle and a later slot, should get those wrapped
    bytes forwarded for its own bytes 0 and 1 (not stale pre-bundle
    memory, bug #1) -- and memory at address 0 should show the same
    value once the store actually commits (bug #2)."""
    h = await _setup(dut)
    MEM_BYTES = 0x10000
    wrap_addr = MEM_BYTES - 2  # 65534: store's own base, unwrapped
    # Sentinel distinguishable from anything the wrapping store could
    # produce, so a missed forward (bug #1) and a correct forward are
    # unambiguous: bytes 0/1 = 0xEE/0xFF (pre-existing, should be
    # replaced), bytes 2/3 = 0x77/0x66 (untouched by this store either way).
    h.set_dmem_word(0, 0x6677FFEE)

    setup_ptr = isa.li_bundles(1, wrap_addr)    # x1 = MEM_BYTES-2
    setup_val = isa.li_bundles(11, 0xCCBBAA99)  # x11 = store value

    test_bundle = isa.bundle(
        slot0=isa.sw(1, 11, 0),  # SW x11 -> x1+0 = MEM_BYTES-2 (wraps onto 0,1)
        slot1=isa.lw(20, 0, 0),  # LW x20 <- addr 0 (same bundle, later slot)
    )
    dump = isa.bundle(isa.sw(0, 20, 0x200))
    prog = setup_ptr + setup_val + [isa.bundle(), test_bundle] + [isa.bundle() for _ in range(3)] + [dump]
    await _run_and_drain(h, prog, drain_cycles=8)

    forwarded = h.get_dmem_word(0x200)
    assert forwarded == 0x6677CCBB, (
        "same-bundle load across the memory boundary didn't get the "
        f"wrapped store's forwarded bytes: got {hex(forwarded)}, expected "
        "0x6677ccbb (bytes 0/1 forwarded from the wrapping store, bytes "
        "2/3 from pre-existing memory)"
    )

    committed = h.get_dmem_word(0)
    assert committed == 0x6677CCBB, (
        "the wrapping store's high bytes (landing at physical 0/1) didn't "
        f"actually commit to memory: got {hex(committed)}, expected "
        "0x6677ccbb -- mem[a+2]/mem[a+3] likely went out of range instead "
        "of wrapping"
    )
