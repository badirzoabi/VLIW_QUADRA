// =============================================================================
// quadra_pkg.sv
//
// QUADRA -- 4-wide, statically-scheduled VLIW RV32I pipeline.
// Shared types, opcode constants and small decode helpers used by every
// pipeline-stage module. Written strictly from SPEC.md (no other project
// file was consulted -- see the implementation report for flagged gaps).
// =============================================================================

package quadra_pkg;

  localparam int XLEN  = 32;
  localparam int NSLOT = 4;          // 4-wide bundle (Section 0 / Section 1)
  localparam int NREG  = 32;

  // Reset vector for the PC. Not specified by SPEC.md -- chosen as a
  // reasonable default (ASSUMPTION, flagged in the report).
  localparam logic [XLEN-1:0] RESET_PC = 32'h0000_0000;

  // Bundles are 4 x 32-bit words, naturally 16B-aligned (Section 1).
  localparam logic [31:0] NOP_INSTR = 32'h0000_0013; // ADDI x0,x0,0

  // Single source of truth for the bundle's width in bytes -- every
  // "+16" used throughout IF/EX (sequential fetch, JAL/JALR return
  // address, the backward-branch fall-through-recovery address) derives
  // from this instead of repeating the literal 32'd16 independently at
  // each site. Mirrors the packer-side BUNDLE_BYTES in packer/packer/isa.py.
  localparam logic [XLEN-1:0] BUNDLE_BYTES = 32'(NSLOT * 4);

  // --------------------------------------------------------------------
  // RV32I opcode map (bits [6:0]) -- the only opcodes SPEC.md's scope
  // requires: base ALU/branch/load-store/jump classes. No CSR, no
  // exceptions/interrupts/privilege (explicitly out of scope, Section "Scope").
  // --------------------------------------------------------------------
  localparam logic [6:0] OPC_LOAD   = 7'b0000011;
  localparam logic [6:0] OPC_STORE  = 7'b0100011;
  localparam logic [6:0] OPC_OP     = 7'b0110011; // R-type ALU, incl. MUL
  localparam logic [6:0] OPC_OPIMM  = 7'b0010011; // I-type ALU
  localparam logic [6:0] OPC_LUI    = 7'b0110111;
  localparam logic [6:0] OPC_AUIPC  = 7'b0010111;
  localparam logic [6:0] OPC_BRANCH = 7'b1100011;
  localparam logic [6:0] OPC_JAL    = 7'b1101111;
  localparam logic [6:0] OPC_JALR   = 7'b1100111;

  // --------------------------------------------------------------------
  // ALU operation encoding (Section 4's op list: add/sub/and/or/xor/
  // sll/srl/sra/slt/sltu/mul). ALU_PASSB is used for LUI (result = imm,
  // operand A unused) and for the lone-branch-bundle address/target
  // adds, which are plain ADDs on overridden operands.
  // --------------------------------------------------------------------
  typedef enum logic [3:0] {
    ALU_ADD,
    ALU_SUB,
    ALU_SLL,
    ALU_SLT,
    ALU_SLTU,
    ALU_XOR,
    ALU_SRL,
    ALU_SRA,
    ALU_OR,
    ALU_AND,
    ALU_MUL,
    ALU_PASSB
  } alu_op_e;

  // --------------------------------------------------------------------
  // Per-slot decode result, latched IF/ID -> ID/EX (Section 3).
  // `pc` is this instruction's *own* byte address (bundle_base + 4*slot),
  // required for AUIPC/JAL PC-relative semantics (Section 1).
  // --------------------------------------------------------------------
  typedef struct packed {
    logic              valid;      // 1 for every slot incl. NOPs (NOPs are
                                    // harmless -- Section 1); only used by
                                    // RTL for readability/assertions.
    logic [XLEN-1:0]   pc;
    logic [4:0]        rs1_addr;
    logic [4:0]        rs2_addr;   // or store-data register (Section 3)
    logic [4:0]        rd_addr;
    logic [XLEN-1:0]   rs1_val;    // register value read in ID, post WB->D bypass
    logic [XLEN-1:0]   rs2_val;    // (Section 3). Further forwarded in EX via
                                    // MEM->EX / WB->EX (Section 4) using rs1_addr/
                                    // rs2_addr -- these are the "RF" priority-3 source.
    logic [XLEN-1:0]   imm;
    logic [2:0]        funct3;
    logic [6:0]        funct7;
    logic [6:0]        opcode;
    logic              is_alu;     // ALU-class (R/I-type ALU, LUI, AUIPC)
    logic              is_load;
    logic              is_store;
    logic              is_branch;  // conditional branch (Bxx)
    logic              is_jal;
    logic              is_jalr;
    logic              reg_write;  // writes rd_addr at WB (own slot's port)
    alu_op_e           alu_op;
  } slot_dec_t;

  // Bundle-level control, carried alongside the 4 slot_dec_t through
  // ID/EX (Section 1 branch-slot detection + Section 8 prediction).
  //
  // branch_slot generalizes the old "lone branch bundle, always slot 0"
  // rule: the packer may now schedule independent instructions ahead of
  // a branch/jump in the same bundle (nothing may follow it -- Section 1
  // invariant 2, relaxed). At most one branch/jump per bundle still
  // holds (packer-trusted); branch_slot names which slot it's in.
  typedef struct packed {
    logic        branch_present; // some slot holds a branch/jump this bundle
    logic [1:0]  branch_slot;    // which slot (meaningful only if branch_present)
    logic is_cond_branch; // branch_slot is Bxx
    logic is_jal;
    logic is_jalr;
    logic was_predicted;  // branch_slot was decoded in ID as a predicted
                           // backward conditional branch, a JAL, or a
                           // RAS-predicted return (all three get the
                           // ID-stage early redirect, Section 8 + its
                           // adopted JAL/RAS extensions)
    logic is_call;             // branch_slot is `JAL ra, target` -- push on confirm (EX)
    logic ras_redirected;      // branch_slot is a ret-shaped JALR AND the RAS had a
                                // valid entry, so its peek drove this cycle's
                                // ID-stage redirect -- pop on confirm (EX)
    logic [XLEN-1:0] ras_predicted_target; // the peeked value used above,
                                            // carried to EX for the target
                                            // compare (meaningful only when
                                            // ras_redirected is set)
  } bundle_ctrl_t;

  // Per-slot EX-stage result, latched EX/MEM -> MEM (Section 4/5).
  typedef struct packed {
    logic              valid;
    logic [4:0]        rd_addr;
    logic              reg_write;      // eligible destination for this slot
    logic              alu_class_fwd;  // 1-cycle-latency producer (ALU/MUL/
                                        // BRANCH-class write, incl. JAL/JALR
                                        // return address) -- eligible for
                                        // MEM->EX forwarding (Section 4).
    logic [XLEN-1:0]   result;         // ALU result, or MEM address
    logic              is_load;
    logic              is_store;
    logic [XLEN-1:0]   store_data;
    logic [2:0]        funct3;         // load/store width+sign
  } slot_ex_t;

  // Per-slot WB-stage result, latched MEM/WB -> WB (Section 6).
  typedef struct packed {
    logic              valid;
    logic [4:0]        rd_addr;
    logic              reg_write;
    logic [XLEN-1:0]   data;
  } slot_wb_t;

  // --------------------------------------------------------------------
  // Immediate decoders -- standard RV32I I/S/B/U/J formats.
  // --------------------------------------------------------------------
  function automatic logic [31:0] imm_i(logic [31:0] insn);
    imm_i = {{20{insn[31]}}, insn[31:20]};
  endfunction

  function automatic logic [31:0] imm_s(logic [31:0] insn);
    imm_s = {{20{insn[31]}}, insn[31:25], insn[11:7]};
  endfunction

  function automatic logic [31:0] imm_b(logic [31:0] insn);
    imm_b = {{19{insn[31]}}, insn[31], insn[7], insn[30:25], insn[11:8], 1'b0};
  endfunction

  function automatic logic [31:0] imm_u(logic [31:0] insn);
    imm_u = {insn[31:12], 12'b0};
  endfunction

  function automatic logic [31:0] imm_j(logic [31:0] insn);
    imm_j = {{11{insn[31]}}, insn[31], insn[19:12], insn[20], insn[30:21], 1'b0};
  endfunction

  // Generic ALU execute, shared by every per-slot ALU and by every
  // overridden lone-branch-bundle adder (Section 4).
  function automatic logic [31:0] alu_exec(alu_op_e op, logic [31:0] a, logic [31:0] b);
    unique case (op)
      ALU_ADD   : alu_exec = a + b;
      ALU_SUB   : alu_exec = a - b;
      ALU_SLL   : alu_exec = a << b[4:0];
      ALU_SLT   : alu_exec = {31'b0, $signed(a) < $signed(b)};
      ALU_SLTU  : alu_exec = {31'b0, a < b};
      ALU_XOR   : alu_exec = a ^ b;
      ALU_SRL   : alu_exec = a >> b[4:0];
      ALU_SRA   : alu_exec = $signed(a) >>> b[4:0];
      ALU_OR    : alu_exec = a | b;
      ALU_AND   : alu_exec = a & b;
      ALU_MUL   : alu_exec = a * b;     // RV32M MUL: low 32 bits of product.
                                         // (ASSUMPTION: only MUL is implemented;
                                         // SPEC.md's op list names "mul" but
                                         // never mentions MULH/MULHSU/MULHU/
                                         // DIV/REM, which are out of this
                                         // RV32I-scoped spec's stated scope.)
      ALU_PASSB : alu_exec = b;
      default   : alu_exec = 32'b0;
    endcase
  endfunction

endpackage : quadra_pkg
