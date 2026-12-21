"""
Directed check for a specific worry raised in an external code review
(2026-12-21): the packer's hazard model (packer/packer/hazards.py) only
reasons about a single static, linear pass through the instruction
stream -- it never explicitly checks a dependency that crosses a loop's
own backward branch (a register written near the bottom of the loop
body, consumed again at the top on the *next dynamic iteration*). The
review treated the 2026-12-14 relaxed_packer.py prototype's dot_loop/
matmul_loop failure (LOG.md) as evidence this is a live risk for the
production (strict, window=4) packer too, not just "empirically lucky."

The counter-argument (not yet tested against real RTL until this file):
a branch is ALWAYS the sole occupant of its own bundle (SPEC.md Section
1/7 invariant 2, enforced unconditionally by the packer). That means the
dynamic bundle-issue gap between the last instruction of iteration K and
the first instruction of iteration K+1 -- whatever they are -- can never
be less than 2: the producer can be at latest the bundle immediately
before the branch, and the consumer can be at earliest the bundle
immediately after it (the branch's own bundle sits strictly between
them). hazards.py's own MIN_GAP table requires a gap of >= 2 only for a
LOAD producer (the strictest case) and >= 1 for ALU/MUL/branch-link --
so this structural floor of 2 should already cover the worst case,
*without* the packer ever needing to explicitly reason about the loop's
wraparound.

This test builds the tightest possible instance of exactly that shape:
a LOAD, as the very last non-branch instruction of the loop body,
whose result is consumed by the very first instruction of the next
iteration -- a dynamic gap of exactly 2, with zero slack either side.
If the structural argument above is wrong (e.g. a taken branch costs an
extra bubble that lands the consumer sooner than expected, or the
forwarding network doesn't actually carry a load's result through an
intervening branch bundle), this program computes the wrong sum.

    ADD  x8, x8, x5      ; consumes x5 loaded by the PREVIOUS dynamic
                         ; iteration's LW (or the seed, on iteration 0)
    LW   x5, 0(x1)       ; loads this iteration's element -- last
                         ; non-branch instruction of the loop body
    ADDI x1, x1, 4
    BNE  x1, x2, loop
    ADD  x8, x8, x5      ; epilogue: consume the final LW's value
    SW   x8, RESULT_OFF(x0)

ADD/LW/ADDI have no RAW among them (ADD<-x5 and x1<-ADDI are both WAR,
relaxed 2026-12-19) so the packer co-bundles all three into one bundle;
BNE is forced into the very next bundle alone. Dynamically that means:
producer LW issues in bundle B (iteration K), the branch issues in
B+1, and the very same bundle B (now iteration K+1's ADD/LW/ADDI) issues
again in B+2 -- a measured gap of exactly 2, matching LOAD's MIN_GAP
exactly, with no margin to spare.
"""

import os
import sys

import cocotb

import isa
from harness import Harness

_PACKER_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "packer"))
if _PACKER_DIR not in sys.path:
    sys.path.insert(0, _PACKER_DIR)

from packer.instruction import parse_asm  # noqa: E402
from packer.packer import assemble  # noqa: E402

ARR_BASE = 256       # a[0..4], 4 bytes apart: 256,260,264,268,272
ARR_VALUES = [10, 20, 30, 40, 50]
ARR_END = ARR_BASE + 4 * len(ARR_VALUES)   # 276, one past a[4]
RESULT_OFF = 288
EXPECTED_SUM = sum(ARR_VALUES)             # 150

PROGRAM_ASM = f"""
    ADDI x10, x0, {ARR_VALUES[0]}
    ADDI x11, x0, {ARR_VALUES[1]}
    ADDI x12, x0, {ARR_VALUES[2]}
    ADDI x13, x0, {ARR_VALUES[3]}
    ADDI x14, x0, {ARR_VALUES[4]}
    SW x10, {ARR_BASE}(x0)
    SW x11, {ARR_BASE + 4}(x0)
    SW x12, {ARR_BASE + 8}(x0)
    SW x13, {ARR_BASE + 12}(x0)
    SW x14, {ARR_BASE + 16}(x0)

    ADDI x1, x0, {ARR_BASE}
    ADDI x2, x0, {ARR_END}
    ADDI x8, x0, 0
    ADDI x5, x0, 0

loop:
    ADD  x8, x8, x5
    LW   x5, 0(x1)
    ADDI x1, x1, 4
    BNE  x1, x2, loop

    ADD x8, x8, x5
    SW x8, {RESULT_OFF}(x0)
"""


def _build_program():
    instructions = parse_asm(PROGRAM_ASM)
    bundles, words = assemble(instructions)
    assert len(words) % 4 == 0
    bundle128_list = [
        isa.bundle(words[i], words[i + 1], words[i + 2], words[i + 3])
        for i in range(0, len(words), 4)
    ]
    return bundle128_list, bundles


def _diagnose_gap(bundles):
    """Confirms this program actually produces the tight shape the
    docstring claims (LW co-bundled with the loop's ADD/ADDI, branch
    alone in the very next bundle) -- so a passing test is evidence
    about the *intended* tight case, not an accidentally looser one."""
    loop_bundle_idx = None
    branch_bundle_idx = None
    for idx, b in enumerate(bundles):
        mnems = [s.mnemonic for s in b.slots if not s.is_nop]
        if mnems and mnems[0] == "ADD" and "LW" in mnems and "ADDI" in mnems:
            loop_bundle_idx = idx
        if mnems == ["BNE"]:
            branch_bundle_idx = idx
    assert loop_bundle_idx is not None, "expected ADD+LW+ADDI to co-bundle; packer schedule changed"
    assert branch_bundle_idx == loop_bundle_idx + 1, (
        f"expected the branch immediately after the loop body bundle "
        f"(body={loop_bundle_idx}, branch={branch_bundle_idx}) -- "
        "the tight 2-bundle-gap shape this test targets no longer holds"
    )


@cocotb.test()
async def test_load_result_consumed_across_backward_branch_tight_gap(dut):
    """Loop-carried LOAD->ALU dependency at exactly MIN_GAP=2, the
    boundary the branch-alone rule provides with zero slack to spare."""
    h = Harness(dut)
    h.start_clock()
    h.start_memory_drivers()
    await h.reset()

    bundle128_list, packed_bundles = _build_program()
    _diagnose_gap(packed_bundles)

    h.load_program(bundle128_list, base_addr=0x0)
    await h.step(len(bundle128_list) * 6 + 40)

    got = h.get_dmem_word(RESULT_OFF) & 0xFFFFFFFF
    assert got == EXPECTED_SUM, (
        f"loop-carried LOAD->ALU dependency across the backward branch "
        f"computed the wrong sum: got {got}, expected {EXPECTED_SUM} "
        f"({ARR_VALUES})"
    )
