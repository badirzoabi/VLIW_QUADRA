# QUADRA — Project Log

Running log of changes made and issues hit while building QUADRA. Append-only,
chronological (oldest at top, newest entries added at the bottom as work
continues). Each entry is tagged `[CHANGE]` or `[ISSUE]`; an issue is marked
`(resolved)` or `(open)`.

This is a process log, distinct from [`BUGS.md`](BUGS.md), which tracks only
confirmed `SPEC.md` content bugs with a type taxonomy. Anything that belongs in
both gets a short entry here plus the full writeup there.

---

## 2026-11-29

- **[CHANGE]** Supervisor feedback required (a) comparing QUADRA against a
  standard pipelined RISC-V processor, not just a self-consistency check, and
  (b) basing the implementation on a solid existing RISC-V RTL model. Decided
  to find and adopt an open-source pipelined core as both the extension
  reference and the comparison baseline.
- **[CHANGE]** Evaluated candidate cores and selected
  [`tilk/riscv-simple-sv`](https://github.com/tilk/riscv-simple-sv)
  (SystemVerilog, 5-stage pipeline, BSD-3-Clause — confirmed via its `LICENSE`
  file and source headers). Added as a git submodule at
  `baseline/riscv-simple-sv`, pointing directly at the upstream URL.
- **[ISSUE] (resolved)** `wsl -e bash -lc "sudo ..."` hung indefinitely
  (~65 min in one case) when installing the toolchain (`verilator`, `yosys`,
  `srecord`, `gcc-riscv64-unknown-elf`) and later `gh`. Cause: no real TTY in a
  non-interactive WSL invocation, so `sudo` blocks forever on stdin instead of
  failing fast. Fix: `wsl --shutdown` from PowerShell to kill the stuck VM,
  then verify via `dpkg -l`/`which` which packages had actually finished
  installing before the kill.
- **[CHANGE]** Built and ran the baseline's own 37-case RV32I ISA test suite
  under Verilator in WSL — 37/37 PASS. Documented in
  `reports/baseline_test_report.html`.
- **[CHANGE]** Drafted `SPEC.md` (Phase 1, implementation-ready spec) from
  `DESIGN_STATIC.md`, then resolved all 5 of its original "Open Questions"
  through iterative discussion: MUL on all 4 ALUs, strict oldest-in-program-
  order packer scheduling, memory-collision handling delegated entirely to the
  packer (no hardware comparator), packer lookahead window = 4 (flagged as a
  tunable), and backward-branch prediction via a new ID-stage predictor adder
  ("Option (a)").
- **[ISSUE] (resolved)** My own first pass at the branch-predictor's squash
  depth claimed both the common case and the rare misprediction case cost only
  a 1-bundle squash. Re-deriving the cycle trace showed the misprediction case
  actually still costs 2 bundles (same as the unpredicted baseline) unless
  extra buffering hardware is added — corrected before writing it into
  `SPEC.md`.
- **[CHANGE]** Generated a per-block PDF spec set under `spec/` (one top-level
  doc + one per pipeline block + packer contract + branch-flush protocol),
  styled like an industry HW IP spec, via a from-scratch Python/reportlab
  script (no pandoc/LaTeX/wkhtmltopdf/LibreOffice was available on this
  machine).
- **[ISSUE] (resolved)** Cosmetic: the PDF script's text sanitizer replaced
  em-dash (`—`) with ` -- ` in body/table text but not in headings — an
  inconsistency, not a correctness bug. Fix: removed that one substitution
  (WinAnsi/base-14 fonts render em-dash fine) and regenerated.
- **[CHANGE]** Per explicit direction, dropped Phase 1.5 (the whole
  cycle-approximate software-simulation-model phase) entirely from
  `work PLAN.txt`. Performance/baseline comparison now happens directly on
  real RTL via Verilator in Phase 3, not through any earlier software model.
- **[CHANGE]** Spawned Phase 2: three fresh agents (Chip Designer,
  Verification, SW Developer), each blind to the other two, each reading
  `SPEC.md` alone, per `work PLAN.txt`.
- **[CHANGE]** SW Developer agent completed: `packer/` (Python greedy
  independence-based list scheduler, oldest-first, lookahead window = 4),
  with its own pytest/hypothesis test suite — 58/58 passing.
- **[ISSUE] (resolved)** SW Developer independently found a real `SPEC.md`
  bug: `JAL`/`JALR`'s return address was specified as `PC + 4`, which lands on
  the call's own in-bundle NOP slot (not the next instruction) given QUADRA's
  16-byte bundling, and violates the 16-byte jump-alignment invariant. Logged
  as `BUGS.md` BUG-001 (design bug). Fixed in `SPEC.md` §4: `PC + 4` → `PC + 16`.
- **[CHANGE]** Chip Designer agent completed: `rtl/` (8 SystemVerilog files,
  full IF–ID–EX–MEM–WB pipeline), lint-clean on Verilator at default
  verbosity.
- **[ISSUE] (resolved)** Chip Designer independently found three more
  `SPEC.md` bugs, all self-inflicted during this session's own edits to §2/§8
  for the Option-(a) branch predictor: (1) §2 attributed the Next-PC mux's
  EX-stage correction source solely to `ALU3`, contradicting §8's use of
  `ALU2` for the mispredict-recovery case (BUG-002, spec mismatch); (2) §8's
  mispredict bullet said the wrongly-fetched bundle "latches into EX for
  cycle N+2" when it should say "ID" (BUG-003, spec bug); (3) §8's baseline
  paragraph silently dropped the explicit statement of the second squashed
  bundle, naming only one of the two (BUG-004, spec bug). All three fixed in
  `SPEC.md`.
- **[CHANGE]** Created `BUGS.md` cataloguing all 4 confirmed bugs, with a type
  taxonomy added on request: Design bug / Spec mismatch / Spec bug / Test bug
  (the last added pre-emptively for whatever Verification's pass turns up).
- **[ISSUE] (resolved)** The PDF-generation script (`gen_spec_pdfs.py`) turned
  out to have the spec's content *hardcoded as separate Python string
  literals*, not parsed live from `SPEC.md`. The first attempt to regenerate
  `spec/*.pdf` after fixing `SPEC.md` silently reproduced the old (buggy)
  text. Fix: located and corrected the same 4 bugs inside the script itself,
  then regenerated and verified no stale text remained.
- **[ISSUE] (resolved)** `core.autocrlf=true` with no `.gitattributes` meant
  git was about to treat the newly-added PDFs as text and rewrite line endings
  on a future checkout — which corrupts PDF binary streams (their `/Length`
  byte counts would no longer match). Fix: added `.gitattributes` marking
  `*.pdf`/`*.docx`/`*.doc`/`*.pptx` binary before staging/committing them.
- **[CHANGE]** Added `.gitignore` for Python/Verilator/cocotb build artifacts
  (`__pycache__`, `.pytest_cache`, `.hypothesis`, `sim_build`, `obj_dir`,
  etc.) before committing `packer/`/`verif/`.
- **[CHANGE]** Committed and pushed 4 commits to `main`: specs (`SPEC.md` +
  `spec/*.pdf`), RTL (`rtl/`), tests (`packer/` + `verif/`), and `BUGS.md`.
- **[CHANGE]** Generated `reports/packer_test_report.html` (same style as the
  existing baseline report). Ran the packer's actual pytest/hypothesis suite
  fresh (58/58 passing, 3.95s) rather than reporting from memory — required
  creating a new venv (`~/packerenv`) since neither existing venv on the
  machine had `pytest`/`hypothesis` installed.
- **[CHANGE]** Committed and pushed both HTML test reports (baseline +
  packer).
- **[CHANGE]** Rewrote `README.md`, which still described the old
  2-ALU+MEM+BRANCH slot layout and a golden-software-model verification flow
  — both long superseded. Replaced with the current 4-wide positional slot
  binding and the actual RTL/testbench/baseline-comparison verification setup.
  Committed and pushed.
- **[ISSUE] (resolved)** Checked how to run `verif/`'s testbenches against the
  real RTL and found a genuine integration gap: `verif/DUT_INTERFACE.md`
  (written blind from `SPEC.md` before any RTL existed) assumes `quadra_top`
  exposes `if_addr`/`if_data`, 4× `dmem_*`, and `dbg_*` ports for cocotb to
  drive/observe — but the actual `rtl/quadra_top.sv` exposes only `clk` and
  `rst_n`, with its own self-contained instruction/data memory wired inside
  (loaded via `$readmemh`). As-is, `make MODULE=... VERILOG_SOURCES=.../rtl/quadra_top.sv`
  has nothing for cocotb to drive stimulus through or observe results on.
- **[CHANGE]** Built `verif/adapter/quadra_top_adapter.sv`: a thin wrapper
  instantiating the real `quadra_if`/`quadra_id`/`quadra_regfile`/`quadra_ex`/
  `quadra_wb` modules unmodified (same wiring as `rtl/quadra_top.sv`) behind
  the exact port list `verif/stub/quadra_stub.sv` already uses, so none of
  the existing cocotb tests need to change. Two documented deviations, both
  forced by `rtl/quadra_top.sv`'s self-contained-memory design rather than
  chosen by the adapter: (1) IF's `if_addr`/`if_data` are routed as real
  ports with zero semantic change, since `quadra_if.sv` already left memory
  to the integrator; (2) `quadra_mem.sv` itself is **not instantiated** — it
  has its own internal byte array with no port-level interface to redirect
  at all, and `verif/cocotb`'s harness is itself the external data-memory
  BFM (Python dict driving `dmem_rdata_*`), so the adapter reimplements
  `quadra_mem.sv`'s documented `load_word` sign-extension logic against the
  `dmem_rdata_*` ports instead. `quadra_mem.sv`'s own file is therefore not
  exercised by this path — left as a residual note for Phase 3 (options:
  give `quadra_mem.sv` a parameterized external-memory mode, or switch to a
  hierarchical backdoor poke of its internal array instead of port-level
  signals).
- **[ISSUE] (resolved)** First attempts to actually run cocotb against the
  adapter failed with `make: *** No rule to make target '-'`, even on the
  pre-existing stub (i.e. unrelated to the adapter). Root cause: this
  repo's own path contains `" - "` (the `OneDrive - Technion` folder name),
  and GNU Make/cocotb's generated Verilator command line splits unquoted
  paths on whitespace, turning that into a bogus `-` target. A symlink to a
  space-free path did **not** work around it (Make resolves symlinks back to
  the real, space-containing path via `$(CURDIR)`). Fix/workaround: copy
  `rtl/` and `verif/` to a real space-free path (e.g. `~/qproj_build` in
  WSL) and run cocotb from there — documented in `verif/cocotb/Makefile`.
  This is a toolchain/environment limitation, not a code defect.
- **[CHANGE]** Verified the adapter end-to-end: lints clean on Verilator
  against the real `rtl/*.sv` stage modules, and **all 8 test modules /
  31 tests in `verif/cocotb` pass against the real RTL** through the
  adapter (`make all TOPLEVEL=quadra_top_adapter VERILOG_SOURCES=...`, run
  from the space-free copy) — including `test_branch_flush` (backward
  predictor timing) and `test_edge_cases` (mixed load/store combos, JALR
  runtime target, simultaneous MEM_FWD/WB_FWD). First real integration
  result tying the Chip Designer's RTL and the Verification agent's
  spec-only testbenches together.
- **[CHANGE]** Created this file (`LOG.md`) to track ongoing changes/issues
  going forward.
- **[CHANGE]** Verification agent reported Phase 2 Part 1 complete: 33/33
  tests passing in self-check against its own throwaway stub (before the
  real RTL existed). Deliverables match what's already described above
  (`DUT_INTERFACE.md`, `cocotb/`, `stub/`, `sva/`). It flagged three
  genuine `SPEC.md` ambiguities it had to assume an answer for, worth a
  look at Phase 3 triage: (1) reset polarity/synchronicity — `SPEC.md`
  never specifies a reset signal at all; assumed synchronous active-low;
  (2) data-memory read timing — assumed combinational (same-cycle), by
  analogy with IF's explicitly-combinational read, but §5 doesn't commit
  to this explicitly; a registered-read memory would shift every load's
  effective latency by one cycle; (3) whether a store's data operand
  shares the same `MEM→EX`/`WB→EX` forwarding network as any other
  operand — assumed yes, since nothing suggests a special case, but it's
  inference, not a stated rule. It also fixed several of its own
  self-check bugs along the way (a harness driver timing bug reading
  `if_addr` one cycle stale; 12-bit-immediate truncation in early test
  construction; two minor test-construction bugs; a missing `LUI` case in
  its reference model) — all internal to its own self-check tooling, not
  `SPEC.md` content.
- **[CHANGE]** Reviewed and committed the Verification agent's finalized
  `verif/cocotb`/`verif/stub`/`verif/requirements.txt` updates (the fixes
  above) after confirming the diff matched its own self-reported changes,
  no secrets, nothing unexpected.
- **[CHANGE]** Generated `reports/dv_test_report.html`, documenting the
  cocotb suite run both against the self-check stub and against the real
  RTL via `quadra_top_adapter` — 31/31 passing in both configurations, with
  the three flagged `SPEC.md` assumptions and the `quadra_mem.sv` coverage
  gap called out explicitly.
- **[CHANGE]** Phase 3 integration check: added
  `verif/cocotb/test_packer_integration.py`, the first test to run the SW
  packer's *actual* scheduling output (not a hand-bundled directed test,
  not the random-bundle generator in `test_random.py`) through the real
  RTL. It parses a small straight-line "vector add + mul" kernel with
  `packer.instruction.parse_asm`, schedules it with the real
  `packer.packer.assemble()`, converts the encoded words into 128-bit
  bundles, and runs them against both the stub and the real RTL (via
  `quadra_top_adapter`), cross-checking the resulting data memory against
  `model.py`'s `RefModel` and against hand-computed expected values.
  Passed in both configurations — first proof that the packer's own
  scheduling decisions (independent-op co-bundling, RAW-forced bundle
  splits, the load-use 2-bundle stall, memory non-aliasing) execute
  correctly on the real pipeline, not just against each side's own
  isolated unit tests. Deliberately kept branch-free: `model.py`'s
  `RefModel` is explicitly architectural-only and does not model
  branches, so a loop/branch program would have no independent oracle
  here; the branch predictor is already exercised by
  `test_branch_flush.py`'s directed tests.
- **[ISSUE]** (resolved) `make MODULE=<x>` with no explicit target
  sometimes also ran the full `all` regression afterward (cocotb's
  included `Makefile.sim` and this Makefile's own `all:` both define
  targets, and GNU Make's default-goal resolution landed on a behavior
  that cascaded into `all` for a bare invocation). Workaround: always
  pass `sim` as an explicit target (`make MODULE=<x> sim`), which runs
  only that module and respects `MODULE`/`TOPLEVEL`/`VERILOG_SOURCES`
  overrides cleanly.
- **[CHANGE]** Closed the `quadra_mem.sv` coverage gap flagged in
  `quadra_top_adapter.sv`'s header: added `verif/adapter/quadra_mem_adapter.sv`,
  a small unit-level adapter that instantiates the real `quadra_mem`
  module directly (no IF/ID/EX/WB) and flattens its `slot_e`/`slot_w`
  struct-array ports into scalar per-slot signals, plus
  `verif/cocotb/test_mem_adapter.py` (4 directed tests: store/load
  round-trip across all widths with LB/LBU and LH/LHU sign/zero-extension
  checks, 4-port independence with permuted ports, SB/SH partial-byte
  writes not clobbering adjacent bytes, and ALU-class passthrough).
  4/4 passing against the real module. This is the first test to exercise
  `quadra_mem.sv`'s own internal array, synchronous store write, and
  combinational load read directly, rather than the reimplementation the
  full-pipeline adapter uses. Deliberately does not test same-cycle
  store+load to the same address (intra-bundle memory aliasing), since
  `SPEC.md` section 5/7 invariant 6 explicitly makes that case don't-care
  (the packer guarantees it never happens) -- only the realistic
  store-commits-then-a-later-cycle's-load-sees-it ordering is checked.
- **[CHANGE]** Closed the 3 `SPEC.md` ambiguities flagged by Verification's
  `DUT_INTERFACE.md` (see its own earlier notes), checking each assumption
  against the as-built RTL:
  1. **Reset polarity/synchronicity** — Verification assumed *synchronous*
     active-low (reasonable, since `SPEC.md` said nothing at all); the
     as-built RTL (`always_ff @(posedge clk or negedge rst_n)` throughout)
     is actually *asynchronous* active-low. This was a real, if harmless
     in practice, mismatch between two independent reasonable guesses.
     Added an explicit "Clocking & reset" statement to `SPEC.md` (new
     paragraph after Scope) matching the as-built RTL, and corrected
     `DUT_INTERFACE.md`'s note accordingly.
  2. **Data-memory read timing** — Verification's derivation (combinational,
     by re-deriving it from the "2 cycles total" latency statement, since
     a registered in-stage read would make it 3) was checked against the
     real `quadra_mem.sv` (`always_comb` load read) and confirmed exactly
     right. `SPEC.md` section 5 now states "combinational" outright instead
     of leaving it as an inferable consequence.
  3. **Store-data forwarding path** — checked against `quadra_ex.sv`
     (`store_data = rs2f[s]`, the identical `fwd_mux` used for any ALU
     source operand) and confirmed `SPEC.md` section 5 already stated this
     explicitly and correctly; no spec change needed, just confirmed.
  All three are now recorded in `SPEC.md`'s "Resolved" section alongside
  the original 5 CEO-deferred open questions.
