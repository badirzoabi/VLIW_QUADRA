#!/bin/bash
# Runs the 18-kernel benchmark suite (test_quadra_benchmarks.py) against the
# real Chip Designer RTL via verif/adapter/quadra_top_adapter.sv (quadra_mem
# included, 2026-12-19 -- see that adapter's header comment / LOG.md).
#
# Must run inside WSL (or any Linux box with the cocotb/Verilator toolchain
# set up in ~/cocotb_venv) -- Verilator's generated Makefile breaks on this
# repo's Windows path (it contains " - ", see this directory's Makefile
# header comment), so this script copies rtl/ and verif/ to a space-free
# path (~/qproj_build) before running, then runs make from there.
#
# Usage, from WSL:
#   bash "$(wslpath 'C:\Users\Bader\OneDrive - Technion\Desktop\Technion\PROJECT_B\verif\cocotb\run_benchmarks.sh')"
# or, already cd'd into the repo under WSL (e.g. /mnt/c/Users/.../PROJECT_B):
#   bash verif/cocotb/run_benchmarks.sh
#
# Requires a one-time setup of ~/cocotb_venv (cocotb + Verilator) -- not
# scripted here, see LOG.md for how it was originally set up.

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
make MODULE=test_quadra_benchmarks TOPLEVEL=quadra_top_adapter VERILOG_SOURCES="$VERILOG_SOURCES" sim
