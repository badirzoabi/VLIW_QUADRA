# QUADRA cocotb Makefile.
#
# Default run uses the throwaway self-check stub (verif/stub/quadra_stub.sv --
# NOT the real RTL, see that file's header comment). Once the Chip Designer's
# real RTL exists, point VERILOG_SOURCES at it instead, e.g.:
#
#   make MODULE=test_branch_flush \
#        VERILOG_SOURCES="$(abspath ../../rtl/quadra_top.sv)"
#
# Usage:
#   make MODULE=test_if
#   make MODULE=test_id
#   make MODULE=test_ex
#   make MODULE=test_mem
#   make MODULE=test_wb
#   make MODULE=test_branch_flush
#   make MODULE=test_random
#   make MODULE=test_edge_cases
#   make all        # runs every test module in sequence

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
