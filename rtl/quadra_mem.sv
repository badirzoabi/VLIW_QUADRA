// =============================================================================
// quadra_mem.sv
//
// MEM -- Memory (Section 5).
//
// 4 generic read/write Data-Memory ports (M0-M3), positionally bound to
// slots 0-3 (Section 0), each independently configured per cycle as load
// or store from that slot's decoded opcode. Address comes from that
// slot's own ALU (already computed in EX, Section 4); there are no
// separate address-adder units.
//
// Intra-bundle memory-hazard resolution -- a hardware/software split
// (updated 2026-12-18, LOG.md; see packer/packer/hazards.py):
//   - WAW (two+ stores to overlapping/identical bytes, same bundle):
//     HARDWARE-RESOLVED. The store loop below applies in fixed slot
//     order 0..3, one synchronous process, per-BYTE non-blocking
//     assignment -- Verilog's "last NBA to a given array element wins"
//     semantics mean the highest-slot-index (= latest-in-program-order)
//     store's byte always wins per touched byte, even under partial
//     overlap. This was already true by construction; it is now a
//     documented, tested guarantee instead of an accidental "don't care".
//   - RAW (a load in the same bundle as an earlier-slot store to an
//     overlapping address): HARDWARE-RESOLVED, by resolve_byte() below --
//     a genuine store-to-load forwarding network, byte-range aware
//     (handles partial sub-word overlap, not just exact-address match),
//     scanning only slots *older* than the requesting load (lower slot
//     index = earlier in program order, Section 1).
//   - WAR (a load in the same bundle as a LATER-slot store to an
//     overlapping address): this module's own slot_w OUTPUT WIRE is
//     write-first/write-through if probed directly with no downstream
//     register (`mem[]` is a plain array: synchronous NBA write,
//     combinational read of the same storage) -- a prior version of this
//     comment concluded from that wire-level fact alone that the load
//     sees the same-cycle store's new data and called this a real
//     hazard. That conclusion was WRONG (2026-12-20, LOG.md): verified
//     through the real downstream MEM/WB pipeline register instead
//     (verif/cocotb/test_mem.py's test_same_bundle_war_* tests -- exact-
//     address, partial-byte-overlap, and WAR-combined-with-WAW, all
//     passing), the value actually latched is the PRE-bundle one. Why:
//     this module's own store-commit always_ff and the downstream
//     MEM/WB register's always_ff are both triggered by the SAME posedge
//     and both compute their next value from PRE-edge signals, before
//     mem[]'s NBA write ever applies -- the write-through behavior the
//     bare wire shows only appears in a later delta-cycle, after both
//     registers have already captured. Relaxed 2026-12-21 (LOG.md;
//     reports/mem_war_relaxation_study.html): has_bundle_conflict() in
//     packer/packer/hazards.py no longer restricts memory ordering at all
//     (register conflicts only) -- every same-bundle load/store pairing,
//     in any slot order, is hardware-resolved per the nearest-preceding-
//     store-wins forwarding rule below. Exhaustively checked by the
//     16-pattern x 4-aliasing-degree RTL matrix in
//     verif/cocotb/test_mem_bundle_matrix.py (64/64 passing).
//
// SPEC.md specifies the 4 ports only as an interface; the byte-addressed
// array here is a self-contained behavioural stand-in for lint/elaboration
// purposes, not a spec requirement.
// =============================================================================

import quadra_pkg::*;

