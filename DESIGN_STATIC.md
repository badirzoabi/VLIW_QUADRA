# Design Decisions — Static VLIW (current direction)

**Context:** following a discussion with the supervisor (2026-11-26), the project is going back to this statically-scheduled design — implementing a full out-of-order core (register renaming, ROB, dynamic issue queue, LSQ) was judged too much hardware-design and verification work for this project's scope. `DESIGN.md` (the out-of-order design) is kept as-is and may be revisited later; this file is the active design from here on.

**The supervisor's own framing, which this file is built around directly:** pack 4 commands that are independent of each other into each clock cycle. If one command depends on another, that is specifically the OoO case he doesn't want ("a lot of work") — so the minimal software layer's one job is to recognize when there is no dependency between commands and package only those together. Jump/branch commands: support exactly one per cycle — never try to also decide whether another command can ride alongside it. Overall instruction: simplify as much as possible; this is a project to learn the process, not a market-breaking design, and it needs to fit inside a semester.

QUADRA is a RISC-V-based, 4-wide, statically-scheduled (VLIW-style) processor. All instruction scheduling and hazard resolution happen in software, at compile time: the packer's one job is to check that the (up to 4) instructions it packs into a bundle are mutually independent — no dependency analysis beyond that single check, no loop-level scheduling trickery. The hardware itself never stalls or reorders anything on its own — it only provides static forwarding paths and a fixed per-op latency table, standard simple pipeline technique, nothing OoO-shaped, so that a dependency *across* bundles (not within one) still resolves correctly without the packer having to insert bubbles for every single one.

## 1. Bundle Layout & Register File Ports

**Bundle layout, per the supervisor's direction: a bundle is either up to 4 general-purpose slots (2 ALU + 2 generic MEM), or exactly 1 branch/jump alone.** Earlier drafts of this design had a fixed 5-slot bundle (2 ALU + 2 MEM + 1 BR together, every cycle) and let the branch's compare ride free on ALU1 whenever possible. The supervisor flagged that as the harder path — deciding whether other commands can safely share a cycle with a jump — and asked for the simpler rule instead: when the packer emits a branch/jump, that bundle contains nothing else. This also removes the register-port caveat below outright, since a branch is never competing for a read port in the same cycle as an ALU/MEM op.

**Write ports: 4, not 3.** STORE and BRANCH never write a register, so the only possible writers in a cycle are ALU0, ALU1, and MEM0/MEM1 when each is a load — 4 simultaneous writers is achievable any cycle both MEM ports are loads.

**Read ports: 8, no longer an open question.** Worst case by slot: ALU0/ALU1 up to 2R each (register-register op), MEM0/MEM1 up to 2R each (store = base + data) = 8R. Because a branch bundle has no other occupied slots, BRANCH's own compare (≤2R) never has to share a cycle with the general-purpose slots' reads — so the 10R worst case an earlier draft flagged (two ALUs plus a branch all needing independent reads in the same cycle) can no longer happen by construction.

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

**Decision: 2 generic read/write memory ports**, each independently configurable per cycle as a load or a store. Same-address read/write collision behavior (read-first vs. write-first) still needs to be fixed as an explicit spec convention before RTL.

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

**Open:** does MUL live in both ALU slots or only one? Replicating a full combinational multiplier in both ALUs roughly doubles that block's area; one ALU only adds a packer-enforced resource constraint (similar to the single-MEM-slot rule). Not yet decided. **Known tradeoff:** a 1-cycle multiplier's delay becomes part of the critical path and may set the core's maximum clock frequency, not just for MUL instructions — to confirm once synthesis timing exists.

## 4. Branch Handling & Control Flow

