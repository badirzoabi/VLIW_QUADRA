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
// - A branch/jump may now share a bundle with independent instructions
//   ahead of it (Section 1 relaxation, 2026-12-22, LOG.md): its own
//   slot's ALU computes its TARGET address, same as every other opcode
//   computes its own result on its own ALU -- no slot is ever stolen
//   from a neighbor. One dedicated (non-ALU) adder, branch_pc16, covers
//   the one remaining value a branch/jump needs at the same time as its
//   target (a conditional branch's fall-through-recovery address, or
//   JAL/JALR's return address).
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
  // Per-slot ALU operand selection, by opcode. A branch/jump slot
  // computes its own TARGET address here (Section 4) -- PC+imm for a
  // conditional branch or JAL, rs1+imm for JALR -- using its own ALU,
  // the same way every other opcode uses its own ALU for its own result.
  // This is what frees ALU1-3 from ever being stolen by a neighboring
  // branch/jump (Section 1 relaxation, 2026-12-22, LOG.md): every slot's
  // ALU is always doing that slot's own real work, regardless of what
  // else is in the bundle.
  // ------------------------------------------------------------------
  logic [XLEN-1:0] defA [NSLOT];
  logic [XLEN-1:0] defB [NSLOT];
  alu_op_e         defOp[NSLOT];

  always_comb begin
    for (int s = 0; s < NSLOT; s++) begin
      unique case (slot_d[s].opcode)
        OPC_OP:     begin defA[s] = rs1f[s];      defB[s] = rs2f[s];       end
        OPC_OPIMM:  begin defA[s] = rs1f[s];      defB[s] = slot_d[s].imm; end
        OPC_LUI:    begin defA[s] = 32'b0;        defB[s] = slot_d[s].imm; end
        OPC_AUIPC:  begin defA[s] = slot_d[s].pc; defB[s] = slot_d[s].imm; end
        OPC_LOAD:   begin defA[s] = rs1f[s];      defB[s] = slot_d[s].imm; end
        OPC_STORE:  begin defA[s] = rs1f[s];      defB[s] = slot_d[s].imm; end
        OPC_BRANCH: begin defA[s] = slot_d[s].pc; defB[s] = slot_d[s].imm; end // target = PC + imm
        OPC_JAL:    begin defA[s] = slot_d[s].pc; defB[s] = slot_d[s].imm; end // target = PC + imm
        OPC_JALR:   begin defA[s] = rs1f[s];      defB[s] = slot_d[s].imm; end // target = rs1 + imm
        default:    begin defA[s] = rs1f[s];      defB[s] = rs2f[s];       end
      endcase
      defOp[s] = slot_d[s].alu_op; // ALU_ADD for every case above except OPC_OP/OPIMM
    end
  end

  logic [XLEN-1:0] alu_result [NSLOT];
  always_comb begin
    for (int s = 0; s < NSLOT; s++) begin
      alu_result[s] = alu_exec(defOp[s], defA[s], defB[s]);
    end
  end

  // The one piece of dedicated (non-ALU) adder hardware this scheme
  // still needs: a branch/jump's own slot's ALU is busy computing its
  // TARGET address (above), so a second value -- bundle_pc+16, i.e. the
  // start of the NEXT bundle -- is computed here instead. It serves two
  // different consumers below: a conditional branch's fall-through-
  // recovery address (mispredict-false correction, Section 8), and
  // JAL/JALR's return-address write (Section 4) -- the exact same
  // "next bundle" address either way.
  //
  // IMPORTANT: this must be the BUNDLE's base PC (slot_d[0].pc) plus 16,
  // NOT the branch/jump's own slot_d[bs].pc plus 16 -- since nothing may
  // follow a branch/jump in its own bundle (Section 1 invariant), the
  // real next-instruction/fall-through address is always the next
  // bundle's slot 0, regardless of which slot bs the branch/jump itself
  // sits in. Using slot_d[bs].pc here (bug, 2026-12-22: found via
  // rv_towers/md5sum mismatches once JAL started sharing bundles with
  // preceding instructions) overshoots by 4*bs bytes whenever bs > 0.
  logic branch_present;
  logic [1:0] bs; // branch_slot
  assign branch_present = bundle_ctrl.branch_present;
  assign bs             = bundle_ctrl.branch_slot;

  logic [XLEN-1:0] branch_pc16;
  assign branch_pc16 = slot_d[0].pc + BUNDLE_BYTES;

  // ------------------------------------------------------------------
  // Branch resolution (Section 8 / baseline mechanism).
  // ------------------------------------------------------------------
  logic eq, lt_s, lt_u, cond_taken, branch_taken;

  assign eq   = (rs1f[bs] == rs2f[bs]);
  assign lt_s = ($signed(rs1f[bs]) < $signed(rs2f[bs]));
  assign lt_u = (rs1f[bs] < rs2f[bs]);

  always_comb begin
    unique case (slot_d[bs].funct3)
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
  //                                    forced in ID), redirect to branch_pc16
  //   not predicted & taken        -> baseline: squash 2 bundles (IF/ID *and*
  //                                    ID/EX), redirect to the branch slot's
  //                                    own ALU result (its target address)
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
  assign predicted_mispredict = branch_present && bundle_ctrl.was_predicted  && !branch_taken;
  assign baseline_redirect    = branch_present && !bundle_ctrl.was_predicted &&  branch_taken;

  // Target address: the branch/jump slot's own ALU result (Section 4 --
  // every slot computes its own result; for a branch/jump slot that's
  // its target address, per the defA/defB cases above).
  logic [XLEN-1:0] branch_target;
  assign branch_target = alu_result[bs];

  // RAS target mismatch (Section 8 RAS extension, quadra_ras.sv): the one
  // misprediction mode predicted_mispredict/baseline_redirect above can't
  // express, because both only ever compare *direction* (taken vs not),
  // which is trivially always 1 for JALR. A RAS-redirected return is
  // "taken" by construction (same as any JALR) but its early-redirect
  // target (the RAS peek, carried via bundle_ctrl.ras_predicted_target)
  // can legitimately differ from the real, fully-forwarded target
  // (branch_target -- rs1+imm, same computation JALR's baseline already
  // uses) if the stack was wrong. Needs its own compare. Only squashes
  // ifid (1 bundle, same as predicted_mispredict) -- nothing wrong-path
  // has reached idex yet in the "was predicted" case either.
  logic ras_target_mismatch;
  assign ras_target_mismatch = branch_present && bundle_ctrl.ras_redirected
                             && (bundle_ctrl.ras_predicted_target != branch_target);

  assign ex_squash_ifid     = predicted_mispredict || baseline_redirect || ras_target_mismatch;
  assign ex_squash_idex     = baseline_redirect;
  assign ex_redirect_valid  = predicted_mispredict || baseline_redirect || ras_target_mismatch;
  assign ex_redirect_target = predicted_mispredict ? branch_pc16    // PC_branch+16 (recovery)
                                                    : branch_target; // branch/jump target
                                                                     // (also correct for
                                                                     // ras_target_mismatch/
                                                                     // baseline_redirect)

  // RAS push/pop commit (EX stage -- see quadra_ras.sv header for why
  // this, not ID, is the squash-safe commit point). Pushed value must
  // match the REAL architectural return address written to ra (below):
  // PC_branch+BUNDLE_BYTES, not PC_branch+4 (BUG-001: the next real
  // instruction starts at the next bundle, not a slot within this one).
  assign ras_push_valid = branch_present && bundle_ctrl.is_call;
  assign ras_push_addr  = branch_pc16;
  assign ras_pop_valid  = branch_present && bundle_ctrl.ras_redirected;

  // ------------------------------------------------------------------
  // Per-slot EX/MEM latch inputs (Section 4/5). Every slot's own decode
  // already carries its own correct reg_write/is_load/is_store (Section
  // 1 relaxation, 2026-12-22: no more cross-slot W-port override -- a
  // branch/jump slot writes through its OWN port now, same as any other
  // slot). The one remaining per-slot override: JAL/JALR's result is its
  // return address (branch_pc16), not what its ALU computed (which is
  // its target address, consumed above instead, never through a W port).
  // ------------------------------------------------------------------
  always_comb begin
    for (int s = 0; s < NSLOT; s++) begin
      slot_e[s].valid        = 1'b1;
      slot_e[s].rd_addr      = slot_d[s].rd_addr;
      slot_e[s].reg_write    = slot_d[s].reg_write;
      slot_e[s].alu_class_fwd= slot_d[s].reg_write && !slot_d[s].is_load;
      slot_e[s].result       = (slot_d[s].is_jal || slot_d[s].is_jalr) ? branch_pc16 : alu_result[s];
      slot_e[s].is_load      = slot_d[s].is_load;
      slot_e[s].is_store     = slot_d[s].is_store;
      slot_e[s].store_data   = rs2f[s];
      slot_e[s].funct3       = slot_d[s].funct3;
    end
  end

endmodule : quadra_ex
