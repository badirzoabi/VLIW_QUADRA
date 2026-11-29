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
- **[ISSUE] (open)** Checked how to run `verif/`'s testbenches against the
  real RTL and found a genuine integration gap: `verif/DUT_INTERFACE.md`
  (written blind from `SPEC.md` before any RTL existed) assumes `quadra_top`
  exposes `if_addr`/`if_data`, 4× `dmem_*`, and `dbg_*` ports for cocotb to
  drive/observe — but the actual `rtl/quadra_top.sv` exposes only `clk` and
  `rst_n`, with its own self-contained instruction/data memory wired inside
  (loaded via `$readmemh`). As-is, `make MODULE=... VERILOG_SOURCES=.../rtl/quadra_top.sv`
  has nothing for cocotb to drive stimulus through or observe results on.
  Not yet resolved — options are (a) a thin adapter wrapper exposing the
  assumed ports by tapping the internal memory, or (b) deferring to Phase 3
  triage for the Chip Designer and Verification agent to reconcile directly.
  Awaiting a decision.
- **[CHANGE]** Created this file (`LOG.md`) to track ongoing changes/issues
  going forward.
