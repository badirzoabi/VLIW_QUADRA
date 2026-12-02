"""
Benchmark kernels compiled from REAL C source (not hand-written asm),
to see how a genuine compiler-generated instruction stream -- real
nested/backward branches, real register allocation, none of it shaped
by QUADRA's own packer in mind -- performs on both cores.

Each kernel here is: a real C function, compiled standalone with
`riscv64-unknown-elf-gcc -S -O1 -march=rv32im -mabi=ilp32` (see
build_c_kernel.sh), translated from GCC's pseudo-op dialect into
packer.instruction.parse_asm's dialect (gcc_asm_import.translate_gcc_asm),
then combined with a small HAND-WRITTEN driver (seed inputs, set up the
RV32 calling convention in a0-a2, `JAL ra, <function>`, check results,
DONE flag + halt) -- exactly the same convention kernels.py's hand-
written kernels use, so it plugs into the same two runners
(test_quadra_benchmarks.py, run_baseline_kernel.py) with no changes.

Only self-contained LEAF functions (no stack frame, no globals, no
calls to other functions) are supported -- see gcc_asm_import.py's
docstring for exactly why. median() (riscv-tests' benchmarks/median,
BSD-3-Clause) is the first: a real median filter with genuine data-
dependent nested branches and (crucially) real BACKWARD branches
forming its loop back-edge -- the first time this benchmark suite
exercises QUADRA's backward-branch predictor (SPEC.md Section 8) with
compiler-generated code rather than a hand-placed test.
"""

import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)
_PACKER_DIR = os.path.abspath(os.path.join(_HERE, "..", "..", "packer"))
if _PACKER_DIR not in sys.path:
    sys.path.insert(0, _PACKER_DIR)

from packer.instruction import parse_asm  # noqa: E402
from gcc_asm_import import translate_gcc_asm  # noqa: E402
import kernels  # noqa: E402

BASE_REG = kernels.BASE_REG
DONE_REG = kernels.DONE_REG
DONE_OFFSET = kernels.DONE_OFFSET
DONE_VALUE = kernels.DONE_VALUE

# GCC output for median(), pinned here (not re-invoked at test time) --
# see build_c_kernel.sh for the exact compile command used to produce
# this. Reproduced verbatim except for whitespace.
_MEDIAN_GCC_ASM = """
median:
	sw	zero,0(a2)
	slli	a4,a0,2
	addi	a4,a4,-4
	add	a5,a2,a4
	sw	zero,0(a5)
	li	a5,2
	ble	a0,a5,.L1
	addi	a5,a2,4
	add	a2,a2,a4
	j	.L9
.L4:
	ble	a3,a0,.L6
	sw	a3,0(a5)
	j	.L5
.L6:
	sw	a0,0(a5)
	j	.L5
.L3:
	bge	a3,a0,.L7
	sw	a3,0(a5)
.L5:
	addi	a1,a1,4
	addi	a5,a5,4
	beq	a5,a2,.L1
.L9:
	lw	a3,0(a1)
	lw	a4,4(a1)
	lw	a0,8(a1)
	bge	a3,a4,.L3
	bge	a4,a0,.L4
	sw	a4,0(a5)
	j	.L5
.L7:
	ble	a4,a0,.L8
	sw	a4,0(a5)
	j	.L5
.L8:
	sw	a0,0(a5)
	j	.L5
.L1:
	ret
"""


def _median_ref(input_vals):
    n = len(input_vals)
    results = [0] * n
    for i in range(1, n - 1):
        a, b, c = input_vals[i - 1], input_vals[i], input_vals[i + 1]
        if a < b:
            results[i] = b if b < c else (a if c < a else c)
        else:
            results[i] = a if a < c else (b if c < b else c)
    return results


def median(n=8):
    """Calls the real compiled median() on n input words. input[] at
    0x00, results[] at 0x40 (n<=16 keeps the two regions from
    overlapping)."""
    assert n <= 16, "median: n>16 would make input[]/results[] overlap at these offsets"
    INPUT, RESULTS = 0x00, 0x40
    ivals = [((i * 37 + 5) % 97) - 48 for i in range(n)]  # some signed spread, deterministic
    expected_vals = _median_ref(ivals)

    lines = []
    for i in range(n):
        lines.append(f"ADDI x5, x0, {ivals[i]}")
        lines.append(f"SW x5, {INPUT + 4*i}(x{BASE_REG})")
    lines.append(f"ADDI a0, x0, {n}")
    lines.append(f"ADDI a1, x{BASE_REG}, {INPUT}")
    lines.append(f"ADDI a2, x{BASE_REG}, {RESULTS}")
    lines.append(f"JAL ra, median")

    driver_asm = "\n".join(lines) + "\n"
    median_asm = translate_gcc_asm(_MEDIAN_GCC_ASM)

    preamble = f"LUI x{BASE_REG}, {kernels.BASE_HI20}\n"
    postamble = f"""
    ADDI x{DONE_REG}, x0, {DONE_VALUE}
    SW x{DONE_REG}, {DONE_OFFSET}(x{BASE_REG})
{kernels._REG_DUMP_ASM}
    SW x{DONE_REG}, {kernels.DUMP_DONE_OFFSET}(x{BASE_REG})
halt_c:
    BEQ x0, x0, halt_c
"""
    body_instrs = parse_asm(driver_asm + median_asm)
    clobbered = [i for i in body_instrs if i.rd in (BASE_REG, DONE_REG)]
    assert not clobbered, "median driver/body writes to reserved x30/x31"

    full_asm = preamble + driver_asm + postamble + median_asm
    instrs = parse_asm(full_asm)

    expected = {RESULTS + 4 * i: v & 0xFFFFFFFF for i, v in enumerate(expected_vals)}
    return instrs, expected, DONE_OFFSET, DONE_VALUE, {}


C_KERNELS = {
    "median": median,
}
