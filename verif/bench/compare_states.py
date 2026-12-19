"""
Direct cross-core correctness check: diffs QUADRA's and the baseline's
FINAL STATE against EACH OTHER for every kernel -- not just each core's
own output against a hand-computed `expected` value.

This complements (doesn't replace) each runner's own expected-value
check: run_baseline_kernel.py and test_quadra_benchmarks.py already
confirm each kernel's own computed outputs match a hand-computed
reference, independently, on each core. This script additionally
confirms the two RTL implementations end up in the IDENTICAL state --
all 32 architectural registers (via each kernel's register-dump tail,
kernels.py's REG_DUMP_OFFSET/DUMP_DONE_OFFSET) plus every address in the
kernel's own `expected` dict -- by diffing the two MEMWRITE: dumps
directly, value for value.

Usage: run the QUADRA cocotb suite first, redirecting its output to a
log file (its register-dump MEMWRITE: lines, one block per kernel, are
what this script parses), then run this script against that log --
it drives the baseline side itself (one subprocess per kernel, via
run_baseline_kernel.run_kernel()):

    cd ~/qproj_build/verif/cocotb
    source ~/cocotb_venv/bin/activate
    make MODULE=test_quadra_benchmarks TOPLEVEL=quadra_top_adapter \
         VERILOG_SOURCES="..." sim > /tmp/quadra_run.log 2>&1
    cd ~/qproj_build/verif/bench
    python3 compare_states.py /tmp/quadra_run.log
"""

import os
import re
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)
import kernels  # noqa: E402
import c_kernels  # noqa: E402
import c_loop_kernels  # noqa: E402
import rvtests_kernels  # noqa: E402
import extra_kernels  # noqa: E402
import run_baseline_kernel  # noqa: E402

ALL_KERNELS = {**kernels.KERNELS, **c_kernels.C_KERNELS, **c_loop_kernels.LOOP_KERNELS,
               **rvtests_kernels.RV_KERNELS, **extra_kernels.EXTRA_KERNELS}

_MEMWRITE_RE = re.compile(r"MEMWRITE: addr=0x([0-9a-fA-F]+) data=0x([0-9a-fA-F]+)")
_BENCH_RE = re.compile(r"BENCH: core=quadra kernel=(\S+) cycles=")


def parse_quadra_log(path):
    """Returns {kernel_name: {addr: data}}. QUADRA's _run_kernel() prints
    its MEMWRITE: block BEFORE the test's own BENCH: line (unlike the
    baseline, which prints them after) -- each kernel's buffered
    MEMWRITE: lines are attached to the kernel= named on the next
    BENCH: line seen."""
    per_kernel = {}
    buf = {}
    with open(path) as f:
        for line in f:
            m = _MEMWRITE_RE.search(line)
            if m:
                buf[int(m.group(1), 16)] = int(m.group(2), 16)
                continue
            m = _BENCH_RE.search(line)
            if m:
                per_kernel[m.group(1)] = buf
                buf = {}
    return per_kernel


def _calls_a_function(instrs):
    """True if the kernel does a real JAL/JALR with a link register (rd !=
    x0) -- i.e. ra (x1) legitimately holds a return address, whose VALUE
    is layout-dependent (QUADRA addresses in 16-byte bundles, the
    baseline in 4-byte flat steps) and is expected to differ between the
    two cores even on fully correct RTL. No hand-written kernel does
    this (all are straight-line); only the compiled-C kernels (c_kernels.py)
    call into a translated function this way."""
    return any(i.mnemonic in ("JAL", "JALR") and i.rd not in (None, 0) for i in instrs)


def compare_one(name, q_mem):
    b_result = run_baseline_kernel.run_kernel(name)
    b_mem = b_result["mem"]
    base = b_result["base"]
    instrs, expected, _, _, _ = ALL_KERNELS[name]()
    calls = _calls_a_function(instrs)

    mismatches = []
    expected_divergences = []
    checked = 0
    for i in range(32):
        addr = (base + kernels.REG_DUMP_OFFSET + 4 * i) & 0xFFFFFFFF
        qv, bv = q_mem.get(addr), b_mem.get(addr)
        checked += 1
        if qv != bv:
            if i == 1 and calls:  # x1 = ra
                expected_divergences.append((f"x{i} (ra)", addr, qv, bv))
            else:
                mismatches.append((f"x{i}", addr, qv, bv))

    for off in expected:
        addr = (base + off) & 0xFFFFFFFF
        qv, bv = q_mem.get(addr), b_mem.get(addr)
        checked += 1
        if qv != bv:
            mismatches.append((f"mem+0x{off:x}", addr, qv, bv))

    return checked, mismatches, expected_divergences


def main():
    if len(sys.argv) < 2:
        print("usage: compare_states.py <quadra_run.log>", file=sys.stderr)
        sys.exit(1)
    quadra_by_kernel = parse_quadra_log(sys.argv[1])

    all_ok = True
    for name in ALL_KERNELS:
        if name not in quadra_by_kernel:
            print(f"{name}: SKIP (no QUADRA MEMWRITE data found in log)")
            all_ok = False
            continue
        checked, mismatches, expected_divergences = compare_one(name, quadra_by_kernel[name])
        n_regs = 32
        n_mem = checked - n_regs
        if mismatches:
            all_ok = False
            print(f"{name}: MISMATCH ({len(mismatches)}/{checked} differ)")
            for label, addr, qv, bv in mismatches:
                qs = f"0x{qv:08x}" if qv is not None else "MISSING"
                bs = f"0x{bv:08x}" if bv is not None else "MISSING"
                print(f"    {label} @ 0x{addr:08x}: quadra={qs} baseline={bs}")
        else:
            print(f"{name}: IDENTICAL final state on both cores "
                  f"({n_regs} registers + {n_mem} result address(es), "
                  f"{checked - len(expected_divergences)}/{checked} match)")
        for label, addr, qv, bv in expected_divergences:
            print(f"    {label} @ 0x{addr:08x}: quadra=0x{qv:08x} baseline=0x{bv:08x} "
                  f"-- EXPECTED divergence (layout-dependent return address, not a bug)")

    sys.exit(0 if all_ok else 1)


if __name__ == "__main__":
    main()
