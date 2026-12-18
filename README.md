# QUADRA

**QU**ad-issue **A**rchitecture with **D**ependency-aware **R**ISC-V **A**ssembler

A custom VLIW (Very Long Instruction Word) processor built on top of the RISC-V instruction set, paired with a software packer/scheduler that turns ordinary sequential code into wide parallel instruction bundles.

## The idea

Modern superscalar processors spend a huge amount of hardware figuring out, at runtime, which instructions can safely run in parallel. VLIW machines take the opposite approach: the **software** decides what can run together ahead of time, and the **hardware** stays simple — it just executes whatever bundle it's handed, every slot, every cycle, no questions asked, with zero runtime hazard detection.

QUADRA explores that tradeoff hands-on, using plain RV32I as the base instruction set instead of inventing one from scratch. The project has two halves that have to agree with each other perfectly:

1. **The processor** — a RISC-V-based, 4-wide pipelined core that fetches and executes a *bundle* of four instructions per cycle instead of one.
2. **The packer** — a software tool that takes normal, sequential RV32I code, figures out which instructions are independent, and packs them into valid bundles — inserting NOPs wherever true parallelism isn't possible.

The full, frozen contract both halves are built against lives in [`SPEC.md`](SPEC.md) (and the same content as a per-block PDF set in [`spec/`](spec/)).

## Architecture overview

Each bundle is exactly **4 unmodified, standard 32-bit RV32I instruction words**, 16-byte aligned — no new encoding, no compression, just plain RV32I scheduled into groups of 4 by the packer. Every slot is bound **positionally** to one instance of each per-slot resource:

| Slot | ALU | RF read ports | RF write port | Data-Mem port |
|---|---|---|---|---|
| 0 | ALU0 | R0, R1 | W0 | M0 |
| 1 | ALU1 | R2, R3 | W1 | M1 |
| 2 | ALU2 | R4, R5 | W2 | M2 |
| 3 | ALU3 | R6, R7 | W3 | M3 |

There are 4 ALUs total — not 4 ALUs plus separate address adders; a MEM-class slot reuses its own slot's ALU to compute `base + offset`. Any slot can hold an ALU-class or MEM-class instruction; a branch/jump, when present, is always alone in slot 0, with slots 1–3 forced to NOP.

The pipeline is a straightforward 5-stage **IF · ID · EX · MEM · WB**, with `MEM→EX` / `WB→EX` forwarding and a `WB→D` same-cycle register-file bypass. A small ID-stage predictor adder gives backward (loop-closing) conditional branches a 1-cycle-early redirect on the common case, falling back to the same 2-bundle squash as everything else on the rare misprediction — see `SPEC.md` §8 for the full protocol.

The hardware does **no** dynamic scheduling, and almost no dynamic hazard detection — it trusts the packer for everything except one case: `quadra_mem.sv` has a real byte-range-aware store-to-load forwarding network plus per-byte store-priority logic, so same-bundle store/store and store/load memory hazards are resolved at runtime regardless of address (2026-12-18). The packer is still responsible for every other invariant, plus the one memory ordering hardware can't give correct results for (a load scheduled before a possibly-aliasing store) — see `SPEC.md` §7 for the complete list.

## The packer/scheduler

The packer ([`packer/`](packer/), Python) is a standalone tool that:

- Parses sequential RV32I instructions.
- Builds a dependency graph (RAW / WAR / WAW on registers, plus one conservative memory-address check: a store may not join a bundle that already has an earlier-slot load to a possibly-aliasing address — the one hazard hardware can't resolve itself).
- Greedily schedules instructions into 4-wide bundles, strictly oldest-in-program-order first, with a 4-instruction lookahead window — respecting per-resource limits and cross-bundle latency (1 bundle for ALU/MUL/BRANCH, 2 for LOAD).
- Forces every branch/jump alone into slot 0 of its own bundle.
- Fills any slot it can't use with a NOP, and recomputes all PC-relative immediates against final, post-packing addresses.
- Emits the final, 16-byte-aligned bundle stream the processor's instruction memory loads.

Validated by its own pytest + hypothesis (property-based) test suite — see [`reports/packer_test_report.html`](reports/packer_test_report.html).

## Verification

There is **no** software reference/golden model in this project — performance and correctness comparisons happen directly against real RTL, not an earlier cycle-approximate simulation:

- **RTL** ([`rtl/`](rtl/)) — the full pipeline in SystemVerilog, lint-clean on Verilator.
- **Testbenches** ([`verif/`](verif/)) — cocotb-based, written straight from `SPEC.md` without looking at the RTL, so the tests aren't shaped by the implementation's own assumptions; later run against the actual RTL and the packer's real output as an integration check.
- **Baseline comparison core** ([`baseline/riscv-simple-sv`](baseline/riscv-simple-sv), a git submodule pointing at [`tilk/riscv-simple-sv`](https://github.com/tilk/riscv-simple-sv), BSD-3-Clause) — a standard 5-stage pipelined RV32I core, validated 37/37 on its RV32I ISA test suite (see [`reports/baseline_test_report.html`](reports/baseline_test_report.html)). QUADRA's RTL is benchmarked against this core's own Verilator flow (cycle count / IPC on vector add, dot product, FIR, matrix multiply) to satisfy the project's "compare against a standard pipelined RISC-V processor" requirement.

Known spec bugs/gaps found during this process — and whether each has been fixed — are tracked in [`BUGS.md`](BUGS.md).

The full build process (spec → RTL/verification/packer built blind from each other → triage) is documented in [`work PLAN.txt`](work%20PLAN.txt).

## Stretch goals: making it a real custom ISA, not just RISC-V in groups

The baseline above reuses plain RISC-V instructions arranged into fixed-width bundles. Two further extensions are planned to turn this into a genuinely custom VLIW instruction format, beyond this build's current scope:

- **Variable-length bundles ("stop bits").** Instead of always issuing a fixed 4-slot bundle (padded with wasted NOPs when fewer than 4 independent operations exist), each instruction carries a bit marking whether it's the last one in its bundle. This makes bundles only as wide as the available parallelism, shrinking code size and instruction-memory traffic.
- **Cross-slot long immediates.** A single instruction slot doesn't have room for a large constant. This extension lets one slot act as a pure data word that an adjacent instruction's slot uses as its immediate operand, allowing a full-width constant to be built in a single cycle instead of two separate instructions.

## Goals of the project

- Understand instruction-level parallelism from both the hardware and the compiler/toolchain side.
- Design and verify a non-trivial RTL core from scratch, built from an implementation-ready spec rather than ad hoc.
- Build real scheduling/dependency-analysis software, not just RTL.
- Practice a full verification methodology: testbenches written independently from the spec, an RTL-level integration check between the packer's actual output and the hardware, and a cycle-accurate comparison against a standard pipelined baseline core.
