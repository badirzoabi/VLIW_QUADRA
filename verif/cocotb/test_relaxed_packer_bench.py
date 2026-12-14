"""
A/B cycle-count comparison: the spec-resolved strict packer (window=4,
packer.packer.assemble) vs. the prototype out-of-order relaxed packer
(window=8, packer.relaxed_packer.assemble_relaxed -- see that module's
docstring for the algorithm, why window=4 alone is a no-op on the strict
packer, and why stores keep relative program order in the relaxed one).

Same harness/convention as test_quadra_benchmarks.py (DONE-flag cycle
count, expected-value check against each kernel's own hand-computed
values) run twice per kernel, once per packer, so correctness is checked
on the RTL itself -- not just a static bundle-count proxy -- for both the
baseline and the experimental schedule.
"""

import os
import sys

import cocotb
from cocotb.triggers import NextTimeStep

import isa
from harness import Harness

_BENCH_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "bench"))
if _BENCH_DIR not in sys.path:
    sys.path.insert(0, _BENCH_DIR)

_PACKER_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "packer"))
if _PACKER_DIR not in sys.path:
    sys.path.insert(0, _PACKER_DIR)

from packer.packer import assemble as assemble_strict  # noqa: E402
from packer.relaxed_packer import assemble_relaxed  # noqa: E402
import kernels  # noqa: E402
import c_kernels  # noqa: E402
import c_loop_kernels  # noqa: E402

MAX_CYCLES = 200000

KERNELS = {
    "matmul2x2": kernels.matmul2x2,
    "fir4": kernels.fir4,
    "vector_add": kernels.vector_add,
    "sequential_sum": kernels.sequential_sum,
    "memcpy": kernels.memcpy,
    "independent_alu": kernels.independent_alu,
    "dot_product": kernels.dot_product,
    "median": c_kernels.median,
    "vvadd_loop": c_loop_kernels.vvadd_loop,
    "dot_loop": c_loop_kernels.dot_loop,
    "fir_loop": c_loop_kernels.fir_loop,
    "matmul_loop": c_loop_kernels.matmul_loop,
}


def _build(words):
    assert len(words) % 4 == 0
    return [
        isa.bundle(words[i], words[i + 1], words[i + 2], words[i + 3])
        for i in range(0, len(words), 4)
    ]


def _words_strict(instrs):
    _, words = assemble_strict(instrs)
    return words


def _words_relaxed(instrs):
    _, words = assemble_relaxed(instrs, window=8)
    return words


async def _run_one(dut, tag, name, kernel_fn, assemble_fn):
    instrs, expected, done_off, done_val, seed = kernel_fn()
    h = Harness(dut)
    h.start_clock()
    h.start_memory_drivers()
    await h.reset()

    words = assemble_fn(instrs)
    bundles = _build(words)
    h.load_program(bundles, base_addr=0x0)

    base = kernels.BASE_HI20 << 12
    for off, val in seed.items():
        h.set_dmem_word((base + off) & 0xFFFFFFFF, val)
    done_addr = (base + done_off) & 0xFFFFFFFF

    cycles = 0
    while h.get_dmem_word(done_addr) != done_val:
        await h.step(1)
        cycles += 1
        assert cycles <= MAX_CYCLES, f"{tag}/{name}: DONE never observed within {MAX_CYCLES} cycles"

    bad = []
    for off, exp in expected.items():
        addr = (base + off) & 0xFFFFFFFF
        got = h.get_dmem_word(addr) & 0xFFFFFFFF
        if got != (exp & 0xFFFFFFFF):
            bad.append((hex(off), got, exp))
    assert not bad, f"{tag}/{name}: result mismatch (offset, got, expected): {bad}"

    n_bundles = len(bundles)
    dut._log.info(
        f"RELAXBENCH: tag={tag} kernel={name} cycles={cycles} "
        f"instructions={len(instrs)} bundles={n_bundles}"
    )
    # avoid rst_n write-during-readonly for the next kernel/variant
    await NextTimeStep()


@cocotb.test()
async def test_strict_vs_relaxed_all_kernels(dut):
    # Collect a result per kernel/tag instead of aborting on the first
    # failure -- this run is specifically to characterize WHICH kernels
    # the relaxed prototype breaks, not just whether all of them pass.
    failures = []
    for name, fn in KERNELS.items():
        for tag, assemble_fn in (("strict", _words_strict), ("relaxed", _words_relaxed)):
            try:
                await _run_one(dut, tag, name, fn, assemble_fn)
            except Exception as e:
                dut._log.error(f"RELAXBENCH: tag={tag} kernel={name} FAILED: {e}")
                failures.append((tag, name, str(e)))
                await NextTimeStep()
    if failures:
        raise AssertionError(f"{len(failures)} kernel/tag combination(s) failed: {failures}")
