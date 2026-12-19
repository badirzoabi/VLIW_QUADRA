# QUADRA — Bug Log

Confirmed bugs found in `SPEC.md` (or its derived artifacts), as distinct from the open design *questions* that were already resolved and recorded in `SPEC.md`'s own "Resolved" history. Each entry: **type**, what's wrong, why, the fix, who found it, and status.

**Type legend:**
- **Design bug** — the underlying architectural decision itself is wrong; it produces functionally broken hardware behavior, regardless of how clearly it's written down.
- **Spec mismatch** — two parts of `SPEC.md` contradict each other; the underlying intended design is sound, but different sections describe it inconsistently.
- **Spec bug** — the wording in one place is wrong, incomplete, or doesn't say what it needs to say, even though nothing else in the document contradicts it and the underlying intended design is sound.
- **Test bug** — the error is in a testbench/test-suite itself (a wrong expected value, a misread of the spec baked into the test, a flawed stimulus generator) — the spec and the design under test are both fine; the test checking them is wrong.

---

## BUG-001: JAL/JALR return address lands inside the call's own bundle

**Type:** Design bug — `PC + 4` is an architecturally wrong choice for this ISA's bundle granularity, not a wording slip; the mechanism as specified genuinely produces a broken return address.

**Found by:** SW Developer agent (Phase 2, packer implementation), while implementing PC-relative immediate recomputation.

**What's wrong:** `SPEC.md` Section 4 computes `JAL`/`JALR`'s return address as literal `PC + 4` (the standard scalar-RISC-V convention). But in QUADRA a call is always a lone-branch bundle — slot 0 alone, slots 1-3 forced NOP — and a bundle is 16 bytes. `PC + 4` therefore lands on **slot 1 of the same bundle**, a forced NOP, not real code, and isn't even 16-byte aligned — directly violating Section 7 invariant 4 ("every jump target must be 16-byte aligned"). A `jalr ra, 0` return would jump into garbage.

