// =============================================================================
// quadra_id.sv
//
// ID -- Decode & Register Read (Section 3) + the Section 8 ID-stage
// predictor adder for backward conditional branches.
//
// - 4 parallel RV32I decoders (one per slot).
// - 8 register-file read-port addresses (positional binding, Section 0):
//     slot i -> R(2i) = rs1, R(2i+1) = rs2 (or store-data register).
// - WB -> D bypass (Section 3): for each of the 8 read ports, compare the
//   requested register number against the 4 WB ports committing this
//   cycle; on a hit, use the WB data instead of the raw regfile read.
// - Branch-slot detection (Section 1): at most one branch/jump per
//   bundle (packer-trusted), in whichever slot the packer placed it --
//   independent instructions may precede it in the same bundle, nothing
//   may follow it.
// - Backward-branch prediction (Section 8): if the bundle's branch is a
//   conditional branch and the immediate is negative, assert
//   id_predicted_target = PC_branch + immediate, and request the IF/ID
//   latch squash for the bundle IF fetched this same cycle.
// - JAL early redirect (adopted extension of SPEC.md's "Noted but not
//   adopted" idea): same mechanism, for JAL only (not JALR -- see the
//   is_jal_redirect comment below for why). Zero misprediction risk
//   since JAL is unconditionally taken and needs no register read.
// - Return-address-stack (RAS) redirect (quadra_ras.sv): a ret-shaped
//   JALR (rd=x0, rs1=ra, imm=0) peeks the RAS instead of reading rs1 --
//   sidesteps the exact reason JALR itself was excluded above (no
//   register read needed to predict), verified against the real,
//   fully-forwarded target in EX (quadra_ex.sv).
// =============================================================================

import quadra_pkg::*;

