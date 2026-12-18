// =============================================================================
// quadra_top.sv
//
// QUADRA top level: wires IF -> ID -> EX -> MEM -> WB together with the
// IF/ID, ID/EX, EX/MEM, MEM/WB pipeline registers, the shared register
// file, and the Section 8 branch-flush/predict control.
//
// Also instantiates a simple byte-addressed instruction memory as a
// self-contained stand-in for the Section 2 "if_addr -> if_data,
// single-cycle combinational" interface -- SPEC.md defines that
// interface but not a concrete memory array; this lets the design
// elaborate/lint and be simulated standalone. Swap IMEM_INIT_FILE (a
// $readmemh hex image) to load a program.
// =============================================================================

import quadra_pkg::*;

module quadra_top #(
  parameter int    IMEM_BYTES     = 65536,
  parameter int    DMEM_BYTES     = 65536,
  parameter string IMEM_INIT_FILE = ""
) (
  input logic clk,
  input logic rst_n
);

  // ===================================================================
  // IF
  // ===================================================================
  logic [XLEN-1:0] if_pc_q;
  logic [XLEN-1:0] if_addr;

  logic            id_predict_valid;
  logic [XLEN-1:0] id_predicted_target;
  logic            ex_redirect_valid;
  logic [XLEN-1:0] ex_redirect_target;

  quadra_if u_if (
    .clk                 (clk),
    .rst_n                (rst_n),
    .id_predict_valid     (id_predict_valid),
    .id_predicted_target  (id_predicted_target),
    .ex_redirect_valid    (ex_redirect_valid),
    .ex_redirect_target   (ex_redirect_target),
    .pc_q                 (if_pc_q),
    .if_addr              (if_addr)
  );

  // ---- behavioural instruction memory (self-contained stand-in) ----
  localparam int AWI = $clog2(IMEM_BYTES);
  logic [7:0] imem [IMEM_BYTES];

  initial begin
    if (IMEM_INIT_FILE != "") $readmemh(IMEM_INIT_FILE, imem);
  end

  logic [XLEN-1:0] if_words [NSLOT];
  always_comb begin
    for (int s = 0; s < NSLOT; s++) begin
      logic [XLEN-1:0] byte_addr;
      logic [AWI-1:0]  a;
      byte_addr = if_addr + 32'(s * 4);
      a = byte_addr[AWI-1:0];
      if_words[s] = {imem[a+3], imem[a+2], imem[a+1], imem[a]};
    end
  end

  // ===================================================================
  // IF/ID pipeline register, with the Section 8 ID-stage-predict and
  // EX-stage-baseline/mispredict squashes (both target this same latch --
  // "the bundle IF fetched this same cycle").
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
  // ID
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
    .bundle_pc            (ifid_pc_q),
    .words                (ifid_words_q),
    .raddr                (raddr),
    .rdata                (rdata),
    .wb_valid             (wb_en),
    .wb_rd                (wb_rd),
    .wb_data              (wb_data),
    .slot_d               (slot_d_c),
    .bundle_ctrl          (bundle_ctrl_c),
    .id_predict_valid     (id_predict_valid),
    .id_predicted_target  (id_predicted_target),
    .ras_peek_valid       (ras_peek_valid),
    .ras_peek_target      (ras_peek_target)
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
    .clk    (clk),
    .rst_n  (rst_n),
    .raddr  (raddr),
    .rdata  (rdata),
    .wen    (wb_en),
    .waddr  (wb_rd),
    .wdata  (wb_data)
  );

  // ===================================================================
  // ID/EX pipeline register, with the Section 8 EX-stage baseline-taken
  // squash (bundle currently in ID forced to NOP). The predicted-mispredict
  // case does NOT squash this latch -- it already carries a NOP forced
  // back in ID (see quadra_ex.sv's note on the predicted_mispredict case).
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
  // EX
  // ===================================================================
  slot_ex_t exmem_q [NSLOT]; // EX/MEM latch (read here as "1-cycle-old" MEM_FWD source)
  slot_wb_t memwb_q [NSLOT]; // MEM/WB latch (read here as "2-cycle-old" WB_FWD source)

  slot_ex_t slot_e_c [NSLOT];

  quadra_ex u_ex (
    .slot_d               (idex_slot_q),
    .bundle_ctrl          (idex_bctrl_q),
    .mem_fwd              (exmem_q),
    .wb_fwd               (memwb_q),
    .slot_e               (slot_e_c),
    .ex_squash_ifid       (ex_squash_ifid),
    .ex_squash_idex       (ex_squash_idex),
    .ex_redirect_valid    (ex_redirect_valid),
    .ex_redirect_target   (ex_redirect_target),
    .ras_push_valid       (ras_push_valid),
    .ras_push_addr        (ras_push_addr),
    .ras_pop_valid        (ras_pop_valid)
  );

  // ===================================================================
  // EX/MEM pipeline register (no squash: EX has already zeroed
  // reg_write/is_load/is_store on every slot that must not commit).
  // ===================================================================
  always_ff @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      for (int s = 0; s < NSLOT; s++) exmem_q[s] <= '0;
    end else begin
      exmem_q <= slot_e_c;
    end
  end

  // ===================================================================
  // MEM
  // ===================================================================
  slot_wb_t slot_w_c [NSLOT];

  quadra_mem #(
    .MEM_BYTES (DMEM_BYTES)
  ) u_mem (
    .clk    (clk),
    .rst_n  (rst_n),
    .slot_e (exmem_q),
    .slot_w (slot_w_c)
  );

  // ===================================================================
  // MEM/WB pipeline register
  // ===================================================================
  always_ff @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      for (int s = 0; s < NSLOT; s++) memwb_q[s] <= '0;
    end else begin
      memwb_q <= slot_w_c;
    end
  end

  // ===================================================================
  // WB
  // ===================================================================
  quadra_wb u_wb (
    .slot_w  (memwb_q),
    .wb_en   (wb_en),
    .wb_rd   (wb_rd),
    .wb_data (wb_data)
  );

endmodule : quadra_top