module quadra_mem #(
  parameter int MEM_BYTES = 65536
) (
  input  logic      clk,
  input  logic      rst_n,

  input  slot_ex_t  slot_e [NSLOT],   // from EX/MEM latch
  output slot_wb_t  slot_w [NSLOT]    // to MEM/WB latch
);

  localparam int AW = $clog2(MEM_BYTES);

  logic [7:0] mem [MEM_BYTES];

  // Access width in bytes for a given load/store funct3 (LB/SB=1,
  // LH/SH=2, LW/SW=4 -- LBU/LHU share the load-only funct3 codes 100/101,
  // same widths as LB/LH).
  function automatic int mem_size_bytes(logic [2:0] funct3);
    unique case (funct3)
      3'b000, 3'b100: mem_size_bytes = 1;
      3'b001, 3'b101: mem_size_bytes = 2;
      default:        mem_size_bytes = 4;
    endcase
  endfunction

  // Resolve one byte for a load issued by `requesting_slot`: scan every
  // *older* slot (s < requesting_slot, i.e. earlier in program order,
  // Section 1) for a store whose byte range covers this address; the
  // nearest (highest-index) such store wins (ascending scan + overwrite-
  // on-match naturally implements "last/nearest match wins", same trick
  // the store-commit loop below relies on). No match -> fall back to the
  // pre-bundle array value. This is the store-to-load forwarding network
  // described in the file header: byte-range aware, so a load that only
  // partially overlaps an earlier store's bytes gets a correct per-byte
  // merge of forwarded and stale-array bytes.
  //
  // Wraparound-safe (fixed 2026-12-21, LOG.md): `b` arrives here already
  // able to exceed MEM_BYTES-1 (load_word_fwd below adds 0..3 to an
  // AW-bit-truncated base), and a store's own address can likewise sit
  // near the top of the address space. The requesting byte and every
  // byte a candidate store touches are each wrapped to AW bits
  // independently and compared for exact equality -- not a `>=`/`<`
  // range check against an only-once-wrapped base -- so a load or store
  // (or both) whose access straddles the MEM_BYTES boundary still finds
  // every real match. A naive "wrap `b` alone, keep the range check"
  // fix would still miss the case where the *store* straddles the
  // boundary (its touched bytes aren't a contiguous range once wrapped).
  function automatic logic [7:0] resolve_byte(
    logic [31:0] b,
    int          requesting_slot,
    slot_ex_t    slot_e_in [NSLOT]
  );
    logic [AW-1:0] bw;
    logic [31:0]   sa;
    logic [31:0]   cand;
    int            ssz;
    bw = b[AW-1:0];
    resolve_byte = mem[bw];
    for (int s = 0; s < requesting_slot; s++) begin
      if (slot_e_in[s].is_store) begin
        sa  = 32'(slot_e_in[s].result[AW-1:0]);
        ssz = mem_size_bytes(slot_e_in[s].funct3);
        for (int o = 0; o < ssz; o++) begin
          cand = sa + 32'(o);
          if (cand[AW-1:0] == bw) begin
            resolve_byte = slot_e_in[s].store_data[8*o +: 8];
          end
        end
      end
    end
  endfunction

  // ---- combinational load read, one per port (M0-M3), forwarding-aware ----
  function automatic logic [XLEN-1:0] load_word_fwd(
    int          requesting_slot,
    logic [31:0] addr,
    logic [2:0]  funct3,
    slot_ex_t    slot_e_in [NSLOT]
  );
    logic [AW-1:0] a;
    logic [31:0]   raw;
    a   = addr[AW-1:0];
    raw = {resolve_byte(32'(a) + 3, requesting_slot, slot_e_in),
           resolve_byte(32'(a) + 2, requesting_slot, slot_e_in),
           resolve_byte(32'(a) + 1, requesting_slot, slot_e_in),
           resolve_byte(32'(a),     requesting_slot, slot_e_in)};
    unique case (funct3)
      3'b000:  load_word_fwd = {{24{raw[7]}},  raw[7:0]};   // LB  (sign-extend)
      3'b001:  load_word_fwd = {{16{raw[15]}}, raw[15:0]};  // LH  (sign-extend)
      3'b010:  load_word_fwd = raw;                          // LW
      3'b100:  load_word_fwd = {24'b0, raw[7:0]};            // LBU
      3'b101:  load_word_fwd = {16'b0, raw[15:0]};           // LHU
      default: load_word_fwd = raw;
    endcase
  endfunction

  // ---- synchronous store writes, all 4 ports in one process to avoid
  //      multi-driver conflicts on the shared array. Per-byte, fixed
  //      slot-order (0..3) non-blocking assignment: when two+ stores in
  //      the same bundle touch the same byte, Verilog's "last NBA to a
  //      variable wins" semantics make the highest-slot-index (latest in
  //      program order, Section 1) store's byte the one that commits --
  //      the correct WAW resolution, now a documented guarantee (see the
  //      file header), not an accidental don't-care ----
  //
  // Wraparound-safe (fixed 2026-12-21, LOG.md, alongside resolve_byte
  // above): `a` is truncated to AW bits, but `a+1`/`a+2`/`a+3` are
  // self-determined expressions that SystemVerilog evaluates at (at
  // least) 32 bits -- for `a` near MEM_BYTES-1 those sums exceed
  // MEM_BYTES-1 without re-truncation, and an out-of-range index into
  // `mem[MEM_BYTES]` silently drops that byte's write instead of
  // wrapping it. Each extra byte's index is now explicitly re-truncated
  // to AW bits.
  always_ff @(posedge clk) begin
    for (int s = 0; s < NSLOT; s++) begin
      if (slot_e[s].is_store) begin
        logic [AW-1:0] a;
        logic [31:0]   a1, a2, a3;
        a  = slot_e[s].result[AW-1:0];
        a1 = 32'(a) + 32'd1;
        a2 = 32'(a) + 32'd2;
        a3 = 32'(a) + 32'd3;
        unique case (slot_e[s].funct3)
          3'b000: begin // SB
            mem[a] <= slot_e[s].store_data[7:0];
          end
          3'b001: begin // SH
            mem[a]            <= slot_e[s].store_data[7:0];
            mem[a1[AW-1:0]]   <= slot_e[s].store_data[15:8];
          end
          3'b010: begin // SW
            mem[a]            <= slot_e[s].store_data[7:0];
            mem[a1[AW-1:0]]   <= slot_e[s].store_data[15:8];
            mem[a2[AW-1:0]]   <= slot_e[s].store_data[23:16];
            mem[a3[AW-1:0]]   <= slot_e[s].store_data[31:24];
          end
          default: ;
        endcase
      end
    end
  end

  // ---- per-port result into the MEM/WB latch ----
  // Load latency = 2 cycles total: address computed in EX, data available
  // at the end of this MEM stage (Section 5), i.e. ready for the MEM/WB
  // latch. ALU-class results pass through unchanged (Section 4: "WB->EX
  // forward... ALU results passed through unchanged"). Each load's own
  // slot index `s` is passed to load_word_fwd so it only ever forwards
  // from an *older* same-bundle store (lower slot index) -- see
  // resolve_byte above.
  always_comb begin
    for (int s = 0; s < NSLOT; s++) begin
      slot_w[s].valid     = slot_e[s].valid;
      slot_w[s].rd_addr   = slot_e[s].rd_addr;
      slot_w[s].reg_write = slot_e[s].reg_write;
      slot_w[s].data      = slot_e[s].is_load
                             ? load_word_fwd(s, slot_e[s].result, slot_e[s].funct3, slot_e)
                             : slot_e[s].result;
    end
  end

endmodule : quadra_mem
