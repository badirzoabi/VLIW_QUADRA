#!/bin/bash
# Captures the per-cycle execution trace (test_trace_capture.py) for the 12
# small kernels tools/quadra_trace_viewer.html animates, against the real
# Chip Designer RTL via verif/adapter/quadra_top_adapter.sv. Writes
# verif/bench/trace_raw/<kernel>.json -- run tools/build_trace_json.py
# afterward to turn those into verif/bench/trace_json/<kernel>.json, then
# splice that into the viewer's embedded window.TRACE_DATA.
#
# Must run inside WSL (or any Linux box with the cocotb/Verilator toolchain
# set up in ~/cocotb_venv) -- see run_benchmarks.sh's header comment for
# why (this repo's Windows path has a space in it) and for usage.

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/../.." && pwd)"
BUILD_DIR="$HOME/qproj_build"
VENV="$HOME/cocotb_venv"

if [ ! -d "$VENV" ]; then
  echo "error: $VENV not found -- the cocotb/Verilator toolchain isn't set up in this environment." >&2
  exit 1
fi

mkdir -p "$BUILD_DIR"
rsync -a --delete "$REPO_ROOT/rtl/" "$BUILD_DIR/rtl/"
rsync -a --delete "$REPO_ROOT/verif/" "$BUILD_DIR/verif/"

# shellcheck disable=SC1090
source "$VENV/bin/activate"
cd "$BUILD_DIR/verif/cocotb"

SRC="$(pwd)/../../rtl"
ADAPTER="$(pwd)/../adapter"
VERILOG_SOURCES="$SRC/quadra_pkg.sv $SRC/quadra_if.sv $SRC/quadra_imem.sv $SRC/quadra_id.sv $SRC/quadra_regfile.sv $SRC/quadra_ex.sv $SRC/quadra_mem.sv $SRC/quadra_wb.sv $SRC/quadra_ras.sv $ADAPTER/quadra_top_adapter.sv"

rm -rf sim_build
make MODULE=test_trace_capture TOPLEVEL=quadra_top_adapter VERILOG_SOURCES="$VERILOG_SOURCES" sim

mkdir -p "$REPO_ROOT/verif/bench/trace_raw"
rsync -a --delete "$BUILD_DIR/verif/bench/trace_raw/" "$REPO_ROOT/verif/bench/trace_raw/"
