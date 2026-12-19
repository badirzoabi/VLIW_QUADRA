"""
Phase 3 performance comparison (work PLAN.txt): run each of the 4
benchmark kernels (verif/bench/kernels.py) through the real RTL via the
adapter, measure the exact cycle count to completion, and check results
against each kernel's own hand-computed expected values.

Precise, not "ran long enough": each kernel ends by storing a DONE flag,
then spins on an unconditional self-branch. Cycle count = number of
clock edges from cycle 0 (right after reset) until the DONE flag is
first observed in memory -- the standard microbenchmark convention, and
exactly comparable to the same measurement on the baseline core
(baseline_bench/test_baseline_benchmarks.py), since both count from
reset to the same "first call that writes DONE" event.

Companion script tools/collect_benchmarks.py runs this file's cocotb log
and the baseline's, and pulls the printed BENCH: lines into the HTML
report -- see reports/benchmark_report.html.
"""

import os
import sys

import cocotb

import isa
from harness import Harness

_BENCH_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "bench"))
if _BENCH_DIR not in sys.path:
    sys.path.insert(0, _BENCH_DIR)

_PACKER_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "packer"))
if _PACKER_DIR not in sys.path:
    sys.path.insert(0, _PACKER_DIR)

from packer.packer import assemble  # noqa: E402
import kernels  # noqa: E402
import c_kernels  # noqa: E402
import c_loop_kernels  # noqa: E402
import rvtests_kernels  # noqa: E402
import extra_kernels  # noqa: E402

MAX_CYCLES = 200000
MAX_EXTRA_CYCLES = 200  # for the register-dump tail, after DONE_OFFSET is observed


def _build(instrs):
    _, words = assemble(instrs)
    assert len(words) % 4 == 0
    bundle128_list = [
        isa.bundle(words[i], words[i + 1], words[i + 2], words[i + 3])
        for i in range(0, len(words), 4)
    ]
    return bundle128_list


async def _setup(dut):
    h = Harness(dut)
    h.start_clock()
    h.start_memory_drivers()
    await h.reset()
    return h


async def _run_kernel(dut, name, kernel_fn):
    instrs, expected, done_off, done_val, seed = kernel_fn()
    h = await _setup(dut)
    bundles = _build(instrs)
    h.load_program(bundles, base_addr=0x0)

    base = kernels.BASE_HI20 << 12
    for off, val in seed.items():
        h.set_dmem_word((base + off) & 0xFFFFFFFF, val)

    done_addr = (base + done_off) & 0xFFFFFFFF

    cycles = 0
    while h.get_dmem_word(done_addr) != done_val:
        await h.step(1)
        await h.settle()
        cycles += 1
        assert cycles <= MAX_CYCLES, f"{name}: DONE flag never observed within {MAX_CYCLES} cycles"

    bad = []
    for off, exp in expected.items():
        addr = (base + off) & 0xFFFFFFFF
        got = h.get_dmem_word(addr) & 0xFFFFFFFF
        if got != (exp & 0xFFFFFFFF):
            bad.append((hex(off), got, exp))
    assert not bad, f"{name}: result mismatch (offset, got, expected): {bad}"

    # Keep running (separately from the `cycles` measurement above, which
    # is already final) until the register-dump tail's own completion flag
    # lands, then print the full architectural-register dump plus the
    # kernel's own result addresses as MEMWRITE: lines -- same format the
    # baseline's bench_main.cpp already prints -- so compare_states.py can
    # diff QUADRA's and the baseline's final state directly against each
    # other, not just against hand-computed expected values.
    dump_done_addr = (base + kernels.DUMP_DONE_OFFSET) & 0xFFFFFFFF
    extra = 0
    while h.get_dmem_word(dump_done_addr) != kernels.DUMP_DONE_VALUE:
        await h.step(1)
        await h.settle()
        extra += 1
        assert extra <= MAX_EXTRA_CYCLES, f"{name}: register-dump tail never completed"

    for i in range(32):
        addr = (base + kernels.REG_DUMP_OFFSET + 4 * i) & 0xFFFFFFFF
        val = h.get_dmem_word(addr) & 0xFFFFFFFF
        dut._log.info(f"MEMWRITE: addr=0x{addr:08x} data=0x{val:08x}")
    for off in expected:
        addr = (base + off) & 0xFFFFFFFF
        val = h.get_dmem_word(addr) & 0xFFFFFFFF
        dut._log.info(f"MEMWRITE: addr=0x{addr:08x} data=0x{val:08x}")

    n_instr = len(instrs)
    n_bundles = len(bundles)
    mix = kernels.instr_mix(instrs)
    dut._log.info(
        f"BENCH: core=quadra kernel={name} cycles={cycles} "
        f"instructions={n_instr} bundles={n_bundles} lwsw_pct={mix*100:.1f}"
    )


@cocotb.test()
async def test_vector_add(dut):
    await _run_kernel(dut, "vector_add", kernels.vector_add)


@cocotb.test()
async def test_dot_product(dut):
    await _run_kernel(dut, "dot_product", kernels.dot_product)


@cocotb.test()
async def test_fir4(dut):
    await _run_kernel(dut, "fir4", kernels.fir4)


@cocotb.test()
async def test_matmul2x2(dut):
    await _run_kernel(dut, "matmul2x2", kernels.matmul2x2)


@cocotb.test()
async def test_memcpy(dut):
    await _run_kernel(dut, "memcpy", kernels.memcpy)


@cocotb.test()
async def test_independent_alu(dut):
    await _run_kernel(dut, "independent_alu", kernels.independent_alu)


@cocotb.test()
async def test_sequential_sum(dut):
    await _run_kernel(dut, "sequential_sum", kernels.sequential_sum)


@cocotb.test()
async def test_median_c(dut):
    await _run_kernel(dut, "median", c_kernels.median)


@cocotb.test()
async def test_vvadd_loop(dut):
    await _run_kernel(dut, "vvadd_loop", c_loop_kernels.vvadd_loop)


@cocotb.test()
async def test_dot_loop(dut):
    await _run_kernel(dut, "dot_loop", c_loop_kernels.dot_loop)


@cocotb.test()
async def test_fir_loop(dut):
    await _run_kernel(dut, "fir_loop", c_loop_kernels.fir_loop)


@cocotb.test()
async def test_matmul_loop(dut):
    await _run_kernel(dut, "matmul_loop", c_loop_kernels.matmul_loop)


@cocotb.test()
async def test_rv_qsort(dut):
    await _run_kernel(dut, "rv_qsort", rvtests_kernels.RV_KERNELS["rv_qsort"])


@cocotb.test()
async def test_rv_rsort(dut):
    await _run_kernel(dut, "rv_rsort", rvtests_kernels.RV_KERNELS["rv_rsort"])


@cocotb.test()
async def test_rv_towers(dut):
    await _run_kernel(dut, "rv_towers", rvtests_kernels.RV_KERNELS["rv_towers"])


@cocotb.test()
async def test_rv_multiply(dut):
    await _run_kernel(dut, "rv_multiply", rvtests_kernels.RV_KERNELS["rv_multiply"])


@cocotb.test()
async def test_crc32(dut):
    await _run_kernel(dut, "crc32", extra_kernels.EXTRA_KERNELS["crc32"])


@cocotb.test()
async def test_md5sum(dut):
    await _run_kernel(dut, "md5sum", extra_kernels.EXTRA_KERNELS["md5sum"])
