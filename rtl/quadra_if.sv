// =============================================================================
// quadra_if.sv
//
// IF -- Fetch (Section 2).
//
// Owns the PC register and the Next-PC mux. The actual instruction-memory
// read (if_addr -> if_data, single-cycle combinational, Section 2) is left
// to the integrator / top level, since SPEC.md specifies it only as an
// interface, not a concrete memory array; quadra_top.sv instantiates a
// simple behavioural instruction memory for lint/elaboration purposes.
//
// The IF/ID squash-to-NOP (Section 8: the bundle IF fetched *this* cycle
// being forced to NOP as it latches into ID) is also left to quadra_top.sv,
// because it gates the IF/ID pipeline register, not anything inside this
// module.
// =============================================================================

import quadra_pkg::*;

module quadra_if (
  input  logic              clk,
  input  logic              rst_n,

  // Next-PC mux, 3 sources, priority order (Section 2, BUG-008 fix):
  //   1. ex_redirect_target   -- EX-stage branch-flush correction
  //   2. id_predicted_target  -- ID-stage predictor adder (backward Bxx)
  //   3. PC+16                -- default sequential fetch
  //
  // EX must win: id_predict_valid is computed combinationally from
  // whatever bundle is sitting in ID *this* cycle, with no check that
  // this is itself a wrong-path bundle EX is about to squash. If ID's
  // bundle is on the dead fall-through side of a branch EX is correcting
  // this same cycle (e.g. a JAL or backward branch sitting in ID right
  // after a forward conditional branch that just resolved taken in EX),
  // letting ID win sends fetch to a wrong address with no recovery --
  // the squash logic only clears bundles already in flight, it cannot
  // undo a PC that already diverged. See BUGS.md BUG-008.
  input  logic               id_predict_valid,
  input  logic [XLEN-1:0]    id_predicted_target,
  input  logic               ex_redirect_valid,
  input  logic [XLEN-1:0]    ex_redirect_target,

  output logic [XLEN-1:0]    pc_q,       // address of the bundle fetched THIS cycle
  output logic [XLEN-1:0]    if_addr     // = pc_q, to instruction memory
);

  logic [XLEN-1:0] pc_seq;
  logic [XLEN-1:0] pc_next;

  // Dedicated, always-on PC+16 adder (Section 2) -- separate from ALU3's
  // branch-target adder, since sequential fetch cannot wait on EX.
  assign pc_seq = pc_q + BUNDLE_BYTES;

  always_comb begin
    priority if (ex_redirect_valid)      pc_next = ex_redirect_target;
    else if (id_predict_valid)           pc_next = id_predicted_target;
    else                                 pc_next = pc_seq;
  end

  always_ff @(posedge clk or negedge rst_n) begin
    if (!rst_n) pc_q <= RESET_PC;
    else        pc_q <= pc_next;
  end

  assign if_addr = pc_q;

endmodule : quadra_if
