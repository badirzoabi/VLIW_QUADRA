// =============================================================================
// quadra_mem_adapter.sv
//
// Unit-level verification adapter for rtl/quadra_mem.sv ALONE (not the full
// pipeline -- see verif/adapter/quadra_top_adapter.sv for that). Closes the
// coverage gap flagged in that adapter's header and in LOG.md: the top-level
// adapter does NOT instantiate the real quadra_mem.sv (it has no port-level
// memory interface at all, so there was nothing to tap), and instead
// reimplements its documented load_word semantics against external BFM
// ports -- meaning quadra_mem.sv's own Verilog (its internal byte array, its
// synchronous store write, its combinational load read) has never itself
// been exercised by any test.
//
// This adapter instantiates the real quadra_mem module UNMODIFIED and simply
// flattens its slot_ex_t-in / slot_wb_t-out struct-array ports into scalar
// per-slot signals a cocotb test can drive/observe directly -- no IF/ID/EX/
// WB involved, no instruction stream, just direct per-slot MEM-stage
// stimulus (address, store data, is_load/is_store, funct3) each cycle,
// exactly the fields slot_ex_t carries into the real MEM stage in the full
// pipeline (rtl/quadra_pkg.sv).
//
// Timing note (matches the real module's own always_comb/always_ff split):
// loads are read COMBINATIONALLY from whatever is already in mem[] at the
// time the inputs are presented -- a store presented in the same cycle as a
// load to the same address has NOT yet committed (stores are always_ff,
// landing at the next posedge), so that load reads the pre-store value.
// This is intentional and matches how the surrounding pipeline latches
// already serialize store-then-load access in rtl/quadra_top.sv -- it is
// not a hazard this adapter needs to hide.
// =============================================================================

import quadra_pkg::*;

module quadra_mem_adapter (
  input  logic        clk,
  input  logic        rst_n,

  input  logic        e_valid_0, e_valid_1, e_valid_2, e_valid_3,
  input  logic [4:0]  e_rd_addr_0, e_rd_addr_1, e_rd_addr_2, e_rd_addr_3,
  input  logic        e_reg_write_0, e_reg_write_1, e_reg_write_2, e_reg_write_3,
  input  logic [31:0] e_result_0, e_result_1, e_result_2, e_result_3,
  input  logic        e_is_load_0, e_is_load_1, e_is_load_2, e_is_load_3,
  input  logic        e_is_store_0, e_is_store_1, e_is_store_2, e_is_store_3,
  input  logic [31:0] e_store_data_0, e_store_data_1, e_store_data_2, e_store_data_3,
  input  logic [2:0]  e_funct3_0, e_funct3_1, e_funct3_2, e_funct3_3,

  output logic        w_valid_0, w_valid_1, w_valid_2, w_valid_3,
  output logic [4:0]  w_rd_addr_0, w_rd_addr_1, w_rd_addr_2, w_rd_addr_3,
  output logic        w_reg_write_0, w_reg_write_1, w_reg_write_2, w_reg_write_3,
  output logic [31:0] w_data_0, w_data_1, w_data_2, w_data_3
);

  slot_ex_t slot_e_c [NSLOT];
  slot_wb_t slot_w_c [NSLOT];

  always_comb begin
    slot_e_c[0] = '{valid: e_valid_0, rd_addr: e_rd_addr_0, reg_write: e_reg_write_0,
                     alu_class_fwd: 1'b0, result: e_result_0, is_load: e_is_load_0,
                     is_store: e_is_store_0, store_data: e_store_data_0, funct3: e_funct3_0};
    slot_e_c[1] = '{valid: e_valid_1, rd_addr: e_rd_addr_1, reg_write: e_reg_write_1,
                     alu_class_fwd: 1'b0, result: e_result_1, is_load: e_is_load_1,
                     is_store: e_is_store_1, store_data: e_store_data_1, funct3: e_funct3_1};
    slot_e_c[2] = '{valid: e_valid_2, rd_addr: e_rd_addr_2, reg_write: e_reg_write_2,
                     alu_class_fwd: 1'b0, result: e_result_2, is_load: e_is_load_2,
                     is_store: e_is_store_2, store_data: e_store_data_2, funct3: e_funct3_2};
    slot_e_c[3] = '{valid: e_valid_3, rd_addr: e_rd_addr_3, reg_write: e_reg_write_3,
                     alu_class_fwd: 1'b0, result: e_result_3, is_load: e_is_load_3,
                     is_store: e_is_store_3, store_data: e_store_data_3, funct3: e_funct3_3};
  end

  quadra_mem u_mem (
    .clk    (clk),
    .rst_n  (rst_n),
    .slot_e (slot_e_c),
    .slot_w (slot_w_c)
  );

  assign w_valid_0 = slot_w_c[0].valid; assign w_valid_1 = slot_w_c[1].valid;
  assign w_valid_2 = slot_w_c[2].valid; assign w_valid_3 = slot_w_c[3].valid;

  assign w_rd_addr_0 = slot_w_c[0].rd_addr; assign w_rd_addr_1 = slot_w_c[1].rd_addr;
  assign w_rd_addr_2 = slot_w_c[2].rd_addr; assign w_rd_addr_3 = slot_w_c[3].rd_addr;

  assign w_reg_write_0 = slot_w_c[0].reg_write; assign w_reg_write_1 = slot_w_c[1].reg_write;
  assign w_reg_write_2 = slot_w_c[2].reg_write; assign w_reg_write_3 = slot_w_c[3].reg_write;

  assign w_data_0 = slot_w_c[0].data; assign w_data_1 = slot_w_c[1].data;
  assign w_data_2 = slot_w_c[2].data; assign w_data_3 = slot_w_c[3].data;

endmodule : quadra_mem_adapter
