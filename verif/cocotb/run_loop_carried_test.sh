#!/bin/bash
# Runs the directed loop-carried-dependency check (test_loop_carried_dependency.py)
# against the real Chip Designer RTL via verif/adapter/quadra_top_adapter.sv.
# See run_regression.sh's header comment for why this must run inside WSL
# (this repo's Windows path has a space in it).

set -uo pipefail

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
rsync -a --delete "$REPO_ROOT/packer/" "$BUILD_DIR/packer/"

# shellcheck disable=SC1090
source "$VENV/bin/activate"
cd "$BUILD_DIR/verif/cocotb"

SRC="$(pwd)/../../rtl"
ADAPTER="$(pwd)/../adapter"
VERILOG_SOURCES="$SRC/quadra_pkg.sv $SRC/quadra_if.sv $SRC/quadra_imem.sv $SRC/quadra_id.sv $SRC/quadra_regfile.sv $SRC/quadra_ex.sv $SRC/quadra_mem.sv $SRC/quadra_wb.sv $SRC/quadra_ras.sv $ADAPTER/quadra_top_adapter.sv"

rm -rf sim_build
make MODULE=test_loop_carried_dependency TOPLEVEL=quadra_top_adapter VERILOG_SOURCES="$VERILOG_SOURCES" sim
