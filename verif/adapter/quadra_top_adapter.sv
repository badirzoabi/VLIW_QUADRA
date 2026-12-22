// =============================================================================
// quadra_top_adapter.sv
//
// Thin verification adapter: wires the REAL Chip Designer per-stage modules
// (rtl/quadra_if.sv, quadra_id.sv, quadra_regfile.sv, quadra_ex.sv,
// quadra_wb.sv -- unmodified, same wiring as rtl/quadra_top.sv) to the
// external port interface verif/DUT_INTERFACE.md and verif/cocotb assume,
// so the existing testbenches can run against the real RTL instead of
// verif/stub/quadra_stub.sv. Port list and every signal name match the
// stub's, EXCEPT the dmem_* ports (removed 2026-12-19 -- see the MEM note
// below): harness.py picks its data-memory access method per-DUT (real
// quadra_mem.sv instance here vs. the stub's own external-port model), so
// no test file needs to change either way.
//
// IF (2026-12-20, LOG.md): rtl/quadra_imem.sv now runs HERE too, unmodified,
// as a real instance (u_imem below) -- if_addr/if_data are purely internal
// wires between quadra_if and quadra_imem, the same shape u_mem below has
// always had for data memory. harness.py seeds a program through a
// hierarchical reference to this instance (u_imem.mem), same XMR technique
// as u_mem.mem. This adapter previously exposed if_addr/if_data as its own
// top-level ports (a stand-in for the instruction memory rtl/quadra_top.sv
// didn't yet have); that stopgap is gone now that a real quadra_imem.sv
// exists -- see rtl/quadra_top.sv's own header.
//
// MEM (2026-12-19, LOG.md): rtl/quadra_mem.sv now runs HERE too,
// unmodified, as a real instance (u_mem below) -- this used to be a
// second deviation (a from-scratch reimplementation of load_word()
// against external dmem_* ports, because quadra_mem's internal array had
// no port to tap). That's gone: quadra_mem's own slot_e[]/slot_w[] ports
// ARE already a complete pipeline-shaped interface (address, store data,
// width, valid -- everything exmem_q already carries), so there was
// nothing stopping a direct instantiation except test-side seeding/
// checking. verif/cocotb/harness.py now does that through a hierarchical
// reference into u_mem.mem[] (same XMR technique already used below for
// u_ex's debug taps) instead of the old external dmem_addr/wdata/we/
// rdata/swidth ports, which are removed. Every full-pipeline test and the
// 18-kernel benchmark suite now exercises quadra_mem.sv's own Verilog --
// including its store-to-load/store-to-store forwarding network -- not a
// reimplementation of it. verif/adapter/quadra_mem_adapter.sv +
// verif/cocotb/test_mem_adapter.py remain as a separate unit-level pair
// (no IF/ID/EX/WB) and are still useful as an isolated, minimal-stimulus
// cross-check, just no longer the only path that reaches the real module.
//
// Every other adapter signal is either a real port already on
// quadra_if/quadra_id/quadra_wb, or a direct hierarchical reference (XMR)
// into the unmodified quadra_ex instance for two wires SPEC.md's EX
// section never asked to be externally visible (branch_taken,
// branch_target) but that this verification setup needs for observability.
// =============================================================================

import quadra_pkg::*;

module quadra_top_adapter (
  input  logic         clk,
  input  logic         rst_n,

  output logic         dbg_wb_valid_0, dbg_wb_valid_1, dbg_wb_valid_2, dbg_wb_valid_3,
  output logic [4:0]   dbg_wb_rd_0, dbg_wb_rd_1, dbg_wb_rd_2, dbg_wb_rd_3,
  output logic [31:0]  dbg_wb_data_0, dbg_wb_data_1, dbg_wb_data_2, dbg_wb_data_3,

  output logic         dbg_branch_taken,
  output logic [31:0]  dbg_branch_target,
  output logic         dbg_id_predict_valid,
  output logic [31:0]  dbg_id_predict_target
);

  // ===================================================================
  // IF  (rtl/quadra_if.sv + rtl/quadra_imem.sv, unmodified)
  // ===================================================================
  logic [31:0]  if_addr;
  logic [127:0] if_data;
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

  quadra_imem u_imem (
    .if_addr (if_addr),
    .if_data (if_data)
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
  assign dbg_branch_target = u_ex.branch_target;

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
  // MEM (rtl/quadra_mem.sv, unmodified, 2026-12-19 -- see header comment).
  // harness.py seeds/reads its internal `mem[]` array via a hierarchical
  // reference to this instance (u_mem.mem), the same XMR technique u_ex's
  // debug taps above already use.
  // ===================================================================
  slot_wb_t slot_w_c [NSLOT];

  quadra_mem u_mem (
    .clk    (clk),
    .rst_n  (rst_n),
    .slot_e (exmem_q),
    .slot_w (slot_w_c)
  );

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
