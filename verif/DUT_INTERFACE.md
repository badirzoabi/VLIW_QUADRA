# QUADRA DUT Interface Contract (assumed by Verification, Part 1)

**Status:** This file documents the top-level port list and signal semantics that the
testbenches in `verif/cocotb/` and `verif/sva/` are written against. It was derived
*strictly* from `SPEC.md` — no RTL was read while writing it (the Chip Designer agent's
work was off-limits for this pass). Where SPEC.md does not literally name a top-level
port (e.g. it describes "Data-Memory" abstractly, not a port list), the port is my own,
clearly-flagged inference, and is called out below. When the real RTL lands, this file
is the thing to diff against: either the RTL's ports match (possibly via a thin adapter/
wrapper module for the `dbg_*` signals), or we've found a genuine mismatch worth discussing
with the Chip Designer.

Top module name assumed: `quadra_top`.

## Clock / reset

| Signal | Dir | Width | Notes |
|---|---|---|---|
| `clk` | in | 1 | Rising-edge. All stages advance on `posedge clk`. |
| `rst_n` | in | 1 | **Asynchronous**, active-low. While low: `PC <= 0`, all pipeline latches cleared to a bubble (equivalent to an all-NOP bundle with all valid/WB bits deasserted). Originally assumed *synchronous* here (SPEC.md didn't define reset at all at the time); Phase 3 integration triage found the as-built RTL uses `always_ff @(posedge clk or negedge rst_n)` (asynchronous), and SPEC.md's "Clocking & reset" note now states this explicitly. The cocotb harness's own reset sequence (hold low 2-4 cycles, then raise, never asserting mid-cycle) is unaffected by this correction — it was already conservative enough to work under either polarity. |

## IF — instruction memory interface (SPEC.md §2)

| Signal | Dir | Width | Notes |
|---|---|---|---|
| `if_addr` | out | 32 | = current `PC`. Always 16-byte aligned (`if_addr[3:0] == 0`). Combinational function of `PC` register. |
| `if_data` | in | 128 | Combinational response to `if_addr`, same cycle ("single-cycle combinational read" per spec). Word layout: slot0 = `if_data[31:0]`, slot1 = `if_data[63:32]`, slot2 = `if_data[95:64]`, slot3 = `if_data[127:96]`. |

Next-PC mux priority, directly from §2 (highest first): `id_predicted_target` (ID-stage backward-branch predictor, §8) > `ex_branch_target` (EX-stage resolved/confirmed redirect, §8/§4) > `PC+16` default. These two redirect sources are **not** top-level ports — they are internal to the core — but their effect is observed externally through the `if_addr` sequence over time, which is how the branch-flush tests verify timing without needing internal visibility.

## MEM — data memory interface (SPEC.md §5)

This is the stub's (`verif/stub/quadra_stub.sv`) and the generic DUT-interface
contract's own data-memory ports. `verif/adapter/quadra_top_adapter.sv` no
longer implements this sub-interface (2026-12-19, LOG.md): it instantiates
the real `rtl/quadra_mem.sv` directly, which has no port-level memory
interface of its own (see that file's header) -- `verif/cocotb/harness.py`
seeds/checks its internal array through a hierarchical reference instead.
The table below still describes the stub's ports and remains the contract
any *other* DUT wrapper (should one be written later) would need to expose
if it chooses the external-port-model approach instead.

4 independent generic R/W ports, one per slot, flattened (no SV unpacked port arrays, for toolchain portability):

| Signal | Dir | Width | Notes |
|---|---|---|---|
| `dmem_addr_i` (i=0..3) | out | 32 | = `ALU_i`'s EX-stage output for a MEM-class slot (`base + offset`). Don't-care when slot `i` is not a MEM-class op this cycle. |
| `dmem_wdata_i` | out | 32 | = `R(2i+1)` (store-data register, already forwarded through `MEM→EX`/`WB→EX` like any operand) for a store; don't-care for a load. |
| `dmem_we_i` | out | 1 | Write enable — asserted exactly when slot `i` is a store this cycle. |
| `dmem_re_i` | out | 1 | Read enable — asserted exactly when slot `i` is a load this cycle. **Not explicitly named in SPEC.md** (the spec only says "read/write control ... from slot i's decode") — added so the testbench can distinguish "no access" from "load of address 0", and so SVA can check the packer's non-aliasing contract (§5/§7.6) without guessing from address 0 being a legitimate address. |
| `dmem_rdata_i` | in | 32 | Combinational read response to `dmem_addr_i`/`dmem_re_i`, same cycle. Originally a derivation from the "2 cycles ... forwarded via WB→EX" wording rather than a literal statement (flagged as a spec gap at the time). Phase 3 integration triage confirmed this derivation was exactly right: the as-built `quadra_mem.sv` reads combinationally (`always_comb`), and SPEC.md §5 now says so explicitly. |
| `dmem_swidth_i` | out | 3 | Store access width in bytes (`1`/`2`/`4` for `SB`/`SH`/`SW`, from slot `i`'s `funct3` — same mapping as `quadra_mem.sv`'s own `mem_size_bytes()`). Don't-care unless `dmem_we_i` is asserted. **Not in SPEC.md at all** — added in `verif/adapter/quadra_top_adapter.sv` (BUG-006, BUGS.md) because the full-pipeline verification adapter's own data-memory model has no internal byte-addressable array to fall back on (unlike `quadra_mem.sv` itself) and needs this to know how many bytes of a store to actually commit at the store's exact, possibly-unaligned address, instead of guessing a full word. |

Same-address collision across ports in the same cycle (one or more being a write) is a **packer-trusted invariant** (§5, §7.6) — hardware does no checking. Our directed/random tests therefore never generate colliding addresses in the same bundle (that would be testing undefined behavior); the SVA file includes a monitor assertion that *would* fire if the testbench itself ever produced such a collision (a self-check on the stimulus generator, not a DUT correctness check), plus a would-be check if the DUT is later found to add a comparator (it should not).

## WB — architectural-state visibility (SPEC.md §6)

SPEC.md names `W0`–`W3` as write ports into the register file but the register file itself
has no external port (it's purely internal state). To make WB-stage correctness and the
`WB→D`/`MEM→EX`/`WB→EX` forwarding timing *observable* from outside the DUT (required for
any verification at all), two complementary observation strategies are used:

1. **Primary (no interface assumption beyond the above):** every directed test that cares
   about a computed/forwarded value routes it to a register that is later stored to data
   memory with a `SW`, and checks `dmem_*` traffic. This works against *any* RTL that
   satisfies SPEC.md, with zero extra ports assumed.
2. **Secondary, debug-only (flagged assumption):** for tests where (1) would be awkward
   (e.g. checking that a write to `x0` is suppressed, or checking exact per-cycle WB timing
   independent of a later load-use chain), the testbenches also drive/check a set of
   debug mirror ports, on the theory that any correct RTL implementation of §6 has these
   values on internal wires already and exposing them costs nothing functionally:

   | Signal | Dir | Width | Notes |
   |---|---|---|---|
   | `dbg_wb_valid_i` (i=0..3) | out | 1 | = "`WB[i].valid`" per §3's own pseudocode notation. |
   | `dbg_wb_rd_i` | out | 5 | = `WB[i].rd`. |
   | `dbg_wb_data_i` | out | 32 | = `WB[i].data`. |
   | `dbg_branch_taken` | out | 1 | EX-stage resolved `branch_taken` (§8 baseline / confirm). |
   | `dbg_branch_target` | out | 32 | EX-stage resolved `branch_target` (`ALU3`, §4/§8). |
   | `dbg_id_predict_valid` | out | 1 | Asserted the cycle ID recognizes a backward `Bxx` and fires the predictor (§8). |
   | `dbg_id_predict_target` | out | 32 | `id_predicted_target` (§8), valid when `dbg_id_predict_valid`. |

   **If the real RTL does not expose these, a thin wrapper that taps the equivalent
   internal wires will be needed before these specific checks can run; every test that
   depends only on strategy (1) needs no such wrapper.** This is called out again in the
   final report.

## Encoding assumed for all stimulus (SPEC.md §1)

- Every bundle = 4 raw 32-bit RV32I words, `if_data[31:0]`=slot0 ... `if_data[127:96]`=slot3.
- NOP = `ADDI x0,x0,0` = `0x00000013`.
- Lone branch/jump bundle: slot0 = the branch/jump, slots 1-3 = NOP.
- PC-relative immediates (`AUIPC`,`JAL`) resolved against the instruction's own byte address, `bundle_base + 4*slot_index`.
