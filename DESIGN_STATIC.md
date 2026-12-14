# Design Decisions — Static VLIW (current direction)

**Context:** following a discussion with the supervisor (2026-11-26), the project is going back to this statically-scheduled design — implementing a full out-of-order core (register renaming, ROB, dynamic issue queue, LSQ) was judged too much hardware-design and verification work for this project's scope. `DESIGN.md` (the out-of-order design) is kept as-is and may be revisited later; this file is the active design from here on.

**The supervisor's own framing, which this file is built around directly:** pack 4 commands that are independent of each other into each clock cycle. If one command depends on another, that is specifically the OoO case he doesn't want ("a lot of work") — so the minimal software layer's one job is to recognize when there is no dependency between commands and package only those together. Jump/branch commands: support exactly one per cycle — never try to also decide whether another command can ride alongside it. Overall instruction: simplify as much as possible; this is a project to learn the process, not a market-breaking design, and it needs to fit inside a semester.

QUADRA is a RISC-V-based, 4-wide, statically-scheduled (VLIW-style) processor. All instruction scheduling and hazard resolution happen in software, at compile time: the packer's one job is to check that the (up to 4) instructions it packs into a bundle are mutually independent — no dependency analysis beyond that single check, no loop-level scheduling trickery. The hardware itself never stalls or reorders anything on its own — it only provides static forwarding paths and a fixed per-op latency table, standard simple pipeline technique, nothing OoO-shaped, so that a dependency *across* bundles (not within one) still resolves correctly without the packer having to insert bubbles for every single one.

## 1. Bundle Layout & Register File Ports

**Bundle layout, per the supervisor's direction: a bundle is either up to 4 general-purpose slots — any mix of ALU-class and generic-MEM-class ops, up to 4 of either, never more than 4 total — or exactly 1 branch/jump alone.** Earlier drafts of this design had a fixed 5-slot bundle (2 ALU + 2 MEM + 1 BR together, every cycle) and let the branch's compare ride free on ALU1 whenever possible. The supervisor flagged that as the harder path — deciding whether other commands can safely share a cycle with a jump — and asked for the simpler rule instead: when the packer emits a branch/jump, that bundle contains nothing else. This also removes the register-port caveat below outright, since a branch is never competing for a read port in the same cycle as an ALU/MEM op.

**Update (2026-11-26): ALU count raised 2 → 4, generic MEM ports raised 2 → 4** (Sections 2 and 5), so the packer can fill all 4 general-purpose slots with independent ALU-class work even when no memory op is available in the lookahead window, and separately so it can fill all 4 slots with memory ops when that's what's available instead. Under the 2-ALU version, 4 mutually-independent R-type instructions back to back cost 2 bundles minimum — only 2 of the 4 could ever be scheduled together — even though nothing about them was dependent; the memory-port side had the identical problem for a burst of loads/stores. Because the bundle's total width stays fixed at 4, neither change affects the register-file port count below: the read/write-port ceiling is set by width (4) × max operands per slot, not by how many ALUs or MEM ports physically exist. (Memory ports are a different story, covered in Section 2 — unlike register-file ports, a true multi-port memory array does get more expensive per port, which is why 3 was the first stop before landing on 4.)

**Write ports: 4, not 3.** STORE and BRANCH never write a register, so the only possible writers in a cycle are whichever of the bundle's (up to 4) occupied slots are ALU ops or loads — bounded at 4 simultaneous writers purely by the bundle's own width, the same ceiling as before the ALU/MEM count change.

**Read ports: 8, no longer an open question.** Worst case: any of the bundle's up-to-4 occupied slots can need up to 2R (an ALU register-register op, or a MEM slot configured as a store = base + data) → 8R worst case = width (4) × max operands/slot (2). This is unchanged by the ALU 2→4 and MEM 2→4 revisions, since it was never driven by the per-type unit count. Because a branch bundle has no other occupied slots, BRANCH's own compare (≤2R) never has to share a cycle with the general-purpose slots' reads — so the 10R worst case an earlier draft flagged (two ALUs plus a branch all needing independent reads in the same cycle) can no longer happen by construction.