- **[ISSUE]** (resolved) While implementing the `JAL`/`JALR` early-redirect
  extension (below), discovered that `BUG-001` (JAL/JALR return address
  must be `PC+16`, not `PC+4`) was fixed in `SPEC.md` but **never actually
  applied to the RTL**: `rtl/quadra_ex.sv` still computed `PC+4`, and
  `verif/cocotb/test_ex.py`/`test_branch_flush.py`/`test_edge_cases.py`
  independently asserted `PC+4` too -- RTL and testbench agreed with each
  other and both silently disagreed with the (already-fixed) spec. Fixed
  `quadra_ex.sv` (both JAL and JALR return-address adders, now `PC+16`)
  and all 4 affected test assertions across the 3 files. Full suite
  reverified 32/32 passing against both the stub and the real RTL after
  the fix.
- **[CHANGE]** Implemented the `JAL`/`JALR` early-redirect extension from
  `SPEC.md`'s "Noted but not adopted" open question -- adopted for `JAL`
  only. `quadra_id.sv` now asserts the same `id_predicted_target` path
  used for the backward-branch predictor whenever it decodes a `JAL`
  (zero misprediction risk: unconditionally taken, no register
  dependency), taking `JAL` from a 2-bundle squash to a 1-bundle squash
  at no additional hardware -- `bundle_ctrl.was_predicted` covers both
  cases, and EX's existing "predicted & confirmed taken -> nothing
  further" logic handles it with zero changes to `quadra_ex.sv`'s
  squash/redirect logic. **`JALR` deliberately excluded**: its target
  needs `rs1`, and the packer's own latency rule legally permits a
  producer just 1 bundle behind a `JALR` -- at that distance the correct
  value only exists via `MEM→EX` forwarding (EX-only hardware), not
  ID's 3-bundles-behind `WB→D` bypass, so an ID-stage `JALR` redirect
  would risk a silently wrong target in ordinary, legal code. This
  refines the original "at no additional hardware cost" claim in
  `SPEC.md`, which turned out true for `JAL` but not `JALR`. `SPEC.md`'s
  "Resolved" section and `verif/stub/quadra_stub.sv` (the throwaway
  self-check model) were both updated to match, so the default stub-based
  run and the real-RTL run agree. New/updated tests:
  `test_branch_flush.py::test_jal_1_bundle_squash` (renamed from
  `test_jal_always_2_bundle_squash`; verifies via `if_addr` trace that
  the address the old baseline would have fetched is never fetched at
  all, not merely squashed after fetch) plus the `PC+16` fix above.
  32/32 passing against both the stub and the real RTL via
  `quadra_top_adapter`.
- **[CHANGE]** Phase 3 performance-comparison benchmark report
  (`reports/benchmark_report.html`): 4 kernels (`vector_add`,
  `dot_product`, `fir4`, `matmul2x2`), each written exactly once as RV32I
  asm text (`verif/bench/kernels.py`) and fed to both cores from the same
  `Instruction` IR/encoder (`packer/packer/isa.py`) — `packer.packer.assemble()`
  bundles it for QUADRA, the new `verif/bench/flat_asm.py` lays it out
  flat (one instruction per 4 bytes, no bundling) for the scalar
  baseline. Both sides use absolute data addresses at `0x8000_0000 +
  small offset`: the baseline's real data region, and — because
  `rtl/quadra_mem.sv` indexes its internal array with `addr[AW-1:0]` and
  `0x8000_0000`'s low 16 bits are all zero — the exact same addresses on
  QUADRA too, with no per-core translation needed.
  Cycle count = clock edges from reset until each kernel's own DONE-flag
  store is first observed, measured identically on both sides: on QUADRA
  via the harness's existing dmem write-capture
  (`verif/cocotb/test_quadra_benchmarks.py`), on the baseline by snooping
  the externally-exposed memory bus (`bus_write_enable`/`bus_address`/
  `bus_write_data`) from a new minimal Verilator C++ testbench
  (`baseline/riscv-simple-sv/testbench/pipeline/bench_main.cpp`) — the
  project's own `main.cpp` only implements the official riscv-tests
  pass/fail signature convention and reports no cycle count, and the
  baseline core's data memory has no port-level interface for a backdoor
  read, same gap already documented for `quadra_mem.sv` in
  `reports/dv_test_report.html`.
  Results (QUADRA cycles / baseline cycles / speedup): `vector_add` 21 /
  72 / 3.43×, `dot_product` 16 / 48 / 3.00×, `fir4` 22 / 81 / 3.68×,
  `matmul2x2` 20 / 75 / 3.75× — all 4 independently checked against each
  kernel's own hand-computed expected values on both cores before any
  cycle count was recorded. QUADRA's cycles−bundles is a constant +2
  across every kernel (drain + the DONE/halt sequence); the baseline's
  cycles−instructions scales with `MUL` count (~3 extra stall cycles per
  multiply, since QUADRA's 4 ALUs all support `MUL` directly per
  `SPEC.md` §4 but the baseline's scalar pipeline doesn't) — the real
  driver of why `fir4`/`matmul2x2` (the most `MUL`-dense kernels) show
  the highest speedups despite not having the best instruction-to-bundle
  packing ratio.
- **[ISSUE] (resolved)** `dot_product`'s tree-reduction register
  allocator (n=8) ran past x29 into x30/x31 — the kernel infrastructure's
  own reserved `DONE_REG`/`BASE_REG` — silently corrupting the base
  address used for the DONE-flag write and causing a 2000-cycle timeout
  on QUADRA (caught immediately by the harness's own cycle cap, not a
  silent wrong answer). Fixed by reducing `dot_product`'s default `n` to
  4 (register budget `4n-1` comfortably clear of x30/x31) and adding a
  generic guard in `kernels.py`'s `_finalize()` that rejects any kernel
  body writing to either reserved register.
- **[ISSUE] (resolved)** `baseline/riscv-simple-sv/testbench/config.sv`
  (not `synth/config.sv`, which was read first and is a different,
  unused-by-this-testbench copy) loads its program via runtime
  `+text_file=`/`+data_file=` plusargs, not a compile-time filename macro
  — `bench_main.cpp`'s first version mismatched Verilator's
  `commandArgsPlusMatch()` calling convention (passed a leading `+` and
  omitted the trailing `=`), so every plusarg silently failed to match.
  Fixed to match `main.cpp`'s own convention (`commandArgsPlusMatch("verbose")`
  takes the bare name); confirmed by all 4 kernels resolving correctly.
