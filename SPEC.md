# QUADRA — Implementation Specification (SPEC.md)

**Status:** Draft v1, produced from `DESIGN_STATIC.md` (as of its "Final Decision" section) plus the architectural discussion that refined it. This is the frozen artifact Phase 2 (Chip Designer, Verification, SW Developer) works from. Items that require a product decision rather than a derivation from already-fixed architecture are **not** guessed here — they are collected in [Open Questions — Deferred to CEO](#open-questions--deferred-to-ceo) at the end.

Scope: the full pipeline, IF·ID·EX·MEM·WB, RV32I base ISA. No CSRs, no exceptions/interrupts, no privilege modes — none are mentioned anywhere in `DESIGN_STATIC.md`, and none are needed for the benchmark kernels (vector add, dot product, FIR, matrix multiply) the project targets. Out of scope for this build.

**Clocking & reset:** single clock domain throughout the pipeline. Reset (`rst_n`) is **asynchronous, active-low**: every pipeline register (PC, every IF/ID·ID/EX·EX/MEM·MEM/WB latch) clears to its reset value — PC to `RESET_PC`, every latch's `valid`/control bits to 0, so any in-flight slot is forced inert — the instant `rst_n` deasserts, independent of `clk`'s edge; normal operation resumes on the first `clk` edge after `rst_n` is re-asserted high. The data-memory array itself is **not** reset (no architectural requirement to zero or restore memory contents — matches how a real memory macro behaves; only the pipeline's own control/data registers are reset).

---

## 0. Fixed Resource Bindings

Every one of the 4 bundle slots is bound **positionally** to one instance of each per-slot resource. This single rule is what makes the rest of this spec simple: there is no separate "which ALU serves which slot" decision anywhere else in the design.

| Slot | ALU | RF read ports (rs1, rs2) | RF write port | Data-Mem port |
|---|---|---|---|---|
| 0 | ALU0 | R0, R1 | W0 | M0 |
| 1 | ALU1 | R2, R3 | W1 | M1 |
| 2 | ALU2 | R4, R5 | W2 | M2 |
| 3 | ALU3 | R6, R7 | W3 | M3 |

There are **4 ALUs total, not 4 ALUs plus separate address adders.** A slot occupied by an ALU-class op uses its ALU for the actual operation; a slot occupied by a MEM-class op uses the *same* ALU to compute `base + offset` (the address), which then drives that slot's Data-Mem port directly (per the current diagram: Data-Memory taps source off each ALU's own EX-stage output line, no separate MEM0–3 units exist).

---

## 1. Bundle & Instruction Encoding

**No new ISA encoding is introduced.** Each bundle is exactly **4 unmodified, standard 32-bit RV32I instruction words**, naturally aligned to a 16-byte boundary in instruction memory. This is a deliberate choice, not a default: it keeps the toolchain simple (a normal RV32I assembler/encoder, untouched) and keeps QUADRA's ISA footprint a strict superset of nothing — it's just RV32I, scheduled into 16-byte groups by the packer. The alternative (a packed/compressed bundle format with new header bits) would buy nothing here and would break the "solid RV32I model to build the extension from" framing the supervisor asked for.

**General bundle (≤4 general-purpose slots):** all 4 words are read as independent RV32I instructions, decoded in parallel by 4 identical per-slot decoders (standard RV32I immediate/opcode decode — I/S/B/U/J-type — nothing new). Any slot not filled by a real independent instruction is **padded by the packer with a NOP** (`ADDI x0, x0, 0`, encoding `0x00000013`). NOPs are already independent of everything (no register effects), so no separate "slot valid" bit is needed anywhere — hardware always decodes and (harmlessly) executes all 4 slots.

**Branch/jump bundle (updated 2026-12-22 — a branch/jump may now join a bundle instead of requiring it alone, see "Resolved" below):** a branch/jump instruction may occupy **any** slot, but it must be the **last occupied slot** in its bundle — nothing may follow it, regardless of resources, since everything after it would execute unconditionally even on the taken path. Independent, hazard-free instructions may be scheduled ahead of it in the same bundle. Hardware cannot infer the bundle's branch slot from a fixed position anymore, so it is carried explicitly instead of inferred:

```
bundle_ctrl.branch_present = any slot's opcode is_branch_or_jump_opcode
bundle_ctrl.branch_slot    = that slot's index (undefined if !branch_present)
```

**Packer invariant (hardware trusts this, does not check it):** at most one branch/jump opcode (`BEQ/BNE/BLT/BGE/BLTU/BGEU/JAL/JALR`) per bundle, and every slot after it (if any) is NOP. It is never followed by a real instruction, under any circumstance. (Before 2026-12-22, this invariant was stricter: a branch/jump had to be the bundle's *only* occupant, in slot 0. See "Resolved" for why that was relaxed.)

**Packer invariant (alignment):** every branch/jump target address must land on a 16-byte bundle boundary. The packer/assembler pads with NOPs before any label that is a branch target so this always holds — bundles are the atomic fetch unit; there is no such thing as entering a bundle mid-way.

**`JALR` alignment is a runtime/software contract, not a packer-provable invariant.** The alignment guarantee above is packer-*provable* for `JAL` and every conditional branch: their targets are symbolic labels resolved at pack time, so the packer can directly pad/verify that the resolved address is bundle-aligned before emitting anything. `JALR`'s target (`rs1 + immediate`) is a runtime value — whatever `rs1` happens to hold when the instruction executes — which the packer cannot see or verify statically. Alignment for `JALR` therefore depends entirely on whoever set up `rs1`: in every pattern this project's own kernels use (`JALR` as a function return, `rs1` = a return address written by a prior `JAL`/`JALR` at `PC + 16`), the value is correct by construction, but this is a property of *how `rs1` was produced*, not something the packer or hardware checks or enforces for `JALR` specifically. A `JALR` through a `rs1` value that was not produced this way (e.g. computed arithmetically, or loaded from unvalidated data) is outside this contract and could violate Section 7 invariant 4 with no diagnostic from either the packer or the hardware — consistent with this project's general "hardware trusts the packer, zero runtime checks" philosophy, but worth stating explicitly since `JALR` is the one case where even the *packer* cannot be the one upholding it.

**PC-relative immediates (`AUIPC`, `JAL`):** computed relative to that instruction's **own** byte address (`bundle_base + 4×slot_index`), exactly as plain RV32I defines it — not relative to the bundle's base address. This is forced by wanting AUIPC/JAL to behave exactly as standard RV32I defines them; the packer/assembler must resolve all PC-relative immediates using each instruction's *final*, post-packing address.

---

## 2. IF — Fetch

- `PC` (32-bit register): address of the current bundle (always 16-byte aligned).
- Instruction memory interface: `if_addr` (32-bit) → `if_data` (128-bit = 4×32-bit words), single-cycle combinational read (consistent with "simplify as much as possible" — no multi-cycle I-fetch in this design).
- **Sequential-fetch adder:** a dedicated, always-on `PC + 16` adder — separate from the branch slot's own target adder, because sequential fetch cannot wait on EX. This is one of only two pieces of address-computation hardware in the design that are *not* an ALU reuse (the other is the ID-stage predictor adder, Section 8).
- **Next-`PC` mux, 3 sources, priority order (BUG-008 fix — EX now wins over ID):**
  1. `ex_branch_target` — asserted when EX resolves an actual branch-flush correction. **Not a single ALU's output** — an EX-stage sub-mux between the branch slot's own ALU result (baseline case: a forward branch resolving taken, `JAL`/`JALR`, or a backward branch confirming its taken-prediction) and the shared `branch_pc16` adder's `bundle_base_PC+16` fall-through address (used only for the rare backward-branch-mispredicted-not-taken case). See Section 8 for exactly which sub-source fires when. **Highest priority**, because `id_predicted_target` (below) is computed from whatever bundle is in ID *this same cycle* with no check that EX is about to squash it as wrong-path — if ID won, a JAL or backward branch sitting in ID on the dead fall-through side of a forward branch EX is correcting this cycle would steer fetch to a wrong address with no recovery (the squash logic only clears bundles already in flight, it cannot undo a PC that already diverged).
  2. `id_predicted_target` (from the **ID-stage predictor adder**, Section 8) — asserted the cycle immediately after a backward conditional branch, JAL, or RAS-predicted return is decoded. Used only when EX isn't redirecting this cycle.
  3. `PC+16` (default) — used whenever neither of the above fires.

---

## 3. ID — Decode & Register Read

- 4 parallel RV32I decoders (one per slot), each producing: opcode class, `rd`, `rs1`, `rs2`, immediate (sign-extended per I/S/B/U/J format), ALU-class vs. MEM-class vs. branch-class tag.
- **8 register-file read ports**, bound per Section 0: slot `i` uses `R(2i)` for `rs1` and `R(2i+1)` for `rs2` (or, for a MEM-class slot configured as a store, `R(2i)` = base register, `R(2i+1)` = store-data register).
- **`WB → D` bypass** (resolves the same-cycle register-file write/read collision): the register file has combinational read / synchronous write, so a write landing this cycle is *not* visible to a combinational read in the same cycle without an explicit bypass. For each of the 8 read ports, compare the requested register number against the 4 destination registers currently committing in WB (this cycle):

  ```
  for each read port p (register number reg_p):
    for each WB port w in {W0,W1,W2,W3}:
      if WB[w].valid and WB[w].rd == reg_p and reg_p != x0:
        read_value[p] = WB[w].data      // bypass
    else:
        read_value[p] = RF[reg_p]       // normal array read
  ```

  **Updated 2026-12-19 (Section 7 invariant 1):** more than one WB port *can* now target the same register number in a given cycle (a same-bundle WAW, no longer packer-excluded — see Section 7). The pseudocode's `for w in {W0,W1,W2,W3}` loop, unconditionally overwriting `read_value[p]` on each match, already resolves this correctly: the highest-slot-index (= latest-in-program-order) match wins, the same priority `quadra_regfile.sv`'s own write-port loop uses for its array write. No separate arbitration logic is needed — this is a trusted, deliberate property of fixed slot-order iteration, not an assumption that a multi-match never happens. This bypass fires specifically for a consumer **3 bundles behind** its producer (producer: ID@N → EX@N+1 → MEM@N+2 → WB@N+3; consumer reading the same register lands in ID at cycle N+3 — exactly when the producer's WB happens). Consumers 1 or 2 bundles behind use `MEM→EX`/`WB→EX` instead (Section 4); consumers 4+ bundles behind read the already-updated RF array directly, no bypass needed.
- `x0` is hardwired to zero: never forwarded, never bypassed, writes to it are no-ops.

---

## 4. EX — Execute

Each `ALU_i` (i = 0..3) takes two operands, each independently muxed from 3 sources, in strict priority order (freshest first):

```
opA_sel[i], opB_sel[i] ∈ { MEM_FWD, WB_FWD, RF }       (priority: MEM_FWD > WB_FWD > RF)
```

- **`MEM → EX` forward** (highest priority): compare the operand's register number against the 4 EX/MEM-latched destination registers (the *previous* bundle's ALU results, 1 cycle old). On a match (valid, not `x0`), forward that value instead of reading `RF`/earlier-forwarded value.
- **`WB → EX` forward**: same comparison against the 4 MEM/WB-latched destination registers (2 cycles old — ALU results passed through unchanged, or load data just produced in MEM). Used only when there's no `MEM_FWD` match.
- **`RF`**: the value read in ID (Section 3), used when neither forward matches.

These are plain tag-compare muxes with **no packer-visible control bits** — the packer's only obligation is to never schedule a dependency whose true latency exceeds what `MEM→EX`/`WB→EX` can cover (i.e., respect the Section-3-of-`DESIGN_STATIC.md` latency table: ALU/MUL/BRANCH = 1 cycle via `MEM→EX`, LOAD = 2 cycles via `WB→EX`).

**Slot-to-ALU operation, by slot content:**
- ALU-class instruction → `ALU_i` computes the actual result (add/sub/and/or/xor/sll/srl/sra/slt/sltu/mul); result → `WB` port `i` (if `rd != x0`).
- MEM-class instruction → `ALU_i` computes `base + offset`; result → Data-Mem port `i` address input (Section 5 covers MEM). A store's data operand (`R(2i+1)`, already read in ID) routes directly to Data-Mem port `i`'s write-data input — no ALU involvement for the data value itself.

**Branch/jump slot (updated 2026-12-22 — no more cross-slot ALU stealing; see "Resolved" below for why this table replaces the old slot-0-only one):**

A branch/jump computes its result on **its own slot's ALU**, exactly like every other opcode — the same per-slot operand mux (above) just gets three more cases:

| Instruction | that slot's own ALU operands | that slot's own ALU result | WB port used |
|---|---|---|---|
| `BEQ/BNE/BLT/BGE/BLTU/BGEU` | `(PC, branch.immediate)` | branch target (not consumed unless taken) — `branch_taken` itself is resolved separately, by dedicated combinational comparators (`eq`/`lt_s`/`lt_u`, selected by `funct3`) operating directly on `(branch.rs1, branch.rs2)` (BUG-005, unchanged: an earlier draft described this as a subtract feeding `branch_status`; the as-built RTL uses the simpler direct-comparator form) | none (conditional branches write no register) |
| `JAL` | `(PC, jal.immediate)` | jump target | this slot's own W port (the one addition below) |
| `JALR` | `(rs1, jalr.immediate)` | jump target | this slot's own W port |

`JAL`/`JALR`'s **return address** is not this ALU result above — it's a separate, dedicated adder shared with the conditional-branch fall-through-recovery address below, since a branch/jump slot's own ALU is busy with the target:

- **One dedicated adder, `branch_pc16 = bundle_base_PC + 16`** (the *bundle's* base address, i.e. `slot0.pc` — **not** the branch/jump's own `PC + 16`, since it may now sit in a later slot: Section 1's invariant guarantees nothing follows it in its own bundle, so the real "next instruction" address is always the next bundle's slot 0, regardless of which slot held the branch/jump). This single adder serves three purposes:
  1. **Conditional-branch fall-through-recovery address** (Section 8): held ready in case a backward branch's taken-prediction resolves wrong.
  2. **`JAL`/`JALR`'s return address**, written through that slot's own W port when `rd != x0` — **`+16`, not `+4`** (BUG-001, unchanged reasoning, now stated generally): nothing follows a branch/jump in its own bundle, so `PC+4` would land on a NOP-padded slot, not the next real instruction; the next bundle's base is always correct and always 16-byte aligned (Section 7 invariant 4).
  3. **RAS push address** (Section 8 extension) — identical `+16` formula.

A branch/jump slot's `reg_write` (for `JAL`/`JALR`) is asserted through that slot's own decode, exactly like an ALU or load slot — there is no cross-slot write-port override anymore (before 2026-12-22, a lone branch bundle's `JAL`/`JALR` always wrote through `W1` regardless of slot, because the branch was always forced into slot 0; see "Resolved").

Every other slot in the bundle (ahead of or — there are none — behind the branch/jump) is completely unaffected: it runs its own opcode on its own ALU exactly as if the branch/jump weren't there. No slot is ever "stolen" from a neighbor, which is precisely what made the 2026-12-22 relaxation possible — the old table's `ALU1`/`ALU2`/`ALU3`-overridden-by-slot-0's-instruction scheme only worked because the branch was guaranteed to be the bundle's sole occupant.

---

## 5. MEM — Memory

- 4 generic read/write Data-Memory ports (`M0`–`M3`), one per slot, each independently configured per cycle as load or store from that slot's decoded opcode.
- Port `i` inputs: `address` (from `ALU_i`), `write_data` (from `R(2i+1)` for a store, forwarded through the same `MEM→EX`/`WB→EX` network if the store's data register is itself a recent producer's result), `read/write` control (from slot `i`'s decode).
- Load latency = 2 cycles (result available at end of this stage, i.e. ready in the MEM/WB latch); forwarded onward via `WB → EX`/`WB → D` like any other producer. The read itself is **combinational** within this stage, from the address already latched in `EX/MEM` (consistent with IF's instruction-read, Section 2) — the 2-cycle total latency comes entirely from the surrounding `EX/MEM` and `MEM/WB` pipeline latches, not from any internal multi-cycle memory access.
- **Data-Memory same-address collision** (two of the 4 ports addressing the same location in the same cycle, one or more being a write): **updated 2026-12-18 — now a hardware/packer split, not a pure packer contract; fully relaxed 2026-12-21.** `quadra_mem.sv` has genuine same-cycle comparator hardware: a byte-range-aware store-to-load forwarding network (a load forwards from the nearest *older*-slot store whose bytes overlap its address, correctly handling partial sub-word overlap, not just exact-address match) plus per-byte write priority for multiple same-cycle stores to overlapping bytes (the latest-in-program-order, i.e. highest-slot-index, store's byte always wins). Together these resolve **store-then-store (WAW)** and **store-then-load (RAW)** correctly regardless of address. The packer used to also keep one directional rule (a store could not join a bundle that already had an earlier-slot load to a possibly-overlapping address, WAR) — that rule is now **removed entirely** (2026-12-21, LOG.md): all 16 possible same-bundle Load/Store slot patterns were verified through the real MEM/WB pipeline register, under every degree of address aliasing (`verif/cocotb/test_mem_bundle_matrix.py`, 64 cases, all passing; `reports/mem_war_relaxation_study.html`). The governing rule: a load forwards from its nearest preceding same-address store if one exists, else reads memory unaffected by any later-slot store regardless of how many exist; the value committed to memory at a given address is from the highest-slot-index store targeting it. This holds because `quadra_mem.sv`'s store-commit `always_ff` and the downstream MEM/WB register's `always_ff` are both triggered by the same posedge and both compute their next value from pre-edge signals, before `mem[]`'s NBA write ever applies. There is now no packer-side memory-ordering restriction at all — see Section 7 invariant 6 and `packer/packer/hazards.py`'s `has_bundle_conflict`, which checks register conflicts only. (This is distinct from, and unrelated to, the register-file collision in Section 3, which is resolved differently, via `WB→D` bypass, because register *numbers* — unlike memory *addresses* — are statically visible to the packer.)

---

## 6. WB — Writeback

- 4 write ports (`W0`–`W3`), bound per Section 0.
- Port `i` writes `RF[slot_i.rd] = result_i` when slot `i`'s decode marked it as register-writing (ALU-class non-branch, or a load) **and** `slot_i.rd != x0`. All other cycles/slots: no write.
- Writes are in strict program order by construction — there is no out-of-order completion in this design, so there is never a WAW hazard *across* bundles to resolve. A WAW hazard *within* a bundle is hardware-resolved, not packer-forbidden — Section 7 invariant 1.

---

## 7. Packer-Trusted Invariants

The hardware is correct only if the packer guarantees every one of these; none is checked at runtime (by design — that is the whole point of static scheduling):

1. **Within-bundle independence (updated 2026-12-19 — now a hardware/packer split, same shape as invariant 6):** only a RAW dependency between any two of a bundle's (up to 4) occupied slots is still packer-excluded. WAR and WAW are hardware-resolved: all 4 slots share one ID-stage register read, three pipeline stages before that same bundle's own writes land in WB, so a same-bundle WAR (an earlier instruction reading a register a later one in the same bundle writes) can never race -- the bundle's own writes don't exist yet, at any point, while it is still being read. A same-bundle WAW (two slots writing the same register) is resolved by both `quadra_regfile.sv`'s write-port loop and the `WB→D` bypass pseudocode above (Section 3): fixed slot-order iteration with unconditional overwrite on each match, so the highest-slot-index (= latest-in-program-order) writer always wins -- the same trick `quadra_mem.sv`'s own store loop already uses, trusted since Section 5. RAW remains forbidden: a later slot's ID-stage read happens at the same cycle as, and therefore strictly before, an earlier same-bundle slot's own result is even computed in EX -- no forwarding path (the fastest, `MEM→EX`, only reaches a consumer one bundle behind) is fast enough to cover it. See `packer/packer/hazards.py`'s `has_register_conflict`.
2. **Resource limits:** ≤4 ALU-class + ≤4 MEM-class slots, never >4 total; all 4 ALUs support MUL (decided — no packer-visible MUL-slot constraint, unlike the MEM-class slot-count rule); **at most 1 branch/jump per bundle** (updated 2026-12-22 — see "Resolved"), in whichever slot the packer placed it, with every slot after it forced to NOP (it may still be alone in slot 0 with slots 1–3 NOP, the pre-2026-12-22 shape, but is no longer required to be).
3. **Cross-bundle latency respected:** a dependent instruction is never scheduled closer to its producer than the producer's latency (Section 3 of `DESIGN_STATIC.md`) allows the forwarding network to cover — 1 bundle for ALU/MUL/BRANCH, 2 bundles for LOAD.
4. **Bundle/branch-target alignment:** every bundle, and every branch/jump target, is 16-byte aligned (Section 1). For `JAL`/`Bxx` this is packer-provable and packer-enforced; for `JALR` it is a runtime contract on whoever produced the register value in `rs1`, not something the packer can itself verify — see Section 1's "`JALR` alignment is a runtime/software contract" note.
5. **PC-relative immediates** are computed against each instruction's final, post-packing address (Section 1).
6. **Memory ordering within a bundle** (updated 2026-12-18 — now a hardware/packer split, see Section 5): hardware resolves store-then-store and store-then-load regardless of address; the packer only still has to exclude a store joining a bundle that already has an earlier-slot load to an address it cannot prove disjoint from the store's (same conservative disjointness test as before, now one-directional).

---

## 8. Branch-Flush Protocol

**Resolved: Option (a) — decode-stage redirect for backward conditional branches.**

**New hardware this requires (the only genuinely new address-computation logic in the whole design):** a small **ID-stage predictor adder** — `id_predicted_target = PC_branch + immediate` — computed combinationally in ID, in parallel with register read, whenever the ID-stage bundle's branch slot (Section 1 — any slot, since 2026-12-22) holds a conditional branch (`Bxx`) with a **negative** (backward-pointing) immediate; `PC_branch` is that slot's own PC (`bundle_base_PC + 4×branch_slot`), not necessarily the bundle's base. This has to be new, dedicated hardware, not an ALU reuse — ALUs don't exist until EX, one stage later than when this redirect must fire. Everything else below reuses existing hardware (the branch slot's own ALU, plus the shared `branch_pc16` adder, per Section 4).

**Scope:** applies only to backward `Bxx` branches. `JAL`/`JALR` never go through this — they're already unconditionally taken by their own semantics (no "wrong guess" possible), so they always use the baseline mechanism below. Forward `Bxx` branches are also never predicted (default stays "not taken"/sequential).

**Mechanism:**

- **ID, cycle N (branch in ID):** decode recognizes a backward `Bxx`. It (1) forces the bundle IF already fetched *this same cycle* (the naive sequential fall-through, fetched before ID knew better) to **NOP** as it latches into ID for cycle N+1, and (2) asserts `id_predicted_target` onto the Next-PC mux (Section 2), so IF's cycle-N+1 fetch pulls from the predicted (loop) target instead of continuing sequentially.
- **EX, cycle N+1 (branch in EX):** dedicated comparators resolve the real `branch_taken`; the branch's own slot's ALU computes the authoritative `branch_target` (confirming `id_predicted_target`); the shared `branch_pc16` adder computes `bundle_base_PC + 16` (the fall-through-recovery address), ready in case it's needed (Section 4).
  - **`branch_taken` confirms true** (common case — true every loop iteration but the last): nothing further happens. **Net squash: 1 bundle** (the one forced to NOP back in ID) — down from the 2-bundle baseline.
  - **`branch_taken` resolves false** (rare — loop exit, prediction was wrong): the bundle currently finishing IF (fetched from the wrongly-predicted target during cycle N+1) is forced to **NOP** as it latches into **ID** for cycle N+2 — not into EX; at this point it has only reached the IF/ID boundary, one stage behind where the baseline mechanism's second squash happens, precisely because this correction fires a cycle earlier than EX. IF's cycle-N+2 fetch is redirected to the shared `branch_pc16` adder's `bundle_base_PC + 16`, refetching the fall-through bundle that was discarded back at cycle N. **Net squash across the whole mispredicted episode: 2 bundles** (the original fall-through bundle, squashed at cycle N when the prediction was first made, plus this one) **— identical to the never-predicted baseline, no regression** (it now happens once per loop, on exit, instead of every iteration).

**Baseline mechanism (unchanged — the only mechanism for forward branches and for `JAL`/`JALR`):**

- `branch_taken` (1 bit): for conditional branches, decoded from the dedicated comparators' compare + `funct3`, available at end of EX. `JAL`/`JALR` are unconditionally "taken."
- `branch_target` (32 bits): the branch slot's own ALU result, available at end of EX.
- When `branch_taken = 1` at end of EX (cycle N), with no prior prediction in play, two squashes fire together:
  1. The bundle currently in **ID** (fetched 1 cycle after the branch) is forced to NOP as it latches into **EX** for cycle N+1.
  2. The bundle currently in **IF** (already fetched, 2 cycles after the branch, about to latch into ID) is *also* forced to NOP as it latches into **ID** for cycle N+1.
  3. IF's own new fetch for cycle N+1 is redirected to `branch_target` (the branch slot's own ALU result), replacing what would otherwise have been a 3rd sequential bundle.

  **Net squash: 2 bundles** — the literal "squashes the 2 bundles already fetched behind it."

**Net effect:** a loop-closing backward branch costs a 1-bundle squash on every iteration but the last, and a normal 2-bundle squash once, on exit — down from paying the full 2-bundle squash on *every* iteration under the pure baseline. Forward branches and `JAL`/`JALR` are unaffected (still 2-bundle baseline, or 0 if never taken).

---

## Resolved

- **MUL placement (was Open Question 1):** all 4 ALUs support MUL. Decided — no packer-visible MUL-slot constraint.
- **Packer candidate-selection priority (was Open Question 3):** strict oldest-in-program-order, hard rule (not just a working assumption). The packer never reaches past a dependent instruction to "cherry-pick" a better-fitting later one out of turn — it only ever fills slots from the next instructions in program order, oldest first, stopping at 4. This makes "which 4 win when more than 4 are available" a non-issue — there's no competition, just a linear scan.
- **Data-Memory same-address collision (was Open Question 2):** originally disallowed entirely by packer contract, no hardware comparator. **Superseded 2026-12-18, fully relaxed 2026-12-21** — see Section 5 and invariant 6 above: `quadra_mem.sv` now has a real byte-range-aware store-to-load forwarding network plus per-byte store-priority hardware, resolving store-then-store, store-then-load, AND load-before-a-possibly-aliasing-store (WAR) all regardless of address — there is no packer-side memory-ordering restriction left at all (`packer/packer/hazards.py`'s `has_bundle_conflict` checks register conflicts only now). The write-first/write-through behavior that originally justified excluding the WAR direction is a bare-wire, no-downstream-register artifact; the real MEM/WB pipeline register latches the correct pre-bundle value, verified exhaustively across all 16 same-bundle Load/Store slot patterns and every degree of address aliasing (`verif/cocotb/test_mem_bundle_matrix.py`, `reports/mem_war_relaxation_study.html`). See Section 5's data-memory entry above for the full derivation. This was motivated by a real scheduling gap the original all-or-nothing contract left on the table: 4 independent stores to 4 different base registers (the common "4 unrelated pointers" case) could never co-bundle at all under the old rule, since the packer has no points-to analysis to prove them disjoint — they now always can, and neither can any other load/store combination be blocked for memory-ordering reasons.
- **Register WAR/WAW within a bundle (was part of Section 7 invariant 1's original flat rule):** originally excluded alongside RAW, on no hardware basis — a same-bundle WAR/WAW was always physically safe (see invariant 1's current text above), it just hadn't been checked and formalized. **Superseded 2026-12-19**, same shape as the memory relaxation above: `quadra_regfile.sv`'s write-port loop and `quadra_id.sv`'s `WB→D` bypass mux both already resolved a same-cycle same-register collision correctly (highest-slot-index wins, via fixed-slot-order loop + overwrite semantics) before this change — the relaxation is a packer-side and spec-text change only, no RTL logic changed. `packer/packer/hazards.py`'s `has_register_conflict` now checks only RAW, and is directional (`earlier`, `later`) rather than symmetric. This was motivated by the same kind of real scheduling gap as the memory case: e.g. two independent reuses of a scratch register in the same bundle, or two unrelated instructions that happen to target the same destination register, could never co-bundle at all under the old rule.
- **Packer lookahead window size (was Open Question 4):** start at **4 instructions ahead** (i.e., in effect, the packer looks only at the next bundle's worth of program order, no further). This is a **pure packer/software tuning parameter** — it has zero effect on hardware correctness or any interface in this spec, since from the hardware's point of view a bundle is a bundle regardless of how the packer chose its contents. **Flagged as a note for Phase 1.5:** once the cycle-approximate performance model exists, re-run the benchmark suite with larger windows (8, 16, unbounded-within-basic-block) and measure whether bundle utilization/IPC improves enough to justify the extra packer complexity. Not spec-blocking — RTL and verification can proceed with window=4 as the initial packer behavior. **Phase-1.5 experiment run (2026-12-14), against real RTL rather than a software model:** simply raising `LOOKAHEAD_WINDOW` on the existing strict packer is a no-op, by construction (the packer above never reaches past a blocker, so a wider window is never actually consulted beyond the 4 instructions needed to fill a bundle) — getting a real effect required a genuine out-of-order list scheduler, prototyped separately in `packer/packer/relaxed_packer.py` (window=8, not wired into production). Measured real speedups up to 23% on straight-line kernels, no change on loop-dominated ones, and two real-loop kernels (`dot_loop`, `matmul_loop`) broke under it — traced to a loop-carried dependency across the backward branch that neither this packer's nor `hazards.py`'s latency checks model (both only reason about one static pass through the instruction text; the strict scheduler's lower packing density has always had enough incidental slack to keep that gap safe, which is exactly what let it go unnoticed until a denser schedule was tried). **Decision: production stays at window=4 / strict scheduling, unchanged** — see `LOG.md`'s 2026-12-14 entry and `DESIGN_STATIC.md` for the full writeup.
- **Backward-branch-predicted-taken (was Open Question 5):** Option (a), decode-stage redirect — see Section 8 for the full resolved mechanism (new ID-stage predictor adder; 1-bundle squash on the common case, 2-bundle squash — no worse than baseline — on the rare loop-exit misprediction).
- **Branch/jump bundle placement (was Section 1/7's original "always slot 0, always alone" rule) — relaxed 2026-12-22.** Motivated by a real scheduling gap: tracing actual benchmark output (`tools/quadra_trace_viewer.html`), a branch/jump immediately following independent, hazard-free instructions (e.g. `addi`/`add` setting up a loop-closing `jal`'s nothing, or — more commonly — argument-register setup right before a call) could never co-bundle with them, even though nothing architectural required that. Fixed by removing the slot-stealing mechanism that made "alone" necessary in the first place: `quadra_ex.sv` previously treated a lone-branch bundle as a special global mode, overriding `ALU1`/`ALU2`/`ALU3`'s operand muxes based on slot 0's opcode regardless of what else might someday occupy those slots. Replaced with a scheme where **every slot always computes its own result on its own ALU** — a branch/jump slot included, now with `OPC_BRANCH`/`OPC_JAL`/`OPC_JALR` cases in the same per-slot operand mux every other opcode uses — plus exactly one new shared (non-ALU) adder, `branch_pc16 = bundle_base_PC + 16`, covering the one value a branch/jump slot's own ALU can't also be computing at the same time (its target): the conditional-branch fall-through-recovery address, `JAL`/`JALR`'s return address, and the RAS push address, all the same formula. No slot is ever stolen from a neighbor anymore, so nothing stops independent instructions from sharing a bundle with a branch/jump ahead of it — only the existing rule still applies: nothing may *follow* it (Section 1 invariant, unchanged — a target must still land at slot 0, and anything placed after a branch/jump would execute unconditionally even on the taken path). Packer side: `packer/packer/packer.py`'s `pack()` now lets a branch/jump join the end of an already-building bundle, subject to the same RAW-conflict (`has_bundle_conflict`) and cross-bundle-latency (`violates_latency`) checks any other candidate gets; `packer/packer/bundle.py`'s `is_branch_alone` became a `branch_slot` property (`None` if absent, else the occupying slot index) with `validate_shape()` checking "at most one branch/jump, nothing after it" instead of "alone in slot 0." See `LOG.md`'s 2026-12-22 entry for the full derivation, the real-hardware what-if study that preceded implementation, and the `branch_pc16` sizing bug (using the branch/jump's own slot PC instead of the bundle's base PC, caught by `rv_towers`/`md5sum` producing wrong results — both merge calls like `addi a0, ...` + `jal ra, func` into one bundle) found and fixed during verification. **Measured real RTL impact, full 18-kernel suite, before vs. after:** total 224,055 → 215,854 cycles (−8,201, −3.66%); largest relative win `rv_towers` 8,312 → 7,428 (−10.6%); largest absolute win `crc32` 77,995 → 72,836 (−5,159, −6.6%); `dot_loop` unchanged (its one merge candidate sits on a dead early-exit path never taken for the benchmark's input size); the 7 fully-unrolled branch-free kernels unchanged (no branches to relax).
- **Reset signal (found underspecified during Phase 3 integration triage):** this spec never stated a reset signal at all, leaving the Chip Designer and Verification agents to make independent, differing assumptions (built: asynchronous active-low; assumed in verification: synchronous active-low). Resolved to match the as-built RTL — asynchronous, active-low — now stated explicitly above ("Clocking & reset").
- **Data-memory read timing (found underspecified during Phase 3 integration triage):** this spec's "2 cycles" load latency (Section 5) always logically implied a combinational in-stage read (a registered read would make it 3 cycles), but never said so outright. Now stated explicitly in Section 5.
- **Store-data forwarding path (checked during Phase 3 integration triage, no spec change needed):** Section 5 already explicitly specifies the store-data operand is forwarded through the same `MEM→EX`/`WB→EX` network as any other operand; confirmed this matches the as-built RTL exactly (`quadra_ex.sv`'s `store_data` assignment reuses the identical `fwd_mux` as any ALU source operand). Flagged defensively by Verification before the RTL existed; no action needed.

## Open Questions — Deferred to CEO

*(none remaining — all five original open questions are resolved above.)*

**`JAL` early redirect (was "Noted but not adopted," now adopted for `JAL` only):** since the ID-stage predictor adder already exists (Section 8), `JAL` reuses it — its target is fully computable at ID (`PC+imm`, no register read involved) and, unlike `Bxx`, it's *unconditionally* taken, so there is zero misprediction risk. This takes `JAL` from a 2-bundle squash down to a guaranteed 1-bundle squash, at no additional hardware cost (same `id_predicted_target` path, same `bundle_ctrl.was_predicted` wiring into EX's existing "predicted & confirmed taken → nothing further" case — see Section 8 and `quadra_id.sv`).

**`JALR` stays on the 2-bundle baseline — deliberately, not deferred.** The original idea assumed `JALR`'s target (`rs1+imm`) was equally free to compute at ID, "using the register value ID already reads." That's true only when `rs1`'s producer is exactly 3 bundles behind (ID's only forwarding path is the `WB→D` bypass, Section 3). The packer's own latency rule (Section 7 invariant 3) explicitly permits scheduling a consumer just **1 bundle** behind an ALU-class producer — a routine, legal case — and at that distance, the correct value only exists via `MEM→EX` forwarding, which lives in EX (Section 4), not ID. An ID-stage `JALR` redirect would therefore risk a silently wrong jump target in ordinary, legal code. Giving `JALR` the same treatment safely would require either duplicating `MEM→EX`/`WB→EX` forwarding hardware into ID, or a target-mismatch verify/recover path in EX — both real additions, not "free" the way `JAL`'s case is. Not implemented (in general); `JALR` keeps the EX-stage baseline mechanism, where `rs1f[0]` is already fully forwarded — **except for one specific, decode-visible shape, see below.**

**Return-address-stack (RAS) redirect for `ret`-shaped `JALR` — resolved 2026-12-19, adopted.** The general case above is unchanged: `JALR`'s target still can't be read safely at ID. But `rd=x0, rs1=ra(x1), imm=0` — the RISC-V `ret` convention — needs no register *value* at ID at all: a small LIFO (`quadra_ras.sv`, 16 entries, sized to the largest real call depth measured across the benchmark suite — 11, for `rv_towers`' 7-disc recursion, with margin) is pushed with `PC+BUNDLE_BYTES` whenever a confirmed `JAL ra, target` ("call") reaches EX, and peeked combinationally in ID to drive the same early-redirect mux `JAL`/backward-branches already use whenever a `ret`-shaped `JALR` is decoded. Measured first (ISA-level simulator, all 16 kernels): 100% RAS precision, 0 mispredicts, 0 underflows, 588 of 588 dynamic returns — comfortably clearing the precision bar a forward-branch predictor could not (see the dated note below and `reports/forward_branch_predictor_study.html`): a return almost always goes back to exactly its matching call site, unlike a forward branch's direction, which this project separately measured as fundamentally unpredictable enough that *any* predictor (static or dynamic) net-regresses under this hardware's asymmetric misprediction cost.

Squash-safety (why push/pop commit in EX, not ID, even though the peek happens in ID): a bundle fully, validly decoded in ID is *not* guaranteed to be on the correct path — `ex_squash_idex` can still discard it one stage later if the bundle behind it in EX turns out to be an unpredicted-taken forward branch. By the time a bundle is latched into EX, it has survived every squash gate this design has; EX is therefore the only point where committing a persistent state mutation (a push or pop) is safe. The ID-stage peek carries none of this risk since it's a pure read with no mutation.

Target mismatch is a genuinely new case the existing `predicted_mispredict`/`baseline_redirect` pair couldn't express: both only ever compare *direction* (taken vs. not), which is trivially always 1 for `JALR`. A RAS-redirected return needs an explicit address compare (`quadra_ex.sv`'s `ras_target_mismatch`, against the `JALR` slot's own ALU result — the same real, fully-forwarded target `JALR`'s baseline already computes, `alu_result[bs]` since 2026-12-22's slot generalization, previously always `alu_result[3]` back when a lone branch was forced into slot 0) to catch the case where the RAS's peek is wrong (e.g. a non-standard program that mutates `ra` between call and return). Only squashes `ifid` (1 bundle), same as `predicted_mispredict` — nothing wrong-path has reached `idex` yet in the "was predicted" case either. Overflow (recursion deeper than 16): a counter tracks frames pushed beyond the physical array; peek is simply invalid while it's nonzero — deeper recursion loses the speedup until it unwinds back into range, never predicts incorrectly.

**Measured real RTL impact, full 16-kernel suite, before vs. after:** `rv_towers` 9,541 → 9,066 cycles (−475, −5.0%); `rv_multiply` 19,923 → 19,821 (−102); `rv_qsort`/`rv_rsort` −3 each; the five loop/C kernels with exactly one call each −1 each; the 7 kernels with no function calls unchanged. Total: **−588 cycles, 0 regressions** — an exact 1:1 match with the measured dynamic RAS-hit count (588), confirming every single predicted return saved exactly the expected 1 bundle and not one was wrong.

---

## Cross-reference

The baseline comparison core (`baseline/riscv-simple-sv`, `core/pipeline`) implements its own `branch_status` compare in a structurally similar way (combinational compare feeding a 2-bit status, per its `riscv_core.sv`) — useful as a working reference for the EX-stage branch-compare wiring in Section 4, independent of the open fetch-timing question above.
