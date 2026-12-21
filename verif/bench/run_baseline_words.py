"""
Generic variant of run_baseline_kernel.py: drives the baseline core's
bench_testbench (built by build_baseline.sh) for an arbitrary flat word
list instead of one of the kernels.py-registry kernels -- used by the
`quadra` CLI (verif/cocotb/test_quadra_cli_run.py) to compare an
arbitrary user program against the baseline, with no kernels.py
dependency.

Run from inside the WSL mirror (~/qproj_build), not the OneDrive-path
original -- see verif/cocotb/Makefile's header comment for why.
"""

import os
import subprocess
import sys

TESTBENCH_BIN = os.path.expanduser(
    "~/qproj_build/baseline/riscv-simple-sv/testbench/pipeline/bench_testbench"
)


def write_hex(words, path):
    with open(path, "w") as f:
        for w in words:
            f.write(f"{w & 0xFFFFFFFF:08x}\n")


def run_words(words, done_addr, done_val, max_cycles=500000,
              data_seed=None, tmp_dir="/tmp/qcli_baseline"):
    """words: flat list of 32-bit instruction words (flat_asm.assemble_flat
    output -- NO bundling). data_seed: optional {byte_offset: word_value}
    to preload data memory, word-aligned offsets from address 0. Returns
    {"cycles": int, "mem": {addr: data}} -- `mem` is every address the
    program stored to, snooped live by the C++ testbench itself (no
    register-dump-tail convention needed)."""
    os.makedirs(tmp_dir, exist_ok=True)
    text_path = os.path.join(tmp_dir, "prog.text.vh")
    data_path = os.path.join(tmp_dir, "prog.data.vh")
    write_hex(words, text_path)
    if data_seed:
        max_off = max(data_seed.keys())
        n_words = max_off // 4 + 1
        data_words = [0] * n_words
        for off, val in data_seed.items():
            data_words[off // 4] = val
        write_hex(data_words, data_path)
    else:
        write_hex([0], data_path)

    args = [
        TESTBENCH_BIN,
        f"+text_file={text_path}",
        f"+data_file={data_path}",
        f"+done_addr=0x{done_addr:08x}",
        f"+done_val={done_val}",
        f"+max_cycles={max_cycles}",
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
            mem[int(parts["addr"], 16)] = int(parts["data"], 16)

    if cycles is None:
        print(out, file=sys.stderr)
        print(result.stderr, file=sys.stderr)
        raise RuntimeError("baseline run: no BENCH: cycles= line in output (TIMEOUT or crash)")

    return {"cycles": cycles, "mem": mem}
