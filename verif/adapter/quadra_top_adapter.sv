// =============================================================================
// quadra_top_adapter.sv
//
// Thin verification adapter: wires the REAL Chip Designer per-stage modules
// (rtl/quadra_if.sv, quadra_id.sv, quadra_regfile.sv, quadra_ex.sv,
// quadra_wb.sv -- unmodified, same wiring as rtl/quadra_top.sv) to the
// external port interface verif/DUT_INTERFACE.md and verif/cocotb assume,
// so the existing testbenches can run against the real RTL instead of
// verif/stub/quadra_stub.sv. Port list and every signal name match the stub
// exactly, so no test file needs to change to point at this adapter.
//
// Two deliberate deviations from a literal transparent passthrough, both
// forced by how rtl/quadra_top.sv was built (self-contained behavioral
// memories with no port-level interface) -- see LOG.md:
//
//  1. IF: rtl/quadra_if.sv already separates PC/mux logic from memory --
//     it takes if_addr as an output and leaves the actual instruction
//     array to the integrator (rtl/quadra_top.sv's own header says so).
//     This adapter just routes if_addr out / if_data in as real ports
//     instead of rtl/quadra_top.sv's internal $readmemh array. Zero
//     semantic deviation: quadra_if's RTL runs completely unmodified.
//
//  2. MEM: rtl/quadra_mem.sv, unlike quadra_if, bakes its own internal
//     byte-addressable array directly into the module with NO address/
//     data ports at all -- there is nothing to tap or pass through.
//     verif/cocotb's harness.py is itself the data-memory BFM (an
//     external Python dict driving dmem_rdata_*, capturing
//     dmem_we_*/dmem_wdata_* on writes), so this adapter does NOT
//     instantiate rtl/quadra_mem.sv. It reimplements that file's
//     documented combinational semantics (load_word's per-funct3 sign
//     extension -- same cases, same priority) directly against the
//     dmem_rdata_* input ports instead of quadra_mem's internal array.
//     rtl/quadra_mem.sv's own Verilog is therefore NOT exercised by this
//     full-pipeline verification path -- it's covered separately, in
//     isolation, by verif/adapter/quadra_mem_adapter.sv +
//     verif/cocotb/test_mem_adapter.py (see LOG.md), which instantiate
//     the real module directly and drive its slot_e/slot_w ports without
//     going through IF/ID/EX/WB at all.
//
//     BUG-006 (BUGS.md) follow-up: the external dmem_* ports as originally
//     defined here carry no load/store width, so harness.py's dmem BFM
//     could not replicate quadra_mem.sv's byte-exact semantics for a
//     sub-word access at a non-word-aligned address -- only word-aligned
//     loads/stores happened to work. Reads were fixed by making the BFM's
//     read genuinely byte-addressable (no address rounding needed, since
//     load_word() below already assumes raw[7:0]/[15:0] is the exact
//     requested byte/halfword, same as quadra_mem.sv's own `raw`). Stores
//     need the store's width to know how many bytes to touch at the exact
//     address (quadra_mem.sv's own per-funct3 case in its synchronous
//     write block) -- dmem_swidth_* (added below) carries exactly that,
//     reusing the same mem_size_bytes() encoding quadra_mem.sv already
//     uses internally.
//
// Every other adapter signal is either a real port already on
// quadra_if/quadra_id/quadra_wb, or a direct hierarchical reference (XMR)
// into the unmodified quadra_ex instance for two wires SPEC.md's EX
// section never asked to be externally visible (branch_taken,
// alu_result[3]) but that this verification setup needs for observability.
// =============================================================================

import quadra_pkg::*;

