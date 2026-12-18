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