- **[CHANGE]** Extended `reports/benchmark_report.html` from 4 to 7 kernels,
  specifically to hunt for the best- and worst-case speedup rather than just
  report an average. Added `memcpy` (N=16, 91.7% `LW`/`SW` — `src[]` is now
  pre-seeded directly into data memory by the test harness via a new `seed`
  field on each kernel's return tuple, rather than built in-kernel with
  `ADDI`+`SW`, so the measured stream is genuinely dominated by memory ops,
  not setup) and `sequential_sum` (N=8, a strictly serial accumulation chain
  with no independent work at any step, unlike `dot_product`'s tree
  reduction) as adversarial "should be worst-case" candidates, plus
  `independent_alu` (N=16, zero loads, zero inter-result dependencies) as a
  "should be best-case" candidate. **All three hypotheses were wrong** — none
  of them beat the original 4 kernels' extremes (`matmul2x2` 3.75× best,
  `dot_product` 3.00× worst still hold across all 7); the actual driver is
  `MUL` density on the baseline's scalar pipeline (~3 extra stall cycles per
  multiply, since QUADRA's 4 ALUs all do `MUL` directly per `SPEC.md` §4),
  not memory fraction or dependency-chain depth. QUADRA's own cycles−bundles
  stayed a constant +2 across every one of the 7 kernels, confirming the
  packer's bundle count already absorbs all scheduling overhead regardless
  of kernel shape. Added `kernels.instr_mix()` to compute/report each
  kernel's LW/SW instruction-mix percentage directly rather than estimating
  it, and documented the exact build/run commands for both sides in the
  report itself (`reports/benchmark_report.html`'s "Exact commands used").
- **[CHANGE]** Added an 8th kernel, `median`, compiled from REAL C
  (`riscv-tests`' `benchmarks/median/median.c`, BSD-3-Clause) rather than
  hand-written — to test whether the hand-unrolled, branch-free kernel
  design (deliberate, to isolate ILP from branch handling — see the report's
  "Why ILP, not branch handling" note) was itself overstating QUADRA's
  advantage. Built a small, deliberately narrow toolchain rather than a full
  RV32 disassembler: `median()` is a self-contained leaf function (no stack
  frame, no globals, no calls), so `riscv64-unknown-elf-gcc -S -O1
  -march=rv32im -mabi=ilp32` output needs no symbol-address relocation
  (`la`/`call`/`tail`) — just a pseudo-op expander
  (`verif/bench/gcc_asm_import.py`: `li`/`mv`/`j`/`ret`/`ble`/`bgt`/`beqz`/
  `bnez`/`neg`/`not`/`seqz`/`snez` → real RV32I) feeding straight into
  `packer.instruction.parse_asm`. GCC's output is pinned verbatim in
  `verif/bench/c_kernels.py` (reproduced by `verif/bench/build_c_kernel.sh`)
  rather than recompiled at test time, so CI doesn't need the RISC-V
  toolchain installed. Wired into both existing runners via
  `c_kernels.C_KERNELS`, no changes needed to either. **Result: this is the
  real worst case, by a wide margin — 1.94× (QUADRA 120 cycles / baseline
  233), well below every hand-written kernel's worst (`dot_product`,
  3.00×).** `median` is also the first kernel with real conditional *and*
  backward branches in the measured code (its loop back-edge) rather than
  fully-unrolled straight-line code; QUADRA's cycles−bundles jumps to +70
  (vs. a constant +2 across all 7 hand-written kernels) from real
  mispredict/squash overhead that the branch-free kernels never pay, and
  losing one mispredicted 4-wide bundle costs proportionally more than
  losing one scalar instruction on the baseline. Updated
  `reports/benchmark_report.html` and `measure_flow.md` to match (best/worst
  banner, chart, results table, new "Why QUADRA isn't a flat 4×" addendum,
  new §5 in `measure_flow.md` documenting the compile pipeline).
- **[CHANGE]** Searched GitHub for a hand-written (non-compiled) RV32I
  assembly benchmark suite to use as a second/parallel source alongside the
  compiled-C path. Found none worth adopting: `riscv-tests`' own
  `rv32ui`/`rv32mi` directories are per-instruction conformance tests, not
  benchmarks; `cgshep/riscv-test-programs` is itself compiler-generated, not
  hand-written; the one genuinely hand-written candidate found
  (`Sourabh362/Sorting-algorithms-in-risc-v`) has 0 stars, no license, and
  no indication it was ever tested against real hardware/RTL. Decided the
  compiled-C path (`median`, above) is the more credible way to get
  realistic non-hand-tuned code into the suite, and did not adopt any
  external hand-written asm suite.
- **[CHANGE]** Added a direct cross-core register-file/memory diff
  (`verif/bench/compare_states.py`), since every check up to this point
  only verified each core's own output against a hand-computed `expected`
  value -- never directly confirmed QUADRA and the baseline end up in the
  SAME state as each other. Every kernel's postamble now dumps all 32
  architectural registers to a fixed memory region (`kernels.
  REG_DUMP_OFFSET`) right after its existing `DONE_OFFSET` store, so the
  dump never inflates the measured cycle counts in the report (verified:
  all 8 kernels' cycle counts are unchanged from before this addition). A
  second flag (`DUMP_DONE_OFFSET`) tells both harnesses when the dump
  itself has landed; `baseline/riscv-simple-sv/testbench/pipeline/
  bench_main.cpp` gained an optional `+dump_done_addr=`/`+dump_done_val=`
  pair for this (defaults to `done_addr`/`done_val`, no behavior change if
  omitted). Also fixed a bug caught while building this: the first version
  of `instr_mix()`'s dump-exclusion logic sliced off "the last 33
  instructions," which silently broke on kernels where the dump sits
  BEFORE the final halt branch (i.e. all of them) -- it was off by one
  instruction and inflated every kernel's reported LW/SW% (e.g. vector_add
  60.3% -> 61.8%). Fixed to filter by target address instead of list
  position. **Result: 8/8 kernels, all 32 registers + every result
  address byte-for-byte identical on both cores**, with exactly one
  expected (non-bug) exception -- `median`'s `ra` differs because it's a
  return address and the two cores lay out code at different
  granularities (confirmed arithmetically: QUADRA's bundle 17 vs. the
  baseline's instruction 21 are both the architecturally correct return
  point on their own side). `median` is the only kernel that calls into
  anything, so the only one where this could arise.

## 2026-12-02

- **[CHANGE]** Added 4 more realistic compiled-C loop kernels
  (`vvadd_loop`, `dot_loop`, `fir_loop`, `matmul_loop`), bringing the
  benchmark suite from 8 to 12 kernels. Unlike `median` (a single
  compiled leaf function at a fixed, tiny N), these use a real *runtime*
  loop trip count (N=32 vector add/dot product, 16 outputs/8 taps FIR,
  6×6 matrix multiply) rather than unrolling the computation away at
  compile time — ported unmodified from the sibling QUADRA Ultra
  (out-of-order) project's own `verif/xbench/c_loop_kernels.py`, built
  there specifically to be more realistic than this project's own
  hand-written/fully-unrolled set, and already targeting the same
  `packer.instruction.parse_asm` + `gcc_asm_import.translate_gcc_asm`
  pipeline and driver convention `median` uses. Added as
  `verif/bench/c_loop_kernels.py` and wired into `run_baseline_kernel.py`,
  `test_quadra_benchmarks.py`, and `compare_states.py` by merging
  `LOOP_KERNELS` into each file's `ALL_KERNELS` dict, same pattern as
  `c_kernels.C_KERNELS` — zero changes needed to `kernels.py` itself or
  to either runner's correctness-checking/cross-core-diff logic.
  `matmul_loop` is also the first kernel in the suite with a real stack
  frame (saves/restores a callee-saved register across its own inner
  loop via `sp`/`s0`). Raised `test_quadra_benchmarks.py`'s `MAX_CYCLES`
  2000 → 6000 to give `matmul_loop`'s longer runtime trip count headroom.
  **Results: all 12 kernels MATCH on both cores** (correctness) **and
  are byte-for-byte state-identical** (register-dump cross-core diff,
  `compare_states.py`) **except each kernel's own `ra`, for the same
  verified-correct layout-dependent-return-address reason `median`
  already established** — 5 kernels now exhibit that expected exception
  (median + the 4 new loop kernels, since all 5 are the only kernels
  that call into a function). Speedups: `vvadd_loop` 2.39×, `matmul_loop`
  2.61×, `fir_loop` 2.71×, `dot_loop` 2.76× — all below every hand-written
  kernel's range (3.00×-3.75×) but above `median`'s 1.94×, consistent
  with each having exactly one backward-taken loop branch (real but
  bounded per-iteration overhead) rather than `median`'s nested
  data-dependent branches. Updated `reports/benchmark_report.html`
  (new "fifth adversary group" note, a second own-scale chart since
  `matmul_loop`'s baseline cycle count (4377) is ~19× the first chart's
  max and would otherwise flatten every other bar, updated results
  table/banners/exact-commands/footer) and `measure_flow.md` (new §7,
  updated §4 results table and §5 exception count).

## 2026-12-02 (continued)

- **[CHANGE]** Added 4 more benchmark kernels: `riscv-tests`' own whole
  benchmark PROGRAMS (`qsort` recursive quicksort, `rsort` iterative
  radix sort, `towers` recursive Towers of Hanoi, `multiply` software
  shift-and-add multiply -- no `MUL` instruction), bringing the suite
  from 12 to 16 kernels. Unlike every earlier kernel (one compiled
  function or one hand-written straight-line body), these are whole
  programs: each benchmark's own `bench.c` (compiled with `main` renamed
  `bench`) is linked together with the suite's own `mem.c`
  (`memcpy`/`memset`), the first kernels in this suite with more than
  one compiled translation unit and real linked global data. Ported
  unmodified from the sibling QUADRA Ultra project's own
  `verif/xbench/rvtests_kernels.py` + `c_import.py` (a small mini-linker
  resolving data placement and `%hi`/`%lo`/`la`/`call`/`tail`
  relocations -- not scheduling, just what a real linker would do) and
  its pinned per-program compiled asm (`c_src/rvtests/<program>/out/`,
  BSD-3-Clause, same suite `median` came from). Inputs match that
  project's own `RVTESTS_PLAN.md` exactly (qsort/rsort: first 512 of the
  suite's 2048-element dataset; towers: 7 discs; multiply: 100-element
  dataset) for direct comparability -- confirmed the baseline and QUADRA
  cycle counts measured here are bit-for-bit identical to that project's
  own already-published numbers for all 4 programs. Added as
  `verif/bench/rvtests_kernels.py` + `verif/bench/c_import.py` +
  `verif/bench/c_src/rvtests/`, wired into all 3 integration points
  (`run_baseline_kernel.py`, `test_quadra_benchmarks.py`,
  `compare_states.py`) the same `RV_KERNELS` dict-merge pattern as every
  earlier addition. Widened `kernels.instr_mix()` from counting only
  `LW`/`SW` to the full RV32I load/store mnemonic sets
  (`packer.isa.LOADS`/`STORES`), since the linked-in `memcpy` is the
  first code in this suite to emit `LBU`/`SB` -- reran the full suite
  after the change and confirmed every earlier kernel's reported LW/SW%
  is unchanged (none of them ever emit a byte/half load or store).
  Bumped `test_quadra_benchmarks.py`'s `MAX_CYCLES` 6000 → 200000 and
  `run_baseline_kernel.py`'s `+max_cycles=`/subprocess timeout
  accordingly, since these programs run tens of thousands of cycles
  (qsort/rsort are the longest-running kernels in the suite by a wide
  margin) -- still only single-digit seconds of real wall-clock time per
  kernel even on QUADRA's slower cocotb-stepped simulation.
  **Results: all 16 kernels MATCH on both cores and are byte-for-byte
  state-identical** (register-dump cross-core diff) **except each
  kernel's own `ra`**, now 9 kernels total (median + 4 loop + all 4
  riscv-tests programs, since all 9 call into a function) for the same
  verified-correct reason established earlier. Speedups: `rsort` 3.19×,
  `multiply` 2.83×, `towers` 2.06×, `qsort` 2.00× -- neither a new best
  nor worst (`matmul2x2` 3.75×/`median` 1.94× still hold), but split
  cleanly by recursion: `qsort`/`towers` (genuinely recursive) land near
  2×; `rsort`/`multiply` (iterative once `bench()` starts) land at
  2.8×-3.2×, within the hand-written kernels' own range -- consistent
  with every recursive call costing QUADRA a lone-dispatched
  `JAL`/`JALR` bundle plus real register-spill overhead, compounding
  with call depth in a way one loop's single backward branch does not.
  Updated `reports/benchmark_report.html` (new "sixth adversary group"
  note, a third own-scale chart since `rsort`'s baseline cycle count
  (154,934) is ~665× the first chart's max, updated results
  table/banners/exact-commands/footer, an addendum to the "Why QUADRA
  isn't a flat 4×" analysis) and `measure_flow.md` (new §8, updated §4
  results table and §5 exception count).

## 2026-12-14

- **[CHANGE]** Prototyped `SPEC.md`'s own flagged Phase-1.5 experiment:
  whether a wider packer lookahead window (8, 16, unbounded-within-
  basic-block) improves bundle utilization/IPC enough to justify the
  extra packer complexity, measured against real RTL rather than a
  software model. First confirmed, empirically, that simply raising
  `LOOKAHEAD_WINDOW` on the existing strict packer (`packer/packer/
  packer.py`) is a complete no-op — identical bundle counts/words across
  window=4/8/16 for all 12 kernels — because the packer's own hard
  "strict oldest-in-program-order, never reach past a blocker" rule
  means a wider window is never actually consulted beyond the 4
  instructions needed to fill a bundle. Built a true out-of-order list
  scheduler instead, `packer/packer/relaxed_packer.py` (window=8,
  intentionally kept separate from `packer.py`, not imported by
  production code): each round scans the whole window and may skip a
  blocked instruction while still filling the bundle with a later,
  independent one, deferring the blocked instruction to a future round
  — bounded to one basic block at a time (branches/jumps are never
  reordered, exactly as in the strict packer). Built a companion A/B
  RTL benchmark (`verif/cocotb/test_relaxed_packer_bench.py`) running
  all 12 kernels through both packers on real RTL (cocotb/Verilator),
  checking both cycle count and correctness against each kernel's own
  expected values, not just a static bundle-count proxy.
