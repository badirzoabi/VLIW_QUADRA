# QUADRA vs. Baseline — Measurement Flow

How to actually run the Phase 3 benchmark suite (`verif/bench/kernels.py`)
against both the real QUADRA RTL and the baseline `riscv-simple-sv`
pipelined core, and where the cycle counts in
[`reports/benchmark_report.html`](reports/benchmark_report.html) come from.

## 0. Why a mirror step

This repo's own path contains a literal `" - "` (`OneDrive - Technion`),
which breaks GNU Make's generated Verilator command line (confirmed on
cocotb 1.9.2 + Verilator 5.020 — see `LOG.md`). Everything below runs
under WSL from a space-free copy at `~/qproj_build/`, synced before each
run:

```bash
cp -r rtl verif packer ~/qproj_build/
cp -r baseline/riscv-simple-sv ~/qproj_build/baseline/
```

Re-run this sync any time a source file changes — nothing below reads
from the original OneDrive path.

## 1. QUADRA — against the real RTL

All 8 kernels (7 hand-written + `median`, compiled from real C — see §5)
run in one cocotb session
(`verif/cocotb/test_quadra_benchmarks.py`), against the real Chip
Designer RTL via the adapter (`verif/adapter/quadra_top_adapter.sv`),
same `VERILOG_SOURCES` convention as `reports/dv_test_report.html`'s
Config B:

```bash
source ~/cocotb_venv/bin/activate
cd ~/qproj_build/verif/cocotb
SRC=~/qproj_build/rtl
make MODULE=test_quadra_benchmarks TOPLEVEL=quadra_top_adapter \
     VERILOG_SOURCES="$SRC/quadra_pkg.sv $SRC/quadra_if.sv $SRC/quadra_id.sv \
                       $SRC/quadra_regfile.sv $SRC/quadra_ex.sv $SRC/quadra_wb.sv \
                       ~/qproj_build/verif/adapter/quadra_top_adapter.sv" \
     sim
```

One-line version of the same thing: `verif/bench/run_quadra_bench.sh`
(copy it into the mirror first, same as the other sources).

**Where the number comes from:** each `@cocotb.test()` in
`test_quadra_benchmarks.py` loads its kernel's bundles, then loops
`await h.step(1); cycles += 1` until `h.get_dmem_word(done_addr) ==
done_val` — i.e. cycles elapsed from reset until that kernel's own
DONE-flag store is observed in data memory. It prints the result
itself, no separate measurement pass:

```
BENCH: core=quadra kernel=matmul2x2 cycles=20 instructions=44 bundles=18 lwsw_pct=47.7
```

## 2. Baseline — against the real RTL

The baseline core's own testbench (`main.cpp`) only implements the
official riscv-tests pass/fail signature convention and reports no
cycle count, so this uses a new, purpose-built harness instead:
`baseline/riscv-simple-sv/testbench/pipeline/bench_main.cpp`.