module quadra_id (
  // ---- bundle fetched by IF, now in ID (already IF/ID-latched) ----
  input  logic [XLEN-1:0]   bundle_pc,
  input  logic [31:0]       words [NSLOT],

  // ---- register-file interface ----
  output logic [4:0]        raddr [2*NSLOT],   // to quadra_regfile
  input  logic [XLEN-1:0]   rdata [2*NSLOT],   // raw array read, no bypass

  // ---- WB->D bypass sources: the 4 ports committing THIS cycle ----
  input  logic              wb_valid [NSLOT],
  input  logic [4:0]        wb_rd    [NSLOT],
  input  logic [XLEN-1:0]   wb_data  [NSLOT],

  // ---- decoded/read bundle, to be latched ID/EX by the caller ----
  output slot_dec_t         slot_d [NSLOT],
  output bundle_ctrl_t      bundle_ctrl,

  // ---- Section 8: ID-stage predictor adder / IF redirect ----
  output logic              id_predict_valid,
  output logic [XLEN-1:0]   id_predicted_target,

  // ---- Section 8: RAS peek (quadra_ras.sv, combinational read) ----
  input  logic               ras_peek_valid,
  input  logic [XLEN-1:0]    ras_peek_target
);

  // ------------------------------------------------------------------
  // Per-slot decode (identical, parallel decoders; NOPs decode harmlessly
  // -- Section 1).
  // ------------------------------------------------------------------
  logic [6:0] opcode   [NSLOT];
  logic [4:0] rd_addr  [NSLOT];
  logic [4:0] rs1_addr [NSLOT];
  logic [4:0] rs2_addr [NSLOT];
  logic [2:0] funct3   [NSLOT];
  logic [6:0] funct7   [NSLOT];

  logic is_load   [NSLOT];
  logic is_store  [NSLOT];
  logic is_alu    [NSLOT];
  logic is_branch [NSLOT];
  logic is_jal    [NSLOT];
  logic is_jalr   [NSLOT];

  logic [XLEN-1:0] imm [NSLOT];
  alu_op_e         alu_op [NSLOT];

  always_comb begin
    for (int s = 0; s < NSLOT; s++) begin
      logic [31:0] insn;
      insn = words[s];

      opcode[s]   = insn[6:0];
      rd_addr[s]  = insn[11:7];
      rs1_addr[s] = insn[19:15];
      rs2_addr[s] = insn[24:20];
      funct3[s]   = insn[14:12];
      funct7[s]   = insn[31:25];

      is_load[s]   = 1'b0;
      is_store[s]  = 1'b0;
      is_alu[s]    = 1'b0;
      is_branch[s] = 1'b0;
      is_jal[s]    = 1'b0;
      is_jalr[s]   = 1'b0;
      imm[s]       = 32'b0;
      alu_op[s]    = ALU_ADD;

      unique case (opcode[s])
        OPC_OP: begin
          is_alu[s] = 1'b1;
          if (funct7[s] == 7'b0000001 && funct3[s] == 3'b000) begin
            alu_op[s] = ALU_MUL;               // RV32M MUL (see pkg note)
          end else begin
            unique case (funct3[s])
              3'b000: alu_op[s] = funct7[s][5] ? ALU_SUB : ALU_ADD;
              3'b001: alu_op[s] = ALU_SLL;
              3'b010: alu_op[s] = ALU_SLT;
              3'b011: alu_op[s] = ALU_SLTU;
              3'b100: alu_op[s] = ALU_XOR;
              3'b101: alu_op[s] = funct7[s][5] ? ALU_SRA : ALU_SRL;
              3'b110: alu_op[s] = ALU_OR;
              3'b111: alu_op[s] = ALU_AND;
              default: alu_op[s] = ALU_ADD;
            endcase
          end
        end

        OPC_OPIMM: begin
          is_alu[s] = 1'b1;
          imm[s] = imm_i(insn);
          unique case (funct3[s])
            3'b000: alu_op[s] = ALU_ADD;
            3'b001: alu_op[s] = ALU_SLL;
            3'b010: alu_op[s] = ALU_SLT;
            3'b011: alu_op[s] = ALU_SLTU;
            3'b100: alu_op[s] = ALU_XOR;
            3'b101: alu_op[s] = funct7[s][5] ? ALU_SRA : ALU_SRL;
            3'b110: alu_op[s] = ALU_OR;
            3'b111: alu_op[s] = ALU_AND;
            default: alu_op[s] = ALU_ADD;
          endcase
        end

        OPC_LUI: begin
          is_alu[s] = 1'b1;
          imm[s]    = imm_u(insn);
          alu_op[s] = ALU_PASSB;          // rd = imm
        end

        OPC_AUIPC: begin
          is_alu[s] = 1'b1;
          imm[s]    = imm_u(insn);
          alu_op[s] = ALU_ADD;            // rd = PC + imm
        end

        OPC_LOAD: begin
          is_load[s] = 1'b1;
          imm[s]     = imm_i(insn);
          alu_op[s]  = ALU_ADD;           // addr = rs1 + imm
        end

        OPC_STORE: begin
          is_store[s] = 1'b1;
          imm[s]      = imm_s(insn);
          alu_op[s]   = ALU_ADD;          // addr = rs1 + imm
        end

        OPC_BRANCH: begin
          is_branch[s] = 1'b1;
          imm[s]       = imm_b(insn);
        end

        OPC_JAL: begin
          is_jal[s] = 1'b1;
          imm[s]    = imm_j(insn);
        end

        OPC_JALR: begin
          is_jalr[s] = 1'b1;
          imm[s]     = imm_i(insn);
        end

        default: begin
          // Unrecognized opcode: SPEC.md defines no exception/trap model
          // (explicitly out of scope). ASSUMPTION/flagged gap: decode as a
          // safe, register-writing no-op (treated like an ALU pass of 0),
          // consistent with the "hardware always decodes/executes all 4
          // slots harmlessly" philosophy used for the NOP padding slots.
          is_alu[s] = 1'b1;
          alu_op[s] = ALU_PASSB;
          imm[s]    = 32'b0;
        end
      endcase
    end
  end

  // ------------------------------------------------------------------
  // Register-file read addresses (Section 0 / Section 3 positional bind).
  // Hardware always issues all 8 reads, every slot, regardless of
  // whether a given slot's op actually consumes them (harmless for
  // LUI/AUIPC/JAL/NOP, same philosophy as always decoding all 4 slots).
  // ------------------------------------------------------------------
  always_comb begin
    for (int s = 0; s < NSLOT; s++) begin
      raddr[2*s]   = rs1_addr[s];
      raddr[2*s+1] = rs2_addr[s];
    end
  end

  // ------------------------------------------------------------------
  // WB -> D bypass (Section 3). Updated 2026-12-19 (Section 7 invariant
  // 1): a same-cycle same-address multi-match (within-bundle WAW) is no
  // longer packer-excluded. This loop's fixed slot order (0..3), with
  // each match unconditionally overwriting rdata_bypassed[p], already
  // resolves it correctly -- the highest-slot-index (= latest-in-program-
  // order) match wins, mirroring quadra_regfile.sv's own write-port
  // resolution and quadra_mem.sv's store loop. No separate arbitration
  // logic is needed; this is a trusted, deliberate property of this
  // loop's order, not an assumption that a multi-match never happens.
  // ------------------------------------------------------------------
  logic [XLEN-1:0] rdata_bypassed [2*NSLOT];

  always_comb begin
    for (int p = 0; p < 2*NSLOT; p++) begin
      rdata_bypassed[p] = rdata[p];
      if (raddr[p] != 5'd0) begin
        for (int w = 0; w < NSLOT; w++) begin
          if (wb_valid[w] && (wb_rd[w] == raddr[p])) begin
            rdata_bypassed[p] = wb_data[w];
          end
        end
      end
    end
  end

  // ------------------------------------------------------------------
  // Branch-slot detection (Section 1): at most one branch/jump per
  // bundle (packer-trusted invariant); branch_present/branch_slot name
  // it regardless of which slot it's in. Packer guarantees every slot
  // after it is NOP (trusted invariant, Section 1 / Section 7.2) -- the
  // slots *before* it may now hold independent real instructions.
  // ------------------------------------------------------------------
  logic branch_here [NSLOT];
  always_comb begin
    for (int s = 0; s < NSLOT; s++) begin
      branch_here[s] = is_branch[s] || is_jal[s] || is_jalr[s];
    end
  end

  logic       branch_present;
  logic [1:0] bs;  // branch_slot: which slot holds it (don't-care if !branch_present)
  always_comb begin
    branch_present = branch_here[0] || branch_here[1] || branch_here[2] || branch_here[3];
    bs = 2'd0;
    for (int s = 0; s < NSLOT; s++) begin
      if (branch_here[s]) bs = 2'(s);
    end
  end

  // This bundle's branch own PC (bundle_pc + 4*bs), used throughout
  // below instead of the old hardcoded bundle_pc (= slot0's pc).
  logic [XLEN-1:0] branch_pc;
  assign branch_pc = bundle_pc + 32'(bs) * 4;

  // ------------------------------------------------------------------
  // Section 8: ID-stage predictor adder for backward conditional
  // branches only. JAL/JALR and forward Bxx never predict here.
  // ------------------------------------------------------------------
  logic is_backward_branch;
  assign is_backward_branch = branch_present && is_branch[bs] && imm[bs][31]; // negative imm

  // JAL early redirect (extension of the "Noted but not adopted" idea in
  // SPEC.md's Open Questions: JAL/JALR could reuse this same adder, since
  // they're unconditionally taken -- zero misprediction risk, unlike a
  // backward Bxx). Adopted for JAL only, NOT JALR: JAL's target is purely
  // PC-relative (bundle_pc + imm[0]), no register read involved, so it is
  // always safe here. JALR's target needs rs1 -- but ID's only forwarding
  // path is the WB->D bypass (Section 3), which only covers a consumer
  // exactly 3 bundles behind its producer; a closer producer (1-2 bundles
  // behind, which the packer's own latency rule explicitly permits for
  // any ALU-class producer, hazards.py MIN_GAP) is handled by MEM->EX/
  // WB->EX forwarding in EX (Section 4) -- hardware this module does not
  // have. An ID-stage JALR redirect would therefore silently use a stale
  // rs1 value in a routine, packer-legal case. JALR stays on the Section 8
  // baseline (EX-stage) mechanism, where rs1f[0] is always fully
  // forwarded.
  logic is_jal_redirect;
  assign is_jal_redirect = branch_present && is_jal[bs];

  // RAS redirect (Section 8 extension, quadra_ras.sv): a "ret"-shaped
  // JALR -- rd=x0, rs1=ra(x1), imm=0 -- is a decode-only pattern match,
  // no register VALUE needed, so it's safe here for the same reason
  // JAL is (contrast the general-JALR case rejected above, which needs
  // rs1's value). Peeking the RAS is a pure read (no mutation), so it
  // carries none of the squash-safety risk a PUSH/POP would -- those
  // commit only in EX, once this instruction is confirmed non-squashed
  // (see quadra_ras.sv's header for why).
  logic is_ret_shape;
  assign is_ret_shape = branch_present && is_jalr[bs]
                      && rd_addr[bs] == 5'd0 && rs1_addr[bs] == 5'd1 && imm[bs] == '0;

  logic is_call;
  assign is_call = branch_present && is_jal[bs] && rd_addr[bs] == 5'd1;

  logic ras_redirected;
  assign ras_redirected = is_ret_shape && ras_peek_valid;

  assign id_predict_valid     = is_backward_branch || is_jal_redirect || ras_redirected;
  assign id_predicted_target  = ras_redirected ? ras_peek_target
                                                : branch_pc + imm[bs]; // PC_branch / PC_jal + immediate (both PC-relative)

  // ------------------------------------------------------------------
  // Pack outputs.
  // ------------------------------------------------------------------
  always_comb begin
    for (int s = 0; s < NSLOT; s++) begin
      slot_d[s].valid    = 1'b1;
      slot_d[s].pc       = bundle_pc + 32'(s * 4);
      slot_d[s].rs1_addr = rs1_addr[s];
      slot_d[s].rs2_addr = rs2_addr[s];
      slot_d[s].rd_addr  = rd_addr[s];
      slot_d[s].rs1_val  = rdata_bypassed[2*s];
      slot_d[s].rs2_val  = rdata_bypassed[2*s+1];
      slot_d[s].imm      = imm[s];
      slot_d[s].funct3   = funct3[s];
      slot_d[s].funct7   = funct7[s];
      slot_d[s].opcode   = opcode[s];
      slot_d[s].is_alu   = is_alu[s];
      slot_d[s].is_load  = is_load[s];
      slot_d[s].is_store = is_store[s];
      slot_d[s].is_branch= is_branch[s];
      slot_d[s].is_jal   = is_jal[s];
      slot_d[s].is_jalr  = is_jalr[s];
      slot_d[s].alu_op   = alu_op[s];
      // reg_write via THIS slot's own WB port: ALU-class, a load, or
      // JAL/JALR's own return address (Section 4), and rd != x0 --
      // always this slot's own port now, no cross-slot W-port override
      // (generalizing away the old "lone branch bundle writes via W1"
      // special case, which only existed because the branch was always
      // forced into slot 0).
      slot_d[s].reg_write = (is_alu[s] || is_load[s] || is_jal[s] || is_jalr[s])
                           && (rd_addr[s] != 5'd0);
    end
  end

  assign bundle_ctrl.branch_present = branch_present;
  assign bundle_ctrl.branch_slot    = bs;
  assign bundle_ctrl.is_cond_branch = branch_present && is_branch[bs];
  assign bundle_ctrl.is_jal         = branch_present && is_jal[bs];
  assign bundle_ctrl.is_jalr        = branch_present && is_jalr[bs];
  assign bundle_ctrl.was_predicted  = is_backward_branch || is_jal_redirect || ras_redirected;
  assign bundle_ctrl.is_call               = is_call;
  assign bundle_ctrl.ras_redirected        = ras_redirected;
  assign bundle_ctrl.ras_predicted_target  = ras_peek_target;

endmodule : quadra_id
