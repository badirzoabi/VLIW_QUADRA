"""
Phase 3 integration check (work PLAN.txt): run the SW packer's *actual*
scheduling output -- not a hand-bundled directed test, not the random
bundle generator in test_random.py -- through the real RTL (via
verif/adapter/quadra_top_adapter.sv) and cross-check the result against
model.py's architectural reference model.

This is the one check that ties the Chip Designer, the SW Developer, and
Verification together: each built their own piece from SPEC.md alone and
passed their own unit tests, but nothing before this actually proved the
packer's bundling decisions execute correctly on the real pipeline.

Program: a small straight-line "vector add" kernel -- seed a[0..3] and
b[0..3] in memory, load them back, add pairwise, store c[i] = a[i]+b[i],
plus one MUL on two of the results. Deliberately branch-free: model.py's
RefModel is itself architectural-only and explicitly does not model
branches (see its own docstring), so a loop/branch program has no
independent oracle to check against here. The backward-branch predictor
is exercised elsewhere (test_branch_flush.py, directed/hand-bundled) and
by the full suite passing end-to-end against the real RTL (see
reports/dv_test_report.html) -- this test's job is specifically the
packer<->RTL scheduling boundary, not branch timing.

Exercises, via the packer's own greedy scheduler rather than hand-placed
NOPs: independent-op co-bundling, RAW-forced bundle splits, the load-use
2-bundle stall (LW -> dependent ADDI/ADD), and compile-time-provable
memory non-aliasing between co-bundled stores.
"""

import os
import sys

import cocotb

import isa
from harness import Harness
from model import RefModel

_PACKER_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "packer"))
if _PACKER_DIR not in sys.path:
    sys.path.insert(0, _PACKER_DIR)

from packer.instruction import parse_asm  # noqa: E402
from packer.packer import assemble  # noqa: E402

PROGRAM_ASM = """
    # seed a[0..3] at byte addresses 64,68,72,76
    ADDI x1, x0, 11
    ADDI x2, x0, 22
    ADDI x3, x0, 33
    ADDI x4, x0, 44
    SW x1, 64(x0)
    SW x2, 68(x0)
    SW x3, 72(x0)
    SW x4, 76(x0)

    # seed b[0..3] at byte addresses 128,132,136,140
    ADDI x5, x0, 100
    ADDI x6, x0, 200
    ADDI x7, x0, 300
    ADDI x8, x0, 400
    SW x5, 128(x0)
    SW x6, 132(x0)
    SW x7, 136(x0)
    SW x8, 140(x0)

    # reload a[] and b[]
    LW x11, 64(x0)
    LW x12, 68(x0)
    LW x13, 72(x0)
    LW x14, 76(x0)
    LW x15, 128(x0)
    LW x16, 132(x0)
    LW x17, 136(x0)
    LW x18, 140(x0)

    # c[i] = a[i] + b[i], stored at 192,196,200,204
    ADD x21, x11, x15
    ADD x22, x12, x16
    ADD x23, x13, x17
    ADD x24, x14, x18
    SW x21, 192(x0)
    SW x22, 196(x0)
    SW x23, 200(x0)
    SW x24, 204(x0)

    # touch MUL too (all 4 ALUs support it per SPEC.md), stored at 208
    MUL x25, x21, x22
    SW x25, 208(x0)
"""

DUMP_ADDRS = [64, 68, 72, 76, 128, 132, 136, 140, 192, 196, 200, 204, 208]


def _build_packer_program():
    """Parse the asm text, schedule it with the real packer, and return
    (bundle128_list, encoded_word_list) -- the exact bytes a real toolchain
    flow would hand to the processor's instruction memory."""
    instructions = parse_asm(PROGRAM_ASM)
    bundles, words = assemble(instructions)
    assert len(words) % 4 == 0
    bundle128_list = [
        isa.bundle(words[i], words[i + 1], words[i + 2], words[i + 3])
        for i in range(0, len(words), 4)
    ]
    return bundle128_list, bundles


async def _setup(dut):
    h = Harness(dut)
    h.start_clock()
    h.start_memory_drivers()
    await h.reset()
    return h


@cocotb.test()
async def test_packer_scheduled_program_matches_reference_model(dut):
    h = await _setup(dut)
    bundle128_list, packed_bundles = _build_packer_program()

    # Sanity on the packer's own output shape before trusting it to the
    # DUT: every bundle is still exactly 4 slots, and the number of
    # bundles comfortably round-trips (no instructions dropped/duplicated).
    total_real_instrs = sum(1 for b in packed_bundles for s in b.slots if not s.is_nop)
    assert total_real_instrs == len(parse_asm(PROGRAM_ASM)), (
        "packer dropped or duplicated instructions while scheduling"
    )

    h.load_program(bundle128_list, base_addr=0x0)
    # Generous drain margin: no branches here, so no replay/squash
    # overhead, but the load-use stall bundles the packer may have
    # inserted already count toward len(bundle128_list).
    await h.step(len(bundle128_list) + 12)

    ref = RefModel()
    ref.exec_program(bundle128_list)

    mismatches = []
    for addr in DUMP_ADDRS:
        dut_val = h.get_dmem_word(addr) & 0xFFFFFFFF
        ref_val = ref.mem.read(addr) & 0xFFFFFFFF
        if dut_val != ref_val:
            mismatches.append((hex(addr), hex(dut_val), hex(ref_val)))

    assert not mismatches, (
        "real RTL vs reference-model mismatch on packer-scheduled program "
        f"at addrs (dut, ref): {mismatches}"
    )

    # Independently confirm the expected architectural values too (not
    # just DUT==ref -- a shared bug in both the packer's constant folding
    # and the reference model's decode would otherwise agree with each
    # other and still be wrong).
    expected = {
        64: 11, 68: 22, 72: 33, 76: 44,
        128: 100, 132: 200, 136: 300, 140: 400,
        192: 11 + 100, 196: 22 + 200, 200: 33 + 300, 204: 44 + 400,
        208: (11 + 100) * (22 + 200),
    }
    bad = []
    for addr, exp in expected.items():
        got = h.get_dmem_word(addr) & 0xFFFFFFFF
        if got != (exp & 0xFFFFFFFF):
            bad.append((hex(addr), got, exp))
    assert not bad, f"DUT result doesn't match hand-computed expected value: {bad}"
