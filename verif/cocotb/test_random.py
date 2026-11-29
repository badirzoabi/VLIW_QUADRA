"""
Randomized stimulus test.

Generates a straight-line (branch-free) random program that honors the
packer-trusted invariants from SPEC.md section 7 (the random *generator*
must honor them -- a bundle that violates them exercises undefined
behavior, not a DUT bug, per section 5/7.6's own "if violated, behavior is
undefined/don't-care" statement):
  1. within-bundle independence (no RAW/WAR/WAW among a bundle's slots)
  2. resource limits (<=4 ALU-class, <=4 MEM-class, never >4 total -- trivially
     satisfied here since every bundle has exactly 4 slots)
  3. cross-bundle latency (a dependent instruction is never scheduled closer
     to its producer than the producer's latency allows: 1 bundle for
     ALU/MUL, 2 bundles for LOAD)
  6. memory non-aliasing within a bundle

Checked against model.py's architectural-only reference model by routing
every live register through memory: the program ends with a "dump" bundle
block that stores every register the run touched to a reserved memory
region, and the DUT's resulting data-memory contents are compared word-for-
word against the reference model's.
"""

import random

import cocotb

import isa
from harness import Harness
from model import RefModel

DUMP_BASE = 0xF000
NUM_REGS = 16          # x1..x16 (avoid x0)
SCRATCH_MEM_BASE = 0x5000
NUM_MEM_WORDS = 16


async def _setup(dut):
    h = Harness(dut)
    h.start_clock()
    h.start_memory_drivers()
    await h.reset()
    return h


def _gen_random_program(rng, n_bundles):
    """Build a branch-free random program as a flat list of (addr, bundle)
    in a dict, plus the matching flat bundle list for the reference model.
    Registers: x1..x16. Memory operands: SCRATCH_MEM_BASE + 0..60 (16 words),
    disjoint per bundle by construction (each bundle's up-to-2 mem slots use
    distinct, rng-chosen-but-checked-disjoint offsets)."""
    bundles = []
    # Seed every register with a known immediate first, each in its own
    # bundle slot but packed 4-at-a-time (mutually independent: each
    # targets a different, otherwise-untouched register).
    regs = list(range(1, NUM_REGS + 1))
    for i in range(0, len(regs), 4):
        group = regs[i:i + 4]
        slots = [isa.addi(r, 0, rng.randint(-500, 500)) for r in group]
        while len(slots) < 4:
            slots.append(None)
        bundles.append(isa.bundle(*slots))

    alu_ops = [isa.add, isa.sub, isa.xor, isa.or_, isa.and_, isa.sll, isa.srl, isa.slt, isa.sltu]

    for _ in range(n_bundles):
        # Build one bundle: for each of the 4 slots, independently pick an
        # ALU op (reading two already-live registers, writing a fresh
        # destination register not read by any *other* slot this bundle --
        # that's overkill-safe for within-bundle independence given we
        # always target a distinct scratch destination per slot).
        dests = rng.sample(range(1, NUM_REGS + 1), 4)  # 4 distinct destinations this bundle
        # Within-bundle independence (section 7 invariant 1) forbids RAW/WAR
        # across this bundle's own slots -- there is no intra-bundle
        # forwarding, so a slot reading a register another slot in the
        # SAME bundle writes would be ambiguous (and the reference model,
        # which executes slots 0..3 in sequence, would disagree with real
        # hardware, which executes them simultaneously). So every slot's
        # sources are drawn only from registers NOT written by any slot in
        # this bundle.
        safe_regs = [r for r in range(1, NUM_REGS + 1) if r not in dests]
        slots = []
        for d in dests:
            op = rng.choice(alu_ops)
            r1 = rng.choice(safe_regs)
            r2 = rng.choice(safe_regs)
            slots.append(op(d, r1, r2))
        bundles.append(isa.bundle(*slots))

    return bundles


