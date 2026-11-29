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
// Per Section 5: "no same-cycle cross-port address comparison at all --
// no extra comparator hardware, no read-first/write-first mux." The
// packer guarantees no two memory-class slots in a bundle alias
// (Section 5 / Section 7 invariant 6); if that contract were ever
// violated, behavior here is intentionally don't-care (the 4 stores
// below simply apply in fixed slot order 0..3 within one synchronous
// process -- deterministic in simulation, but not a hazard check).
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

  // ---- combinational load read, one per port (M0-M3) ----
  function automatic logic [XLEN-1:0] load_word(logic [XLEN-1:0] addr, logic [2:0] funct3);
    logic [AW-1:0] a;
    logic [31:0]   raw;
    a   = addr[AW-1:0];
    raw = {mem[a+3], mem[a+2], mem[a+1], mem[a]};
    unique case (funct3)
      3'b000:  load_word = {{24{raw[7]}},  raw[7:0]};   // LB  (sign-extend)
      3'b001:  load_word = {{16{raw[15]}}, raw[15:0]};  // LH  (sign-extend)
      3'b010:  load_word = raw;                          // LW
      3'b100:  load_word = {24'b0, raw[7:0]};            // LBU
      3'b101:  load_word = {16'b0, raw[15:0]};           // LHU
      default: load_word = raw;
    endcase
  endfunction

  // ---- synchronous store writes, all 4 ports in one process to avoid
  //      multi-driver conflicts on the shared array (Section 5: no
  //      hardware hazard check -- fixed slot-order resolution is simply
  //      one legal "don't care" outcome if the packer contract is ever
  //      violated) ----
  always_ff @(posedge clk) begin
    for (int s = 0; s < NSLOT; s++) begin
      if (slot_e[s].is_store) begin
        logic [AW-1:0] a;
        a = slot_e[s].result[AW-1:0];
        unique case (slot_e[s].funct3)
          3'b000: begin // SB
            mem[a]   <= slot_e[s].store_data[7:0];
          end
          3'b001: begin // SH
            mem[a]   <= slot_e[s].store_data[7:0];
            mem[a+1] <= slot_e[s].store_data[15:8];
          end
          3'b010: begin // SW
            mem[a]   <= slot_e[s].store_data[7:0];
            mem[a+1] <= slot_e[s].store_data[15:8];
            mem[a+2] <= slot_e[s].store_data[23:16];
            mem[a+3] <= slot_e[s].store_data[31:24];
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
  // forward... ALU results passed through unchanged").
  always_comb begin
    for (int s = 0; s < NSLOT; s++) begin
      slot_w[s].valid     = slot_e[s].valid;
      slot_w[s].rd_addr   = slot_e[s].rd_addr;
      slot_w[s].reg_write = slot_e[s].reg_write;
      slot_w[s].data      = slot_e[s].is_load ? load_word(slot_e[s].result, slot_e[s].funct3)
                                               : slot_e[s].result;
    end
  end

endmodule : quadra_mem
