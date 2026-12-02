#!/bin/bash
set -e
source ~/cocotb_venv/bin/activate
cd ~/qproj_build/verif/cocotb
SRC_DIR="$(pwd)/../../rtl"
ADAPTER_DIR="$(pwd)/../adapter"
VERILOG_SOURCES="$SRC_DIR/quadra_pkg.sv $SRC_DIR/quadra_if.sv $SRC_DIR/quadra_id.sv $SRC_DIR/quadra_regfile.sv $SRC_DIR/quadra_ex.sv $SRC_DIR/quadra_wb.sv $ADAPTER_DIR/quadra_top_adapter.sv"
make MODULE=test_quadra_benchmarks TOPLEVEL=quadra_top_adapter VERILOG_SOURCES="$VERILOG_SOURCES" sim
