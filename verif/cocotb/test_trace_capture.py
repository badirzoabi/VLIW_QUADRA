"""
Per-cycle execution trace capture for the public waveform-viewer artifact
(not part of the Phase 3 performance suite -- see test_quadra_benchmarks.py
for that). This is a separate, display-only instrumentation pass: for a
handful of SMALL kernels (chosen so a full cycle-by-cycle trace is small
enough to embed and animate in a browser), record every single cycle's
fetched PC plus the dbg_wb_i debug ports (SPEC.md Sec 6 / DUT_INTERFACE.md),
and dump one JSON file per kernel to verif/bench/trace_raw/.

No RTL decode needed for mnemonics: the kernel's own packer Bundle objects
(verif/bench/.../packer.assemble()'s first return value) are already the
ground truth for what each slot IS -- this just needs to correlate that
static bundle list against the dynamic dbg_wb retirement stream, which
tools/build_trace_json.py (a separate, non-cocotb script) does offline.

Usage (same VERILOG_SOURCES/TOPLEVEL as run_quadra_bench.sh):
    make MODULE=test_trace_capture TOPLEVEL=quadra_top_adapter \
         VERILOG_SOURCES="..." sim
Output: verif/bench/trace_raw/<kernel>.json
"""

import json
import os
import sys

import cocotb
from cocotb.triggers import RisingEdge, ReadOnly, NextTimeStep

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

# Only kernels whose full cycle count is small enough to embed+animate in a
# browser artifact. Excludes the 4 riscv-tests whole-program kernels
# (rv_qsort/rv_rsort/rv_towers/rv_multiply): those run 10k-50k cycles,
# 10x-100x more than the largest kernel captured here.
TRACE_KERNELS = {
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

OUT_DIR = os.path.join(_BENCH_DIR, "trace_raw")
MAX_CYCLES = 10000
DRAIN_CYCLES = 8  # extra cycles stepped after DONE, to flush in-flight WB


def _build(instrs):
    bundles, words = assemble(instrs)
    assert len(words) % 4 == 0
    bundle128_list = [
        isa.bundle(words[i], words[i + 1], words[i + 2], words[i + 3])
        for i in range(0, len(words), 4)
    ]
    return bundles, bundle128_list, words


async def _capture_one(dut, name, kernel_fn):
    instrs, expected, done_off, done_val, seed = kernel_fn()
    h = Harness(dut)
    h.start_clock()
    h.start_memory_drivers()
    await h.reset()
    bundles, bundle128_list, words = _build(instrs)
    h.load_program(bundle128_list, base_addr=0x0)

    base = kernels.BASE_HI20 << 12
    for off, val in seed.items():
        h.set_dmem_word((base + off) & 0xFFFFFFFF, val)
    done_addr = (base + done_off) & 0xFFFFFFFF

    rows = []
    cycle = 0
    drain = None
    while True:
        await RisingEdge(dut.clk)
        await ReadOnly()
        pc = int(dut.if_addr.value)
        wb = [
            [
                int(getattr(dut, f"dbg_wb_valid_{i}").value),
                int(getattr(dut, f"dbg_wb_rd_{i}").value),
                int(getattr(dut, f"dbg_wb_data_{i}").value),
            ]
            for i in range(4)
        ]
        rows.append({"pc": pc, "wb": wb})

        done = h.get_dmem_word(done_addr) == done_val
        if done and drain is None:
            drain = 0
        if drain is not None:
            drain += 1
            if drain > DRAIN_CYCLES:
                break
        cycle += 1
        assert cycle <= MAX_CYCLES, f"{name}: never finished within {MAX_CYCLES} cycles"

    # Leave the read-only phase before the next kernel's h.reset() tries to
    # write rst_n -- a write during read-only raises in cocotb/Verilator.
    await NextTimeStep()

    os.makedirs(OUT_DIR, exist_ok=True)
    with open(os.path.join(OUT_DIR, f"{name}.json"), "w") as f:
        json.dump(
            {
                "bundle_slots": [
                    [
                        {
                            "mnemonic": s.mnemonic, "rd": s.rd, "rs1": s.rs1, "rs2": s.rs2,
                            "imm": s.imm, "raw": words[4 * b.index + j],
                        }
                        for j, s in enumerate(b.slots)
                    ]
                    for b in bundles
                ],
                "cycles": rows,
            },
            f,
        )
    dut._log.info(f"TRACE_DUMP_OK: kernel={name} cycles={len(rows)} bundles={len(bundles)}")


@cocotb.test()
async def test_capture_all(dut):
    for name, fn in TRACE_KERNELS.items():
        await _capture_one(dut, name, fn)
