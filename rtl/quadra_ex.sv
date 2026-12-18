// =============================================================================
// quadra_ex.sv
//
// EX -- Execute (Section 4) + the EX-stage half of the Section 8
// branch-flush protocol.
//
// - 4 ALUs (ALU0..ALU3), positionally bound to slots 0..3 (Section 0).
// - Each ALU operand is muxed from 3 sources in strict priority order
//   (freshest first): MEM->EX (1-cycle-old EX/MEM latch) > WB->EX
//   (2-cycle-old MEM/WB latch) > RF (the value ID already read, itself
//   already WB->D-bypassed in ID -- Section 3).
// - Lone branch/jump bundle (slot0 only): ALU1/ALU2/ALU3's operand muxes
//   are overridden per the Section 4 table; ALU0 stays idle.
// - Branch resolution and the Section 8 predict/baseline flush logic.
// =============================================================================

import quadra_pkg::*;

module quadra_ex (
  input  slot_dec_t      slot_d [NSLOT],     // from ID/EX latch
  input  bundle_ctrl_t   bundle_ctrl,        // from ID/EX latch

  input  slot_ex_t       mem_fwd [NSLOT],    // EX/MEM latch (previous bundle, 1-cycle-old)
  input  slot_wb_t       wb_fwd  [NSLOT],    // MEM/WB latch (2-cycles-old)

  output slot_ex_t       slot_e [NSLOT],     // to EX/MEM latch

  // Section 8 flush/redirect outputs
  output logic            ex_squash_ifid,
  output logic            ex_squash_idex,
  output logic            ex_redirect_valid,
  output logic [XLEN-1:0] ex_redirect_target,

  // Section 8 RAS commit outputs (quadra_ras.sv) -- confirmed (squash-
  // safe) push/pop, one cycle after the corresponding ID-stage peek.
  output logic            ras_push_valid,
  output logic [XLEN-1:0] ras_push_addr,
  output logic            ras_pop_valid
);

  // ------------------------------------------------------------------
  // MEM->EX / WB->EX forwarding mux (Section 4), priority
  // MEM_FWD > WB_FWD > RF. `rf_val` is the Section-3 (ID, WB->D-bypassed)
  // register value -- lowest priority here.
  // ------------------------------------------------------------------
  function automatic logic [XLEN-1:0] fwd_mux(
    logic [4:0]      raddr,
    logic [XLEN-1:0] rf_val,
    slot_ex_t        mem_lat [NSLOT],
    slot_wb_t        wb_lat  [NSLOT]
  );
    logic [XLEN-1:0] v;
    v = rf_val;
    if (raddr != 5'd0) begin
      // Apply WB_FWD first, then let MEM_FWD override -- gives MEM_FWD
      // the higher priority as required.
      for (int w = 0; w < NSLOT; w++) begin
        if (wb_lat[w].valid && wb_lat[w].reg_write && (wb_lat[w].rd_addr == raddr)) begin
          v = wb_lat[w].data;
        end
      end
      for (int w = 0; w < NSLOT; w++) begin
        if (mem_lat[w].valid && mem_lat[w].reg_write && mem_lat[w].alu_class_fwd
            && (mem_lat[w].rd_addr == raddr)) begin
          v = mem_lat[w].result;
        end
      end
    end
    return v;
  endfunction

  logic [XLEN-1:0] rs1f [NSLOT]; // forwarded rs1 (or store-data-irrelevant) per slot
  logic [XLEN-1:0] rs2f [NSLOT]; // forwarded rs2 / store-data register per slot

  always_comb begin
    for (int s = 0; s < NSLOT; s++) begin
      rs1f[s] = fwd_mux(slot_d[s].rs1_addr, slot_d[s].rs1_val, mem_fwd, wb_fwd);
      rs2f[s] = fwd_mux(slot_d[s].rs2_addr, slot_d[s].rs2_val, mem_fwd, wb_fwd);
    end
  end

  // ------------------------------------------------------------------
  // Default (non-branch-alone) per-slot ALU operand selection, by opcode.
  // ------------------------------------------------------------------
  logic [XLEN-1:0] defA [NSLOT];
  logic [XLEN-1:0] defB [NSLOT];
  alu_op_e         defOp[NSLOT];

  always_comb begin
    for (int s = 0; s < NSLOT; s++) begin
      unique case (slot_d[s].opcode)
        OPC_OP:    begin defA[s] = rs1f[s];       defB[s] = rs2f[s];       end
        OPC_OPIMM: begin defA[s] = rs1f[s];       defB[s] = slot_d[s].imm; end
        OPC_LUI:   begin defA[s] = 32'b0;         defB[s] = slot_d[s].imm; end
        OPC_AUIPC: begin defA[s] = slot_d[s].pc;  defB[s] = slot_d[s].imm; end
        OPC_LOAD:  begin defA[s] = rs1f[s];       defB[s] = slot_d[s].imm; end
        OPC_STORE: begin defA[s] = rs1f[s];       defB[s] = slot_d[s].imm; end
        default:   begin defA[s] = rs1f[s];       defB[s] = rs2f[s];       end // branch/jal/jalr @slot0: overridden elsewhere, value unused
      endcase
      defOp[s] = slot_d[s].alu_op;
    end
  end

  // ------------------------------------------------------------------
  // Lone branch/jump bundle (Section 1/4): override ALU1/ALU2/ALU3
  // operand muxes. ALU0 is left at its default (its result is simply
  // never consumed when branch_alone, matching "ALU0 stays genuinely
  // idle").
  // ------------------------------------------------------------------
  logic branch_alone;
  assign branch_alone = bundle_ctrl.branch_alone;

  logic [XLEN-1:0] finA [NSLOT];
  logic [XLEN-1:0] finB [NSLOT];
  alu_op_e         finOp[NSLOT];

  always_comb begin
    for (int s = 0; s < NSLOT; s++) begin
      finA[s] = defA[s];
      finB[s] = defB[s];
      finOp[s] = defOp[s];
    end

    if (branch_alone) begin
      if (bundle_ctrl.is_cond_branch) begin
        // ALU1: idle. branch_taken is resolved below (eq/lt_s/lt_u,
        // Section "Branch resolution") by dedicated combinational
        // comparators operating directly on (rs1f[0], rs2f[0]) -- not by
        // this ALU. (BUG-005: an earlier SPEC.md draft described this
        // slot as computing a subtract whose result feeds branch_status
        // decode; the as-built RTL uses the simpler direct-comparator
        // form instead, so this ALU is never actually consumed here --
        // same "genuinely idle" treatment as ALU0/ALU2/ALU3 elsewhere in
        // a branch-alone bundle where a slot has nothing to do. See
        // BUGS.md and SPEC.md Section 4.)
        finA[1] = 32'b0; finB[1] = 32'b0; finOp[1] = ALU_ADD;
        // ALU2: fall-through-recovery address PC+16 (Section 8; computed
        // unconditionally here for any conditional branch -- it is only
        // architecturally *consumed* for the backward/predicted case, but
        // computing it is harmless for a forward branch since it is simply
        // not selected onto the redirect mux in that case).
        finA[2] = slot_d[0].pc; finB[2] = BUNDLE_BYTES; finOp[2] = ALU_ADD;
        // ALU3: branch target PC + immediate.
        finA[3] = slot_d[0].pc; finB[3] = slot_d[0].imm; finOp[3] = ALU_ADD;
      end else if (bundle_ctrl.is_jal) begin
        // ALU1: return address PC+16 -> W1 (BUG-001: a call is always a
        // lone-branch bundle, so PC+4 would land on this same bundle's
        // own NOP-padded slot 1, not the next real instruction -- see
        // BUGS.md and SPEC.md section 4).
        finA[1] = slot_d[0].pc; finB[1] = BUNDLE_BYTES; finOp[1] = ALU_ADD;
        // ALU2: idle (JAL is unconditionally taken, no recovery path needed).
        finA[2] = 32'b0; finB[2] = 32'b0; finOp[2] = ALU_ADD;
        // ALU3: jump target PC + immediate.
        finA[3] = slot_d[0].pc; finB[3] = slot_d[0].imm; finOp[3] = ALU_ADD;
      end else if (bundle_ctrl.is_jalr) begin
        // ALU1: return address PC+16 -> W1 (BUG-001, same reason as JAL).
        finA[1] = slot_d[0].pc; finB[1] = BUNDLE_BYTES; finOp[1] = ALU_ADD;
        // ALU2: idle.
        finA[2] = 32'b0; finB[2] = 32'b0; finOp[2] = ALU_ADD;
        // ALU3: jump target rs1 + immediate.
        finA[3] = rs1f[0]; finB[3] = slot_d[0].imm; finOp[3] = ALU_ADD;
      end
    end
  end

  logic [XLEN-1:0] alu_result [NSLOT];
  always_comb begin
    for (int s = 0; s < NSLOT; s++) begin
      alu_result[s] = alu_exec(finOp[s], finA[s], finB[s]);
    end
  end

  // ------------------------------------------------------------------
  // Branch resolution (Section 8 / baseline mechanism).
  // ------------------------------------------------------------------
  logic eq, lt_s, lt_u, cond_taken, branch_taken;

  assign eq   = (rs1f[0] == rs2f[0]);
  assign lt_s = ($signed(rs1f[0]) < $signed(rs2f[0]));
  assign lt_u = (rs1f[0] < rs2f[0]);

  always_comb begin
    unique case (slot_d[0].funct3)
      3'b000: cond_taken = eq;     // BEQ
      3'b001: cond_taken = !eq;    // BNE
      3'b100: cond_taken = lt_s;   // BLT
      3'b101: cond_taken = !lt_s;  // BGE
      3'b110: cond_taken = lt_u;   // BLTU
      3'b111: cond_taken = !lt_u;  // BGEU
      default: cond_taken = 1'b0;
    endcase
  end

  assign branch_taken = bundle_ctrl.is_jal || bundle_ctrl.is_jalr ? 1'b1
                       : bundle_ctrl.is_cond_branch               ? cond_taken
                       : 1'b0;

  // Case split, see Section 8:
  //   predicted & confirmed taken  -> nothing further (net squash stayed at 1)
  //   predicted & resolves !taken  -> mispredict: squash 1 more bundle (IF/ID
  //                                    only -- ID/EX already carries the NOP
  //                                    forced in ID), redirect to ALU2 (PC+16)
  //   not predicted & taken        -> baseline: squash 2 bundles (IF/ID *and*
  //                                    ID/EX), redirect to ALU3 (target)
  //
  // NOTE (flagged spec gap): Section 8's mispredict bullet literally says
  // the redirected/squashed bundle "latches into EX for cycle N+2", but a
  // cycle-accurate trace of the rest of Section 8 only reproduces the
  // stated "net squash: 2 bundles, identical to baseline" result if that
  // squash actually targets the IF/ID latch (the bundle about to *enter*
  // ID, fetched from the wrongly-predicted target) one cycle later, not
  // the ID/EX latch. We implement the latter (IF/ID-latch squash) as the
  // only internally-consistent reading; the ID/EX latch needs no separate
  // mispredict-triggered squash because it already carries the NOP forced
  // back in ID (Section 8, bullet 1).
  logic predicted_mispredict, baseline_redirect;
  assign predicted_mispredict = branch_alone && bundle_ctrl.was_predicted  && !branch_taken;
  assign baseline_redirect    = branch_alone && !bundle_ctrl.was_predicted &&  branch_taken;

  // RAS target mismatch (Section 8 RAS extension, quadra_ras.sv): the one
  // misprediction mode predicted_mispredict/baseline_redirect above can't
  // express, because both only ever compare *direction* (taken vs not),
  // which is trivially always 1 for JALR. A RAS-redirected return is
  // "taken" by construction (same as any JALR) but its early-redirect
  // target (the RAS peek, carried via bundle_ctrl.ras_predicted_target)
  // can legitimately differ from the real, fully-forwarded target
  // (alu_result[3] -- rs1+imm, same ALU3 computation JALR's baseline
  // already uses) if the stack was wrong. Needs its own compare. Only
  // squashes ifid (1 bundle, same as predicted_mispredict) -- nothing
  // wrong-path has reached idex yet in the "was predicted" case either.
  logic ras_target_mismatch;
  assign ras_target_mismatch = branch_alone && bundle_ctrl.ras_redirected
                             && (bundle_ctrl.ras_predicted_target != alu_result[3]);

  assign ex_squash_ifid     = predicted_mispredict || baseline_redirect || ras_target_mismatch;
  assign ex_squash_idex     = baseline_redirect;
  assign ex_redirect_valid  = predicted_mispredict || baseline_redirect || ras_target_mismatch;
  assign ex_redirect_target = predicted_mispredict ? alu_result[2]   // ALU2: PC_branch+16
                                                    : alu_result[3];  // ALU3: branch/jump target
                                                                      // (also correct for
                                                                      // ras_target_mismatch/
                                                                      // baseline_redirect)

  // RAS push/pop commit (EX stage -- see quadra_ras.sv header for why
  // this, not ID, is the squash-safe commit point). Pushed value must
  // match the REAL architectural return address written to ra (ALU1,
  // above): PC+BUNDLE_BYTES, not PC+4 -- same BUG-001 reason (a call is
  // always a lone-branch bundle, so the next real instruction starts at
  // the next bundle, not this bundle's own NOP-padded slot 1).
  assign ras_push_valid = branch_alone && bundle_ctrl.is_call;
  assign ras_push_addr  = slot_d[0].pc + BUNDLE_BYTES;
  assign ras_pop_valid  = branch_alone && bundle_ctrl.ras_redirected;

  // ------------------------------------------------------------------
  // Per-slot EX/MEM latch inputs, with the branch_alone cross-slot
  // write-port overrides of the Section 4 table (only JAL/JALR's return
  // address, via W1, ever writes in a lone-branch bundle).
  // ------------------------------------------------------------------
  always_comb begin
    for (int s = 0; s < NSLOT; s++) begin
      slot_e[s].valid        = 1'b1;
      slot_e[s].rd_addr      = slot_d[s].rd_addr;
      slot_e[s].reg_write    = slot_d[s].reg_write;
      slot_e[s].alu_class_fwd= slot_d[s].reg_write && !slot_d[s].is_load;
      slot_e[s].result       = alu_result[s];
      slot_e[s].is_load      = slot_d[s].is_load;
      slot_e[s].is_store     = slot_d[s].is_store;
      slot_e[s].store_data   = rs2f[s];
      slot_e[s].funct3       = slot_d[s].funct3;
    end

    if (branch_alone) begin
      // ALU0 (slot0 itself): genuinely idle -- never writes, never touches memory.
      slot_e[0].reg_write     = 1'b0;
      slot_e[0].alu_class_fwd = 1'b0;
      slot_e[0].is_load       = 1'b0;
      slot_e[0].is_store      = 1'b0;

      // ALU2/ALU3: never write a register or touch memory in this mode.
      slot_e[2].reg_write     = 1'b0;
      slot_e[2].alu_class_fwd = 1'b0;
      slot_e[2].is_load       = 1'b0;
      slot_e[2].is_store      = 1'b0;

      slot_e[3].reg_write     = 1'b0;
      slot_e[3].alu_class_fwd = 1'b0;
      slot_e[3].is_load       = 1'b0;
      slot_e[3].is_store      = 1'b0;

      if (bundle_ctrl.is_jal || bundle_ctrl.is_jalr) begin
        // ALU1 result (PC+4) commits via W1 (Section 4 table), using the
        // branch/jump instruction's own rd (decoded at slot0).
        // ASSUMPTION (flagged): JAL/JALR's return-address write is treated
        // as a 1-cycle-latency (ALU-class) producer for MEM->EX forwarding
        // purposes, matching ALU/MUL/BRANCH -- Section 4's latency table
        // names "ALU/MUL/BRANCH" explicitly but does not separately list
        // JAL/JALR, which this spec treats identically to a normal ALU op
        // for every other purpose (Section 4 table, WB port W1).
        slot_e[1].reg_write     = (slot_d[0].rd_addr != 5'd0);
        slot_e[1].rd_addr       = slot_d[0].rd_addr;
        slot_e[1].alu_class_fwd = (slot_d[0].rd_addr != 5'd0);
        slot_e[1].is_load       = 1'b0;
        slot_e[1].is_store      = 1'b0;
      end else begin
        // Conditional branch: writes nothing.
        slot_e[1].reg_write     = 1'b0;
        slot_e[1].alu_class_fwd = 1'b0;
        slot_e[1].is_load       = 1'b0;
        slot_e[1].is_store      = 1'b0;
      end
    end
  end

endmodule : quadra_ex