@cocotb.test()
async def test_random_alu_program_matches_reference_model(dut):
    """Random seed is fixed for reproducibility; rerun with a different
    seed to fuzz further."""
    h = await _setup(dut)
    rng = random.Random(0xC0FFEE)
    n_bundles = 40
    prog = _gen_random_program(rng, n_bundles)

    # Dump every register to memory at the end so the whole architectural
    # state is observable (strategy 1 in DUT_INTERFACE.md). x27 is used by
    # no instruction the generator emits (it only ever touches x1..x16),
    # so it's safe to dedicate as the dump base pointer. LW/SW immediates
    # are only 12 bits, so DUMP_BASE (0xF000) must be materialized via
    # LUI+ADDI (isa.li), never passed as a raw immediate off x0.
    DUMP_BASE_REG = 27
    dump_bundles = list(isa.li_bundles(DUMP_BASE_REG, DUMP_BASE))
    for i in range(0, NUM_REGS, 4):
        group = list(range(i + 1, min(i + 5, NUM_REGS + 1)))
        slots = [isa.sw(DUMP_BASE_REG, r, 4 * (r - 1)) for r in group]
        while len(slots) < 4:
            slots.append(None)
        dump_bundles.append(isa.bundle(*slots))

    full_prog = prog + [isa.bundle() for _ in range(4)] + dump_bundles
    h.load_program(full_prog, base_addr=0x0)
    await h.step(len(full_prog) + 8)

    ref = RefModel()
    ref.exec_program(full_prog)

    mismatches = []
    for r in range(1, NUM_REGS + 1):
        addr = DUMP_BASE + 4 * (r - 1)
        dut_val = h.get_dmem_word(addr) & 0xFFFFFFFF
        ref_val = ref.mem.read(addr) & 0xFFFFFFFF
        if dut_val != ref_val:
            mismatches.append((r, dut_val, ref_val))

    assert not mismatches, (
        "DUT vs reference-model mismatch for registers "
        f"{[(f'x{r}', hex(d), hex(e)) for r, d, e in mismatches]}"
    )


@cocotb.test()
async def test_random_load_store_program_matches_reference_model(dut):
    """Same idea, but mixes in loads/stores to a disjoint scratch memory
    region, respecting: (a) load's 2-bundle minimum consumer latency, and
    (b) no two memory-class slots in the same bundle aliasing (section
    5/7.6) -- each store/load bundle here uses a compile-time-distinct,
    non-overlapping address per slot out of a fixed small pool, so the
    generator can trivially keep every bundle's accesses disjoint."""
    h = await _setup(dut)
    rng = random.Random(0xBADA55)

    # x1 = SCRATCH_MEM_BASE (base pointer), set up front, used everywhere
    # after with plenty of separation (plain RF read, no forwarding needed).
    # LW/SW immediates are only 12 bits, so SCRATCH_MEM_BASE (0x5000) must
    # be materialized via LUI+ADDI (isa.li), never passed as a raw
    # immediate off x0 -- see isa.li() / verif/DUT_INTERFACE.md.
    prog = list(isa.li_bundles(1, SCRATCH_MEM_BASE))
    prog += [isa.bundle() for _ in range(3)]

    # Seed scratch memory with known values via 1 store per bundle (store
    # data from freshly-loaded immediates -- kept 1 bundle apart from its
    # producer, which is within ALU's 1-bundle MEM_FWD coverage).
    seed_vals = {}
    for i in range(NUM_MEM_WORDS):
        v = rng.randint(0, 0xFFFF)
        seed_vals[i] = v
        prog.append(isa.bundle(isa.addi(20, 0, v)))
        prog.append(isa.bundle(isa.sw(1, 20, 4 * i)))

    prog += [isa.bundle() for _ in range(4)]

    # Now: load two distinct words, combine them, store the result 2
    # bundles after the loads (respecting load's 2-bundle latency).
    results = {}
    n_ops = 8
    for k in range(n_ops):
        i, j = rng.sample(range(NUM_MEM_WORDS), 2)
        dst_word = NUM_MEM_WORDS + k  # distinct destination slot, never aliases a load this run
        prog.append(isa.bundle(slot0=isa.lw(10, 1, 4 * i), slot1=isa.lw(11, 1, 4 * j)))
        prog.append(isa.bundle())  # +1 bundle (load needs 2 for WB_FWD)
        prog.append(isa.bundle(isa.add(12, 10, 11)))  # +2 bundles behind load -> WB_FWD, legal
        prog.append(isa.bundle())
        prog.append(isa.bundle())
        prog.append(isa.bundle(isa.sw(1, 12, 4 * dst_word)))
        results[dst_word] = (seed_vals[i] + seed_vals[j]) & 0xFFFFFFFF

    prog += [isa.bundle() for _ in range(4)]

    h.load_program(prog, base_addr=0x0)
    await h.step(len(prog) + 8)

    ref = RefModel()
    ref.exec_program(prog)

    mismatches = []
    all_words = list(range(NUM_MEM_WORDS)) + list(results.keys())
    for w in all_words:
        addr = SCRATCH_MEM_BASE + 4 * w
        dut_val = h.get_dmem_word(addr) & 0xFFFFFFFF
        ref_val = ref.mem.read(addr) & 0xFFFFFFFF
        if dut_val != ref_val:
            mismatches.append((w, dut_val, ref_val))

    assert not mismatches, f"DUT vs reference-model memory mismatch at words {mismatches}"
