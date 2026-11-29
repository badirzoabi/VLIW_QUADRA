// =============================================================================
// quadra_regfile.sv
//
// 8-read / 4-write register file (Section 0 / Section 3).
// Combinational read, synchronous write, x0 hardwired to zero.
//
// The WB->D bypass described in Section 3 is implemented by the caller
// (quadra_id.sv), which compares its 8 requested register numbers against
// the 4 WB ports and overrides this module's raw array-read value when a
// same-cycle write is in flight. That keeps this module a plain array,
// exactly matching the spec's framing ("the register file has
// combinational read / synchronous write... a write landing this cycle is
// not visible... without an explicit bypass" -- i.e. the bypass is
// explicitly extra logic around a plain array, not a feature of the array
// itself).
// =============================================================================

import quadra_pkg::*;

module quadra_regfile #(
  parameter int NPORT_R = 2*NSLOT,   // 8 read ports
  parameter int NPORT_W = NSLOT      // 4 write ports
) (
  input  logic                   clk,
  input  logic                   rst_n,

  input  logic [4:0]             raddr   [NPORT_R],
  output logic [XLEN-1:0]        rdata   [NPORT_R],   // raw array read (no bypass)

  input  logic                   wen     [NPORT_W],
  input  logic [4:0]             waddr   [NPORT_W],
  input  logic [XLEN-1:0]        wdata   [NPORT_W]
);

  logic [XLEN-1:0] regs [NREG];

  // ---------------- combinational read ----------------
  always_comb begin
    for (int p = 0; p < NPORT_R; p++) begin
      rdata[p] = (raddr[p] == 5'd0) ? 32'b0 : regs[raddr[p]];
    end
  end

  // ---------------- synchronous write ----------------
  // Section 7, invariant 1 (packer's within-bundle WAW check) guarantees
  // at most one of the 4 write ports targets any given register number in
  // a given cycle, so no inter-port arbitration is needed here either.
  always_ff @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      for (int r = 0; r < NREG; r++) regs[r] <= 32'b0;
    end else begin
      for (int w = 0; w < NPORT_W; w++) begin
        if (wen[w] && (waddr[w] != 5'd0)) begin
          regs[waddr[w]] <= wdata[w];
        end
      end
    end
  end

endmodule : quadra_regfile