**Decision: monolithic 8-read / 4-write register file** (flip-flop array, combinational read, synchronous write), `x0` hardwired to zero, same-cycle write-conflict assertion. (Clustering, banking, and a replicated register file were considered and rejected — clustering and banking both add packer-visible complexity the project doesn't need; a replicated RF is a possible later area/timing experiment, not a baseline change.)

## 2. Memory Ports

**Instruction mix:** load ≈ 26%, store ≈ 9%, other ≈ 65%.

**Coverage of a random 4-instruction group, by memory-port design:**

| Design | Ports | Coverage |
|---|---|---|
| 1 generic port | 1 | ~38% |
| 1 load port + 1 store port (fixed-function) | 2 | ~68% (fails on 2 loads or 2 stores) |
| 2 generic R/W ports | 2 | ~87% (any mix of ≤2 mem ops) |
| 2 load ports + 1 store port | 3 | ~90% |
| 3 generic R/W ports | 3 | ~98.5% (any mix of ≤3 mem ops; fails only when all 4 instructions in the group are loads/stores) |
| **4 generic R/W ports** | **4** | **100%** (every random 4-instruction group fits, by construction — at most 4 mem ops can ever occur in a 4-instruction group) |

**Decision: 4 generic read/write memory ports**, each independently configurable per cycle as a load or a store. Raised from 2 → 4 (2026-11-26) in two steps — 3 ports closes the coverage gap to ~98.5%, leaving only the all-4-memory-ops case uncovered; 4 closes that last case too. Unlike register-file ports (free to add as long as bundle width stays 4, see the note above), each memory port is a real port into the Data Memory array itself — a true multi-port SRAM/BRAM macro is a coarser, costlier jump per port than register-file porting — so this was weighed port-by-port against the shrinking coverage gain rather than assumed free; 4 was judged worth it specifically because it closes the gap to exactly 100%, not just another marginal step. Same-address read/write collision behavior (read-first vs. write-first) still needs to be fixed as an explicit spec convention before RTL.

## 3. Pipeline Forwarding & Latency Table

**No dynamic hazard detection unit.** The hardware never stalls or inserts a bubble on its own — correctness comes entirely from the packer's static schedule, which is guaranteed to never read a register before its producer's result exists. A dynamic hazard-detect-and-stall unit would reintroduce exactly the runtime complexity this design is meant to avoid, so it's explicitly excluded.

**Forwarding paths (static bypass muxes, not decision logic):**
- `MEM → EX` — forwards an ALU result sitting in the EX/MEM pipeline register to the EX stage of the very next bundle (back-to-back ALU dependency, zero gap).
- `WB → EX` — forwards a result sitting in the MEM/WB pipeline register to the EX stage of a bundle two cycles behind.
- `WB → D` — bypasses the register-file read in Decode when a producer's write-back lands the same cycle as a consumer's read.

These are always-on muxes picking the freshest available value — no runtime comparison-and-stall decision involved.

**Why load-use is different:** an ALU result exists at the end of EX, so `MEM → EX` delivers it with no gap. A load's result doesn't exist until the end of its own MEM stage, which lands when the next bundle is already in EX — no forwarding path can deliver a value before it's produced, so a load's result is readable only 2 cycles after issue, same as a classic scalar pipeline's load-use hazard. The difference: it's resolved statically by the packer's schedule, never by a runtime stall.

**Latency table (cycles until a result is safely readable by a dependent instruction):**

| Op | Latency | Forwarding path |
|---|---|---|
| ALU (ADD/SUB/AND/OR/...) | 1 | `MEM → EX` |
| MUL | 1 (combinational multiplier in EX) | `MEM → EX` |
| LOAD | 2 | `WB → EX` |
| STORE | 1 (no destination register) | n/a |
| BRANCH | 1 (folded into ALU1's compare) | `MEM → EX` |

This table is the single source of truth the RTL forwarding network and the packer's scheduler must agree on exactly — a mismatch produces silently wrong results, not a crash.

**Open:** does MUL live in all 4 ALU slots or only some of them? Replicating a full combinational multiplier in every ALU scales that block's area ×4; restricting it to a subset of ALUs only adds a packer-enforced resource constraint (similar to the MEM-slot-count rule). Not yet decided. **Known tradeoff:** a 1-cycle multiplier's delay becomes part of the critical path and may set the core's maximum clock frequency, not just for MUL instructions — to confirm once synthesis timing exists.

## 4. Branch Handling & Control Flow

**Branch resolution: flush, not delay slots.** The branch condition resolves at the end of EX (on ALU1's compare). Fetch runs 2 stages ahead of EX, so a taken branch unconditionally squashes the 2 bundles already fetched behind it — a fixed, deterministic flush triggered directly by the branch-taken signal, not a dynamic decision. The packer never needs to prove anything safe about what follows a branch; squashed bundles are simply discarded.

**Every branch/jump is packed alone, in its own bundle** (Section 1) — the packer never has to decide whether some other instruction can safely share a cycle with a jump, which is exactly the simplification the supervisor asked for. Structurally enforced (nothing else is placed in a branch bundle) and additionally checked as a packer assertion.

**Branch target address (`PC + immediate`): computed on ALU3, reusing it rather than adding a 6th adder.** Since a branch bundle is always alone, ALU0/ALU2/ALU3 are otherwise idle that cycle — only ALU1 does anything (the condition compare, Section 3). ALU3 is assigned the target-address add for free: no new hardware, no packer-visible resource conflict (a branch bundle never contains anything that could compete with ALU3 for the same cycle, by construction). This differs from the PC+1-bundle fall-through adder (Section on IF, a separate always-on dedicated adder, since sequential fetch can't wait on EX) — the target address is only needed when a branch is actually in EX, which is exactly when ALU3 is free.

**JAL:** scheduled alone in its own bundle (packing it with the destination function's entry would need interprocedural scheduling — deferred as a stretch goal). Its return-address write reuses ALU1's existing write port, staying within the 4-write budget (Section 1).

**Branch prediction: backward branches predict taken** — static, zero-hardware-cost (compare target to branch address at decode, no history, no predictor). This matters for any loop: a loop-closing branch is taken on every pass but the last, so this rule means the flush penalty is paid once, on loop exit, instead of on every iteration.

## 5. Packer Scheduling Algorithm — Greedy Independence-Based List Scheduling

**Decision: the packer does one thing — check independence, and pack.** Per the supervisor's direction, the scheduling algorithm is deliberately kept to the simplest thing that works: walk the instructions in program order and greedily fill each 4-wide bundle with the next available instructions that (a) have no RAW/WAR/WAW dependency on anything else already placed in *this* bundle, and (b) don't violate a resource limit (≤4 ALU-class and ≤4 MEM-class — i.e. neither has a cap beyond the bundle's own 4-slot width — with MUL restricted to whichever ALU slot(s) are decided in Section 3; ≤1 branch, and a branch always goes alone in its own bundle per Section 4). An instruction that depends on something still in this bundle, or still in flight and not yet safely forwardable per the Section 3 latency table, is simply left for a later bundle — there is no lookback, no loop restructuring, and no attempt to overlap separate loop iterations.

**Why not software pipelining (modulo scheduling):** an earlier draft of this design used software pipelining — computing a Minimum Initiation Interval and overlapping multiple loop iterations in a fixed kernel/prologue/epilogue — to get closer to full 4-wide utilization on loop-dominated code. That is a real compiler technique, but it is exactly the kind of extra engineering effort the supervisor flagged as unnecessary for a project that has to fit inside a semester: this design does not need the hardware or the software to approach peak throughput, it needs a working, understandable pipeline. **It's dropped as a requirement.** A straight-line or lightly-unrolled loop body will often not fill all 4 slots every cycle under plain greedy scheduling — that's an accepted, explicit tradeoff, not a bug, and the packer never needs to reason across more than one bundle's worth of instructions at a time to produce correct code.

**What this buys:** the packer is a single dependency/resource check, not a scheduler with its own correctness proof. If it can't be proven simple enough to hand-verify, it's already more than this project needs.

**Possible later enhancement, not required this semester:** modulo scheduling / software pipelining, if time allows after the baseline pipeline and packer are working and verified — kept here only as a note, not a commitment.

**Open implementation questions — resolved in `SPEC.md`:** both items below were open when this file was written; `SPEC.md`'s "Resolved" section (Phase 1) closed them before Phase 2 implementation started, and that resolution is still the production behavior as of this writing:
- **Candidate-selection priority:** strict oldest-in-program-order, hard rule — the packer never reaches past a dependent instruction to cherry-pick a later one out of turn.
- **Lookahead window size:** fixed at **4 instructions ahead** (exactly one bundle's worth). `SPEC.md` flagged re-running the benchmark suite with a larger window (8, 16, unbounded-within-basic-block) as a Phase-1.5 follow-up experiment, *not* spec-blocking. That experiment was prototyped later (window=8, true out-of-order list scheduling, not just a bigger slice of the existing strict scanner — see `packer/packer/relaxed_packer.py` and `LOG.md`'s 2026-12-14 entry): it measured real cycle-count wins on straight-line kernels (up to 23% fewer cycles) but broke two of the four real-loop kernels outright, exposing an unmodeled loop-carried-dependency hazard across backward branches. **Decision: production packer stays at window=4, strict oldest-first scheduling (`packer/packer/packer.py`), unchanged.** The relaxed scheduler remains an unintegrated, documented prototype/experiment only.

## Final Decision

**Bundle: up to 4 general-purpose instructions — any mix of up to 4 ALU-class and up to 4 generic-MEM-class, never more than 4 total — or exactly 1 branch/jump alone — never mixed in the same cycle.**
**Register file: 8 read / 4 write ports, monolithic flip-flop array — unchanged by the ALU/MEM count increase below, since the port ceiling is set by the bundle's width (4), not by per-type unit count (Section 1).**
**Memory: 4 generic read/write ports — 100% coverage of any 4-instruction group by construction (Section 2).**
**Hazards: no dynamic detection or stall unit — static `MEM→EX`, `WB→EX`, `WB→D` forwarding plus a fixed per-op latency table, enforced entirely by the packer's schedule.**
**Branches: flush-based (2-bundle squash on taken), backward branches predicted taken.**
**Packer: greedy independence-based list scheduling — pack up to 4 mutually-independent instructions per bundle (dependency + resource check only); a dependent instruction is simply left for a later bundle. No loop-overlap/software-pipelining in the baseline.**
**ALU count: 4, not 2 — raised (2026-11-26) specifically so the packer can fill all 4 general-purpose slots with independent ALU-class work (e.g. 4 independent R-type instructions) in a single bundle; under the 2-ALU version that same burst cost 2 bundles minimum. Costs no additional register-file ports, since the width stays 4 (Section 1). Open: how many of the 4 ALUs carry the multiplier (Section 3).**