- **[ISSUE] (resolved, prototype-only — does not affect production)**
  The relaxed scheduler's first full run found a genuine race:
  `matmul2x2`'s benchmark-harness completion-flag store (`SW DONE_REG,
  DONE_OFFSET(BASE_REG)`) has no register/address conflict with the
  result stores it's meant to be reported after, so a purely hazard-
  driven out-of-order scheduler is free to legally retire it a bundle
  early — racing the test harness's "poll DONE then immediately read
  results" convention (wrong result observed at matmul2x2's `0x8c`
  offset: got 0, expected 50). Confirmed via an independent static
  hazard check (no rule violations) plus direct bundle-position
  inspection. A first fix attempt (fencing the harness's postamble by
  splitting program text at the first DONE-flag write) fixed the 7
  straight-line kernels but broke `median` and all 4 loop kernels with
  `PackerError: undefined label referenced` — their instruction stream
  places the postamble textually *between* the call site and the
  callee's compiled body (`driver_asm + JAL + postamble + compiled_fn`),
  so a positional text split separates a `JAL` from its own target
  label. **Adopted fix instead:** a general rule in
  `relaxed_packer.py` — a store never jumps ahead of any *other* store
  still pending this round, even a provably address-disjoint one (total
  store ordering; loads and ALU ops are unaffected and still reorder
  freely). Simpler, more general, and correctly handles the call-based
  kernels with no special-casing.
- **[ISSUE] (open, prototype-only — does not affect production)** Two
  of the four real-loop kernels fail outright under the relaxed
  scheduler even after the store-ordering fix: `dot_loop` computes a
  wrong final result (got 276, expected 1325), and `matmul_loop` (the
  only nested-loop kernel in the suite) hangs, never reaching its DONE
  flag within 200,000 cycles. Working, unconfirmed hypothesis: a loop-
  carried dependency across the loop's own backward branch (a register
  written near the bottom of the loop body, consumed again at the top
  on the *next* dynamic iteration) that neither `relaxed_packer.py` nor
  `hazards.py`'s latency/conflict checks model — both only reason about
  a single static pass through the instruction text. The strict
  packer's lower, fixed packing density has always left enough
  incidental slack to keep that gap safe without anyone noticing it was
  never actually checked; the relaxed scheduler's tighter packing (the
  very thing that makes it faster) can shrink a loop body enough to
  violate it. Left open — out of scope for the prototype's purpose
  (measuring whether the production packer should change, which it is
  not) rather than pursued to a fix.
- **[CHANGE]** Full A/B results, strict (window=4) vs. relaxed
  (window=8), real RTL cycle counts: `matmul2x2` 20→16 (-20%), `fir4`
  22→17 (-23%), `dot_product` 16→15 (-6%), `sequential_sum` 19→18 (-5%),
  `vector_add`/`memcpy`/`independent_alu`/`median` unchanged,
  `vvadd_loop` 241→240 and `fir_loop` 900→899 (~0%, negligible),
  `dot_loop`/`matmul_loop` fail as above. Straight-line kernels benefit
  most, since the strict scheduler's "stop at the first blocker" rule
  throws away real, available ILP a few instructions further down;
  existing loop bodies are mostly too tightly chained for an 8-deep
  lookahead to find much to reorder even when correct. **Decision:
  production packer and RTL are unchanged — stays window=4, strict
  oldest-first scheduling.** The relaxed scheduler and its benchmark
  are kept as a documented, standalone experiment
  (`packer/packer/relaxed_packer.py`,
  `verif/cocotb/test_relaxed_packer_bench.py`), not integrated into the
  production packer or the main benchmark suite. `SPEC.md`'s "Resolved"
  section and `DESIGN_STATIC.md`'s open-questions note were updated to
  record this outcome.
- **[CHANGE]** Acted on 4 of the lower-risk items from an external
  code-review suggestion list (relayed by the user's collaborator; the
  higher-effort item from that same list, cycle-by-cycle branch-flush
  tests, was deliberately left as a separate, not-yet-started task):
  - **Packer immediate/register validation** (`packer/packer/isa.py`
    `encode()`): previously only `BRANCH`/`JAL` immediates were
    range-checked before encoding; every other field (I-type ALU/LOAD/
    STORE/`JALR` 12-bit signed immediates, `SLLI`/`SRLI`/`SRAI`'s 5-bit
    shift amount, `LUI`/`AUIPC`'s 20-bit field, and every `rd`/`rs1`/
    `rs2` register number) was silently truncated/wrapped by `_u()`
    instead of raising. Added explicit range checks for all of them.
    First attempt used `fits_signed(imm, 20)` for `LUI`/`AUIPC`, which
    is wrong — that field is unsigned (it fills bits [31:12] directly,
    no sign-extension at this level) — caught immediately by running
    the full 16-kernel RTL benchmark suite afterward (`LUI immediate
    524288 out of 20-bit range`, a real, legitimately-large `BASE_HI20`
    value); fixed with a new `fits_unsigned()` helper. Re-ran `pytest`
    (58 passed) and the full benchmark suite (16/16 passed, cycle
    counts unchanged) after the fix.
  - **`JALR` alignment contract** (`SPEC.md` Section 1 + Section 7
    invariant 4): documented explicitly that bundle-target alignment is
    packer-*provable* for `JAL`/`Bxx` (symbolic labels, resolved at pack
    time) but is a *runtime* contract on whoever produced the `rs1`
    value for `JALR` — the packer cannot see or verify a register value
    statically. Pure documentation, no code change.
  - **BUG-005** (new entry in `BUGS.md`): `SPEC.md`'s Section 4 table
    described `ALU1`, for a conditional branch, as computing a subtract
    that `branch_status` is "decoded from" -- but the as-built
    `quadra_ex.sv` resolves `branch_taken` via separate, dedicated
    `eq`/`lt_s`/`lt_u` comparators instead, never consuming `ALU1`'s
    result. Functionally harmless (already-correct, already-tested
    behavior) but genuinely dead logic and a real spec/RTL mismatch.
    Fixed by setting `ALU1` idle for this case (matching how
    `ALU0`/`ALU2`/`ALU3` are already idle elsewhere in a lone-branch
    bundle) and updating `SPEC.md`'s table to describe the actual
    mechanism. Verified no behavior change: re-ran `test_ex.py` (5/5),
    `test_branch_flush.py` (6/6), `test_edge_cases.py` (5/5), and the
    full benchmark suite (16/16) against the fixed RTL.
  - **Bundle-constant unification**: the bundle width (16 bytes = 4
    slots &times; 4 bytes) was hardcoded independently in 4 places in
    the RTL (`32'd16` literals in `quadra_if.sv` and 3&times; in
    `quadra_ex.sv`) and 3 places in the packer (`bundle.py`'s
    `base_address`, `instruction.py`'s `final_address`, and a second,
    independent `SLOTS_PER_BUNDLE = 4` in `packer.py`). Added a single
    source of truth on each side -- `BUNDLE_BYTES` in `quadra_pkg.sv`
    (RTL), `SLOTS_PER_BUNDLE`/`BUNDLE_BYTES` in `isa.py` (Python,
    re-exported from `packer.py` so `relaxed_packer.py`'s existing
    import keeps working unchanged) -- and pointed every other site at
    it instead of repeating the literal.

## 2026-12-18