**Build once** (Verilator, `+define+M_MODULE` enables the multiply
extension QUADRA's own ALUs all support):

```bash
cd ~/qproj_build/baseline/riscv-simple-sv/testbench/pipeline
verilator -Wno-fatal +define+M_MODULE -I.. -I../../core/common -I../../core/pipeline \
    --cc --exe --build -Mdir bench_build \
    ../../core/pipeline/toplevel.sv bench_main.cpp \
    --top-module toplevel -o bench_testbench
```

**Run all 8 kernels** (or name specific ones):

```bash
cd ~/qproj_build/verif/bench
python3 run_baseline_kernel.py
python3 run_baseline_kernel.py median   # or a subset
```

`run_baseline_kernel.py` assembles each kernel flat (one instruction per
4 bytes, no bundling — `verif/bench/flat_asm.py`), writes the
`$readmemh`-format hex files the core's `+text_file=`/`+data_file=`
plusargs expect, and invokes the built binary with
`+done_addr=`/`+done_val=`.

**Where the number comes from:** `bench_main.cpp` itself counts —
it snoops `bus_write_enable`/`bus_address`/`bus_write_data` every clock
edge after reset (the only externally observable state this core
exposes; its data memory is otherwise fully internal, no port-level
interface), incrementing a cycle counter until the snooped value at
`+done_addr=` equals `+done_val=`, then prints:

```
BENCH: core=baseline kernel=matmul2x2 cycles=75
```

plus one `MEMWRITE: addr=0x... data=0x...` line per distinct address
ever written, which `run_baseline_kernel.py` checks against each
kernel's own hand-computed expected values before trusting the cycle
count.

## 3. Source map

| What | File |
|---|---|
| Kernel definitions (asm text, expected values, optional pre-seeded data) | `verif/bench/kernels.py` |
| Compiled-C kernel (`median`) | `verif/bench/c_kernels.py` |
| GCC pseudo-op → packer IR translator | `verif/bench/gcc_asm_import.py` |
| Compile provenance for `median` (re-run manually if `median.c` changes) | `verif/bench/build_c_kernel.sh` |
| Flat (non-bundled) assembler, for the baseline | `verif/bench/flat_asm.py` |
| QUADRA cocotb test (8 kernels) | `verif/cocotb/test_quadra_benchmarks.py` |
| Baseline testbench (new) | `baseline/riscv-simple-sv/testbench/pipeline/bench_main.cpp` |
| Baseline build script | `verif/bench/build_baseline.sh` |
| Baseline run/check script | `verif/bench/run_baseline_kernel.py` |
| One-line QUADRA run script | `verif/bench/run_quadra_bench.sh` |
| Cross-core register/memory diff | `verif/bench/compare_states.py` |
| Full write-up with results, charts, best/worst analysis | `reports/benchmark_report.html` |

## 4. Current results (8 kernels, all MATCH on both cores)

| Kernel | LW/SW % | QUADRA cycles | Baseline cycles | Speedup |
|---|---|---|---|---|
| matmul2x2 | 47.7% | 20 | 75 | **3.75× (best)** |
| fir4 | 43.8% | 22 | 81 | 3.68× |
| vector_add | 60.3% | 21 | 72 | 3.43× |
| sequential_sum | 48.6% | 19 | 65 | 3.42× |
| memcpy | 91.7% | 14 | 44 | 3.14× |
| independent_alu | 47.2% | 13 | 40 | 3.08× |
| dot_product | 50.0% | 16 | 48 | 3.00× |
| median (real compiled C) | 35.1% | 120 | 233 | **1.94× (worst)** |

See `reports/benchmark_report.html` for the full analysis of why the
"should be worst/best" hand-written kernels (`memcpy`, `sequential_sum`,
`independent_alu`) didn't actually land at the extremes — and why
`median`, the one kernel compiled from real C rather than hand-written,
beats all of them to the actual worst case by a wide margin (real
branches, real compiler register allocation, a 1.14-wide average bundle
packing ratio vs. 2-3× for the hand-unrolled kernels).

## 5. Verifying, not just measuring: a direct register-file/memory diff

Checking each kernel's output against a hand-computed `expected` value
(§1-4 above) only ever checks a handful of addresses per kernel, on
each core independently. It never directly asks "did QUADRA and the
baseline end up in the IDENTICAL state" for everything else -- the
other 29+ registers, any scratch memory that isn't part of the kernel's
own declared output.

Every kernel's postamble (`kernels.py`'s `_POSTAMBLE`) now also dumps
all 32 architectural registers to a fixed memory region
(`REG_DUMP_OFFSET = 0x100`) right after its `DONE_OFFSET` store -- so
this NEVER shows up in the cycle counts in §4, which are still measured
at `DONE_OFFSET` exactly as before. A second, later flag
(`DUMP_DONE_OFFSET`) tells both harnesses the dump itself has landed
before they stop and print their accumulated `MEMWRITE:` log (QUADRA's
`test_quadra_benchmarks.py` keeps stepping past `DONE_OFFSET` to catch
it too; the baseline's `bench_main.cpp` was extended with an optional
`+dump_done_addr=`/`+dump_done_val=` pair for the same purpose,
defaulting to `done_addr`/`done_val` if omitted -- no behavior change
for anything that doesn't pass them).

```bash
cd ~/qproj_build/verif/cocotb
# (same make command as §1, redirected to a log this time)
make MODULE=test_quadra_benchmarks TOPLEVEL=quadra_top_adapter VERILOG_SOURCES="..." \
     sim > /tmp/quadra_run.log 2>&1
cd ~/qproj_build/verif/bench
python3 compare_states.py /tmp/quadra_run.log
```

`compare_states.py` parses QUADRA's `MEMWRITE:` blocks out of that log
(one per kernel), runs the baseline itself (one `run_baseline_kernel.
run_kernel()` call per kernel, same as §2), and diffs the two sides'
32-register dump plus every address in the kernel's own `expected`
dict -- directly against each other.

**Result: 8/8 kernels, all 32 registers + every result address
byte-for-byte identical on both cores**, with exactly one expected
exception: `median`'s `ra` (x1) differs (QUADRA `0x110`, baseline
`0x00400054`) because it's a return address and the two cores lay out
code at different granularities (QUADRA: 16 bytes/bundle -> bundle 17;
baseline: 4 bytes/instruction -> instruction 21) -- verified
arithmetically to be exactly the architecturally correct return point
on each side, not a bug. `median` is the only kernel that calls into
anything (`JAL ra, median`), so it's the only one where this could even
arise; `compare_states.py` recognizes it by checking for a real
JAL/JALR with a link register and reports it as an expected divergence
rather than a failure (exit code 0).

## 6. `median` — how a real compiled C kernel got in here

Unlike the other 7, `median` is not hand-written asm: it's
`riscv-tests`' real median-filter kernel (`median.c`, BSD-3-Clause),
compiled standalone and spliced into a small hand-written driver. The
full pipeline:

1. `verif/bench/build_c_kernel.sh` runs
   `riscv64-unknown-elf-gcc -S -O1 -march=rv32im -mabi=ilp32` on
   `median.c` — chosen because it's a self-contained leaf function (no
   stack frame, no globals, no calls to other functions), so it compiles
   to plain RV32I with no `la`/`call`/`tail` (which would need symbol
   relocation this toolchain doesn't do).
2. The GCC output is pinned verbatim as `c_kernels.py`'s
   `_MEDIAN_GCC_ASM` string (not re-compiled at test time, so CI doesn't
   need the RISC-V toolchain installed).
3. `verif/bench/gcc_asm_import.py` translates GCC's pseudo-ops (`li`,
   `mv`, `j`, `ret`, `ble`/`bgt`/`bleu`/`bgtu`, `beqz`/`bnez`, `neg`/
   `not`/`seqz`/`snez`) into the real RV32I instructions
   `packer.instruction.parse_asm` already understands; real instructions
   and local labels (`.L1`, `.L2`, ...) pass through unchanged.
4. `c_kernels.py`'s `median()` seeds an 8-word input array, sets up the
   RV32 calling convention (`a0`=n, `a1`=`&input[]`, `a2`=`&results[]`),
   does `JAL ra, median`, then the usual DONE-flag + halt postamble —
   exactly the same convention every hand-written kernel uses, so it
   needs zero changes to either runner.

This is also the first kernel in the suite with real conditional *and*
backward branches in the measured code (median's loop back-edge) —
everything else is fully unrolled straight-line code specifically to
keep the comparison about ILP, not branch handling (see
`reports/benchmark_report.html`'s "Why ILP, not branch handling" note).
