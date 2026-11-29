// =============================================================================
// quadra_sva.sv -- protocol-invariant assertions, bound onto quadra_top.
//
// These check the subset of SPEC.md's invariants that are observable purely
// from the top-level interface defined in verif/DUT_INTERFACE.md (no internal
// RTL visibility assumed beyond the dbg_* mirror ports already documented
// there). Written from SPEC.md only, blind to any RTL implementation.
//
// To use: add this file (and this bind) to VERILOG_SOURCES alongside the DUT.
// Requires a simulator with assertion support (verilator: pass --assert).
// =============================================================================

module quadra_protocol_checker (
    input logic clk,
    input logic rst_n,

    input logic [31:0] if_addr,

    input logic dmem_we_0, dmem_we_1, dmem_we_2, dmem_we_3,
    input logic [31:0] dmem_addr_0, dmem_addr_1, dmem_addr_2, dmem_addr_3,

    input logic dbg_wb_valid_0, dbg_wb_valid_1, dbg_wb_valid_2, dbg_wb_valid_3,
    input logic [4:0] dbg_wb_rd_0, dbg_wb_rd_1, dbg_wb_rd_2, dbg_wb_rd_3
);

  // ---------------------------------------------------------------------
  // 1. SPEC.md section 1/7.4: every bundle fetch address is 16B-aligned.
  // ---------------------------------------------------------------------
  property p_if_addr_aligned;
    @(posedge clk) disable iff (!rst_n)
    if_addr[3:0] == 4'b0000;
  endproperty
  assert property (p_if_addr_aligned)
    else $error("PROTOCOL VIOLATION: if_addr 0x%08x not 16B-aligned", if_addr);

  // ---------------------------------------------------------------------
  // 2. SPEC.md section 5/7.6: no two Data-Memory ports may collide on the
  //    same address in the same cycle when at least one is a write. This is
  //    a packer-trusted invariant -- hardware does no runtime check -- so
  //    this assertion is really a *stimulus* sanity check (it should never
  //    fire against a conforming testbench) and a safety net in case a
  //    future DUT revision adds unexpected same-cycle write/write or
  //    read/write aliasing that the spec says must never happen.
  // ---------------------------------------------------------------------
  logic [31:0] waddr [4];
  logic        we    [4];
  always_comb begin
    we    = '{dmem_we_0, dmem_we_1, dmem_we_2, dmem_we_3};
    waddr = '{dmem_addr_0, dmem_addr_1, dmem_addr_2, dmem_addr_3};
  end

  generate
    for (genvar a = 0; a < 4; a++) begin : g_a
      for (genvar b = a + 1; b < 4; b++) begin : g_b
        property p_no_collision;
          @(posedge clk) disable iff (!rst_n)
          !(waddr[a] == waddr[b] && (we[a] || we[b]));
        endproperty
        assert property (p_no_collision)
          else $error("PROTOCOL VIOLATION: dmem ports %0d/%0d collide at 0x%08x with a write (packer-trusted non-aliasing invariant, SPEC.md 7.6)", a, b, waddr[a]);
      end
    end
  endgenerate

  // ---------------------------------------------------------------------
  // 3. SPEC.md section 3: "the packer's within-bundle WAW check guarantees
  //    at most one WB port targets any given register number in a given
  //    cycle." Checkable directly on the dbg_wb_* mirror ports.
  // ---------------------------------------------------------------------
  logic        wv   [4];
  logic [4:0]  wrd  [4];
  always_comb begin
    wv  = '{dbg_wb_valid_0, dbg_wb_valid_1, dbg_wb_valid_2, dbg_wb_valid_3};
    wrd = '{dbg_wb_rd_0, dbg_wb_rd_1, dbg_wb_rd_2, dbg_wb_rd_3};
  end

  generate
    for (genvar a = 0; a < 4; a++) begin : g_wa
      for (genvar b = a + 1; b < 4; b++) begin : g_wb
        property p_no_waw_same_cycle;
          @(posedge clk) disable iff (!rst_n)
          !(wv[a] && wv[b] && wrd[a] == wrd[b] && wrd[a] != 5'd0);
        endproperty
        assert property (p_no_waw_same_cycle)
          else $error("PROTOCOL VIOLATION: WB ports %0d/%0d both valid targeting x%0d same cycle (SPEC.md section 3's no-arbitration-needed guarantee violated)", a, b, wrd[a]);
      end
    end
  endgenerate

endmodule

bind quadra_top quadra_protocol_checker u_quadra_protocol_checker (
    .clk(clk),
    .rst_n(rst_n),
    .if_addr(if_addr),
    .dmem_we_0(dmem_we_0), .dmem_we_1(dmem_we_1), .dmem_we_2(dmem_we_2), .dmem_we_3(dmem_we_3),
    .dmem_addr_0(dmem_addr_0), .dmem_addr_1(dmem_addr_1), .dmem_addr_2(dmem_addr_2), .dmem_addr_3(dmem_addr_3),
    .dbg_wb_valid_0(dbg_wb_valid_0), .dbg_wb_valid_1(dbg_wb_valid_1), .dbg_wb_valid_2(dbg_wb_valid_2), .dbg_wb_valid_3(dbg_wb_valid_3),
    .dbg_wb_rd_0(dbg_wb_rd_0), .dbg_wb_rd_1(dbg_wb_rd_1), .dbg_wb_rd_2(dbg_wb_rd_2), .dbg_wb_rd_3(dbg_wb_rd_3)
);