module quadra_top_adapter (
  input  logic         clk,
  input  logic         rst_n,

  output logic [31:0]  if_addr,
  input  logic [127:0] if_data,

  output logic [31:0]  dmem_addr_0, dmem_addr_1, dmem_addr_2, dmem_addr_3,
  output logic [31:0]  dmem_wdata_0, dmem_wdata_1, dmem_wdata_2, dmem_wdata_3,
  output logic         dmem_we_0, dmem_we_1, dmem_we_2, dmem_we_3,
  output logic         dmem_re_0, dmem_re_1, dmem_re_2, dmem_re_3,
  output logic [2:0]   dmem_swidth_0, dmem_swidth_1, dmem_swidth_2, dmem_swidth_3,
  input  logic [31:0]  dmem_rdata_0, dmem_rdata_1, dmem_rdata_2, dmem_rdata_3,

  output logic         dbg_wb_valid_0, dbg_wb_valid_1, dbg_wb_valid_2, dbg_wb_valid_3,
  output logic [4:0]   dbg_wb_rd_0, dbg_wb_rd_1, dbg_wb_rd_2, dbg_wb_rd_3,
  output logic [31:0]  dbg_wb_data_0, dbg_wb_data_1, dbg_wb_data_2, dbg_wb_data_3,

  output logic         dbg_branch_taken,
  output logic [31:0]  dbg_branch_target,
  output logic         dbg_id_predict_valid,
  output logic [31:0]  dbg_id_predict_target
);

  // ===================================================================
  // IF  (rtl/quadra_if.sv, unmodified)
  // ===================================================================
  logic [XLEN-1:0] if_pc_q;

  logic            id_predict_valid;
  logic [XLEN-1:0] id_predicted_target;
  logic            ex_redirect_valid;
  logic [XLEN-1:0] ex_redirect_target;

  quadra_if u_if (
    .clk                 (clk),
    .rst_n               (rst_n),
    .id_predict_valid    (id_predict_valid),
    .id_predicted_target (id_predicted_target),
    .ex_redirect_valid   (ex_redirect_valid),
    .ex_redirect_target  (ex_redirect_target),
    .pc_q                (if_pc_q),
    .if_addr             (if_addr)
  );

  logic [XLEN-1:0] if_words [NSLOT];
  assign if_words[0] = if_data[31:0];
  assign if_words[1] = if_data[63:32];
  assign if_words[2] = if_data[95:64];
  assign if_words[3] = if_data[127:96];

  // ===================================================================
  // IF/ID pipeline register (identical to rtl/quadra_top.sv)
  // ===================================================================
  logic ex_squash_ifid;
  logic ifid_squash;
  assign ifid_squash = id_predict_valid || ex_squash_ifid;

  logic [XLEN-1:0] ifid_pc_q;
  logic [XLEN-1:0] ifid_words_q [NSLOT];

  always_ff @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      ifid_pc_q <= RESET_PC;
      for (int s = 0; s < NSLOT; s++) ifid_words_q[s] <= NOP_INSTR;
    end else begin
      ifid_pc_q <= if_pc_q;
      for (int s = 0; s < NSLOT; s++) begin
        ifid_words_q[s] <= ifid_squash ? NOP_INSTR : if_words[s];
      end
    end
  end

  // ===================================================================
  // ID  (rtl/quadra_id.sv + rtl/quadra_regfile.sv, unmodified)
  // ===================================================================
  logic [4:0]      raddr [2*NSLOT];
  logic [XLEN-1:0] rdata [2*NSLOT];

  logic            wb_en   [NSLOT];
  logic [4:0]      wb_rd   [NSLOT];
  logic [XLEN-1:0] wb_data [NSLOT];

  slot_dec_t    slot_d_c [NSLOT];
  bundle_ctrl_t bundle_ctrl_c;

  logic            ras_peek_valid;
  logic [XLEN-1:0] ras_peek_target;
  logic            ras_push_valid;
  logic [XLEN-1:0] ras_push_addr;
  logic            ras_pop_valid;

  quadra_id u_id (
    .bundle_pc           (ifid_pc_q),
    .words               (ifid_words_q),
    .raddr               (raddr),
    .rdata               (rdata),
    .wb_valid            (wb_en),
    .wb_rd               (wb_rd),
    .wb_data             (wb_data),
    .slot_d              (slot_d_c),
    .bundle_ctrl         (bundle_ctrl_c),
    .id_predict_valid    (id_predict_valid),
    .id_predicted_target (id_predicted_target),
    .ras_peek_valid      (ras_peek_valid),
    .ras_peek_target     (ras_peek_target)
  );

  quadra_ras u_ras (
    .clk          (clk),
    .rst_n        (rst_n),
    .peek_valid   (ras_peek_valid),
    .peek_target  (ras_peek_target),
    .push_valid   (ras_push_valid),
    .push_addr    (ras_push_addr),
    .pop_valid    (ras_pop_valid)
  );

  quadra_regfile u_rf (
    .clk   (clk),
    .rst_n (rst_n),
    .raddr (raddr),
    .rdata (rdata),
    .wen   (wb_en),
    .waddr (wb_rd),
    .wdata (wb_data)
  );

  assign dbg_id_predict_valid  = id_predict_valid;
  assign dbg_id_predict_target = id_predicted_target;

  // ===================================================================
  // ID/EX pipeline register (identical to rtl/quadra_top.sv)
  // ===================================================================
  logic ex_squash_idex;

  slot_dec_t    idex_slot_q [NSLOT];
  bundle_ctrl_t idex_bctrl_q;

  always_ff @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      for (int s = 0; s < NSLOT; s++) idex_slot_q[s] <= '0;
      idex_bctrl_q <= '0;
    end else if (ex_squash_idex) begin
      for (int s = 0; s < NSLOT; s++) idex_slot_q[s] <= '0;
      idex_bctrl_q <= '0;
    end else begin
      idex_slot_q  <= slot_d_c;
      idex_bctrl_q <= bundle_ctrl_c;
    end
  end

  // ===================================================================
  // EX  (rtl/quadra_ex.sv, unmodified)
  // ===================================================================
  slot_ex_t exmem_q [NSLOT];
  slot_wb_t memwb_q [NSLOT];

  slot_ex_t slot_e_c [NSLOT];

  quadra_ex u_ex (
    .slot_d              (idex_slot_q),
    .bundle_ctrl         (idex_bctrl_q),
    .mem_fwd             (exmem_q),
    .wb_fwd              (memwb_q),
    .slot_e              (slot_e_c),
    .ex_squash_ifid      (ex_squash_ifid),
    .ex_squash_idex      (ex_squash_idex),
    .ex_redirect_valid   (ex_redirect_valid),
    .ex_redirect_target  (ex_redirect_target),
    .ras_push_valid      (ras_push_valid),
    .ras_push_addr       (ras_push_addr),
    .ras_pop_valid       (ras_pop_valid)
  );

  // Hierarchical taps (XMR) into u_ex for the two wires noted in the
  // header comment -- not on quadra_ex's own port list, needed only for
  // verification observability.
  assign dbg_branch_taken  = u_ex.branch_taken;
  assign dbg_branch_target = u_ex.alu_result[3];

  // ===================================================================
  // EX/MEM pipeline register (identical to rtl/quadra_top.sv)
  // ===================================================================
  always_ff @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      for (int s = 0; s < NSLOT; s++) exmem_q[s] <= '0;
    end else begin
      exmem_q <= slot_e_c;
    end
  end

  // ===================================================================
  // MEM -- NOT rtl/quadra_mem.sv (see header comment, deviation 2).
  // Reimplements its documented load_word semantics against the
  // external dmem_rdata_* ports instead of an internal array.
  // ===================================================================
  logic [31:0] dmem_addr   [NSLOT];
  logic [31:0] dmem_wdata  [NSLOT];
  logic        dmem_we     [NSLOT];
  logic        dmem_re     [NSLOT];
  logic [2:0]  dmem_swidth [NSLOT];
  logic [31:0] dmem_rdata  [NSLOT];

  // Same access-width-in-bytes mapping as rtl/quadra_mem.sv's own
  // mem_size_bytes() (LB/SB/LBU=1, LH/SH/LHU=2, else=4) -- only meaningful
  // here when dmem_we[s] is set; harness.py's write-capture consumes it to
  // know exactly how many bytes (starting at the exact, non-rounded
  // address) a store should touch.
  function automatic logic [2:0] store_width_bytes(logic [2:0] funct3);
    unique case (funct3)
      3'b000: store_width_bytes = 3'd1;  // SB
      3'b001: store_width_bytes = 3'd2;  // SH
      default: store_width_bytes = 3'd4; // SW
    endcase
  endfunction

  always_comb begin
    for (int s = 0; s < NSLOT; s++) begin
      dmem_addr[s]   = exmem_q[s].result;
      dmem_wdata[s]  = exmem_q[s].store_data;
      dmem_we[s]     = exmem_q[s].is_store;
      dmem_re[s]     = exmem_q[s].is_load;
      dmem_swidth[s] = store_width_bytes(exmem_q[s].funct3);
    end
  end

  assign dmem_addr_0  = dmem_addr[0];  assign dmem_addr_1  = dmem_addr[1];
  assign dmem_addr_2  = dmem_addr[2];  assign dmem_addr_3  = dmem_addr[3];
  assign dmem_wdata_0 = dmem_wdata[0]; assign dmem_wdata_1 = dmem_wdata[1];
  assign dmem_wdata_2 = dmem_wdata[2]; assign dmem_wdata_3 = dmem_wdata[3];
  assign dmem_we_0    = dmem_we[0];    assign dmem_we_1    = dmem_we[1];
  assign dmem_we_2    = dmem_we[2];    assign dmem_we_3    = dmem_we[3];
  assign dmem_re_0    = dmem_re[0];    assign dmem_re_1    = dmem_re[1];
  assign dmem_re_2    = dmem_re[2];    assign dmem_re_3    = dmem_re[3];
  assign dmem_swidth_0 = dmem_swidth[0]; assign dmem_swidth_1 = dmem_swidth[1];
  assign dmem_swidth_2 = dmem_swidth[2]; assign dmem_swidth_3 = dmem_swidth[3];

  assign dmem_rdata[0] = dmem_rdata_0; assign dmem_rdata[1] = dmem_rdata_1;
  assign dmem_rdata[2] = dmem_rdata_2; assign dmem_rdata[3] = dmem_rdata_3;

  // Same per-funct3 sign-extension as rtl/quadra_mem.sv's own load_word
  // function (LB/LH/LW/LBU/LHU), applied to the external dmem_rdata_*
  // value instead of an internal array read.
  function automatic logic [31:0] load_word(logic [31:0] raw, logic [2:0] funct3);
    unique case (funct3)
      3'b000:  load_word = {{24{raw[7]}},  raw[7:0]};   // LB
      3'b001:  load_word = {{16{raw[15]}}, raw[15:0]};  // LH
      3'b010:  load_word = raw;                          // LW
      3'b100:  load_word = {24'b0, raw[7:0]};            // LBU
      3'b101:  load_word = {16'b0, raw[15:0]};           // LHU
      default: load_word = raw;
    endcase
  endfunction

  slot_wb_t slot_w_c [NSLOT];
  always_comb begin
    for (int s = 0; s < NSLOT; s++) begin
      slot_w_c[s].valid     = exmem_q[s].valid;
      slot_w_c[s].rd_addr   = exmem_q[s].rd_addr;
      slot_w_c[s].reg_write = exmem_q[s].reg_write;
      slot_w_c[s].data      = exmem_q[s].is_load
                                 ? load_word(dmem_rdata[s], exmem_q[s].funct3)
                                 : exmem_q[s].result;
    end
  end

  // ===================================================================
  // MEM/WB pipeline register (identical to rtl/quadra_top.sv)
  // ===================================================================
  always_ff @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      for (int s = 0; s < NSLOT; s++) memwb_q[s] <= '0;
    end else begin
      memwb_q <= slot_w_c;
    end
  end

  // ===================================================================
  // WB  (rtl/quadra_wb.sv, unmodified)
  // ===================================================================
  quadra_wb u_wb (
    .slot_w  (memwb_q),
    .wb_en   (wb_en),
    .wb_rd   (wb_rd),
    .wb_data (wb_data)
  );

  assign dbg_wb_valid_0 = wb_en[0];   assign dbg_wb_valid_1 = wb_en[1];
  assign dbg_wb_valid_2 = wb_en[2];   assign dbg_wb_valid_3 = wb_en[3];
  assign dbg_wb_rd_0    = wb_rd[0];   assign dbg_wb_rd_1    = wb_rd[1];
  assign dbg_wb_rd_2    = wb_rd[2];   assign dbg_wb_rd_3    = wb_rd[3];
  assign dbg_wb_data_0  = wb_data[0]; assign dbg_wb_data_1  = wb_data[1];
  assign dbg_wb_data_2  = wb_data[2]; assign dbg_wb_data_3  = wb_data[3];

endmodule : quadra_top_adapter
