// =============================================================================
// quadra_stub.sv -- NOT THE DELIVERABLE RTL.
//
// This is a throwaway behavioral reference model, written by the Verification
// agent purely to self-check that the cocotb testbenches in verif/cocotb/ run,
// drive the right signals at the right times, and make sane pass/fail calls --
// BEFORE any real RTL exists to run them against. It was written from SPEC.md
// only (same constraint as the testbenches themselves). It is deliberately
// simple/behavioral (not synthesizable-quality, not performance-tuned) and
// must be thrown away / ignored once the Chip Designer's real RTL is ready.
//
// Port list and signal semantics follow verif/DUT_INTERFACE.md exactly.
// =============================================================================

module quadra_top (
    input  logic        clk,
    input  logic         rst_n,

    output logic [31:0] if_addr,
    input  logic [127:0] if_data,

    output logic [31:0] dmem_addr_0, dmem_addr_1, dmem_addr_2, dmem_addr_3,
    output logic [31:0] dmem_wdata_0, dmem_wdata_1, dmem_wdata_2, dmem_wdata_3,
    output logic        dmem_we_0, dmem_we_1, dmem_we_2, dmem_we_3,
    output logic        dmem_re_0, dmem_re_1, dmem_re_2, dmem_re_3,
    input  logic [31:0] dmem_rdata_0, dmem_rdata_1, dmem_rdata_2, dmem_rdata_3,

    output logic        dbg_wb_valid_0, dbg_wb_valid_1, dbg_wb_valid_2, dbg_wb_valid_3,
    output logic [4:0]  dbg_wb_rd_0, dbg_wb_rd_1, dbg_wb_rd_2, dbg_wb_rd_3,
    output logic [31:0] dbg_wb_data_0, dbg_wb_data_1, dbg_wb_data_2, dbg_wb_data_3,

    output logic        dbg_branch_taken,
    output logic [31:0] dbg_branch_target,
    output logic        dbg_id_predict_valid,
    output logic [31:0] dbg_id_predict_target
);

  // --------------------------------------------------------------- opcodes --
  localparam logic [6:0] OP_OP     = 7'b0110011;
  localparam logic [6:0] OP_OPIMM  = 7'b0010011;
  localparam logic [6:0] OP_LOAD   = 7'b0000011;
  localparam logic [6:0] OP_STORE  = 7'b0100011;
  localparam logic [6:0] OP_BRANCH = 7'b1100011;
  localparam logic [6:0] OP_JAL    = 7'b1101111;
  localparam logic [6:0] OP_JALR   = 7'b1100111;
  localparam logic [6:0] OP_LUI    = 7'b0110111;

  localparam logic [127:0] NOP_BUNDLE = {4{32'h00000013}};

  // ------------------------------------------------------------ decode_t ---
  typedef struct packed {
    logic [4:0]  rd;
    logic [4:0]  rs1;
    logic [4:0]  rs2;
    logic [31:0] imm;
    logic [2:0]  funct3;
    logic [6:0]  funct7;
    logic        is_op;
    logic        is_opimm;
    logic        is_load;
    logic        is_store;
    logic        is_branch;
    logic        is_jal;
    logic        is_jalr;
    logic        is_lui;
  } decode_t;

  function automatic decode_t decode_word(logic [31:0] w);
    decode_t d;
    logic [6:0] opcode;
    opcode = w[6:0];
    d = '0;
    d.rd     = w[11:7];
    d.rs1    = w[19:15];
    d.rs2    = w[24:20];
    d.funct3 = w[14:12];
    d.funct7 = w[31:25];
    case (opcode)
      OP_OP: d.is_op = 1'b1;
      OP_OPIMM: begin
        d.is_opimm = 1'b1;
        d.imm = {{20{w[31]}}, w[31:20]};
      end
      OP_LOAD: begin
        d.is_load = 1'b1;
        d.imm = {{20{w[31]}}, w[31:20]};
      end
      OP_STORE: begin
        d.is_store = 1'b1;
        d.imm = {{20{w[31]}}, w[31:25], w[11:7]};
      end
      OP_BRANCH: begin
        d.is_branch = 1'b1;
        d.imm = {{19{w[31]}}, w[31], w[7], w[30:25], w[11:8], 1'b0};
      end
      OP_JAL: begin
        d.is_jal = 1'b1;
        d.imm = {{11{w[31]}}, w[31], w[19:12], w[20], w[30:21], 1'b0};
      end
      OP_JALR: begin
        d.is_jalr = 1'b1;
        d.imm = {{20{w[31]}}, w[31:20]};
      end
      OP_LUI: begin
        d.is_lui = 1'b1;
        d.imm = {w[31:12], 12'b0};  // already the full 32-bit result value
      end
      default: ; // unrecognized -> treated as inert (NOP-like)
    endcase
    return d;
  endfunction

  function automatic logic [31:0] alu_result(decode_t d, logic [31:0] a, logic [31:0] b);
    logic [31:0] res;
    res = 32'h0;
    if (d.is_op || d.is_opimm) begin
      logic [31:0] bb;
      bb = d.is_opimm ? d.imm : b;
      unique case (d.funct3)
        3'b000: res = (d.is_op && d.funct7 == 7'b0100000) ? (a - bb) :
                       (d.is_op && d.funct7 == 7'b0000001) ? (32'($signed(a) * $signed(bb))) :
                       (a + bb);
        3'b001: res = a << bb[4:0];
        3'b010: res = ($signed(a) < $signed(bb)) ? 32'd1 : 32'd0;
        3'b011: res = (a < bb) ? 32'd1 : 32'd0;
        3'b100: res = a ^ bb;
        3'b101: res = (d.is_op && d.funct7 == 7'b0100000) ? (32'($signed(a) >>> bb[4:0])) : (a >> bb[4:0]);
        3'b110: res = a | bb;
        3'b111: res = a & bb;
        default: res = 32'h0;
      endcase
    end else if (d.is_lui) begin
      res = d.imm;
    end
    return res;
  endfunction

  // ------------------------------------------------------- pipeline state --
  logic [31:0] pc;

  logic [127:0] id_bundle;
  logic [31:0]  id_pc;

  typedef struct packed {
    logic [4:0]  rd;
    logic [4:0]  rs1;
    logic [4:0]  rs2;
    logic [31:0] imm;
    logic [31:0] opA_id;
    logic [31:0] opB_id;
    logic        is_alu;   // ALU-class writeback (OP/OP_IMM, rd!=0)
    logic        is_load;
    logic        is_store;
    logic        is_op;
    logic        is_opimm;
    logic        is_lui;
    logic [2:0]  funct3;
    logic [6:0]  funct7;
  } slot_ex_t;

  slot_ex_t exL_slot[4];
  logic        exL_branch_alone;
  logic        exL_is_bxx, exL_is_jal, exL_is_jalr;
  logic        exL_predicted;
  logic [31:0] exL_pc;

  typedef struct packed {
    logic [4:0]  rd;
    logic        is_alu_result_valid;
    logic [31:0] alu_result;
    logic        is_load;
    logic        is_store;
    logic [31:0] addr;
    logic [31:0] store_data;
  } mem_slot_t;

  mem_slot_t memL[4];

  typedef struct packed {
    logic [4:0]  rd;
    logic        valid;
    logic [31:0] data;
  } wb_slot_t;

  wb_slot_t wbL[4];

  logic [31:0] RF[32];

  // ---------------------------------------------------------------- IF ----
  assign if_addr = pc;

  // ------------------------------------------------------- ID (comb) -----
  decode_t id_slot_dec[4];
  logic id_branch_alone;
  logic id_is_bxx, id_is_jal, id_is_jalr;
  logic id_predict_fire;
  logic [31:0] id_predict_target;

  always_comb begin
    for (int i = 0; i < 4; i++) begin
      id_slot_dec[i] = decode_word(id_bundle[32*i +: 32]);
    end
    id_branch_alone = id_slot_dec[0].is_branch || id_slot_dec[0].is_jal || id_slot_dec[0].is_jalr;
    id_is_bxx  = id_branch_alone && id_slot_dec[0].is_branch;
    id_is_jal  = id_branch_alone && id_slot_dec[0].is_jal;
    id_is_jalr = id_branch_alone && id_slot_dec[0].is_jalr;

    // Backward-branch predictor (SPEC.md section 8), extended to JAL's
    // adopted early redirect (SPEC.md "Resolved": zero misprediction risk,
    // no register dependency -- unlike JALR, excluded for the reason in
    // SPEC.md's "Resolved" section).
    id_predict_fire   = (id_is_bxx && id_slot_dec[0].imm[31]) || id_is_jal;
    id_predict_target = id_pc + id_slot_dec[0].imm;
  end

  // RF read with WB->D bypass (SPEC.md section 3). 8 read ports, slot i uses
  // R(2i)=rs1, R(2i+1)=rs2 (or base/store-data for a MEM-class slot).
  function automatic logic [31:0] rf_read_bypassed(logic [4:0] regnum);
    logic [31:0] v;
    v = RF[regnum];
    if (regnum != 5'd0) begin
      for (int w = 0; w < 4; w++) begin
        if (wbL[w].valid && wbL[w].rd == regnum) v = wbL[w].data;
      end
    end
    return v;
  endfunction

  // --------------------------------------------------- EX (comb) ---------
  function automatic logic [31:0] ex_forward(logic [4:0] regnum, logic [31:0] id_val);
    logic [31:0] v;
    v = id_val;
    if (regnum != 5'd0) begin
      // WB_FWD (2 cycles old) -- checked first, then overridden by MEM_FWD
      // (1 cycle old, higher priority) below, matching MEM_FWD > WB_FWD > RF.
      for (int w = 0; w < 4; w++) begin
        if (wbL[w].valid && wbL[w].rd == regnum) v = wbL[w].data;
      end
      for (int m = 0; m < 4; m++) begin
        if (memL[m].is_alu_result_valid && memL[m].rd == regnum) v = memL[m].alu_result;
      end
    end
    return v;
  endfunction

  logic ex_is_branch, ex_is_jal_or_jalr;
  logic ex_branch_taken_c;
  logic [31:0] ex_branch_target_c, ex_fallthrough_c, ex_jump_target_c;
  logic flush_fire;
  logic [31:0] flush_target;

  always_comb begin
    ex_is_branch      = exL_branch_alone && exL_is_bxx;
    ex_is_jal_or_jalr = exL_branch_alone && (exL_is_jal || exL_is_jalr);

    begin
      logic [31:0] a, b;
      a = ex_forward(exL_slot[0].rs1, exL_slot[0].opA_id);
      b = ex_forward(exL_slot[0].rs2, exL_slot[0].opB_id);
      unique case (exL_slot[0].funct3)
        3'b000: ex_branch_taken_c = (a == b);
        3'b001: ex_branch_taken_c = (a != b);
        3'b100: ex_branch_taken_c = ($signed(a) <  $signed(b));
        3'b101: ex_branch_taken_c = ($signed(a) >= $signed(b));
        3'b110: ex_branch_taken_c = (a <  b);
        3'b111: ex_branch_taken_c = (a >= b);
        default: ex_branch_taken_c = 1'b0;
      endcase
      ex_branch_target_c = exL_pc + exL_slot[0].imm;      // ALU3
      ex_fallthrough_c   = exL_pc + 32'd16;               // ALU2
      ex_jump_target_c   = exL_is_jalr ? (a + exL_slot[0].imm) : (exL_pc + exL_slot[0].imm);
    end

    // branch_alone_taken mirrors the real RTL's `branch_taken` (quadra_ex.sv):
    // JAL/JALR are unconditionally taken; a conditional branch depends on
    // its compare. This unifies the predicted/baseline split across BOTH
    // the backward-branch predictor and JAL's adopted early redirect,
    // instead of JAL/JALR having their own separate always-fire path --
    // otherwise a "predicted" JAL would ALSO trip this block's old
    // unconditional JAL/JALR case, double-redirecting.
    begin
      logic branch_alone_taken;
      logic predicted_mispredict, baseline_redirect;
      branch_alone_taken = (exL_is_jal || exL_is_jalr) ? 1'b1
                          : exL_is_bxx                 ? ex_branch_taken_c
                          : 1'b0;
      predicted_mispredict = exL_branch_alone &&  exL_predicted && !branch_alone_taken;
      baseline_redirect    = exL_branch_alone && !exL_predicted &&  branch_alone_taken;

      flush_fire   = predicted_mispredict || baseline_redirect;
      flush_target = predicted_mispredict        ? ex_fallthrough_c
                    : (exL_is_jal || exL_is_jalr) ? ex_jump_target_c
                    :                               ex_branch_target_c;
    end
  end

  // Debug mirrors (assumed ports -- see DUT_INTERFACE.md)
  assign dbg_branch_taken       = ex_is_branch ? ex_branch_taken_c : ex_is_jal_or_jalr;
  assign dbg_branch_target      = ex_is_jal_or_jalr ? ex_jump_target_c : ex_branch_target_c;
  assign dbg_id_predict_valid   = id_predict_fire;
  assign dbg_id_predict_target  = id_predict_target;

  // Next-PC mux (SPEC.md section 2), strict priority order.
  logic [31:0] next_pc;
  always_comb begin
    if (id_predict_fire)      next_pc = id_predict_target;
    else if (flush_fire)      next_pc = flush_target;
    else                      next_pc = pc + 32'd16;
  end

  // Per-slot EX ALU results for general (non-branch-alone) bundles.
  logic [31:0] ex_opA[4], ex_opB[4], ex_alu_out[4];
  decode_t ex_dd[4];
  always_comb begin
    for (int i = 0; i < 4; i++) begin
      ex_opA[i] = ex_forward(exL_slot[i].rs1, exL_slot[i].opA_id);
      ex_opB[i] = ex_forward(exL_slot[i].rs2, exL_slot[i].opB_id);
      ex_dd[i] = '0;
      ex_dd[i].is_op    = exL_slot[i].is_op;
      ex_dd[i].is_opimm = exL_slot[i].is_opimm;
      ex_dd[i].is_lui   = exL_slot[i].is_lui;
      ex_dd[i].imm      = exL_slot[i].imm;
      ex_dd[i].funct3   = exL_slot[i].funct3;
      ex_dd[i].funct7   = exL_slot[i].funct7;
      ex_alu_out[i] = alu_result(ex_dd[i], ex_opA[i], ex_opB[i]);
    end
  end

  // ---------------------------------------------------------- MEM (comb) --
  assign dmem_addr_0 = memL[0].addr; assign dmem_addr_1 = memL[1].addr;
  assign dmem_addr_2 = memL[2].addr; assign dmem_addr_3 = memL[3].addr;
  assign dmem_wdata_0 = memL[0].store_data; assign dmem_wdata_1 = memL[1].store_data;
  assign dmem_wdata_2 = memL[2].store_data; assign dmem_wdata_3 = memL[3].store_data;
  assign dmem_we_0 = memL[0].is_store; assign dmem_we_1 = memL[1].is_store;
  assign dmem_we_2 = memL[2].is_store; assign dmem_we_3 = memL[3].is_store;
  assign dmem_re_0 = memL[0].is_load; assign dmem_re_1 = memL[1].is_load;
  assign dmem_re_2 = memL[2].is_load; assign dmem_re_3 = memL[3].is_load;

  logic [31:0] dmem_rdata[4];
  assign dmem_rdata[0] = dmem_rdata_0; assign dmem_rdata[1] = dmem_rdata_1;
  assign dmem_rdata[2] = dmem_rdata_2; assign dmem_rdata[3] = dmem_rdata_3;

  // ---------------------------------------------------------- WB (comb) ---
  assign dbg_wb_valid_0 = wbL[0].valid; assign dbg_wb_rd_0 = wbL[0].rd; assign dbg_wb_data_0 = wbL[0].data;
  assign dbg_wb_valid_1 = wbL[1].valid; assign dbg_wb_rd_1 = wbL[1].rd; assign dbg_wb_data_1 = wbL[1].data;
  assign dbg_wb_valid_2 = wbL[2].valid; assign dbg_wb_rd_2 = wbL[2].rd; assign dbg_wb_data_2 = wbL[2].data;
  assign dbg_wb_valid_3 = wbL[3].valid; assign dbg_wb_rd_3 = wbL[3].rd; assign dbg_wb_data_3 = wbL[3].data;

  // -------------------------------------------------------- sequential ---
  always_ff @(posedge clk) begin
    if (!rst_n) begin
      pc <= 32'h0;
      id_bundle <= NOP_BUNDLE;
      id_pc <= 32'h0;
      for (int i = 0; i < 4; i++) begin
        exL_slot[i] <= '0;
        memL[i] <= '0;
        wbL[i] <= '0;
      end
      for (int r = 0; r < 32; r++) RF[r] <= 32'h0;
      exL_branch_alone <= 1'b0;
      exL_is_bxx <= 1'b0; exL_is_jal <= 1'b0; exL_is_jalr <= 1'b0;
      exL_predicted <= 1'b0;
      exL_pc <= 32'h0;
    end else begin
      // ---- PC ----
      pc <= next_pc;

      // ---- IF -> ID latch (squash on id_predict_fire OR flush_fire) ----
      if (id_predict_fire || flush_fire) id_bundle <= NOP_BUNDLE;
      else id_bundle <= if_data;
      id_pc <= pc;

      // ---- ID -> EX latch (squash on flush_fire) ----
      if (flush_fire) begin
        for (int i = 0; i < 4; i++) exL_slot[i] <= '0;
        exL_branch_alone <= 1'b0;
        exL_is_bxx <= 1'b0; exL_is_jal <= 1'b0; exL_is_jalr <= 1'b0;
        exL_predicted <= 1'b0;
      end else begin
        for (int i = 0; i < 4; i++) begin
          slot_ex_t s;
          s.rd      = id_slot_dec[i].rd;
          s.rs1     = id_slot_dec[i].rs1;
          s.rs2     = id_slot_dec[i].rs2;
          s.imm     = id_slot_dec[i].imm;
          s.opA_id  = rf_read_bypassed(id_slot_dec[i].rs1);
          s.opB_id  = rf_read_bypassed(id_slot_dec[i].rs2);
          s.is_alu  = (id_slot_dec[i].is_op || id_slot_dec[i].is_opimm || id_slot_dec[i].is_lui) && (id_slot_dec[i].rd != 5'd0) && !id_branch_alone;
          s.is_load = id_slot_dec[i].is_load && !id_branch_alone;
          s.is_store= id_slot_dec[i].is_store && !id_branch_alone;
          s.is_op   = id_slot_dec[i].is_op;
          s.is_opimm= id_slot_dec[i].is_opimm;
          s.is_lui  = id_slot_dec[i].is_lui;
          s.funct3  = id_slot_dec[i].funct3;
          s.funct7  = id_slot_dec[i].funct7;
          exL_slot[i] <= s;
        end
        exL_branch_alone <= id_branch_alone;
        exL_is_bxx  <= id_is_bxx;
        exL_is_jal  <= id_is_jal;
        exL_is_jalr <= id_is_jalr;
        exL_predicted <= id_predict_fire;
      end
      exL_pc <= id_pc;

      // ---- EX -> MEM latch ----
      for (int i = 0; i < 4; i++) begin
        mem_slot_t m;
        m = '0;
        if (exL_branch_alone) begin
          if ((exL_is_jal || exL_is_jalr) && i == 1) begin
            m.rd = exL_slot[0].rd;
            m.alu_result = exL_pc + 32'd16;  // BUG-001: PC+4 would land in this bundle's own NOP slot 1
            m.is_alu_result_valid = (exL_slot[0].rd != 5'd0);
          end
          // all other slots in a lone branch/jump bundle write nothing.
        end else begin
          m.rd = exL_slot[i].rd;
          m.is_alu_result_valid = exL_slot[i].is_alu;
          m.alu_result = ex_alu_out[i];
          m.is_load = exL_slot[i].is_load;
          m.is_store = exL_slot[i].is_store;
          m.addr = ex_opA[i] + exL_slot[i].imm;         // base + offset
          m.store_data = ex_opB[i];                      // forwarded store data
        end
        memL[i] <= m;
      end

      // ---- MEM -> WB latch ----
      for (int i = 0; i < 4; i++) begin
        wb_slot_t wv;
        wv.rd    = memL[i].rd;
        wv.valid = memL[i].is_alu_result_valid || memL[i].is_load;
        wv.data  = memL[i].is_load ? dmem_rdata[i] : memL[i].alu_result;
        wbL[i] <= wv;
      end

      // ---- WB: commit to RF (synchronous write) ----
      for (int i = 0; i < 4; i++) begin
        if (wbL[i].valid && wbL[i].rd != 5'd0) RF[wbL[i].rd] <= wbL[i].data;
      end
    end
  end

endmodule
