// =============================================================================
// quadra_imem.sv
//
// IMEM -- Instruction memory (Section 2's if_addr/if_data boundary, now
// backed by real storage instead of a testbench model).
//
// Single read port: if_addr in, if_data (that address's 128-bit bundle) out,
// purely combinational -- fetch issues exactly one request per cycle (one PC,
// one bundle), never more, so unlike data memory (quadra_mem.sv, 4 independent
// R/W ports) this module needs no banking, no multi-port cell, and no
// packer-level restriction: a plain single-port array already matches the
// real access pattern (2026-12-20, LOG.md, option-1 SRAM study). There is no
// write port driven by the datapath -- nothing in the ISA ever stores to
// instruction memory -- so loading a program is purely a testbench/boot-time
// concern: verif/cocotb/harness.py pokes `mem[]` directly through a
// hierarchical reference (same technique already used for quadra_mem.sv's own
// `mem[]`, see u_mem.mem in quadra_top_adapter.sv) before releasing reset. A
// real implementation's equivalent would be a boot-load sequence writing
// through this same array before the core's first fetch, or a mask-
// programmed ROM if the program never changes post-fabrication; either way,
// that load path is out of scope for this module, same as $readmemh-style
// elaboration-time loading was ruled out for quadra_top.sv (see that file's
// own header).
//
// SPEC.md Section 2 specifies if_addr/if_data only as an interface; the
// word-addressed array here is a self-contained behavioural stand-in for
// lint/elaboration purposes, not a spec requirement.
// =============================================================================

import quadra_pkg::*;

module quadra_imem #(
  parameter int IMEM_BYTES = 65536
) (
  input  logic [31:0]  if_addr,
  output logic [127:0] if_data
);

  localparam int AW      = $clog2(IMEM_BYTES);
  localparam int NBUNDLE = IMEM_BYTES / 16;

  logic [127:0] mem [NBUNDLE];

  assign if_data = mem[if_addr[AW-1:4]];

endmodule : quadra_imem
