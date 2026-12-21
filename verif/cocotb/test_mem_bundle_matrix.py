"""
Exhaustive same-bundle LW/SW matrix (2026-12-21, LOG.md).

Supersedes test_mem.py's narrower test_same_bundle_war_* set: this file
hand-builds (isa.bundle() directly, bypassing the packer's own scheduling
so every slot pattern below is actually exercised regardless of what the
packer itself would currently choose to schedule) every one of the 16
possible Load(L)/Store(S) assignments across the 4 slots of a single
bundle, each under 4 address-aliasing scenarios:

  all_same    -- all 4 slots target the SAME address (full aliasing)
  three_share -- slots 0,1,2 share one address, slot 3 its own
  two_share   -- slots 0,1 share one address, slots 2,3 each their own
  distinct    -- all 4 slots target different addresses (no aliasing)

16 patterns x 4 scenarios = 64 tests, driven through the REAL full
pipeline (quadra_top_adapter.sv), not the bare quadra_mem.sv wire --
the same distinction that mattered for the original WAR finding (LOG.md
2026-12-20): a load's committed value is only correct as observed through
the real MEM/WB pipeline register, not quadra_mem's own output wire.

The governing rule (confirmed case-by-case, matches hazards.py's module
docstring and SPEC.md invariant 6):
  - a LOAD forwards from its nearest preceding (lower-slot-index)
    SAME-ADDRESS store in the bundle, if one exists;
  - otherwise it reads memory, UNAFFECTED by any later-slot store to that
    address, no matter how many there are or what they write;
  - the value actually committed to memory at a given address is from the
    HIGHEST-slot-index store targeting that address in the bundle, if
    any -- otherwise memory there is unchanged.

This is exactly what justifies removing has_bundle_conflict's old WAR
restriction (hazards.py, 2026-12-21): every one of these 64 cases passing
is the evidence for that relaxation, not a consequence of it (the packer
is bypassed entirely here).
"""

import itertools

import cocotb

import isa
from harness import Harness

BASE = 0x5000

# word-aligned, 16 bytes apart: plenty of room for 4-byte SW/LW with zero
# accidental byte-range overlap between different "address groups".
ADDR_OFF = {0: 0x00, 1: 0x10, 2: 0x20, 3: 0x30}
DUMP_OFF = {0: 0x40, 1: 0x44, 2: 0x48, 3: 0x4C}

STORE_SRC_REG = {0: 10, 1: 11, 2: 12, 3: 13}
LOAD_DST_REG = {0: 20, 1: 21, 2: 22, 3: 23}

STORE_VALUE = {s: 0x50 + s for s in range(4)}  # distinguishable per-slot store data


def seed_value(group):
    return 0xAA000000 | group


SCENARIOS = {
    "all_same": (0, 0, 0, 0),
    "three_share": (0, 0, 0, 1),
    "two_share": (0, 0, 1, 2),
    "distinct": (0, 1, 2, 3),
}

PATTERNS = ["".join(p) for p in itertools.product("SL", repeat=4)]


def expected_results(pattern, groups):
    """Returns (expected_load[slot] for L slots, expected_final[group] for
    groups actually used), per the governing rule in the module docstring."""
    expected_load = {}
    for i in range(4):
        if pattern[i] != "L":
            continue
        preceding = [s for s in range(i) if pattern[s] == "S" and groups[s] == groups[i]]
        if preceding:
            expected_load[i] = STORE_VALUE[max(preceding)]
        else:
            expected_load[i] = seed_value(groups[i])

    expected_final = {}
    for g in set(groups):
        stores = [s for s in range(4) if pattern[s] == "S" and groups[s] == g]
        expected_final[g] = STORE_VALUE[max(stores)] if stores else seed_value(g)

    return expected_load, expected_final


async def _setup(dut):
    h = Harness(dut)
    h.start_clock()
    h.start_memory_drivers()
    await h.reset()
    return h


async def _run(dut, pattern, groups):
    h = await _setup(dut)

    for g in set(groups):
        h.set_dmem_word(BASE + ADDR_OFF[g], seed_value(g))

    setup_base = isa.li_bundles(1, BASE)  # x1 = BASE

    store_setup_slots = {}
    for i in range(4):
        if pattern[i] == "S":
            store_setup_slots[f"slot{i}"] = isa.addi(STORE_SRC_REG[i], 0, STORE_VALUE[i])
    setup_vals = isa.bundle(**store_setup_slots)

    under_test_slots = {}
    for i in range(4):
        if pattern[i] == "S":
            under_test_slots[f"slot{i}"] = isa.sw(1, STORE_SRC_REG[i], ADDR_OFF[groups[i]])
        else:
            under_test_slots[f"slot{i}"] = isa.lw(LOAD_DST_REG[i], 1, ADDR_OFF[groups[i]])
    under_test = isa.bundle(**under_test_slots)

    dump_slots = {}
    for i in range(4):
        if pattern[i] == "L":
            dump_slots[f"slot{i}"] = isa.sw(1, LOAD_DST_REG[i], DUMP_OFF[i])
    dump = isa.bundle(**dump_slots)

    prog = setup_base + [setup_vals, isa.bundle(), under_test] + [isa.bundle() for _ in range(3)] + [dump]
    h.load_program(prog, base_addr=0x0)
    await h.step(len(prog) + 6)

    expected_load, expected_final = expected_results(pattern, groups)

    for i, exp in expected_load.items():
        got = h.get_dmem_word(BASE + DUMP_OFF[i])
        assert got == exp, (
            f"pattern={pattern} groups={groups}: load slot{i} = {hex(got)}, "
            f"expected {hex(exp)}"
        )

    for g, exp in expected_final.items():
        got = h.get_dmem_word(BASE + ADDR_OFF[g])
        assert got == exp, (
            f"pattern={pattern} groups={groups}: final mem at group {g} = "
            f"{hex(got)}, expected {hex(exp)}"
        )


def _make_test(pattern, scenario_name, groups):
    async def _t(dut):
        await _run(dut, pattern, groups)
    _t.__name__ = f"test_bundle_{pattern}_{scenario_name}"
    _t.__doc__ = f"pattern={pattern} (slot0..3), groups={groups} ({scenario_name})"
    return _t


for _pattern in PATTERNS:
    for _scenario_name, _groups in SCENARIOS.items():
        _test_fn = _make_test(_pattern, _scenario_name, _groups)
        globals()[_test_fn.__name__] = cocotb.test()(_test_fn)
