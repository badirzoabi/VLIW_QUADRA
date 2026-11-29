// =============================================================================
// quadra_wb.sv
//
// WB -- Writeback (Section 6).
//
// 4 write ports (W0-W3), positionally bound to slots 0-3 (Section 0).
// Port i writes RF[slot_i.rd] = result_i when slot i's decode marked it
// as register-writing (ALU-class non-branch, or a load) AND rd != x0.
// All other cycles/slots: no write.
//
// This module is a thin, explicit re-statement of that rule over the
// MEM/WB latch contents; upstream (ID/EX decode) already never sets
// reg_write for an x0 destination, so the rd!=x0 check here is
// belt-and-suspenders, matching the spec's explicit "x0 ... writes to it
// are no-ops" (Section 3).
//
// The same {wb_en, wb_rd, wb_data} per port feed three consumers:
//   - the register file's 4 write ports (commit),
//   - quadra_id's WB->D bypass (Section 3),
//   - (indirectly, via the MEM/WB latch itself, not this module) EX's
//     WB->EX forward (Section 4) -- that one reads the latch directly,
//     one cycle "older" than this module's combinational view of it.
// =============================================================================

import quadra_pkg::*;

module quadra_wb (
  input  slot_wb_t  slot_w [NSLOT],   // from MEM/WB latch

  output logic              wb_en   [NSLOT],
  output logic [4:0]        wb_rd   [NSLOT],
  output logic [XLEN-1:0]   wb_data [NSLOT]
);

  always_comb begin
    for (int s = 0; s < NSLOT; s++) begin
      wb_en[s]   = slot_w[s].valid && slot_w[s].reg_write && (slot_w[s].rd_addr != 5'd0);
      wb_rd[s]   = slot_w[s].rd_addr;
      wb_data[s] = slot_w[s].data;
    end
  end

endmodule : quadra_wb
