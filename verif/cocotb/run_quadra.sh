#!/bin/bash
# `quadra` CLI: runs a packed program (packer/pack_cli.py's output) against
# the real Chip Designer RTL via verif/adapter/quadra_top_adapter.sv, and
# reports cycles/bundles. By default also runs the SAME program (NOP-
# stripped, flat-assembled) against the baseline scalar core and diffs
# every memory address the baseline wrote against QUADRA's own value at
# that address.
#
# Must run inside WSL (or any Linux box with the cocotb/Verilator toolchain
# set up in ~/cocotb_venv) -- see run_benchmarks.sh's header for why (this
# repo's Windows path has spaces, which breaks Verilator's generated
# Makefile).
#
# Usage, from WSL:
#   bash "$(wslpath 'C:\Users\Bader\...\PROJECT_B\verif\cocotb\run_quadra.sh')" code_packed.S
# or, already cd'd into the repo under WSL:
#   bash verif/cocotb/run_quadra.sh code_packed.S [done_addr] [done_val] [max_cycles] [0|1 baseline]
#
# Data-memory addressing (only matters if baseline comparison is on, the
# default): every load/store in your program must address data relative
# to 0x80000000 (materialize it once via `LUI breg, 0x80000`, then small
# offsets off breg) -- that's the baseline core's real data region
# (baseline/riscv-simple-sv/core/common/constants.sv); QUADRA's own memory
# accepts the same absolute addresses directly. The DONE flag (default
# addr 0x800001f8, val 1) must be in that same region: end your program
# with a store of done_val to done_addr, then an infinite self-branch.

set -euo pipefail

if [ $# -lt 1 ]; then
  echo "usage: $0 <packed.S> [done_addr] [done_val] [max_cycles] [baseline:0|1]" >&2
  exit 1
fi

PACKED_FILE_IN="$1"
DONE_ADDR="${2:-0x800001f8}"
DONE_VAL="${3:-1}"
MAX_CYCLES="${4:-200000}"
BASELINE="${5:-1}"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/../.." && pwd)"
BUILD_DIR="$HOME/qproj_build"
VENV="$HOME/cocotb_venv"

if [ ! -d "$VENV" ]; then
  echo "error: $VENV not found -- the cocotb/Verilator toolchain isn't set up in this environment." >&2
  exit 1
fi

# PACKED_FILE_IN may be a Windows path (e.g. "C:\...\x.S" or "C:/.../x.S",
# passed straight through from the Windows side) -- convert only if it
# actually looks like one (drive-letter colon or backslashes); a path
# already in /mnt/c/... Linux form must pass through untouched, since
# `wslpath -u` on an already-Linux path does NOT just return it as-is.
case "$PACKED_FILE_IN" in
  [A-Za-z]:*|*\\*)
    PACKED_FILE_WSL="$(wslpath -u "$PACKED_FILE_IN")"
    ;;
  *)
    PACKED_FILE_WSL="$PACKED_FILE_IN"
    ;;
esac

mkdir -p "$BUILD_DIR"
rsync -a --delete "$REPO_ROOT/rtl/" "$BUILD_DIR/rtl/"
rsync -a --delete "$REPO_ROOT/verif/" "$BUILD_DIR/verif/"
rsync -a --delete "$REPO_ROOT/packer/" "$BUILD_DIR/packer/"
cp "$PACKED_FILE_WSL" "$BUILD_DIR/_quadra_cli_input.S"

# shellcheck disable=SC1090
source "$VENV/bin/activate"
cd "$BUILD_DIR/verif/cocotb"

SRC="$(pwd)/../../rtl"
ADAPTER="$(pwd)/../adapter"
VERILOG_SOURCES="$SRC/quadra_pkg.sv $SRC/quadra_if.sv $SRC/quadra_imem.sv $SRC/quadra_id.sv $SRC/quadra_regfile.sv $SRC/quadra_ex.sv $SRC/quadra_mem.sv $SRC/quadra_wb.sv $SRC/quadra_ras.sv $ADAPTER/quadra_top_adapter.sv"

export QUADRA_CLI_PACKED_FILE="$BUILD_DIR/_quadra_cli_input.S"
export QUADRA_CLI_DONE_ADDR="$DONE_ADDR"
export QUADRA_CLI_DONE_VAL="$DONE_VAL"
export QUADRA_CLI_MAX_CYCLES="$MAX_CYCLES"
export QUADRA_CLI_BASELINE="$BASELINE"

rm -rf sim_build
LOG="$BUILD_DIR/_quadra_cli_run.log"
set +e
make MODULE=test_quadra_cli_run TOPLEVEL=quadra_top_adapter VERILOG_SOURCES="$VERILOG_SOURCES" sim > "$LOG" 2>&1
STATUS=$?
set -e

echo "---- QUADRA CLI report ----"
grep -E "QUADRA_CLI_RESULT:|QUADRA_CLI_BASELINE_CYCLES:|QUADRA_CLI_MATCH:|QUADRA_CLI_MISMATCH:" "$LOG" || true
if [ $STATUS -ne 0 ]; then
  echo "---- run FAILED (exit $STATUS) -- tail of log: ----"
  tail -n 40 "$LOG"
fi
exit $STATUS
