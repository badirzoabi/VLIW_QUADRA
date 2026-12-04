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

All 16 kernels (7 hand-written + `median`, compiled from real C — see §6 —
+ 4 more realistic compiled-C loop kernels — see §7 — + 4 whole compiled
programs from `riscv-tests` — see §8) run in one cocotb session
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

**Run all 16 kernels** (or name specific ones):

```bash
cd ~/qproj_build/verif/bench
python3 run_baseline_kernel.py
python3 run_baseline_kernel.py rv_qsort   # or a subset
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
| Realistic compiled-C loop kernels (`vvadd_loop`/`dot_loop`/`fir_loop`/`matmul_loop`) | `verif/bench/c_loop_kernels.py` |
| riscv-tests whole-program kernels (`rv_qsort`/`rv_rsort`/`rv_towers`/`rv_multiply`) | `verif/bench/rvtests_kernels.py` |
| Mini-linker (data placement, `%hi`/`%lo`/`la`/`call`/`tail` relocations) | `verif/bench/c_import.py` |
| Pinned per-program compiled asm for the riscv-tests kernels | `verif/bench/c_src/rvtests/` |
| Flat (non-bundled) assembler, for the baseline | `verif/bench/flat_asm.py` |
| QUADRA cocotb test (8 kernels) | `verif/cocotb/test_quadra_benchmarks.py` |
| Baseline testbench (new) | `baseline/riscv-simple-sv/testbench/pipeline/bench_main.cpp` |
| Baseline build script | `verif/bench/build_baseline.sh` |
| Baseline run/check script | `verif/bench/run_baseline_kernel.py` |
| One-line QUADRA run script | `verif/bench/run_quadra_bench.sh` |
| Cross-core register/memory diff | `verif/bench/compare_states.py` |
| Full write-up with results, charts, best/worst analysis | `reports/benchmark_report.html` |

## 4. Current results (16 kernels, all MATCH on both cores)

| Kernel | LW/SW % | QUADRA cycles | Baseline cycles | Speedup |
|---|---|---|---|---|
| matmul2x2 | 47.7% | 20 | 75 | **3.75× (best)** |
| fir4 | 43.8% | 22 | 81 | 3.68× |
| vector_add | 60.3% | 21 | 72 | 3.43× |
| sequential_sum | 48.6% | 19 | 65 | 3.42× |
| memcpy | 91.7% | 14 | 44 | 3.14× |
| independent_alu | 47.2% | 13 | 40 | 3.08× |
| dot_product | 50.0% | 16 | 48 | 3.00× |
| rsort (radix sort, riscv-tests) | 32.1% | 48,521 | 154,934 | 3.19× |
| dot_loop (real C loop, N=32) | 15.4% | 210 | 580 | 2.76× |
| fir_loop (real C loop, 16 out/8 taps) | 11.4% | 900 | 2436 | 2.71× |
| matmul_loop (real C loop, 6×6) | 11.3% | 1679 | 4377 | 2.61× |
| multiply (software multiply, riscv-tests) | 29.2% | 19,923 | 56,415 | 2.83× |
| vvadd_loop (real C loop, N=32) | 16.7% | 241 | 576 | 2.39× |
| towers (recursive Hanoi, riscv-tests) | 34.8% | 9,957 | 20,499 | 2.06× |
| qsort (recursive quicksort, riscv-tests) | 30.5% | 40,161 | 80,355 | 2.00× |
| median (real compiled C) | 35.1% | 120 | 233 | **1.94× (worst)** |

(The table above is sorted by speedup, not by kernel family — the
per-row category tag says where each one came from.)

See `reports/benchmark_report.html` for the full analysis of why the
"should be worst/best" hand-written kernels (`memcpy`, `sequential_sum`,
`independent_alu`) didn't actually land at the extremes; why `median`,
the one kernel compiled from real C rather than hand-written, beats all
of them to the actual worst case by a wide margin (real branches, real
compiler register allocation, a 1.14-wide average bundle packing ratio
vs. 2-3× for the hand-unrolled kernels); why the 4 realistic
compiled-C loop kernels (§7) land in between (2.39×-2.76×) — one simple
backward-taken loop branch repeated N times costs real per-iteration
overhead an unrolled kernel never pays, but far less than `median`'s
nested data-dependent branches; and why the 4 `riscv-tests` programs
(§8) split into two bands by recursion, not size — `qsort`/`towers`
(recursive) land near 2×, `rsort`/`multiply` (iterative) land at
2.8×-3.2×, since every recursive call is a `JAL`/`JALR` QUADRA must
dispatch alone plus real register-spill overhead around it.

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

**Result: 16/16 kernels, all 32 registers + every result address
byte-for-byte identical on both cores**, with exactly 9 expected
exceptions -- one per kernel that calls into a function (`JAL ra, ...`):
`median`, the 4 loop kernels, and all 4 `riscv-tests` programs (every
one calls its own `bench()` entry point; `qsort`/`towers` additionally
recurse into themselves many times at runtime, which doesn't change
that exactly one register ends up architecturally different). Each
diverges in exactly one register, `ra` (x1) -- e.g. `median`: QUADRA
`0x110`, baseline `0x00400054` -- because it's a return address and the
two cores lay out code at different granularities (QUADRA: 16
bytes/bundle; baseline: 4 bytes/instruction). Every one of the 9 was
verified arithmetically to be exactly the architecturally correct
return point on each side, not a bug. The 7 hand-written, fully
straight-line kernels never call anything, so this divergence can't
arise for them; `compare_states.py` recognizes it generically by
checking for a real JAL/JALR with a link register and reports it as an
expected divergence rather than a failure (exit code 0).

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

## 7. `vvadd_loop`/`dot_loop`/`fir_loop`/`matmul_loop` — more realistic than even `median`

`median` (§6) is real compiled C, but it's still a single self-contained
leaf function sized by a tiny, fixed N. The sibling QUADRA Ultra
(out-of-order) project built its own benchmark suite
(`verif/xbench/c_loop_kernels.py` in that repo) specifically to be more
realistic than this project's own hand-written/fully-unrolled set: the
same four computations (vector add, dot product, FIR, matrix multiply),
written as plain C loops with a real *runtime* trip count, compiled the
same way as `median` (`riscv64-unknown-elf-gcc 13.2.0 -S -O1
-march=rv32im -mabi=ilp32`). Since those kernels already target QUADRA's
own IR (via the same `packer.instruction.parse_asm` +
`gcc_asm_import.translate_gcc_asm` pipeline `median` uses) and the same
driver convention, they were ported into this project unmodified as
`verif/bench/c_loop_kernels.py` and wired into both runners exactly like
`c_kernels.py`'s `median` — no changes needed to `kernels.py`,
`run_baseline_kernel.py`'s correctness checking, `test_quadra_
benchmarks.py`'s harness, or `compare_states.py`'s cross-core diff.

Each kernel's loop body executes N times at runtime instead of being
unrolled N times at compile time (N=32 for vector add/dot product, 16
outputs × 8 taps for FIR, 6×6 for matrix multiply) — `matmul_loop` is
also the first kernel in the suite with a real stack frame (`addi
sp,sp,-16` / `sw s0,12(sp)` to save a callee-saved register across its
own inner loop), genuine compiler-generated call overhead on top of the
loop itself. Results (full state cross-checked identically to every
other kernel, §5): 2.39×-2.76× speedup, below every hand-written kernel
but above `median` — see `reports/benchmark_report.html`'s "A fifth
adversary group" note for why that ordering is exactly what a single
backward-taken loop branch (vs. `median`'s nested data-dependent
branches) predicts.

## 8. `rv_qsort`/`rv_rsort`/`rv_towers`/`rv_multiply` — whole compiled programs, not just one function

Every kernel through §7 is still a single translated function spliced
into a hand-written driver. `verif/bench/rvtests_kernels.py` adds 4 of
`riscv-tests`' own benchmark PROGRAMS (`benchmarks/`, BSD-3-Clause, the
same suite `median.c` came from, commit
`fbf2e99730936310d54ed356467d2178d05d3328`): **qsort** (recursive
quicksort), **rsort** (iterative radix sort), **towers** (recursive
Towers of Hanoi over linked lists), **multiply** (software multiply --
shift-and-add, deliberately *not* using the `MUL` instruction). Each
links the benchmark's own `bench.c` (compiled with `main` renamed to
`bench`) together with the suite's own `mem.c` (`memcpy`/`memset`) --
the first kernels in this suite with more than one compiled translation
unit and with real linked global data, not just one function's locals.

Carried over unmodified from the sibling QUADRA Ultra project's own
`verif/xbench/rvtests_kernels.py` + `verif/bench/c_import.py` (a small
mini-linker: places global data from `DATA_OFF`, resolves `%hi`/`%lo`/
`la`/`call`/`tail`, renames per-file local labels so two linked files
can both use `.L1` -- no instruction is hand-edited, reordered or
unrolled). That project's `RVTESTS_PLAN.md` fixed the exact 4
programs/inputs in advance: `qsort`/`rsort` sort the first 512 of the
suite's 2048-element dataset (capped because of a 200k-retirement limit
on a reference simulator used in that project, not relevant here, but
the input was kept identical for comparability); `towers` runs the
suite's own default (7 discs); `multiply` runs the suite's own
100-element dataset. Pinned compiled asm lives under
`verif/bench/c_src/rvtests/<program>/out/{bench.s,mem.s}`.

The driver: sets `sp` (stack top at `BASE + 0xF000`, page-aligned so one
`LUI` suffices), calls `bench()` with `JAL ra`, re-materializes
`BASE_REG`, stores `bench()`'s return value (0 = the suite's own
internal verify passed) to `RESULT`, then the standard DONE +
register-dump postamble -- identical convention to every other kernel,
so both runners accept it unchanged; `instr_mix()` (`kernels.py`) was
widened from counting only `LW`/`SW` to the full RV32I load/store
mnemonic sets (`packer.isa.LOADS`/`STORES`) specifically because these
are the first kernels in the suite to use `LBU`/`SB` (the linked-in
`memcpy`'s byte-copy loop) -- confirmed to change nothing for any
earlier kernel, since none of them ever emit a byte/half load or store.

**Results (full state cross-checked identically to every other kernel,
§5): `rsort` 3.19×, `multiply` 2.83×, `towers` 2.06×, `qsort` 2.00×** --
none set a new best or worst (`matmul2x2` 3.75×/`median` 1.94× still
hold across all 16), but they split cleanly into two bands by
recursion, not program size: `qsort`/`towers` are genuinely recursive
and land near 2×; `rsort`/`multiply` are iterative once `bench()`
starts and land at 2.8×-3.2×, within the hand-written kernels' own
range. Every recursive call is a `JAL`/`JALR` QUADRA must dispatch
alone (`SPEC.md` §4) plus real register-spill `SW`/`LW` pairs around it
-- overhead that compounds with call depth, unlike a loop's single
backward branch.