**Branch resolution: flush, not delay slots.** The branch condition resolves at the end of EX (on ALU1's compare). Fetch runs 2 stages ahead of EX, so a taken branch unconditionally squashes the 2 bundles already fetched behind it — a fixed, deterministic flush triggered directly by the branch-taken signal, not a dynamic decision. The packer never needs to prove anything safe about what follows a branch; squashed bundles are simply discarded.

**Every branch/jump is packed alone, in its own bundle** (Section 1) — the packer never has to decide whether some other instruction can safely share a cycle with a jump, which is exactly the simplification the supervisor asked for. Structurally enforced (nothing else is placed in a branch bundle) and additionally checked as a packer assertion.

**JAL:** scheduled alone in its own bundle (packing it with the destination function's entry would need interprocedural scheduling — deferred as a stretch goal). Its return-address write reuses ALU1's existing write port, staying within the 4-write budget (Section 1).

**Branch prediction: backward branches predict taken** — static, zero-hardware-cost (compare target to branch address at decode, no history, no predictor). This matters for any loop: a loop-closing branch is taken on every pass but the last, so this rule means the flush penalty is paid once, on loop exit, instead of on every iteration.

## 5. Packer Scheduling Algorithm — Greedy Independence-Based List Scheduling

**Decision: the packer does one thing — check independence, and pack.** Per the supervisor's direction, the scheduling algorithm is deliberately kept to the simplest thing that works: walk the instructions in program order and greedily fill each 4-wide bundle with the next available instructions that (a) have no RAW/WAR/WAW dependency on anything else already placed in *this* bundle, and (b) don't violate a resource limit (≤2 ALU-class, with MUL restricted to whichever ALU slot is decided in Section 3; ≤2 MEM-class; ≤1 branch, and a branch always goes alone in its own bundle per Section 4). An instruction that depends on something still in this bundle, or still in flight and not yet safely forwardable per the Section 3 latency table, is simply left for a later bundle — there is no lookback, no loop restructuring, and no attempt to overlap separate loop iterations.

**Why not software pipelining (modulo scheduling):** an earlier draft of this design used software pipelining — computing a Minimum Initiation Interval and overlapping multiple loop iterations in a fixed kernel/prologue/epilogue — to get closer to full 4-wide utilization on loop-dominated code. That is a real compiler technique, but it is exactly the kind of extra engineering effort the supervisor flagged as unnecessary for a project that has to fit inside a semester: this design does not need the hardware or the software to approach peak throughput, it needs a working, understandable pipeline. **It's dropped as a requirement.** A straight-line or lightly-unrolled loop body will often not fill all 4 slots every cycle under plain greedy scheduling — that's an accepted, explicit tradeoff, not a bug, and the packer never needs to reason across more than one bundle's worth of instructions at a time to produce correct code.

**What this buys:** the packer is a single dependency/resource check, not a scheduler with its own correctness proof. If it can't be proven simple enough to hand-verify, it's already more than this project needs.

**Possible later enhancement, not required this semester:** modulo scheduling / software pipelining, if time allows after the baseline pipeline and packer are working and verified — kept here only as a note, not a commitment.

**Open implementation questions remaining:**
- Exact priority/order the packer uses when more than 4 independent candidates are available in the lookahead window (e.g. oldest-first is simplest and is the working assumption, but not yet written down as a hard rule).
- How far ahead in program order the packer is allowed to look when searching for independent instructions to fill a bundle — unbounded lookahead finds more ILP but costs compile-time complexity; a small fixed window is simpler and is the current leaning, exact size not yet fixed.

## Final Decision

**Bundle: up to 4 general-purpose instructions (2 ALU + 2 generic MEM), or exactly 1 branch/jump alone — never mixed in the same cycle.**
**Register file: 8 read / 4 write ports, monolithic flip-flop array — clean, no open port-count caveat (Section 1).**
**Memory: 2 generic read/write ports.**
**Hazards: no dynamic detection or stall unit — static `MEM→EX`, `WB→EX`, `WB→D` forwarding plus a fixed per-op latency table, enforced entirely by the packer's schedule.**
**Branches: flush-based (2-bundle squash on taken), backward branches predicted taken.**
**Packer: greedy independence-based list scheduling — pack up to 4 mutually-independent instructions per bundle (dependency + resource check only); a dependent instruction is simply left for a later bundle. No loop-overlap/software-pipelining in the baseline.**
**ALU count: 2, not 3 — for the target loop-dominated workloads, memory ties ALU as the resource bottleneck, so a 3rd ALU would not improve throughput while adding further register-file port pressure.**
