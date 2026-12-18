// =============================================================================
// quadra_ras.sv
//
// Section 8 extension: a small return-address stack (RAS), predicting
// `JALR` function returns (the `ret` shape: rd=x0, rs1=ra(x1), imm=0)
// only. Every other JALR (computed/indirect jumps -- function pointers,
// switch-table dispatch) and every JAL stay exactly as today: JAL keeps
// its existing, unconditional ID-stage redirect; a non-"ret"-shaped
// JALR keeps the EX-stage baseline.
//
// Why a RAS and not a saturating-counter table (contrast with the
// forward-conditional-branch predictor this project tried and reverted,
// see reports/forward_branch_predictor_study.html): that predictor died
// because forward-branch misprediction cost is asymmetric here (a wrong
// "taken" guess costs 2 bundles where doing nothing costs 0), so it
// needed >67% precision just to break even, which no saturating counter
// delivered on this suite. A return almost always goes back to exactly
// its matching call site -- measured 100% precision, zero mispredicts,
// zero underflows across all 16 kernels (588 of 588 dynamic returns),
// comfortably clearing that bar. Depth: max real call-stack depth
// measured across the suite is 11 (rv_towers, 7-disc recursion); 16
// entries covers it with margin.
//
// Squash-safety (why push/pop are driven from EX, not ID): a bundle
// that is fully, validly decoded in ID is NOT guaranteed to be on the
// correct path -- `ex_squash_idex` (quadra_ex.sv) can still discard it
// one stage later, if the bundle immediately behind it in EX turns out
// to be an unpredicted-taken forward branch. By the time a bundle is
// latched into EX (idex_slot_q/idex_bctrl_q), it has already survived
// every squash gate this design has (both ex_squash_ifid, applied
// before ID, and ex_squash_idex, applied entering EX) -- so EX is this
// design's only point where "commit a persistent state mutation" is
// safe. The ID-stage PEEK (used for the early redirect, mirroring how
// backward-branch/JAL prediction already works) is a pure read with no
// mutation, so it carries none of this risk even though it runs one
// stage earlier than the corresponding commit.
//
// Overflow: on a push past NDEPTH, nothing is pushed or overwritten --
// an `overflow` counter tracks how many un-trackable frames are above
// the physical array; peek is invalid whenever overflow != 0. On pop,
// overflow decrements first if nonzero. This never predicts incorrectly
// -- deeper recursion than NDEPTH just stops getting sped up until it
// unwinds back into range, same "never wrong, sometimes not helpful"
// philosophy as this project's other speculative mechanisms.
// =============================================================================

import quadra_pkg::*;

module quadra_ras #(
  parameter int NDEPTH = 16
) (
  input  logic            clk,
  input  logic             rst_n,

  // ---- peek (ID stage, combinational read) ----
  output logic             peek_valid,
  output logic [XLEN-1:0]  peek_target,

  // ---- push (EX stage, confirmed `JAL ra, target`) ----
  input  logic             push_valid,
  input  logic [XLEN-1:0]  push_addr,

  // ---- pop (EX stage, confirmed RAS-redirected return) ----
  input  logic             pop_valid
);

  localparam int PBITS = $clog2(NDEPTH + 1); // sp itself ranges 0..NDEPTH (needs the extra bit)
  localparam int IBITS = $clog2(NDEPTH);     // an actual `stack` index is always < NDEPTH

  logic [XLEN-1:0] stack [NDEPTH];
  logic [PBITS-1:0] sp;       // count of valid physical entries, 0..NDEPTH
  logic [15:0]      overflow; // frames pushed beyond NDEPTH, not physically stored

  assign peek_valid  = (overflow == '0) && (sp != '0);
  assign peek_target = stack[IBITS'(sp - 1'b1)]; // sp!=0 here (peek_valid), so sp-1 < NDEPTH

  always_ff @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      sp       <= '0;
      overflow <= '0;
    end else begin
      // At most one of push_valid/pop_valid fires in a cycle -- a return
      // and a call can never share a bundle (Section 1: a branch/jump
      // opcode is always alone in its own bundle).
      if (push_valid) begin
        if (overflow != '0) begin
          overflow <= overflow + 16'd1;
        end else if (sp == NDEPTH[PBITS-1:0]) begin
          overflow <= overflow + 16'd1;
        end else begin
          stack[IBITS'(sp)] <= push_addr; // sp < NDEPTH here (else-branch of the full check above)
          sp                <= sp + 1'b1;
        end
      end else if (pop_valid) begin
        if (overflow != '0) begin
          overflow <= overflow - 16'd1;
        end else if (sp != '0) begin
          sp <= sp - 1'b1;
        end
        // sp == 0 && overflow == 0: genuine underflow (malformed code --
        // return with no matching call ever observed); no-op, matching
        // this cycle's peek_valid, which was already false.
      end
    end
  end

endmodule : quadra_ras
