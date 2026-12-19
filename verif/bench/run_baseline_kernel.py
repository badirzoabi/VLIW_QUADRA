"""
Drives the baseline core's bench_testbench (built by build_baseline.sh)
for one kernel from verif/bench/kernels.py: assembles it flat (one
instruction per 4 bytes, no bundling -- see flat_asm.py), writes the
$readmemh-format hex files testbench/config.sv's +text_file=/+data_file=
plusargs expect, runs the binary, and checks the snooped bus writes
against the kernel's own expected values.

Run from inside the WSL mirror (~/qproj_build), not the OneDrive-path
original -- see verif/cocotb/Makefile's header comment for why.
"""

import argparse
import os
import subprocess
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _HERE)
import kernels  # noqa: E402
import c_kernels  # noqa: E402
import c_loop_kernels  # noqa: E402
import rvtests_kernels  # noqa: E402
import extra_kernels  # noqa: E402
import flat_asm  # noqa: E402

ALL_KERNELS = {**kernels.KERNELS, **c_kernels.C_KERNELS, **c_loop_kernels.LOOP_KERNELS,
               **rvtests_kernels.RV_KERNELS, **extra_kernels.EXTRA_KERNELS}

BASE_ADDR = 0x00400000
TESTBENCH_BIN = os.path.expanduser(
    "~/qproj_build/baseline/riscv-simple-sv/testbench/pipeline/bench_testbench"
)


def write_hex(words, path):
    with open(path, "w") as f:
        for w in words:
            f.write(f"{w & 0xFFFFFFFF:08x}\n")


def run_kernel(name, tmp_dir="/tmp/qbench"):
    os.makedirs(tmp_dir, exist_ok=True)
    fn = ALL_KERNELS[name]
    instrs, expected, done_off, done_val, seed = fn()
    words = flat_asm.assemble_flat(instrs, base_addr=BASE_ADDR)

    base = kernels.BASE_HI20 << 12
    text_path = os.path.join(tmp_dir, f"{name}.text.vh")
    data_path = os.path.join(tmp_dir, f"{name}.data.vh")
    write_hex(words, text_path)
    if seed:
        max_off = max(seed.keys())
        n_words = max_off // 4 + 1
        data_words = [0] * n_words
        for off, val in seed.items():
            data_words[off // 4] = val
        write_hex(data_words, data_path)
    else:
        write_hex([0], data_path)

    done_addr = (base + done_off) & 0xFFFFFFFF
    dump_done_addr = (base + kernels.DUMP_DONE_OFFSET) & 0xFFFFFFFF

    args = [
        TESTBENCH_BIN,
        f"+text_file={text_path}",
        f"+data_file={data_path}",
        f"+done_addr=0x{done_addr:08x}",
        f"+done_val={done_val}",
        f"+dump_done_addr=0x{dump_done_addr:08x}",
        f"+dump_done_val={kernels.DUMP_DONE_VALUE}",
        f"+kernel_name={name}",
        "+max_cycles=500000",
    ]
    result = subprocess.run(args, capture_output=True, text=True, timeout=180)
    out = result.stdout

    cycles = None
    mem = {}
    for line in out.splitlines():
        if line.startswith("BENCH:"):
            parts = dict(p.split("=", 1) for p in line.split()[1:])
            if "cycles" in parts:
                cycles = int(parts["cycles"])
        elif line.startswith("MEMWRITE:"):
            parts = dict(p.split("=", 1) for p in line.split()[1:])
            addr = int(parts["addr"], 16)
            data = int(parts["data"], 16)
            mem[addr] = data

    if cycles is None:
        print(out, file=sys.stderr)
        print(result.stderr, file=sys.stderr)
        raise RuntimeError(f"{name}: no BENCH: cycles= line in output (TIMEOUT or crash)")

    bad = []
    for off, exp in expected.items():
        addr = (base + off) & 0xFFFFFFFF
        got = mem.get(addr, None)
        if got != (exp & 0xFFFFFFFF):
            bad.append((hex(off), got, exp))
    if bad:
        raise AssertionError(f"{name}: result mismatch (offset, got, expected): {bad}")

    n_instr = len(instrs)
    mix = kernels.instr_mix(instrs)
    return {
        "cycles": cycles,
        "instructions": n_instr,
        "name": name,
        "lwsw_pct": mix * 100,
        "mem": mem,
        "base": base,
    }


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("kernels", nargs="*", default=list(ALL_KERNELS.keys()))
    args = ap.parse_args()
    for name in args.kernels:
        r = run_kernel(name)
        print(f"BENCH: core=baseline kernel={r['name']} cycles={r['cycles']} "
              f"instructions={r['instructions']} lwsw_pct={r['lwsw_pct']:.1f}")
