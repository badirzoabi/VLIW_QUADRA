"""
riscv-tests' own compiled benchmark programs: qsort, rsort (radix sort),
towers (recursive Towers of Hanoi), multiply (software multiply, shift-
and-add, no MUL instruction). A third, larger realism step beyond
kernels.py's hand-written/unrolled set and c_kernels.py/c_loop_kernels.py's
single-function compiled-C kernels: these are whole small PROGRAMS (not
one leaf function or one loop), with real global data sections, real
recursive/non-leaf calls (`call`), and -- unlike every earlier kernel in
this suite -- more than one compiled translation unit linked together
(each benchmark's own bench.c plus the suite's mem.c, for memcpy/memset).

Source: `riscv-software-src/riscv-tests`, `benchmarks/` (BSD-3-Clause --
see c_src/rvtests/LICENSE.riscv-tests -- the same suite median.c came
from), commit fbf2e99730936310d54ed356467d2178d05d3328. Compiled with
`riscv64-unknown-elf-gcc 13.2.0 -S -O1 -march=rv32im -mabi=ilp32
-ffreestanding -msmall-data-limit=0` against a minimal util.h stub
(setStats = no-op, verify = the suite's own 0-means-pass convention).
The generated assembly (c_src/rvtests/<bench>/out/{bench.s,mem.s}) is
pinned verbatim -- no instruction hand-edited, reordered or unrolled --
and linked by c_import.link(), a mini-linker that resolves what a real
assembler/linker would (data placement, %hi/%lo relocations, la/call/tail)
but does no scheduling of its own.

qsort/rsort run on the first 512 of the suite's 2048-element dataset
(c_src/rvtests/<bench>/dataset1.h) -- a full 2048-element run would take
materially longer to simulate for no benefit to the QUADRA-vs-baseline
comparison. towers runs the suite's own default (7 discs); multiply runs
the suite's own 100-element dataset.

Each kernel returns the same tuple every other kernel in this suite
does -- (instrs, expected, DONE_OFFSET, DONE_VALUE, seed) -- so both
unchanged runners accept it with no changes. The driver: sets `sp`
(stack top at BASE + 0xF000), calls `bench()` (which calls the suite's
own, renamed `main()`), re-materializes BASE_REG (x31 = t6, which
compiled code may use as a temporary), stores main's return value (0 =
the suite's own verify passed) to RESULT, then the standard DONE +
register-dump postamble.
"""

import os
import re
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)
_PACKER_DIR = os.path.abspath(os.path.join(_HERE, "..", "..", "packer"))
if _PACKER_DIR not in sys.path:
    sys.path.insert(0, _PACKER_DIR)

from packer.instruction import parse_asm  # noqa: E402
import kernels as qk  # noqa: E402
import c_import  # noqa: E402

BASE = qk.BASE_HI20 << 12
RESULT_OFF = 0x1F0
STACK_TOP = 0xF000
_DIR = os.path.join(_HERE, "c_src", "rvtests")


def _read(b, f):
    with open(os.path.join(_DIR, b, "out", f)) as fh:
        return fh.read()


def _sorted_ref(b):
    """Reference for the sorts: sorted() of the same input (also = the dataset's verify_data)."""
    txt = open(os.path.join(_DIR, b, "dataset1.h")).read()
    body = re.search(r"input_data\[DATA_SIZE\]\s*=\s*\{([^}]*)\}", txt).group(1)
    vals = [int(v) for v in body.split(",") if v.strip()]
    return sorted(v & 0xFFFFFFFF for v in vals) if b == "rsort" else sorted(vals)


def _make(b):
    def k():
        asm, seed, syms = c_import.link([_read(b, "bench.s"), _read(b, "mem.s")], BASE)
        B = qk.BASE_REG
        driver = f"""LUI x{B}, {qk.BASE_HI20}
LUI sp, {((BASE + STACK_TOP) >> 12) & 0xFFFFF}
JAL ra, bench
LUI x{B}, {qk.BASE_HI20}
SW a0, {RESULT_OFF}(x{B})
    ADDI x{qk.DONE_REG}, x0, {qk.DONE_VALUE}
    SW x{qk.DONE_REG}, {qk.DONE_OFFSET}(x{B})
{qk._REG_DUMP_ASM}
    SW x{qk.DONE_REG}, {qk.DUMP_DONE_OFFSET}(x{B})
halt_rv_{b}:
    BEQ x0, x0, halt_rv_{b}
"""
        instrs = parse_asm(driver + asm)
        expected = {RESULT_OFF: 0}
        if b in ("qsort", "rsort"):
            arr = syms["input_data"] - BASE
            for i, v in enumerate(_sorted_ref(b)):
                expected[arr + 4 * i] = v & 0xFFFFFFFF
        return instrs, expected, qk.DONE_OFFSET, qk.DONE_VALUE, seed
    k.__name__ = f"rv_{b}"
    return k


RV_KERNELS = {f"rv_{b}": _make(b) for b in ("qsort", "rsort", "towers", "multiply")}
