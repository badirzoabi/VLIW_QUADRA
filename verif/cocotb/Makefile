# QUADRA cocotb Makefile.
#
# Default run uses the throwaway self-check stub (verif/stub/quadra_stub.sv --
# NOT the real RTL, see that file's header comment).
#
# To run against the real Chip Designer RTL instead, point TOPLEVEL and
# VERILOG_SOURCES at the adapter under verif/adapter/ -- NOT at
# rtl/quadra_top.sv directly, which only exposes clk/rst_n (both its
# instruction and data memory are internal RTL instances, with no
# port-level interface for cocotb to drive). The adapter wires the real
# per-stage modules (quadra_if/imem/id/regfile/ex/mem/wb, unmodified --
# quadra_mem.sv since 2026-12-19, quadra_imem.sv since 2026-12-20, LOG.md)
# to the same port list this Makefile's default stub already uses, minus
# the stub's dmem_*/if_addr/if_data ports (harness.py talks to the real
# quadra_mem/quadra_imem instances' internal arrays directly instead --
# see that adapter's header comment):
#
#   make MODULE=test_branch_flush TOPLEVEL=quadra_top_adapter \
#        VERILOG_SOURCES="$(abspath ../../rtl/quadra_pkg.sv) \
#                          $(abspath ../../rtl/quadra_if.sv) \
#                          $(abspath ../../rtl/quadra_imem.sv) \
#                          $(abspath ../../rtl/quadra_id.sv) \
#                          $(abspath ../../rtl/quadra_regfile.sv) \
#                          $(abspath ../../rtl/quadra_ex.sv) \
#                          $(abspath ../../rtl/quadra_mem.sv) \
#                          $(abspath ../../rtl/quadra_wb.sv) \
#                          $(abspath ../../rtl/quadra_ras.sv) \
#                          $(abspath ../adapter/quadra_top_adapter.sv)"
#
# KNOWN ENVIRONMENT ISSUE: this repo's own path contains " - " (the OneDrive
# folder name), and GNU Make/cocotb's generated Verilator command line splits
# unquoted paths on spaces, which turns that into a bogus "-" target
# ("No rule to make target '-'"). Confirmed on cocotb 1.9.2 + Verilator 5.020.
# Workaround: copy (not symlink -- Make resolves symlinks back to the real,
# space-containing path) rtl/ and verif/ to a space-free path before running
# cocotb from it, e.g. in WSL: `cp -r rtl verif ~/qproj_build/` and run make
# from there. This is a toolchain/path limitation, not a code issue -- see
# LOG.md.
#
# Usage (always pass `sim` as an explicit target -- see note below):
#   make MODULE=test_if sim
#   make MODULE=test_id sim
#   make MODULE=test_ex sim
#   make MODULE=test_mem sim
#   make MODULE=test_wb sim
#   make MODULE=test_branch_flush sim
#   make MODULE=test_random sim
#   make MODULE=test_edge_cases sim
#   make MODULE=test_packer_integration sim   # Phase 3: packer output vs real RTL (LOG.md)
#   make all        # runs every module in ALL_MODULES in sequence
#
# verif/adapter/quadra_mem_adapter.sv + test_mem_adapter.py are a SEPARATE,
# unit-level pair: they instantiate the real rtl/quadra_mem.sv directly (no
# IF/ID/EX/WB) with raw per-slot stimulus. Now that quadra_top_adapter.sv
# also instantiates the real module (2026-12-19), this pair is no longer
# the only path that reaches it -- it remains useful as an isolated,
# minimal-stimulus cross-check:
#   make MODULE=test_mem_adapter TOPLEVEL=quadra_mem_adapter \
#        VERILOG_SOURCES="$(abspath ../../rtl/quadra_pkg.sv) \
#                          $(abspath ../../rtl/quadra_mem.sv) \
#                          $(abspath ../adapter/quadra_mem_adapter.sv)" \
#        sim
#
# NOTE: `make MODULE=<x>` with no explicit target can also cascade into
# running `all` afterward (this Makefile's own `all:` target and cocotb's
# included Makefile.sim both define targets, and GNU Make's default-goal
# resolution isn't reliable here across the two). Always pass `sim`
# explicitly to run just one module -- see LOG.md.

TOPLEVEL_LANG ?= verilog
SIM ?= verilator
TOPLEVEL = quadra_top
MODULE ?= test_if

VERILOG_SOURCES ?= $(abspath ../stub/quadra_stub.sv)

EXTRA_ARGS += --timing

export PYTHONPATH := $(shell pwd):$(PYTHONPATH)

include $(shell cocotb-config --makefiles)/Makefile.sim

ALL_MODULES = test_if test_id test_ex test_mem test_wb test_branch_flush test_random test_edge_cases

.PHONY: all
all:
	@for m in $(ALL_MODULES); do \
		echo "=== $$m ==="; \
		$(MAKE) MODULE=$$m sim || exit 1; \
	done