- **[CHANGE]** Moved intra-bundle memory-ordering resolution partly into
  hardware, closing a real packer limitation: with the old all-or-nothing
  `may_alias` contract, 4 independent stores through 4 different base
  registers (the common "4 unrelated pointers" case) could never co-bundle
  at all, since the packer has no points-to analysis to prove the
  addresses disjoint. Motivated by a direct discussion of whether
  `quadra_mem.sv` could resolve this itself instead of asking the packer
  to prove more than it ever could.
  - **`rtl/quadra_mem.sv`**: added `resolve_byte()`, a byte-range-aware
    store-to-load forwarding network -- for each load, scans only
    *older*-slot (lower slot index, i.e. earlier in program order)
    same-bundle stores, and forwards the nearest (highest-index) one whose
    byte range overlaps, merging at the byte level so partial sub-word
    overlap (e.g. an `SW` then an overlapping `SB`) resolves correctly,
    not just exact-address matches. `load_word_fwd()` replaces the old
    `load_word()`, calling `resolve_byte()` for each of up to 4 bytes.
    Multi-store WAW to overlapping bytes was *already* resolved correctly
    by construction (the store-commit loop's per-byte non-blocking
    assignments mean the highest-slot-index store always wins) -- that was
    an accidental "don't care" before; it's now a documented, tested
    guarantee.
  - **Verified, then corrected, a wrong assumption (WAR):** initially
    assumed a load at a *lower* slot than a same-address store would
    "just work" (no new hardware needed) because the store's write is
    synchronous and the load's read is combinational. A directed cocotb
    test (`test_load_then_store_...`) proved this wrong: `mem[]` is a
    plain array with a synchronous write and combinational read of the
    *same* storage -- a write-first/write-through memory. By the time any
    reader's result is latched at the end of the cycle, every same-cycle
    store has already taken effect for every reader, regardless of slot
    order. Making the load-before-store case correct (old data visible to
    an *earlier*-slot load) would need real old-data-capture/staging
    hardware, not just comparators -- out of scope for the benefit it
    buys, given the packer can trivially still prevent exactly this one
    ordering with a purely syntactic, position-aware check.
  - **Adopted contract** (discussed and confirmed before implementing):
    hardware fully resolves store-then-store and store-then-load,
    regardless of address, byte-range-overlap-aware; the packer keeps
    exactly one narrow, directional rule -- a store candidate may not join
    a bundle that already has an earlier-slot load to a possibly-
    overlapping address. Every other same-bundle memory pairing no longer
    needs any address reasoning at all.
  - **`packer/packer/hazards.py`**: `has_bundle_conflict` now only invokes
    `may_alias` for `(candidate.is_store, other.is_load)` pairs where
    `other` is already placed (hence at a lower slot index); `may_alias`
    itself is untouched (same conservative same-base-register-disjoint-
    range-or-not math as before -- what changed is when it's consulted,
    not how it computes). Updated `packer.py`'s and `hazards.py`'s module
    docstrings to match.
  - **Docs**: `SPEC.md` Section 5's memory-collision paragraph, Section 7
    invariant 6, and the "Resolved" entry for the original Open Question 2
    all rewritten to describe the new hardware/packer split.
    `rtl/quadra_mem.sv` and `verif/adapter/quadra_mem_adapter.sv` header
    comments rewritten to state the real (write-first) WAR behavior
    accurately instead of the earlier wrong assumption. `README.md`'s
    "no dynamic hazard detection" claim softened to describe the new
    forwarding network.
  - **Tests added**: `verif/cocotb/test_mem_adapter.py` gained 5 new
    directed tests against the real `quadra_mem.sv` (via
    `quadra_mem_adapter.sv`) -- store-then-load forwarding, the "nearest
    preceding store wins, not just any earlier one" sharp case
    (`S@0,L@1,S@2,L@3`, same address), two-stores-same-address WAW
    priority, partial-byte-overlap merge forwarding, and a regression-
    pinning test documenting the real (write-through, not stale) load-
    before-store behavior. `packer/tests/test_hazards.py` gained a new
    `TestBundleConflictMemoryOrdering` class (9 cases) directly exercising
    `has_bundle_conflict`'s new directional rule. `packer/tests/
    test_properties.py`'s old symmetric `test_no_within_bundle_memory_alias`
    hypothesis property was replaced with a directional version plus a
    new property test asserting `has_bundle_conflict` only ever returns
    True for memory reasons in the one (store, earlier load) case.
    `packer/tests/test_packer_edge_cases.py`'s
    `test_aliasing_stores_kept_out_of_same_bundle` (asserting the OLD
    behavior) was flipped into `test_aliasing_stores_now_co_bundle`
    (asserting they now DO co-bundle -- the actual motivating capability),
    plus a new `test_load_before_aliasing_store_kept_out_of_same_bundle`
    confirming the one remaining restriction still holds end-to-end
    through the real `pack()` function.
  - **Verification**: packer `pytest` 69/69 (was 58/58 before this
    session's additions). `test_mem_adapter.py` (real `quadra_mem.sv`)
    9/9. Full 16-kernel RTL benchmark suite (`test_quadra_benchmarks` via
    `quadra_top_adapter`) re-run end-to-end: 16/16 pass, every cycle count
    identical to the prior known-good values (e.g. `rv_multiply
    cycles=19923`, unchanged) -- confirming none of today's real kernels
    actually produce a bundle that needs the new forwarding (their
    pointers already happen to be same-base-register-provable or never
    co-scheduled), so this is a real capability unlock for future/other
    code, not an observed behavior change in the current suite.
  - **[KNOWN GAP, not fixed this session]**: `quadra_top_adapter.sv` (used
    by the full benchmark suite) does not instantiate the real
    `quadra_mem.sv` at all -- it reimplements `load_word` against
    externally-driven `dmem_rdata_*` ports, fed by `harness.py`'s Python
    BFM (`_dmem_port_driver`/`_write_capture`). Inspection shows that BFM
    models memory as read-before-write (each port's same-cycle read
    samples `self.dmem` before `_write_capture`'s same-edge updates land,
    since cocotb schedules the dmem-port-driver coroutines before the
    write-capture coroutine), word-granularity only (no sub-word SB/SH
    byte masking) -- the *opposite* timing of `quadra_mem.sv`'s real
    write-through behavior, and no forwarding logic of any kind. This
    didn't matter before (the packer never produced an aliasing bundle to
    exercise it) and doesn't matter for any of today's 16 kernels (just
    confirmed above), but it means the benchmark/adapter path cannot
    currently give a trustworthy result for any future kernel whose
    packing *does* rely on the new forwarding -- only
    `quadra_mem_adapter.sv` (unit-level, real `quadra_mem.sv`) can. Closing
    this would mean either wiring the real `quadra_mem.sv` into
    `quadra_top_adapter.sv` (mirroring how `quadra_mem_adapter.sv` already
    does it) or reworking `harness.py`'s dmem driver timing/granularity --
    flagged here rather than silently left for a future session to
    rediscover.

## 2026-12-19

- **[EXPERIMENT -> REVERTED]** Scoped and implemented a 2-bit per-PC
  saturating-counter predictor for forward conditional branches
  (`rtl/quadra_predictor.sv`, wired into `quadra_id.sv`/`quadra_ex.sv`/
  `quadra_top.sv`), motivated by an ISA-level measurement
  (`reports/forward_branch_predictor_study.html`) showing `rv_towers`/
  `median` had large static-vs-dynamic accuracy gaps. Lint-clean, all
  existing regressions passed, ran against the full 16-kernel suite --
  measured a **net regression: +98 cycles** (`rv_qsort` alone +114,
  dwarfing real wins on `rv_towers`/`median`/`rv_rsort`, 16 cycles
  combined). Root cause, confirmed by a cycle-level cost model that
  reproduced the real RTL deltas exactly: this architecture's forward-
  branch misprediction cost is **asymmetric** -- "never predict" is
  already free (0 cost) whenever the branch is actually not taken (the
  common case), so a wrong "taken" guess costs the full 2-bundle squash
  where doing nothing would have cost 0, while a right one only saves 1
  bundle. Net benefit requires >=67% precision, not the >50% accuracy a
  saturating counter was measured against. Swept bit-width (2-6) x
  threshold -- no cheap rescue; only a 6-bit counter at a hand-tuned,
  near-maximal threshold found a small (-2 to -4 cycle) win, overfit to
  this suite. Also checked a pure static heuristic (predict taken iff
  forward displacement <= some threshold) against the same asymmetric
  cost model -- every non-trivial threshold was worse than never
  predicting at all. **Decision: reverted.** All RTL/adapter/Makefile
  changes backed out to exactly the pre-predictor baseline (verified
  identical cycle counts, e.g. `rv_qsort` back to 39,318);
  `quadra_predictor.sv` deleted rather than kept unused, since it was
  wired directly into the live pipeline, not an opt-in prototype like
  `relaxed_packer.py`. `reports/forward_branch_predictor_study.html`
  updated with a full post-implementation addendum rather than left
  stale with the now-falsified "use 2-bit" recommendation.

- **[CHANGE]** Added a return-address-stack (RAS) redirect for `ret`-
  shaped `JALR` (`rd=x0, rs1=ra, imm=0`) -- see SPEC.md Section 8 for
  the full resolved mechanism. Motivated directly by the forward-branch
  predictor's own failure mode above: that experiment needed >=67%
  precision to pay off and couldn't find a signal anywhere near that on
  real forward branches; a return address is a signal that clears it
  easily, since it almost always goes back to exactly its matching call
  site.
  - Measured first (ISA-level simulator, all 16 kernels, before writing
    any RTL): simulated a RAS (push on `jal ra,..`, pop-and-compare on
    `jalr x0,0(ra)`) against the real dynamic instruction trace -- **100%
    precision, 0 mispredicts, 0 underflows, 588 of 588 dynamic returns**.
    Also measured max real call-stack depth needed for full coverage:
    11 (`rv_towers`' 7-disc recursion), everything else <=3 -- sized the
    RAS to 16 entries, comfortable margin.
  - **`rtl/quadra_ras.sv`** (new): 16-entry LIFO, combinational peek
    (`peek_valid`/`peek_target`), synchronous push/pop with graceful
    overflow handling (an `overflow` counter tracks frames pushed beyond
    the physical array; peek is simply invalid while it's nonzero --
    deeper recursion loses the speedup until it unwinds back into
    range, never predicts incorrectly).
  - **Squash-safety, worked out before writing any RTL, not discovered
    by a failing test:** confirmed (by tracing `quadra_top.sv`'s actual
    `ifid_squash`/`ex_squash_idex` signals cycle-by-cycle) that a bundle
    fully, validly decoded in ID is *not* guaranteed to be on the
    correct path -- `ex_squash_idex` can still discard it one stage
    later if the bundle behind it in EX turns out to be an unpredicted-
    taken forward branch. This meant the RAS push/pop (persistent state
    mutations) had to commit in EX (`idex_slot_q`/`idex_bctrl_q`, which
    has already survived every squash gate), not in ID alongside the
    peek -- the peek itself carries none of that risk since it's a pure
    read.
  - **`rtl/quadra_pkg.sv`**: extended `bundle_ctrl_t` with `is_call`,
    `ras_redirected`, `ras_predicted_target` (threaded ID -> EX for the
    new target-mismatch compare below).
  - **`rtl/quadra_id.sv`**: `is_ret_shape`/`is_call` are decode-only
    pattern matches (register *numbers*, never values) -- the same
    reason this is safe where general `JALR` early-redirect was
    rejected (SPEC.md's existing "deliberately, not deferred" note).
    RAS peek feeds the existing `id_predict_valid`/`id_predicted_target`
    mux alongside backward-branch/`JAL` prediction.
  - **`rtl/quadra_ex.sv`**: added `ras_target_mismatch` -- a genuinely
    new case the existing `predicted_mispredict`/`baseline_redirect`
    pair can't express, since both only ever compare direction (taken
    vs. not), trivially always 1 for `JALR`. Needs an explicit address
    compare (RAS's peeked target vs. `alu_result[3]`, the same real
    forwarded target `JALR`'s baseline already computes) to catch a
    stale/wrong RAS entry (e.g. a program that mutates `ra` between
    call and return). Only squashes `ifid` (1 bundle), matching
    `predicted_mispredict`'s existing cost. Push/pop commit here too,
    gated on `idex_bctrl_q` (squash-safe). **Caught and fixed a bug
    before it ever reached simulation:** the first draft pushed
    `PC+4`, not the real architectural return address (`PC+BUNDLE_BYTES`
    -- BUG-001's existing correction, since a call is always a lone-
    branch bundle) -- would have made every single prediction wrong by
    a constant 12-byte offset. Caught by re-deriving the push value
    from `quadra_ex.sv`'s own existing ALU1 return-address computation
    before running anything, not from a failing test.
  - **`rtl/quadra_top.sv` / `verif/adapter/quadra_top_adapter.sv`**:
    instantiate `quadra_ras.sv`, wire peek into `quadra_id`, push/pop
    into `quadra_ex`.
  - **New tests** (`verif/cocotb/test_branch_flush.py`):
    `test_ras_call_return_1_bundle_squash` (correct prediction: verifies
    via if_addr trace that the old 2-bundle baseline's second fetch
    never happens, same technique as the existing `test_jal_1_bundle_squash`)
    and `test_ras_mispredict_recovery` (a deliberately pathological
    program that corrupts `ra` between call and return, confirming the
    wrongly-predicted address is fetched-but-never-executed and the
    real corrected target is what actually runs). All 8 branch-flush
    tests and the full existing regression suite (16 tests) pass
    unchanged.
  - **Measured real RTL impact, full 16-kernel suite:** `rv_towers`
    9,541 -> 9,066 cycles (-475, -5.0%); `rv_multiply` 19,923 -> 19,821
    (-102); `rv_qsort`/`rv_rsort` -3 each; 5 kernels with exactly one
    call each -1 each; 7 kernels with no calls unchanged. **Total: -588
    cycles, 0 regressions** -- an exact match to the measured dynamic
    RAS-hit count, confirming every predicted return saved exactly 1
    bundle and none were wrong.

- **[CHANGE]** Refreshed `reports/benchmark_report.html` with a full fresh
  re-measurement, both cores, all 16 kernels -- not a patch of only the
  numbers today's RAS changed. Its old table predated three RTL changes
  (memory-ordering relaxation, BUG-005, the RAS) and a harness change (a
  register-dump postamble added to `kernels.py`/`c_kernels.py`'s kernels
  after the report's original run, inflating their `instructions`/`bundles`
  counts without touching `cycles` -- confirmed by diffing a fresh run
  against the old table on `vector_add`, an RAS-unaffected kernel with 0
  calls: cycles matched exactly, instructions/bundles did not).
  Re-ran the baseline core too (rebuilt Verilator testbench, all 16
  kernels): **byte-for-byte identical to the original run on every
  kernel** -- it was never touched, confirming only QUADRA's own numbers
  needed refreshing. 9 kernels changed cycles (the same 9 the RAS predicts
  returns for); `rv_qsort`/`rv_towers` also dropped in bundle count
  (memory-ordering relaxation packing their recursive traffic denser --
  `rv_rsort`/`rv_multiply` didn't benefit from this, bundle count
  unchanged for those two). Best speedup unchanged (`matmul2x2`, 3.75x);
  worst moved 1.94x -> 1.96x (`median`, still worst, still by a wide
  margin). Re-ran the DUT-vs-DUT register/memory diff too: all 16 kernels
  still show identical final architectural state on both cores, with the
  same 9 expected `ra`-only divergences as before -- confirms the RAS
  changes execution speed, not architectural correctness.

- **[FIX]** BUG-006 (BUGS.md): fixed a full-pipeline test-harness bug, not
  an RTL bug. Found while importing two new real-compiled-C benchmark
  kernels (`crc32`, `md5sum`; `verif/bench/extra_kernels.py`). `crc32`
  failed on the full-pipeline path; direct `dmem_addr_i`/`dmem_rdata_i`
  instrumentation showed `verif/cocotb/harness.py`'s data-memory BFM was
  rounding every load/store address down to its word boundary before
  responding, while `verif/adapter/quadra_top_adapter.sv`'s `load_word()`
  (a documented non-RTL reimplementation of `quadra_mem.sv`'s own
  byte-addressable semantics) assumes the response is already positioned
  at the exact requested byte -- true only when that address happened to
  already be word-aligned. Every pre-existing kernel only ever loads/
  stores at word-aligned or lane-0 offsets, which is why this was never
  caught; `crc32_compute()`'s `lbu` at `buf+1`, `buf+2`, ... (and
  `bench()`'s own tight `buf[i] = (unsigned char)i` `SB` seeding loop,
  on the store side) hit it immediately. `rtl/quadra_mem.sv` itself was
  never in question -- it's covered independently by
  `verif/adapter/quadra_mem_adapter.sv` + `test_mem_adapter.py`, and is
  genuinely byte-addressable already.
  Fix: `harness.py`'s dmem model is now keyed by exact byte address (not
  word-aligned), with a load's response built as
  `{dmem[a+3],dmem[a+2],dmem[a+1],dmem[a]}` for the literal requested `a`
  -- matching `quadra_mem.sv`'s own `raw` construction exactly, no
  rounding. Stores needed a width signal the external interface didn't
  carry: added `dmem_swidth_0..3` to `quadra_top_adapter.sv` (reusing
  `quadra_mem.sv`'s own `mem_size_bytes()` mapping), so a store now
  touches exactly its own 1/2/4 bytes at its own exact address instead of
  blindly overwriting a whole word-aligned chunk. `verif/DUT_INTERFACE.md`
  updated with the new signal.
  Verified: a standalone repro (`crc32_compute()` called directly at
  `n = 1, 2, 4, 8, 16, 32, 64, 128, 256, 257, 512, 1024` bytes) now
  matches `zlib.crc32` at every size. Re-ran the existing 16-kernel suite
  after the fix: all 16 still pass, byte-for-byte identical results --
  confirms no regression from either the read or write change. `crc32`
  now passes end to end through `bench()`. `md5sum` still fails, but with
  the exact same wrong-but-internally-consistent value the ISA simulator
  and baseline core already agreed on before this fix -- a separate bug
  in this session's own `verif/bench/extra_kernels.py`, unrelated to
  BUG-006 (see below).

- **[FIX]** BUG-007 (BUGS.md): found and fixed the `md5sum` bug left open
  above. Natively compiling `md5_core.c`/`md5_driver.c` and calling `md5()`
  directly (bypassing `bench()`) through the ISA simulator at message
  lengths spanning the single-/multi-chunk boundary (0, 3, 43, 55, 56, 57,
  64, 100, 128, 200 bytes) all matched `hashlib.md5` exactly, and reading
  `bench()`'s own generated assembly found nothing wrong with its stack
  frame or buffer-fill loop -- ruling out the C algorithm, the compiled
  assembly, and the Python reference computation one at a time. Running
  `extra_kernels.md5sum()` itself, unmodified, through the same ISA
  simulator still reproduced the failure; diffing it against a hand-built
  driver calling the identical linked object files found the one
  difference: `md5sum()`'s own `return` statement discarded the `seed`
  dict `c_import.link()` had just returned (`return ..., {}` instead of
  `return ..., seed`). That `seed` dict carries a program's `.rodata`
  initial memory contents -- confirmed directly to hold 433 entries, the
  first being `md5_core.c`'s own `r[]` per-round shift-amount table
  (`7, 12, 17, 22, 7, ...`). Without it seeded, `md5()`'s per-round `k[]`/
  `r[]` constants all read as zero, giving a wrong-but-fully-deterministic
  hash -- exactly why QUADRA, the ISA simulator, and the baseline core had
  all agreed on the same wrong value: they were all running the same
  zero-constant computation, not hitting three independent bugs.
  `crc32()`'s own `return ..., {}` looks identical but was never a bug,
  because `crc32_bench.c`'s CRC loop has no precomputed table and depends
  on no seed data at all; `md5sum()` copied that pattern without checking
  whether its own program shared that property.
  Fix: one line, `extra_kernels.py`'s `md5sum()` now returns `seed` instead
  of `{}`. Verified at the ISA-simulator level (now matches `hashlib.md5`
  exactly) and via the full 18-kernel RTL regression: all 18 now pass,
  including `crc32` (BUG-006) and `md5sum` (this bug) together, no
  regressions on the 16 pre-existing kernels.

- **[CHANGE]** Removed `packer/packer/relaxed_packer.py` (the prototype
  out-of-order, window=8 list-scheduling packer) and its A/B benchmark
  test, `verif/cocotb/test_relaxed_packer_bench.py`, from the repo. Both
  were a standalone, never-production-integrated experiment (see the
  entries above from when it was built and measured) -- `packer.py` and
  `hazards.py` only ever *mentioned* it in comments, never imported from
  it, so removing it changes no behavior; those two dangling comment
  references were updated to drop the mention. The experiment's full
  write-up, methodology and results stay exactly where they already were
  (above, and `reports/forward_branch_predictor_study.html`) -- this
  removal doesn't touch either. Both files are archived outside the repo,
  at `PROJECT_B_ARCHIVE/relaxed_packer_experiment/` (sibling to this
  project's own folder), for anyone who wants to pick the experiment back
  up later.

- **[BUG FOUND EXTERNALLY -> FIXED]** An independent external design
  review of `rtl/*.sv` and `packer/` (a from-the-RTL, spec-blind review,
  not produced by this project's own agents, delivered as a slide deck)
  flagged a critical finding: `quadra_if.sv`'s next-PC mux gave the
  ID-stage predictor priority over EX's branch-flush correction, on the
  stated (pre-fix) rationale that ID is "the freshest redirect." Cross-
  checked every specific, falsifiable claim in that deck against this
  session's actual RTL/packer source before acting on any of it -- several
  held up exactly (this finding; `quadra_id.sv`'s R-type decode silently
  mapping unimplemented M-extension opcodes like `MULH`/`DIV`/`REM` onto
  `SLL`/`SLT`/etc. instead of faulting; `packer.py`'s already-documented
  AUIPC hi20-only relocation limitation), its own "bugs found during the
  build" narrative matched this project's real BUG-001 through BUG-005
  almost exactly (independently arriving at the same history), but one
  specific claim (a packer immediate silently truncating out-of-range
  values with no error) did **not** reproduce -- `isa.py`'s `encode()`
  already raises `ValueError` for exactly that case, confirmed already
  present in committed `HEAD`, not something added this session. The
  deck's own "next steps" (RAS, a benchmark suite vs. baseline, synthesis
  if wanted) were also clearly already done by the time it was reviewed --
  it reflects an earlier project snapshot, not current `HEAD`. Reproduced
  the critical finding directly against this repo's real RTL (not taken
  on the deck's word) by tracing `quadra_id.sv`'s `id_predict_valid`
  (`is_backward_branch || is_jal_redirect || ras_redirected`, purely
  combinational off whatever bundle is in ID this cycle, with no check
  that EX is squashing it as wrong-path this same cycle) against
  `quadra_if.sv`'s mux priority -- confirmed the race is real: an
  unpredicted forward conditional branch resolving taken in EX, with a
  `JAL`/backward-branch sitting in ID on the dead fall-through side that
  same cycle, lost the mux to that dead bundle's own prediction, steering
  fetch to its target with no recovery.
  - **Fix:** swapped `rtl/quadra_if.sv`'s next-PC mux priority -- EX now
    checked first, ID second -- and updated `SPEC.md` Section 2 to match
    and explain why (BUG-008, added to `BUGS.md`).
  - **New regression** (`verif/cocotb/test_branch_flush.py`):
    `test_forward_branch_taken_not_steered_by_wrong_path_jal`, reproducing
    the exact scenario from the external review (`addi x1,x0,1; bne
    x1,x0,SKIP` forward-taken; `jal x0,FAR` as the wrong-path fall-through
    bundle). Confirmed this test is a real regression test, not a false
    sense of security, the hard way: it initially reported "passed" after
    reverting the priority back to the buggy order, which turned out to
    be a **stale cached Verilator build silently not recompiling** (the
    object file's mtime was older than the edited source, but `make`
    still reused it) -- a clean rebuild (`rm -rf sim_build`) with the
    buggy priority correctly **failed** (the wrong-path `JAL`'s target was
    fetched), and the same clean rebuild with the fix correctly passed.
    Lesson: a WSL/Verilator regression check after any RTL edit in this
    environment must force a clean rebuild, not trust `make`'s own
    dependency tracking.
  - **Full regression re-run clean** (`test_if/id/ex/wb/branch_flush/
    edge_cases/random`): all pass, no regressions.
  - **Full 18-kernel benchmark suite re-run** after the fix: every cycle
    count bit-for-bit identical to `reports/benchmark_report.html`'s
    existing numbers -- behavior-neutral for every real kernel, since none
    of them happens to trigger this specific race.

- **[VERIFICATION GAP CLOSED]** `rtl/quadra_mem.sv`'s own Verilog (in
  particular its byte-range store-to-load/store-to-store forwarding
  network, 2026-12-18) was previously exercised only by the isolated
  unit-level pair `verif/adapter/quadra_mem_adapter.sv` +
  `verif/cocotb/test_mem_adapter.py` (no IF/ID/EX/WB, raw per-slot
  stimulus) -- every full-pipeline test and the 18-kernel benchmark suite
  instead ran against `verif/adapter/quadra_top_adapter.sv`'s own
  from-scratch reimplementation of `load_word()`'s semantics against
  external `dmem_*` ports, because `quadra_mem.sv`'s internal 64KB array
  has no port-level interface to tap. Raised independently (question:
  "what is this Memory stage testing?") and closed the same session.
  - **Fix:** `quadra_mem.sv`'s own `slot_e[]`/`slot_w[]` ports are already
    a complete pipeline-shaped interface (address, store data, width,
    valid -- everything `exmem_q` already carries), so there was nothing
    actually stopping a direct instantiation except test-side seeding/
    checking. `quadra_top_adapter.sv` now instantiates the real module
    directly (`u_mem`); the from-scratch reimplementation and the now-
    unused external `dmem_addr/wdata/we/re/swidth/rdata_*` ports are
    removed. `verif/cocotb/harness.py`'s `set_dmem_word`/`get_dmem_word`
    now poke/peek `u_mem.mem[]` through a hierarchical reference (the
    same XMR technique already used for `u_ex`'s debug taps) instead of
    driving those ports; it picks this path automatically
    (`hasattr(dut, "u_mem")`) so `verif/stub/quadra_stub.sv` (which still
    has the external-port model) is unaffected.
  - **Three real bugs found and fixed in the testbench itself while
    wiring this up** (none in `quadra_mem.sv`'s own Verilog, confirmed by
    the unit-level pair's tests staying green throughout, unmodified):
    1. `rtl/quadra_mem.sv`'s internal `mem[]` array has no reset (real
       memory doesn't reset to zero either) and persists across
       `@cocotb.test()` functions sharing one simulation binary. The old
       Python-dict BFM implicitly gave every test fresh, zeroed memory (a
       new `Harness()` = a new empty dict); without an equivalent for the
       real array, a kernel's test could see a *previous* kernel's
       leftover writes at the same addresses. Fixed by zeroing the whole
       array in `Harness.reset()` when `_real_mem`.
    2. Queuing that many (65536) deferred `.value=` array-element writes
       in the exact same scheduling callback as another pending signal
       write (`rst_n.value = 0`) was empirically confirmed to silently
       drop **all** of them on this cocotb/Verilator combination, with no
       error -- confirmed by timing the loop (near-instant, meaning it
       never actually ran) vs. the same loop run with nothing else
       pending beforehand (genuinely ~1.1s, and correct). Tried
       separating them with a plain `await NextTimeStep()` next -- that
       let a real clock edge slip in and broke almost every other test's
       exact-cycle-count assertions, so it was reverted. Fixed properly
       by switching every testbench-side poke of `u_mem.mem[]`
       (`_mem_array_clear`, `_mem_array_write_word_aligned`) from
       `.value =` to `.setimmediatevalue()`, which applies synchronously
       with no deferred-write phase to race or need flushing at all.
    3. A tight `await h.step(1)` (bare `RisingEdge`, no settle) immediately
       followed by reading `get_dmem_word()` raced the real module's own
       synchronous store write (NBA) for the exact cycle a kernel's DONE
       flag first lands -- the same class of bug `_imem_driver`'s own
       comment already documents for `if_addr` (a bare `RisingEdge` can
       resume before a clocked process's NBA update has propagated).
       Showed up as a uniform **+1 cycle** on all 18 benchmark kernels
       (every kernel ends with the identical DONE-flag poll, so the same
       one-cycle observation lag hit every one of them identically).
       Fixed by adding `Harness.settle()` (`await ReadOnly()`) and calling
       it right after each `step()` in `test_quadra_benchmarks.py`'s two
       polling loops, rather than changing `step()` itself (which every
       other already-passing test relies on staying a bare `RisingEdge`).
  - **Full regression re-run clean** (`test_if/id/ex/wb/branch_flush/
    edge_cases/random/trace_capture/packer_integration`) plus the
    unit-level `quadra_mem_adapter` pair: all pass, no regressions.
  - **Full 18-kernel benchmark suite re-run**: every cycle count
    bit-for-bit identical to `reports/benchmark_report.html`'s existing
    numbers -- behavior-neutral, now with the real forwarding network
    actually exercised end-to-end by every one of them instead of a
    reimplementation of it.

- **[CHANGE]** Relaxed SPEC.md Section 7 invariant 1 (within-bundle
  register independence): only RAW is still packer-excluded; same-bundle
  WAR and WAW are hardware-resolved, not packer-forbidden. Motivated by a
  user question challenging the original flat "no RAW/WAR/WAW" rule --
  on inspection, that rule was never actually hardware-necessary for
  WAR/WAW, just the literal, unexamined spec-text reading (the old
  `hazards.py` module docstring already said as much, citing the timing
  argument but choosing the conservative rule anyway "to avoid inventing
  hardware behavior the spec does not commit to").
  - **Why WAR is safe:** all 4 slots share one ID-stage register read,
    three pipeline stages before that same bundle's own writes land in
    WB. A bundle's own writes don't exist yet, at any point, while it is
    still being read -- there is no same-cycle race to resolve, unlike
    the analogous (and genuinely unresolvable) memory WAR case from the
    2026-12-18 memory-ordering relaxation, where a load and a store
    execute in the very same stage.
  - **Why WAW is safe:** both `quadra_regfile.sv`'s write-port loop and
    `quadra_id.sv`'s `WB->D` bypass mux already resolve a same-cycle
    same-register collision by picking the highest-slot-index (=
    latest-in-program-order) writer -- fixed slot-order iteration with
    unconditional overwrite on each match, the exact same trick
    `quadra_mem.sv`'s own store loop already uses for its own (already-
    trusted, Section 5) WAW resolution. Since this is a fixed-depth,
    non-stalling pipeline with no out-of-order completion, every slot of
    a bundle always commits at WB on the identical cycle, so "highest
    slot wins" always means "latest in program order wins" -- confirmed
    by reading both modules, **no RTL logic changed at all**, only the
    framing of their existing comments (from "the packer guarantees this
    never happens" to "this is a trusted, deliberate resolution").
  - `packer/packer/hazards.py`'s `has_register_conflict` rewritten:
    RAW-only, and now directional (`earlier`, `later`) rather than
    symmetric -- its caller, `has_bundle_conflict`, updated to pass
    arguments in the matching order. SPEC.md Section 3 (`WB->D` bypass
    pseudocode), Section 6 (WB), Section 7 invariant 1, and a new
    "Resolved" entry all updated; `rtl/quadra_regfile.sv`/
    `rtl/quadra_id.sv`'s comments reframed to match.
  - **Packer test suite**: 70 tests pass (69 previous + 1 new property
    test). Fixed 3 tests that had encoded the old stricter rule as
    correct behavior (`test_waw_hazard_splits_bundle` /
    `test_war_hazard_also_splits_bundle_per_literal_spec_rule` in
    `test_packer_edge_cases.py`, now asserting the pair co-bundles
    instead of splitting; `test_jal_writes_link_reg_no_reads` in
    `test_hazards.py`, which had mislabeled a WAW pair as a RAW
    "conflicting" case).
  - **New cocotb regression tests** in `verif/cocotb/test_id.py`:
    `test_same_bundle_waw_highest_slot_wins` (two slots writing the same
    register in one bundle; a consumer 3 bundles behind, forced through
    the `WB->D` bypass path, must observe the later slot's value) and
    `test_same_bundle_war_reads_pre_bundle_value` (an earlier slot
    reading a register a later slot in the same bundle writes must see
    the pre-bundle value). Both pass against the real RTL.
  - **Full regression re-run clean** (all 10 full-pipeline modules plus
    the unit-level `quadra_mem_adapter` pair): all pass, no regressions.
  - **Full 18-kernel benchmark suite re-measured**: the 7 fully-unrolled,
    independent-register kernels (`vector_add`, `dot_product`, `fir4`,
    `matmul2x2`, `memcpy`, `independent_alu`, `sequential_sum`) are
    unchanged -- nothing to exploit, no same-bundle register reuse in
    their code. The other 11 measurably improved (bundles, cycles
    before -> after): `median` 58,119 -> 49,110; `vvadd_loop` 25,240 ->
    24,208; `dot_loop` 27,209 -> 26,208; `fir_loop` 31,899 -> 30,883;
    `matmul_loop` 40,1678 -> 38,1641; `rv_rsort` 251,48518 -> 242,45446;
    `rv_multiply` 116,19821 -> 112,19620; `rv_towers` 247,9066 ->
    233,8312; `rv_qsort` 178,39315 -> 170,36123; `crc32` 51,80046 ->
    46,77995; `md5sum` 205,39536 -> 190,33384 (largest single win,
    -15.6%). All 18 kernels still pass their own correctness checks.
    `reports/benchmark_report.html` updated with a fresh re-measurement
    note and the new numbers.
  - New reusable scripts added, `verif/cocotb/run_regression.sh` and
    `run_benchmarks.sh` (both rsync `rtl/`/`verif/` to a space-free WSL
    path first, per this Makefile's own documented path-with-spaces
    limitation, then run against the real adapter RTL) -- one-command
    reruns instead of ad hoc shell invocations.

## 2026-12-20

- **[FINDING]** `quadra_mem.sv`'s header, `hazards.py`'s docstring,
  SPEC.md, LOG.md (2026-12-18) and `test_mem_adapter.py`'s
  `test_load_then_store_same_bundle_is_write_through_not_stale` all
  claim an earlier-slot load sharing a bundle with a later-slot store
  to the same address sees the store's NEW data ("write-through"), and
  that this is why the packer must keep forbidding that ordering
  (`has_bundle_conflict`'s one remaining directional memory check). That
  claim was only ever checked by probing `quadra_mem`'s `slot_w` output
  wire directly, with no downstream register (`quadra_mem_adapter.sv`,
  unit-level, no IF/ID/EX/WB) -- a same-cycle comb-settle artifact, not
  what the real pipeline latches. A new directed test driven through the
  real MEM/WB pipeline register (`quadra_top.sv`'s/`quadra_top_adapter.sv`'s
  `memwb_q`, an `always_ff @(posedge clk)` fed by `quadra_mem`'s
  `slot_w`), bypassing the packer via a hand-built `isa.bundle()`, shows
  the load's value as actually latched into the register file is the
  PRE-bundle value, not the same-cycle store's -- the opposite of the
  documented claim. Verilog NBA semantics explain why: `quadra_mem`'s own
  store-commit `always_ff` and the downstream `memwb_q` `always_ff` are
  both triggered by the same `posedge` and both compute their next value
  from pre-edge signals, before `mem[]`'s NBA write ever applies; the
  write-through behavior the wire-level test sees only shows up in a
  later delta-cycle, after this edge's register captures already
  happened. Added `test_same_bundle_war_reads_pre_bundle_value_full_pipeline`
  in `verif/cocotb/test_mem.py`, passing, pinning this down. Suggests
  the packer's same-bundle load-before-store restriction may be as
  unnecessarily conservative as the register WAR/WAW restriction was
  before the 2026-12-19 relaxation.
  - Closed the two remaining edge cases the same day: added
    `test_same_bundle_war_partial_overlap_full_pipeline` (full-word LW,
    single-byte SB landing inside the word rather than at the exact same
    address) and `test_same_bundle_war_plus_waw_full_pipeline` (one
    load, TWO later conflicting stores -- WAR combined with WAW) to
    `test_mem.py`, both through the real full pipeline. Both pass: the
    load latches the pre-bundle value in both cases, and the higher-slot
    store still correctly wins the WAW. All 8 tests in `test_mem.py`
    pass.
  - Corrected every stale artifact that had drawn the opposite
    conclusion from the wire-level-only probe: `test_mem_adapter.py`'s
    module docstring and its
    `test_load_then_store_same_bundle_is_write_through_not_stale` test
    (reframed as a true, narrow statement about the bare wire only, not
    a hazard -- the test itself still passes unchanged), `quadra_mem.sv`'s
    header comment, `hazards.py`'s module docstring and
    `has_bundle_conflict`'s inline comment, and `SPEC.md`'s Section 5
    data-memory entry plus its Open Questions history entry.
  - **Not yet acted on**: `has_bundle_conflict`'s actual restriction
    itself is unchanged -- the packer still forbids scheduling a load
    before a possibly-aliasing same-bundle store, pending a deliberate
    decision to relax it and a check of whether this pattern appears
    often enough in the 18-kernel benchmark suite to be worth it.
- **[CHANGE]** `rtl/quadra_top.sv`: instruction memory is now external.
  `if_addr` (output) and `if_data` (input, 128-bit) are real top-level
  ports -- the same names/widths `verif/adapter/quadra_top_adapter.sv`
  has used since 2026-12-19 -- replacing the internal `$readmemh`-loaded
  behavioral array and the `IMEM_BYTES`/`IMEM_INIT_FILE` parameters.
  Reason: a top level with only `clk`/`rst_n` and no observable output
  has nothing for a synthesis tool to keep (the whole core would be
  optimized away), and an `initial`-block-loaded array has no
  synthesizable equivalent -- this was a simulation/lint convenience
  SPEC.md never required (confirmed: SPEC.md never mentions `quadra_top`
  or `$readmemh` at all, only the abstract inter-stage IF interface),
  and it stood in the way of the project's actual synthesis+P&R
  requirement. `quadra_if.sv` needed zero changes -- it already treats
  `if_addr`/`if_data` as the boundary to "the integrator." Data memory
  (`quadra_mem.sv`, still instantiated internally via `u_mem`) is
  unchanged -- SPEC.md's 4 generic per-slot ports are between MEM and
  EX, not a top-level requirement, and bringing those out too is a
  separate, not-yet-made change. Verified: Verilator `--lint-only`
  clean, and -- for the first time -- `test_if` and `test_random` both
  pass running directly against the real `quadra_top.sv` as `TOPLEVEL`
  (no adapter needed at all for these two, since it now has real,
  drivable ports). The existing full-pipeline test suite still runs
  against `verif/adapter/quadra_top_adapter.sv` (which instantiates the
  per-stage modules directly, not `quadra_top.sv`), so it is unaffected
  by this change either way.
- **[CHANGE]** Added an end-to-end CLI workflow: `code.S` -> pack ->
  run -> report, in two pieces.
  - `packer/pack_cli.py` (new): `python3 pack_cli.py code.S -o
    code_packed.S`. Parses with `instruction.parse_asm` (already
    supported a real text dialect with labels/branches, previously only
    ever called from inside Python test files -- this is its first CLI
    entry point), runs `pack()`, and writes the result back out as flat,
    re-parseable asm text via a new disassembler (`packer/packer/
    disasm.py`'s `render_packed`/`to_asm_line`, the exact inverse of
    `parse_asm`'s grammar) -- exactly 4 instruction lines per bundle,
    NOP-padded, one block per bundle, branch/JAL/AUIPC targets printed
    as their symbolic label (never a resolved numeric delta) so the
    file stays meaningful text. Also added `packer.packer.
    assemble_prepacked()`: the counterpart to `assemble()` for a
    program that's already been scheduled -- trusts the input's flat
    order as the final bundle/slot grouping (4 at a time) instead of
    re-running `pack()`'s scheduler on it, and only resolves branch/
    jump deltas against that grouping. Round-trip verified: packing a
    small program, writing it out, re-parsing it, and calling
    `assemble_prepacked` produces byte-identical encoded words to
    calling `assemble()` on the original program directly.
  - `verif/cocotb/run_quadra.sh` + `verif/cocotb/test_quadra_cli_run.py`
    (new): `bash run_quadra.sh code_packed.S [done_addr] [done_val]
    [max_cycles] [baseline:0|1]`. Loads the packed program into the
    real adapter RTL, runs until a DONE flag is stored (default addr
    0x800001f8, val 1 -- the program must end with that store then an
    infinite self-branch), and reports `cycles`/`bundles`/
    `instructions`. By default also re-derives the equivalent flat
    (NOP-stripped) program and runs it on the baseline scalar core via
    a new `verif/bench/run_baseline_words.py` (a kernels.py-registry-
    free generalization of `run_baseline_kernel.py`, taking a raw word
    list instead of a kernel name), then diffs every memory address the
    baseline's own live write-snoop recorded against QUADRA's value at
    that same address (via `harness.py`'s existing `get_dmem_word`) --
    no register-dump-tail convention needed, since the comparison is
    memory-write-based, not a full-register dump. Requires data
    addresses to be relative to 0x80000000 (the baseline's real data
    region, same convention `verif/bench/kernels.py`'s kernels already
    use) for the two cores' addresses to land on the same memory --
    documented in both scripts' headers.
  - Verified end-to-end: a small hand-written sum-1-to-5 program (12
    instructions, LUI-materialized base, a backward-branch loop, 2
    stores) packed into 7 bundles, ran in 29 QUADRA cycles vs. 58
    baseline cycles, both stored addresses (result + DONE flag)
    matched between the two cores.
- **[FINDING]** `quadra_mem.sv`'s current behavioral model is functionally
  an 8-ported memory (4 independent-address reads + 4 independent-address
  writes per cycle, confirmed by reading the store-commit loop and
  `load_word_fwd`/`resolve_byte` directly) -- not something any standard
  SRAM compiler offers as catalog IP (single-port or dual-port is the
  realistic option space). Three candidate fixes identified: (1) restrict
  the packer to <=1 memory-class instruction per bundle, matching a plain
  single-port SRAM; (2) a flip-flop-based register-file memory (no port
  restriction, but ~524,288 bits of raw storage -- likely far too much
  area at this node, unconfirmed without a real cell area); (3) a DMA/
  arbiter running the SRAM at 2-4x the core's clock to time-multiplex a
  single port -- gated on real Fmax numbers for both the SRAM (pending
  audit) and the core itself (not yet measured either), plus real clock-
  generation/DMA design work. None of this changes the WAR finding above
  -- it holds regardless of which fix the real memory ends up using.
  - Measured option 1's real throughput cost: see
    `reports/option1_single_port_sram_study.html`. No RTL change needed
    (option 1 is a strict subset of what the adapter already executes) --
    monkeypatched `hazards.has_bundle_conflict` for the study only to
    additionally forbid any same-bundle load+store pair regardless of
    address. A first pass compared static bundle counts only (packer,
    no RTL run): **+54.6% more bundles summed across the suite** (1,327
    -> 2,052). That number turned out to significantly overstate the
    real cost -- redid it properly, running **all 36 programs (18
    kernels x 2 variants) on the real adapter RTL**, measuring actual
    cycles-to-DONE: **+4.6% total cycles** (224,055 -> 234,418), not
    +54.6%. Reason for the gap: bundle count is static (weights every
    kernel's code equally regardless of how many times it actually
    runs); cycle count is dynamic. The kernels that dominate this
    suite's real runtime (crc32, rv_qsort, rv_rsort, md5sum,
    rv_multiply -- 97% of all cycles) are tight, heavily-iterated loops
    barely touched by the restriction (+0.0% to +10.7%); only a few
    small, straight-line, memory-dense micro-kernels see large
    percentage hits (memcpy +164.3%, vector_add +128.6%), but those are
    tens of absolute cycles out of a 224,055-cycle total. All 36 runs
    also matched their kernel's expected memory values -- option 1's
    packing is correct everywhere, not just fast or slow.
  - This materially changes option 1's standing: a +4.6% real cost is
    considerably more attractive than +54.6% alone suggested. Not yet
    decided: whether to commit to option 1, or still pursue option 2/3
    once their own open questions (real FF area; real SRAM and core
    Fmax) are answered.
- **[CHANGE]** Instruction memory is real RTL now, same day the
  if_addr/if_data external-port stopgap (above) was added -- `rtl/
  quadra_imem.sv` is a new, synthesizable, single-port instruction
  memory (fetch only ever issues one request per cycle, so unlike data
  memory it needs no multi-port cell or packer restriction at all). It's
  wired internally in both `rtl/quadra_top.sv` and `verif/adapter/
  quadra_top_adapter.sv`, the same shape `quadra_mem.sv`/`u_mem` already
  has -- `if_addr`/`if_data` are purely internal wires again, and both
  modules' external port lists are back down to `clk`/`rst_n` (plus the
  adapter's own debug ports). This supersedes the external-if_addr/
  if_data stopgap from earlier today rather than sitting alongside it.
  - Loading a program is a testbench/boot-time concern, not something
    the datapath ever writes to (no ISA instruction stores to instruction
    memory) -- `verif/cocotb/harness.py`'s `load_program()`/`set_imem()`
    now poke `u_imem.mem[]` directly via the same hierarchical XMR
    technique already used for `u_mem.mem[]`, and `_imem_driver()` (the
    old Python BFM) is skipped entirely whenever a real `u_imem` instance
    exists. `reset()` also clears `u_imem.mem[]` to the all-NOP bundle on
    every test, same reasoning as the existing `u_mem.mem[]` clear
    (persists across `@cocotb.test()` functions sharing one sim binary).
  - Verified with zero functional change intended or found: the full
    regression suite (`run_regression.sh`, 11 modules, 50/50 tests) and
    the 18-kernel benchmark suite (`run_benchmarks.sh`) both pass, and
    every one of the 18 kernels' cycle counts came back **byte-identical**
    to the pre-change numbers (224,055 total, same per-kernel values) --
    exactly what a pure plumbing change (same timing, different storage)
    should produce.
- **[DECISION]** The memory-implementation question (option 1 vs. 2 vs.
  3 above) is now settled, directed by the supervisor (Amnon, email,
  2026-12-21): implement all memories as flip-flop arrays. The lab's
  SRAM compiler requires sampling registers before/after the macro and
  was judged too complex to use correctly; area is explicitly a
  non-concern since this design is never going to be fabricated.
  - No RTL change needed: neither `quadra_mem.sv` nor `quadra_imem.sv`
    ever instantiated an SRAM macro -- both are already plain behavioral
    arrays (`logic [7:0] mem [MEM_BYTES]`, `logic [127:0] mem [NBUNDLE]`
    respectively), synthesizing to flip-flops, exactly what's now being
    asked for. This also fully resolves the port-count problem that
    motivated the option-1/2/3 study in the first place: a flip-flop
    array has no SRAM-style port-count limit, so data memory's existing
    4-read/4-write-port design needs no restriction at all.
  - Consequence: option 1 (the single-port-SRAM packer restriction) is
    **not** being pursued -- `reports/option1_single_port_sram_study.html`
    stays as a record of the throughput cost that restriction would have
    had, now moot. Options 2/3's own open questions (real FF area, real
    SRAM/core Fmax) are also moot for the same reason -- there's no SRAM
    macro and no fabrication, so neither was ever a real constraint here.
- **[CHANGE]** The same-bundle memory-ordering restriction `has_bundle_
  conflict()` still carried (a STORE could not join a bundle that already
  had an earlier-slot LOAD to a possibly-aliasing address, the WAR
  direction) is now fully removed -- `packer/packer/hazards.py`'s
  `has_bundle_conflict()` checks register conflicts only. All 16 possible
  same-bundle Load/Store slot patterns were enumerated (`MEM_BUNDLE_
  CASES.md`) and verified, under 4 degrees of address aliasing each (all
  4 slots same address, 3-of-4, 2-of-4, none), through the real MEM/WB
  pipeline register on the full pipeline -- 64 cases total, all passing
  (`verif/cocotb/test_mem_bundle_matrix.py`, `run_mem_bundle_matrix.sh`).
  Report: `reports/mem_war_relaxation_study.html`.
  - Governing rule, confirmed by every case: a load forwards from its
    nearest preceding (lower-slot-index) same-address store if one exists
    in the bundle; otherwise it reads memory unaffected by any later-slot
    store, no matter how many exist; the value committed to memory at a
    given address is from the highest-slot-index store targeting it, if
    any. This is the mechanical reason the relaxation is safe: it's not a
    new behavior, it's the behavior the real hardware (quadra_mem.sv's
    forwarding network + the pipeline register's same-posedge,
    pre-edge-signal capture) already had.
  - Updated to match: `packer/tests/test_hazards.py`'s
    `TestBundleConflictMemoryOrdering` class, `packer/tests/
    test_properties.py`'s `test_memory_ordering_never_blocks` (replacing
    the two tests that encoded the old restriction), and `packer/tests/
    test_packer_edge_cases.py`'s renamed `test_load_before_aliasing_
    store_now_co_bundles`.
  - Verified no regression: full packer unit/property suite (69/69), the
    new 64-case matrix (64/64), full cocotb regression (11 modules,
    50/50 tests), and the 18-kernel benchmark suite (18/18) all pass. The
    benchmark suite's per-kernel cycle/bundle counts came back unchanged
    on every single kernel -- none of the 18 happened to be blocked by
    the old restriction in the first place, so this relaxation is a
    general scheduling-freedom win validated by the matrix, not a
    measured speedup on this particular suite.
  - This closes the "not yet decided" memory-ordering relaxation item
    this log has carried since 2026-12-20.

## 2026-12-21

- **[CHANGE]** Triaged an external AI code review of the whole repo
  (never ran anything itself -- static reading only) by independently
  re-checking every concrete, checkable claim against the live code
  rather than taking it on faith. Confirmed true and fixed in this pass:
  documentation left behind by the 2026-12-21 memory-ordering relaxation
  above (`rtl/quadra_mem.sv`'s header still described the old, removed
  WAR restriction; `MEM_BUNDLE_CASES.md`'s status column still said
  "Needs separating" for 11 rows and its "Your resolution" column, filled
  in by hand earlier, had never been written back into the file;
  `packer/packer/packer.py`'s module docstring still described the old
  restriction as current packer behavior; a stale block comment in
  `packer/tests/test_packer_edge_cases.py` just above
  `test_aliasing_stores_now_co_bundle` made the same claim;
  `reports/packer_test_report.html` still listed pre-relaxation test
  names/counts, including one test name that no longer exists). All five
  regenerated/corrected to match the current, already-shipped state; no
  behavior changed.
- **[CHANGE]** Verified, rather than just argued, the review's "loop-
  carried dependency" worry (that the packer's hazard model only reasons
  about a single static linear pass, never a dependency crossing a
  loop's own backward branch, and that the 2026-12-14 relaxed_packer.py
  dot_loop/matmul_loop failure was evidence the strict production packer
  is only "empirically lucky" here too). Structural counter-argument: a
  branch is always the sole occupant of its own bundle, so the dynamic
  bundle-issue gap between the last instruction of one iteration and the
  first of the next can never be below 2 -- which covers hazards.py's
  own MIN_GAP table (1 for ALU/MUL/branch-link, 2 for LOAD, the
  strictest case) with zero slack to spare in the worst case, by
  construction, not luck. New directed test
  (`verif/cocotb/test_loop_carried_dependency.py`,
  `run_loop_carried_test.sh`) builds exactly that tightest case -- a LOAD
  as the last instruction before the branch, consumed by the first ALU
  of the next iteration, a measured gap of exactly 2 -- and confirms it
  sums a 5-element array correctly across 5 real loop iterations on the
  real RTL. Also reread the original 2026-12-14 entry: that failure
  happened under a different, never-shipped, out-of-order prototype
  scheduler, and its own root cause was explicitly logged as an
  "unconfirmed hypothesis," left open as out of scope -- the review's
  framing overstated the risk for the current, shipped strict packer.
  Caveat not covered by this argument or test: a dependency spanning two
  or more loop iterations (not checked against the 18-kernel suite for
  this pattern).
- **[FIX]** Two real, separate wraparound bugs in `rtl/quadra_mem.sv`,
  both confirmed by direct code tracing (the review's Claim C) then by a
  new directed test, both now fixed:
  1. `resolve_byte()`'s same-bundle store-to-load forwarding compared an
     unwrapped load byte address (`load_word_fwd` can pass it a value up
     to 3 past MEM_BYTES-1) against an only-once-wrapped store base
     address + size, as a `>=`/`<` range check -- so a load whose own
     wrapped byte addresses land near the bottom of the address space
     could never match a store whose unwrapped base sits near
     MEM_BYTES-1, even for the same physical byte. Fixed by wrapping
     every candidate byte address (both sides) to AW bits and comparing
     for exact equality per byte, instead of a range check on partially-
     wrapped values -- correctly handles the load wrapping, the store
     wrapping, or both (a store's own touched bytes aren't a contiguous
     range once wrapped, so "just wrap the load side" would still miss
     that case).
  2. The store-commit `always_ff` computed `mem[a+1]`/`mem[a+2]`/
     `mem[a+3]` for SH/SW without re-truncating to AW bits; SystemVerilog
     evaluates `a+1` etc. as self-determined expressions at (at least)
     32 bits, so for `a` near MEM_BYTES-1 those sums exceed MEM_BYTES-1
     and the out-of-range array index silently dropped that byte's
     write instead of wrapping it -- a real, silent-data-loss bug, more
     severe than bug 1. Fixed by explicitly re-truncating each extra
     byte's index to AW bits before indexing `mem[]`.
  New test `test_same_bundle_forward_across_mem_boundary_wrap`
  (`verif/cocotb/test_mem.py`) catches both at once: a word SW at
  MEM_BYTES-2 (wrapping onto physical bytes 0/1), forwarded to a
  same-bundle word LW from address 0, checked against a sentinel that
  makes a missed forward or a dropped write unambiguous. First attempt
  at the fix had a real Verilog syntax error (`(expr)[AW-1:0]` -- a
  part-select directly on a parenthesized expression isn't legal;
  needs an intermediate variable), caught immediately by Verilator
  failing to build, fixed by introducing `cand`/`a1`/`a2`/`a3` temporaries.
  Verified no regression: full regression (11 modules, 51/51 -- test_mem
  now 9/9 with the new test), the 64-case matrix (64/64), and the
  18-kernel benchmark suite (18/18, every cycle/bundle count byte-
  identical to before the fix, since no current kernel's addresses
  approach the 64KB boundary).
- **[CHANGE]** Added `HOW_TO_RUN.md`: the end-to-end `pack_cli.py` ->
  `run_quadra.sh` workflow for packing a plain `.S` file, loading it into
  the real IMEM, and running it against the real RTL (with or without
  the baseline-core diff).

## 2026-12-22

- **[CHANGE]** Repo cleanup: surveyed every tracked file (excluding the
  `baseline/` submodule) for real in-repo references -- grepped for each
  file's name across every script, doc and report, not just assumed from
  its location -- to separate genuinely unused files from ones a narrow
  first grep made look unused but turned out to be imported/run
  somewhere (`disasm.py`, `bundle.py`, `run_baseline_words.py`, the
  `rvtests/*/out/*.s` checked-in generated assembly, `quadra_stub.sv`:
  all confirmed in active use on a deeper check). Ten files confirmed to
  have zero real references anywhere in the repo moved out of git
  tracking into a new, gitignored `local/` directory (kept on disk,
  dropped from the repo): `tirgul7OOO.pdf` (an unrelated course tutorial
  deck), `QUADRA_Requirements.pdf` and `QUADRA_Static_Requirements.
  docx`/`.pdf` and `PrjReqTemplate.doc` (superseded/duplicate requirement
  docs, distinct from the still-tracked, untouched `QUADRA_Project_
  Requirements.docx`/`.pdf`), `dump_all_ideas.html` (a one-off exported
  conversation-log dump), `reports/code_guide.pdf` and `reports/
  architecture_diagram_preview.png` (PDF/PNG exports of HTML reports that
  nothing links to), `verif/sva/quadra_sva.sv` (an SVA assertion module
  whose own header says "add this file to VERILOG_SOURCES to use" --
  confirmed never actually in any run script's VERILOG_SOURCES), and
  `QUADRA_ULTRA_HANDOFF.md` (a handoff pointer to the sibling Ultra repo,
  not referenced from this repo's own docs). `spec/*.pdf` (the 8
  original per-section course-issued chapters) were also unreferenced by
  path from any other file, but kept and are being rewritten in place
  (see below) rather than removed, since they're the authoritative
  source material `SPEC.md` was synthesized from.
- **[CHANGE]** Rewrote all 8 `spec/*.pdf` chapters (00 top-level through
  07 branch/return prediction) from scratch. The previous versions were
  generated 2026-11-29, against the Phase-1-frozen design, and had not
  tracked any of the architecture changes made since (the real IMEM, the
  register and memory same-bundle WAR/WAW relaxations, the Return-
  Address Stack, the two memory-boundary wraparound fixes). The new
  versions describe only the current, final design, in direct present-
  tense declarative prose, with no changelog language ("was," "updated,"
  "superseded," bug-ID references) -- that history stays in this log and
  in `SPEC.md`'s own Resolved section, which is intentionally left in its
  existing narrative form and was not touched here. Content is sourced
  from `SPEC.md` plus this session's own findings, reorganized per-
  chapter with added `Overview`/`Interface` framing; two findings get a
  first formal write-up here that previously existed only in `SPEC.md`
  prose or this log: the loop-carried-dependency structural guarantee
  (06, "Loop-Carried Dependencies") and the full Return-Address-Stack
  mechanism with its measured 588/588 precision (07, Sections 4-5).
  Generated with `reportlab` via a one-off authoring script
  (`local/gen_spec_pdfs.py` + `local/spec_content.py`, not tracked --
  kept alongside the other local-only material from the cleanup above in
  case the chapters need a further pass later).
- **[CHANGE]** Relaxed SPEC.md Section 1/7 invariant 2: a branch/jump no
  longer has to be the sole occupant of its bundle, only the *last*
  occupied one. Motivated by a real scheduling gap visible in
  `tools/quadra_trace_viewer.html`'s own trace output: an `addi`/`add`
  bundle immediately followed by a lone `jal` bundle, with nothing
  stopping the `jal` from joining the `addi`/`add` bundle except the old
  hardware-driven "branch must be alone" rule. Before implementing,
  quantified the real benefit with a what-if study: reimplemented the
  relaxed rule in a scratch packer (reusing the real `has_bundle_conflict`/
  `violates_latency` unmodified), ran it against all 18 benchmark kernels
  for the *static* bundle-count reduction, then cross-referenced every
  eliminated bundle's original address against the real per-cycle `if_addr`
  trace (re-running real RTL/cocotb capture for all 18 kernels, including
  a one-off capture for the 6 largest) to get the *dynamic* cycle impact --
  static savings alone would have overstated kernels where the merge sits
  on a loop body (executed many times) or dead code (e.g. `dot_loop`'s
  one candidate sits behind an early-exit guard never taken at n=32).
  Predicted ~8,449 cycles (3.77%) saved across the suite, with `rv_towers`
  the largest relative win and `crc32` the largest absolute one, and
  `rv_qsort` becoming the new worst-speedup kernel (previously `median`).
  **RTL implementation:** `rtl/quadra_pkg.sv`'s `bundle_ctrl_t.branch_alone`
  became `branch_present` + a new `branch_slot[1:0]`. `rtl/quadra_id.sv`
  generalized branch-slot detection from a hardcoded slot 0 to a 4-way
  scan, fixed the ID-stage predicted-target math (previously
  `bundle_pc + imm[0]`, now `slot_d[branch_slot].pc + imm[branch_slot]`,
  since the branch's own PC is no longer necessarily the bundle's base),
  and unified `reg_write` to cover JAL/JALR through their own slot
  (removing the need for any cross-slot W-port routing at all).
  `rtl/quadra_ex.sv` deleted both `branch_alone`-conditioned override
  blocks (the operand-mux override and the write-enable override) --
  replaced with `OPC_BRANCH`/`OPC_JAL`/`OPC_JALR` cases added to the same
  per-slot operand mux every other opcode already uses, so a branch/jump
  slot computes its own target on its own ALU like anything else, plus
  one new shared (non-ALU) adder, `branch_pc16`, covering the one value
  that scheme can't also give a branch/jump slot (the fall-through-
  recovery address, the `JAL`/`JALR` return address, and the RAS push
  address -- all the same `+16` formula). Updated
  `verif/adapter/quadra_top_adapter.sv`'s `dbg_branch_target` debug tap
  (`alu_result[3]` was no longer guaranteed to be the branch target).
  **Packer implementation:** promoted the what-if scratch logic into
  `packer/packer/packer.py`'s real `pack()`, and rewrote
  `packer/packer/bundle.py`'s `is_branch_alone`/`validate_shape()` into a
  generalized `branch_slot` property + "nothing follows the branch slot"
  shape check. Updated `packer/tests/test_properties.py` and
  `test_packer_edge_cases.py` for the new, intentionally relaxed
  invariant (two tests previously asserted the old slot-0-alone shape by
  construction).
- **[ISSUE] (resolved)** The real packer schedule matched the what-if
  study's predictions bundle-for-bundle across all 18 kernels, and the
  packer pytest suite (70/70) and full cocotb regression passed
  immediately -- but `rv_towers` and `md5sum` both failed the 18-kernel
  benchmark suite's correctness check (wrong final memory contents) once
  the relaxed rule was live. Bisected by toggling which merge class the
  packer was allowed to produce (JALR-into-nonempty, then JAL-into-
  nonempty, then forcing the old lone-branch-only rule) while keeping the
  new RTL fixed, which isolated the fault to `JAL`-with-rd=ra (call)
  merges specifically -- both failing kernels merge an argument-setup
  instruction (e.g. `addi a0, ...`) with the `jal ra, func` right after
  it; the passing kernels either don't have this pattern or have it only
  once. Root cause: the new shared `branch_pc16` adder was computing
  `slot_d[branch_slot].pc + 16` instead of `slot_d[0].pc + 16` (the
  *bundle's* base address). These coincide whenever `branch_slot == 0`
  (every lone-branch bundle, and most merges, which is why only these two
  kernels' specific call sites exposed it), but overshoot by
  `4 * branch_slot` bytes otherwise -- a `JAL` merged into slot 1 computed
  its return address 4 bytes into the *next* bundle's slot 1, not that
  bundle's slot 0, corrupting the return address pushed to the stack and
  written to `ra`. Fixed in `rtl/quadra_ex.sv` by basing `branch_pc16` on
  `slot_d[0].pc` instead. Re-ran the full regression and 18-kernel
  benchmark suite clean after the fix.
- **[CHANGE]** Measured real RTL impact, full 18-kernel suite, before vs.
  after (same `test_quadra_benchmarks` harness both sides): total
  224,055 -> 215,854 cycles (-8,201, -3.66%) -- close to, but not
  identical to, the pre-implementation what-if prediction (-8,449,
  -3.77%), the gap being exactly the kind of real-pipeline effect the
  what-if's static dynamic-bundle-count model couldn't capture.
  `rv_towers` 8,312 -> 7,428 (-10.6%, largest relative win); `crc32`
  77,995 -> 72,836 (-5,159, largest absolute win); `median` 110 -> 103;
  `matmul_loop` 1,641 -> 1,608; `fir_loop` 883 -> 865; `rv_qsort` 36,123 ->
  35,395; `rv_multiply` 19,620 -> 19,033; `md5sum` 33,384 -> 32,605;
  `vvadd_loop` 208 -> 207; `rv_rsort` 45,446 -> 45,441; `dot_loop`
  unchanged (its one merge candidate sits on dead code, per the what-if
  study above); the 7 fully-unrolled branch-free kernels unchanged.
  Updated `SPEC.md` (Sections 1, 4, 7, 8) and the `spec/*.pdf` chapters
  (00, 02, 03, 06, 07 -- just rewritten this same day, now updated again
  to track this change) to describe the relaxed rule directly. Also
  updated `reports/benchmark_report.html` (new top note, all 4 charts,
  the full-results table, and the "why QUADRA isn't a flat 4x" analysis
  prose) and `tools/quadra_trace_viewer.html` (`KERNELS` summary array
  re-sorted by the new speedups -- `fir_loop` now outranks `dot_loop`,
  which it didn't before -- plus a full `TRACE_DATA` regeneration from a
  fresh `test_trace_capture` run against the new RTL/packer, since the
  12 traced kernels' bundle contents and addresses shifted). One
  correction to the what-if study's own prediction, caught only once
  real numbers were in hand: it predicted `rv_qsort` would overtake
  `median` as the worst-speedup kernel; the real measurement has `qsort`
  at 2.27x against `median`'s 2.26x -- close, but `median` is still
  (barely) worst.
