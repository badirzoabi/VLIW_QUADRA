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
