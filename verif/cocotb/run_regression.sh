#!/bin/bash
# Runs every full-pipeline cocotb test module against the real Chip
# Designer RTL via verif/adapter/quadra_top_adapter.sv, plus the separate
# unit-level quadra_mem_adapter pair. See run_benchmarks.sh (same
# directory) for the 18-kernel benchmark suite, kept separate since it's
# much slower.
#
# Must run inside WSL (or any Linux box with the cocotb/Verilator toolchain
# set up in ~/cocotb_venv) -- see run_benchmarks.sh's header comment for
# why (this repo's Windows path has a space in it) and for usage.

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

# shellcheck disable=SC1090
source "$VENV/bin/activate"
cd "$BUILD_DIR/verif/cocotb"

SRC="$(pwd)/../../rtl"
ADAPTER="$(pwd)/../adapter"
VERILOG_SOURCES="$SRC/quadra_pkg.sv $SRC/quadra_if.sv $SRC/quadra_imem.sv $SRC/quadra_id.sv $SRC/quadra_regfile.sv $SRC/quadra_ex.sv $SRC/quadra_mem.sv $SRC/quadra_wb.sv $SRC/quadra_ras.sv $ADAPTER/quadra_top_adapter.sv"
MEM_SOURCES="$SRC/quadra_pkg.sv $SRC/quadra_mem.sv $ADAPTER/quadra_mem_adapter.sv"

MODULES="test_if test_id test_ex test_mem test_wb test_branch_flush test_random test_edge_cases test_trace_capture test_packer_integration"

OVERALL=0
for m in $MODULES; do
  echo "=== $m ==="
  rm -rf sim_build
  if ! make MODULE=$m TOPLEVEL=quadra_top_adapter VERILOG_SOURCES="$VERILOG_SOURCES" sim; then
    OVERALL=1
  fi
done

echo "=== test_mem_adapter (unit-level, separate toplevel) ==="
rm -rf sim_build
if ! make MODULE=test_mem_adapter TOPLEVEL=quadra_mem_adapter VERILOG_SOURCES="$MEM_SOURCES" sim; then
  OVERALL=1
fi

exit $OVERALL