**Fix:** change the return-address formula from `PC + 4` to `PC + 16` (the next bundle's base address) — reusing the same `+16` constant already used by the IF sequential-fetch adder and by `ALU2`'s fall-through-recovery adder (Section 8). Automatically satisfies 16-byte alignment, no new hardware.

**Status:** Fixed — applied to `SPEC.md` Section 4. **Follow-up (Phase 3 integration triage):** the Chip Designer's actual RTL (`rtl/quadra_ex.sv`) and Verification's own testbench expectations (`verif/cocotb/test_ex.py`, `test_branch_flush.py`, `test_edge_cases.py`) were both built against the pre-fix spec and still computed/asserted `PC+4` — a real, live implementation bug, not just a stale doc, that independently escaped both agents' blind builds (RTL and testbench agreed with each other, both wrong). Fixed in the RTL and all affected test assertions; see `LOG.md`.

---

## BUG-002: Next-PC mux source 2 mislabeled as solely ALU3's output

**Type:** Spec mismatch — Section 2 and Section 8 disagree with each other about which ALU drives the backward-mispredict case; the design itself (as Section 8 correctly describes it) is sound, Section 2 just doesn't match it.

**Found by:** Chip Designer agent (Phase 2, RTL implementation), while wiring the EX-stage redirect mux.

**What's wrong:** `SPEC.md` Section 2 names the Next-PC mux's priority-2 source as "`ex_branch_target` (from `ALU3`)," used for both "a forward branch resolving taken" *and* "a backward branch's prediction resolving wrong." But Section 8 explicitly routes the backward-mispredict recovery through `ALU2`'s `PC_branch+16` output, not `ALU3`'s. Sections 2 and 8 contradict each other on which ALU drives this case.

**Fix:** clarify that `ex_branch_target` is not a single ALU's output but an EX-stage sub-mux: `ALU3`'s branch target for the baseline case (forward-taken, `JAL`/`JALR`, backward-confirmed-taken), `ALU2`'s fall-through address for the backward-mispredict-recovery case only.

**Status:** Fixed — applied to `SPEC.md` Section 2.

---

## BUG-003: Backward-mispredict squash names the wrong pipeline latch

**Type:** Spec bug — a single wrong word ("EX" for "ID") within Section 8 itself; nothing else in the document contradicts it, and the intended mechanism (confirmed by re-deriving the cycle trace) is correct once the word is fixed.

**Found by:** Chip Designer agent (Phase 2), while cycle-tracing the branch-flush protocol for RTL.

**What's wrong:** `SPEC.md` Section 8's backward-branch-mispredict recovery says the wrongly-fetched bundle "is forced to NOP as it latches **into EX** for cycle N+2." A precise cycle trace shows that bundle has only reached the IF/ID boundary by then, not ID/EX — squashing at EX as written would either under-squash or double-count, breaking the stated "net squash: 2 bundles" claim.

**Fix:** change "latches into EX for cycle N+2" to "latches into **ID** for cycle N+2."

**Status:** Fixed — applied to `SPEC.md` Section 8.

---

## BUG-004: Baseline branch-flush squash under-specifies its second squashed bundle

**Type:** Spec bug — missing information within Section 8 (an editing regression from an earlier, more complete version of this section), not a contradiction with any other section and not a wrong design decision — the intended 2-bundle squash is correct, just incompletely stated.

**Found by:** Chip Designer agent (Phase 2), cross-checking the baseline mechanism's "net squash: 2 bundles" claim.

**What's wrong:** A `SPEC.md` edit made earlier this session compressed the baseline mechanism's wording down to explicitly describing only one squash (the bundle in ID, forced to NOP as it enters EX) before claiming "net squash: 2 bundles." The second squashed bundle (the one already sitting in IF, about to enter ID) is never explicitly stated, only implied by the bundle count — a wording regression from an earlier, correct version of this section.

**Fix:** restore the explicit second squash: the bundle currently in IF (already fetched, about to latch into ID) is also forced to NOP as it enters ID for cycle N+1, in addition to the bundle in ID being forced to NOP as it enters EX.

**Status:** Fixed — applied to `SPEC.md` Section 8.

---

All four bugs were found independently by Phase 2 agents working blind, from `SPEC.md` alone — exactly the kind of gap the spec/RTL/verification isolation process (`work PLAN.txt`) is designed to surface before Phase 3.

---

## BUG-005: `ALU1`'s conditional-branch "subtract" is dead logic; `SPEC.md` described a mechanism that was never actually built

**Type:** Spec bug — the underlying as-built design is sound and produces correct results; the wording in `SPEC.md`'s Section 4 table described a different (also-correct-if-it-had-been-built) mechanism than what the RTL actually implements, with nothing else in the document contradicting either version.

**Found by:** external code-review suggestion (relayed by the user's collaborator) during a post-implementation audit, confirmed independently by direct RTL dataflow analysis.

**What's wrong:** `SPEC.md` Section 4's table described `ALU1`, for a conditional branch (`BEQ`/`BNE`/.../`BGEU`), as computing `(branch.rs1 - branch.rs2)` with `branch_status` "decoded from the result + `funct3`". But the as-built `quadra_ex.sv` never does this: `branch_taken` is resolved by a separate, dedicated set of combinational comparators (`eq`, `lt_s`, `lt_u`) computed directly from `(rs1f[0], rs2f[0])`, entirely independent of `ALU1`. `ALU1`'s subtract (`alu_result[1]`) was computed every cycle in a conditional-branch bundle but never read by anything — `slot_e[1].reg_write` is forced to 0 for this case, so the result never even reaches a write port. Functionally harmless (the direct comparators are correct and were already what every passing test validated), but it is dead logic, and the spec's description of the mechanism didn't match what was actually built.

**Fix:** `ALU1` is now set idle (operands 0,0 / `ALU_ADD`) for the conditional-branch case, consistent with how `ALU0`/`ALU2`/`ALU3` are already idle elsewhere in a lone-branch bundle when a slot has nothing to do. `SPEC.md` Section 4's table and its following paragraph were updated to describe the actual mechanism (dedicated comparators, `ALU1` idle) instead of the subtract-based one that was never built.

**Status:** Fixed — applied to `SPEC.md` Section 4 and `rtl/quadra_ex.sv`. No behavior change (verified `alu_result[1]` was unreachable from any write port or forwarding path in this case before the fix); re-ran `test_ex.py`, `test_branch_flush.py`, and `test_edge_cases.py` after the change to confirm no regression.

---

## BUG-006: full-pipeline test harness rounds data-memory addresses to word boundaries, breaking any sub-word access at a non-zero byte offset

**Type:** Test bug — `rtl/quadra_mem.sv` (the real, synthesizable memory module) is byte-addressable and correct, verified independently by its own standalone adapter/testbench (`verif/adapter/quadra_mem_adapter.sv` + `verif/cocotb/test_mem_adapter.py`). The bug is entirely in the *other* verification path: `verif/adapter/quadra_top_adapter.sv` (the full-pipeline IF/ID/EX/WB verification adapter, explicitly documented as a non-RTL "deviation 2" reimplementation of `quadra_mem.sv`'s semantics) together with `verif/cocotb/harness.py`'s data-memory BFM, which didn't actually replicate those semantics for any address that wasn't word-aligned.

**Found by:** direct investigation while importing two new real-compiled-C benchmark kernels (`crc32`, `md5sum`; see `verif/bench/extra_kernels.py`, uncommitted at time of writing). `crc32` failed its result check through the full-pipeline test path (`got=0xf42c7f98` vs `expected=0xb70b4c26` for the full 1024-byte case) while both an independent ISA-level Python functional simulator and the baseline scalar core's *own* full-pipeline test path (same harness.py BFM) initially seemed to disagree — but closer inspection showed the baseline core's own check for this specific case hadn't actually been exercised the same way; re-deriving the symptom from first principles (below) resolved the apparent contradiction.

**What's wrong:** an initial investigation session mis-attributed this to a branch-misprediction/squash pipeline-timing bug (a now-corrected earlier draft of this entry), based on a cycle trace that looked consistent with that story. Directly instrumenting the data-memory port signals (`dmem_addr_i`/`dmem_re_i`/`dmem_rdata_i`) disproved that theory outright: `crc32_compute()`'s `lbu a5,0(a2)` issued the *correct* address (`0x80001001`, i.e. `buf+1`) every time, but `dmem_rdata` came back as `0x00000100` — the whole word at the *word-aligned* address `0x80001000` (bytes `[buf[0],buf[1],buf[2],buf[3]] = [0,1,0,0]`), not byte 1 shifted down to bit `[7:0]`. `verif/adapter/quadra_top_adapter.sv`'s `load_word()` function (its reimplementation of `quadra_mem.sv`'s own per-funct3 extraction) always takes `raw[7:0]` for `LBU`/`LB`, correctly matching `quadra_mem.sv`'s real behavior — where the byte at the *exact* requested address is already in bit position 0, because that module's internal array is genuinely byte-addressable (`raw = {mem[a+3],mem[a+2],mem[a+1],mem[a]}`, no alignment rounding at all). `verif/cocotb/harness.py`'s `_dmem_port_driver`, however, stored `self.dmem` keyed by *word*-aligned address (`addr & 0xFFFFFFFC`) and returned that word verbatim — so `load_word()`'s assumption held only when the requested address happened to already be word-aligned (byte lane 0), which is exactly why `crc32`'s very first byte (`n=1` in an isolated repro, address `buf+0`) passed while every subsequent byte (lane 1, 2, 3 within their words) failed. None of the pre-existing 16 kernels ever issue an `LB`/`LBU`/`LH`/`LHU` at a non-zero-within-word byte offset, which is why this had never been caught.

  A parallel, same-root-cause issue existed on the store side: `harness.py`'s `_write_capture` also rounded store addresses down to a word boundary and then wrote the *entire* incoming `dmem_wdata` (the raw store-data register, never masked by width anywhere in the adapter) as a full word — correct for `SW`, but for `SB`/`SH` this overwrites all 4 bytes of the aligned word with the store register's own byte-decomposition, corrupting the 1–3 bytes that instruction wasn't supposed to touch. This had also gone uncaught by the existing suite's limited `SB` usage (`c_src/rvtests/qsort/out/mem.s`'s memcpy remainder loop) but was immediately exposed by `crc32`'s `bench()` function, which seeds its whole 1024-byte buffer with a tight `buf[i] = (unsigned char)i` loop — i.e. 1024 consecutive, mostly-unaligned `SB`s.

**Fix:** `verif/cocotb/harness.py`: `_dmem_port_driver`'s read is now genuinely byte-addressable — `self.dmem` is keyed by exact byte address, and a load's 32-bit response is built as `{dmem[a+3],dmem[a+2],dmem[a+1],dmem[a]}` for the *exact* requested `a`, matching `quadra_mem.sv`'s own `raw` construction exactly (no rounding). `verif/adapter/quadra_top_adapter.sv` gained a new output, `dmem_swidth_0..3` (3-bit, same `SB`/`SH`/else → `1`/`2`/`4` mapping as `quadra_mem.sv`'s own `mem_size_bytes()`), so `_write_capture` can write exactly `dmem_swidth` bytes starting at the exact (non-rounded) store address, instead of a blind word-aligned full-word overwrite. The external `set_dmem_word`/`get_dmem_word` seeding/checking API (used for buffer seeding and the register-dump result check, always word-granular by convention/design) is unaffected in behavior, just re-implemented against the same byte-granular `self.dmem` dict.

**Status:** Fixed — applied to `verif/cocotb/harness.py` and `verif/adapter/quadra_top_adapter.sv`. Verified: a standalone repro (`verif/bench/crc32_debug.py` + `verif/cocotb/test_crc32_debug.py`, calling `crc32_compute()` directly at `n = 1, 2, 4, 8, 16, 32, 64, 128, 256, 257, 512, 1024` bytes, bypassing `bench()`) now matches `zlib.crc32` at every size, including the ones that straddle multiple words and the exact 1024-byte case. Re-ran the full existing 16-kernel regression (`test_quadra_benchmarks.py`) after the fix: all 16 still pass, byte-for-byte identical to before (confirms no regression from either the read or the write change). `crc32` itself now passes through the full benchmark harness (`bench()`'s own `SB`-based seeding loop included). `md5sum` still failed at this point, but with the exact same wrong-but-internally-consistent value the ISA simulator and baseline core already independently agreed on before this fix — confirming that failure was unrelated to BUG-006. See BUG-007 for that one, found and fixed in the same session.

## BUG-007: `extra_kernels.md5sum()` discards its own linker-provided `.rodata` seed, running MD5's core round logic against all-zero constant tables

**Type:** Test/kernel-authoring bug in this session's own `verif/bench/extra_kernels.py` — not an RTL bug, and not a bug in the imported `md5_core.c` algorithm itself (confirmed correct byte-for-byte against the Embench-iot original, and independently confirmed to produce the right digest for every tested message length when exercised directly, see below).

**Found by:** continuing the BUG-006 investigation once `crc32` was fixed — `md5sum` still failed, but with a value independently reproduced by three separate paths (QUADRA RTL, an ISA-level Python functional simulator, and the real baseline scalar core), which ruled out any pipeline/RTL cause and pointed at the compiled program itself. Natively compiling `md5_core.c`+`md5_driver.c` on x86_64 and running it directly disagreed with `hashlib.md5` too, at first suggesting an algorithm bug — but that native binary's `h0..h3` turned out to exactly equal `extra_kernels.md5sum()`'s own `expected` dict (i.e. the *true* `hashlib.md5`-derived answer), proving the C algorithm and the Python reference computation were both already correct, and native compilation was a red herring (misleading only because of how its `main()` printed the digest, not because of any divergence from `hashlib`). Calling `md5()` directly (bypassing `bench()`) through the ISA simulator at message lengths `0, 3, 43, 55, 56, 57, 64, 100, 128, 200` (deliberately spanning the single-chunk/multi-chunk boundary) all matched `hashlib.md5` exactly, and reading `bench()`'s own generated assembly (`md5_driver.s`) line by line found nothing wrong with its stack frame, buffer-fill loop, or call sequence either. Running `bench()` itself (zero-arg call, same linked object files) through a hand-built debug driver on the ISA simulator *also* passed — only calling `extra_kernels.md5sum()` itself, unmodified, through the exact same simulator reproduced the failure. Diffing that function against the hand-built driver line by line found the one difference: `md5sum()`'s `return` statement.

**What's wrong:** `extra_kernels.py`'s `md5sum()` (previously line 101) ended with `return instrs, expected, qk.DONE_OFFSET, qk.DONE_VALUE, {}` — discarding the `seed` dict that `c_import.link()` had just returned from linking `md5_core.s`/`md5_driver.s`/`mem.s`, and passing an empty dict instead. That `seed` dict is exactly how this project's linker communicates a program's `.rodata`/`.data` initial memory contents to the simulator/testbench (confirmed directly: it holds 433 entries, the first five being `(4096, 7), (4100, 12), (4104, 17), (4108, 22), (4112, 7)` — precisely `md5_core.c`'s `r[]` per-round shift-amount table, `7, 12, 17, 22, 7, ...`). `md5_core.c` depends heavily on this data: its `k[]`/`r[]` tables (512 bytes of `.rodata`, copied into `md5()`'s own stack frame at the start of every call) are MD5's per-round additive constants and shift amounts — without them seeded, every round computes with `k[i]==0` and `r[i]==0`, producing a wrong-but-fully-deterministic hash (the same wrong value every run, which is exactly why three independent execution methods agreed on one consistent wrong answer: all three were running the *same* zero-constant computation, not hitting independent bugs). `crc32`'s own `return ..., {}` (`extra_kernels.py`, `crc32()`) looks identical but was never actually a bug, because `crc32_bench.c`'s CRC computation is a bit-by-bit loop with no precomputed table at all — nothing in that kernel actually depends on `seed`, so discarding it there is a no-op. `md5sum()` copied that same `{}` pattern without checking whether its own program had the same property.

**Fix:** `extra_kernels.py`'s `md5sum()`: changed the final `return instrs, expected, qk.DONE_OFFSET, qk.DONE_VALUE, {}` to `return instrs, expected, qk.DONE_OFFSET, qk.DONE_VALUE, seed`, passing through the `seed` dict `c_import.link()` already computed instead of discarding it.

**Status:** Fixed. Verified at the ISA-simulator level first (`extra_kernels.md5sum()` run directly through the same Python functional simulator used for the original triangulation: now matches `hashlib.md5` exactly), then via the full `test_quadra_benchmarks.py` RTL regression: all 18 kernels now pass (`test_md5sum`: `cycles=39536 instructions=327 bundles=205 lwsw_pct=28.6`, result `0xb0bdeccb 0xc1ced5fd 0x3b4942e2 0x79cc0860` matching `hashlib.md5(bytes(range(1000) truncated to a byte each)).digest()` exactly), alongside `crc32` (fixed separately by BUG-006) and all 16 pre-existing kernels, with no regressions.

---

## BUG-008: IF-stage next-PC mux let a wrong-path ID-stage prediction override a same-cycle EX-stage branch correction

**Type:** Design bug — the documented priority order (`SPEC.md` Section 2, pre-fix: ID before EX) is itself wrong, not just a wording slip; it describes hardware that genuinely fetches from an incorrect address with no recovery path.

**Found by:** An independent external design review (a from-the-RTL, spec-blind review of `rtl/*.sv` and `packer/`, not built by this project's own agents), reproduced and confirmed against this repository's actual RTL before being accepted and fixed.

**What's wrong:** `rtl/quadra_if.sv`'s next-PC mux gave `id_predict_valid` (the ID-stage predictor, covering backward branches, `JAL`, and RAS-predicted returns) priority over `ex_redirect_valid` (EX's branch-flush correction), on the stated rationale that the ID-stage signal is "the freshest redirect" (`SPEC.md` Section 2, pre-fix). That reasoning doesn't hold: `id_predict_valid` is computed purely combinationally from whatever bundle happens to be sitting in ID *this cycle*, with no check that this bundle is itself on a wrong path EX is correcting away from in the same cycle. Concretely: a forward conditional branch that is *not* predicted (QUADRA predicts only backward branches/`JAL`/RAS-returns) resolves taken in EX; the bundle immediately following it in program order — fetched speculatively on the (wrong) fall-through assumption — lands in ID that exact same cycle, and if *that* bundle happens to be a `JAL` or backward branch, it also asserts `id_predict_valid`. Under the old priority, this dead, about-to-be-squashed ID-stage prediction won the mux over EX's legitimate correction, steering fetch to the dead bundle's own target with no recovery: the `ifid`/`idex` squash logic only clears bundles already in flight, it cannot undo a PC that has already diverged to the wrong address. Confirmed live in the pre-fix RTL by direct trace inspection (no existing test caught it — none of the 18 benchmark kernels happens to place a `JAL`/backward-branch bundle immediately after an unpredicted forward branch).

**Fix:** swapped the priority in `rtl/quadra_if.sv`'s next-PC mux so `ex_redirect_valid` is checked first, `id_predict_valid` second — EX, being the older and already-resolved instruction, always wins over a same-cycle ID-stage prediction that might itself be on a dead path. Updated `SPEC.md` Section 2 to document the corrected order and the reasoning. No new hardware; the mux's third input (`PC+16` default) is unchanged.

**Status:** Fixed. Added a dedicated regression (`verif/cocotb/test_branch_flush.py::test_forward_branch_taken_not_steered_by_wrong_path_jal`) reproducing the exact scenario (`addi x1,x0,1; bne x1,x0,SKIP` forward-taken; `jal x0,FAR` as the immediate wrong-path fall-through bundle) — confirmed this test **fails** against the pre-fix priority order (the wrong-path `JAL`'s target is fetched) and **passes** against the fix, via an explicit revert-and-rerun on a clean Verilator rebuild (not just re-running a cached build, which silently did not recompile and gave a false pass the first time). Full regression suite (`test_if/id/ex/wb/branch_flush/edge_cases/random`) re-run clean after the fix: all pass, no regressions. Full 18-kernel benchmark suite re-run after the fix: every cycle count is bit-for-bit identical to `reports/benchmark_report.html`'s existing numbers — this fix is behavior-neutral for every real kernel in the suite, since none of them happens to trigger the specific race condition it corrects.
