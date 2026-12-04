"""
Benchmark kernels for the QUADRA-vs-baseline performance comparison
(work PLAN.txt Phase 3). Each kernel is written ONCE, as plain RV32I
asm text (packer.instruction.parse_asm's tiny dialect), and fed to BOTH
cores: packer.packer.assemble() bundles it for QUADRA, flat_asm.assemble_flat()
lays it out flat (4 bytes/instruction, no bundling) for the scalar
baseline core. Same Instruction IR, same encoder (packer/packer/isa.py)
on both sides -- the two programs cannot silently diverge.

All data addresses are BASE_REG + small offset, where BASE_REG is
materialized once via a single LUI to 0x8000_0000 (the baseline core's
data region, baseline/riscv-simple-sv/core/common/constants.sv). QUADRA's
own data memory is a plain 64KB array indexed by addr[15:0] with no
region check (rtl/quadra_mem.sv: `a = addr[AW-1:0]`), and 0x8000_0000's
low 16 bits are all zero -- so the exact same absolute addresses land at
the matching small offset in QUADRA's memory too. One address scheme,
correct on both DUTs, no per-core translation.

Every kernel ends by storing DONE_VALUE to DONE_OFFSET, then spins on an
unconditional self-branch forever -- the completion signal both runners
poll for, and a safety net against either core running off the end of
its program into undefined words.

Fully unrolled (no loops in the benchmarked code itself) -- small enough
to keep simulation time reasonable, and it sidesteps RefModel/predictor
timing concerns entirely; the interesting comparison here is instruction-
level parallelism (QUADRA's packer-exploited ILP) vs. a scalar in-order
issue, not branch handling.
"""

import os
import sys

_PACKER_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "packer"))
if _PACKER_DIR not in sys.path:
    sys.path.insert(0, _PACKER_DIR)

from packer.instruction import parse_asm  # noqa: E402
from packer.isa import LOADS, STORES  # noqa: E402

BASE_HI20 = 0x80000          # LUI immediate -> BASE_REG = 0x8000_0000
BASE_REG = 31
DONE_REG = 30
DONE_OFFSET = 0x1F8          # word-aligned, clear of every kernel's own data
DONE_VALUE = 1

# Full architectural-register dump, written AFTER the DONE_OFFSET store so
# it never inflates the measured "cycles to DONE" figure (that checkpoint's
# position/semantics are unchanged from before this existed). A second,
# later flag (DUMP_DONE_OFFSET) tells both runners the dump itself has
# landed in memory, so verif/bench/compare_states.py can read back and
# directly diff QUADRA's and the baseline's final register file against
# each other -- not just against a few hand-picked expected values.
# REG_DUMP_OFFSET..+0x7C (32 words) sits clear of every kernel's own data
# (all <= 0xAC) and of RESULT (0x1F0)/DONE_OFFSET (0x1F8).
REG_DUMP_OFFSET = 0x100
DUMP_DONE_OFFSET = 0x1F4
DUMP_DONE_VALUE = 1

_PREAMBLE = f"LUI x{BASE_REG}, {BASE_HI20}\n"
_REG_DUMP_ASM = "\n".join(
    f"SW x{i}, {REG_DUMP_OFFSET + 4*i}(x{BASE_REG})" for i in range(32)
) + "\n"
_POSTAMBLE = f"""
    ADDI x{DONE_REG}, x0, {DONE_VALUE}
    SW x{DONE_REG}, {DONE_OFFSET}(x{BASE_REG})
{_REG_DUMP_ASM}
    SW x{DONE_REG}, {DUMP_DONE_OFFSET}(x{BASE_REG})
halt:
    BEQ x0, x0, halt
"""


def _finalize(body_asm):
    body_instrs = parse_asm(body_asm)
    clobbered = [i for i in body_instrs if i.rd in (BASE_REG, DONE_REG)]
    assert not clobbered, (
        f"kernel body writes to reserved x{BASE_REG} (BASE_REG) or x{DONE_REG} "
        f"(DONE_REG) -- register budget overflow, see dot_product's n for an example fix"
    )
    return parse_asm(_PREAMBLE + body_asm + _POSTAMBLE)


def _is_dump_store(i):
    """True for a store targeting the register-dump region or its
    DUMP_DONE flag (see _POSTAMBLE) -- identified by target address, not
    position, since the dump tail sits BETWEEN the DONE_OFFSET store and
    the final halt branch, not at the literal end of the instruction
    list."""
    if i.mnemonic != "SW" or i.rs1 != BASE_REG or i.imm is None:
        return False
    return i.imm == DUMP_DONE_OFFSET or REG_DUMP_OFFSET <= i.imm < REG_DUMP_OFFSET + 128


def instr_mix(instrs):
    """Fraction of the (fully-assembled, preamble+postamble included, but
    EXCLUDING the register-dump verification tail) instruction stream
    that is any load or store (LW/SW and, for the riscv-tests kernels in
    rvtests_kernels.py, LB/LBU/LH/LHU/SB/SH too) -- the metric used to
    target memcpy's 80-90% LW/SW mix. Every pre-existing hand-written/
    compiled kernel only ever emits LW/SW, so widening this from
    ("LW","SW") to the full LOADS|STORES sets changes nothing for any of
    them -- confirmed by rerunning the full suite after this change."""
    relevant = [i for i in instrs if not _is_dump_store(i)]
    n_memory = sum(1 for i in relevant if i.mnemonic in LOADS or i.mnemonic in STORES)
    return n_memory / len(relevant)


def vector_add(n=8):
    """c[i] = a[i] + b[i], i = 0..n-1. a[] at 0x00, b[] at 0x40, c[] at 0x80."""
    A, B, C = 0x00, 0x40, 0x80
    lines = []
    expected = {}
    for i in range(n):
        av, bv = 11 + i, 100 + 10 * i
        lines.append(f"ADDI x{1+i}, x0, {av}")
    for i in range(n):
        lines.append(f"SW x{1+i}, {A + 4*i}(x{BASE_REG})")
    for i in range(n):
        bv = 100 + 10 * i
        lines.append(f"ADDI x{1+n+i}, x0, {bv}")
    for i in range(n):
        lines.append(f"SW x{1+n+i}, {B + 4*i}(x{BASE_REG})")
    for i in range(n):
        lines.append(f"LW x{1+i}, {A + 4*i}(x{BASE_REG})")
        lines.append(f"LW x{1+n+i}, {B + 4*i}(x{BASE_REG})")
    for i in range(n):
        lines.append(f"ADD x{1+2*n+i}, x{1+i}, x{1+n+i}")
    for i in range(n):
        lines.append(f"SW x{1+2*n+i}, {C + 4*i}(x{BASE_REG})")
        av, bv = 11 + i, 100 + 10 * i
        expected[C + 4 * i] = (av + bv) & 0xFFFFFFFF
    return _finalize("\n".join(lines) + "\n"), expected, DONE_OFFSET, DONE_VALUE, {}


def dot_product(n=4):
    """sum(a[i]*b[i] for i in 0..n-1), n a power of 2, tree reduction.
    a[] at 0x00, b[] at 0x40, partial products / tree levels at 0x80+,
    final scalar result at RESULT.

    Register budget: 2n (a/b) + n (products) + (n-1) (tree sums) = 4n-1
    working registers, must stay clear of x30/x31 (DONE_REG/BASE_REG) --
    n=8 needs 31 and collides; n=4 needs 15."""
    assert n & (n - 1) == 0, "dot_product: n must be a power of 2 for the tree reduction"
    assert 4 * n - 1 < min(DONE_REG, BASE_REG), (
        f"dot_product: n={n} needs {4*n-1} registers, would collide with x{DONE_REG}/x{BASE_REG}"
    )
    A, B, P = 0x00, 0x40, 0x80
    RESULT = 0x1F0
    lines = []
    avals = [3 + i for i in range(n)]
    bvals = [5 + 2 * i for i in range(n)]
    for i in range(n):
        lines.append(f"ADDI x{1+i}, x0, {avals[i]}")
    for i in range(n):
        lines.append(f"SW x{1+i}, {A + 4*i}(x{BASE_REG})")
    for i in range(n):
        lines.append(f"ADDI x{1+n+i}, x0, {bvals[i]}")
    for i in range(n):
        lines.append(f"SW x{1+n+i}, {B + 4*i}(x{BASE_REG})")
    for i in range(n):
        lines.append(f"LW x{1+i}, {A + 4*i}(x{BASE_REG})")
        lines.append(f"LW x{1+n+i}, {B + 4*i}(x{BASE_REG})")

    reg = 1 + 2 * n
    prod_regs = []
    for i in range(n):
        lines.append(f"MUL x{reg}, x{1+i}, x{1+n+i}")
        prod_regs.append(reg)
        reg += 1

    level = prod_regs
    while len(level) > 1:
        nxt = []
        for i in range(0, len(level), 2):
            lines.append(f"ADD x{reg}, x{level[i]}, x{level[i+1]}")
            nxt.append(reg)
            reg += 1
        level = nxt

    lines.append(f"SW x{level[0]}, {RESULT}(x{BASE_REG})")
    expected_val = sum(a * b for a, b in zip(avals, bvals)) & 0xFFFFFFFF
    return _finalize("\n".join(lines) + "\n"), {RESULT: expected_val}, DONE_OFFSET, DONE_VALUE, {}


def fir4(n_out=4, taps=4):
    """Causal FIR, triangular startup: y[k] = sum_{j=0..min(k,taps-1)} h[j]*x[k-j],
    k = 0..n_out-1. h[] at 0x00 (taps words), x[] at 0x40 (n_out words),
    y[] at 0x80 (n_out words)."""
    H, X, Y = 0x00, 0x40, 0x80
    hvals = [2 + j for j in range(taps)]
    xvals = [10 + 3 * k for k in range(n_out)]
    lines = []
    for j in range(taps):
        lines.append(f"ADDI x{1+j}, x0, {hvals[j]}")
    for j in range(taps):
        lines.append(f"SW x{1+j}, {H + 4*j}(x{BASE_REG})")
    for k in range(n_out):
        lines.append(f"ADDI x{1+taps+k}, x0, {xvals[k]}")
    for k in range(n_out):
        lines.append(f"SW x{1+taps+k}, {X + 4*k}(x{BASE_REG})")
    for j in range(taps):
        lines.append(f"LW x{1+j}, {H + 4*j}(x{BASE_REG})")
    for k in range(n_out):
        lines.append(f"LW x{1+taps+k}, {X + 4*k}(x{BASE_REG})")

    reg = 1 + taps + n_out
    expected = {}
    for k in range(n_out):
        terms = []
        for j in range(min(k, taps - 1) + 1):
            lines.append(f"MUL x{reg}, x{1+j}, x{1+taps+(k-j)}")
            terms.append(reg)
            reg += 1
        acc = terms[0]
        for t in terms[1:]:
            lines.append(f"ADD x{reg}, x{acc}, x{t}")
            acc = reg
            reg += 1
        lines.append(f"SW x{acc}, {Y + 4*k}(x{BASE_REG})")
        expected[Y + 4 * k] = sum(hvals[j] * xvals[k - j] for j in range(min(k, taps - 1) + 1)) & 0xFFFFFFFF

    return _finalize("\n".join(lines) + "\n"), expected, DONE_OFFSET, DONE_VALUE, {}


def matmul2x2():
    """C = A*B, 2x2 matrices. A[] at 0x00 (row-major, 4 words), B[] at
    0x40, C[] at 0x80."""
    A, B, C = 0x00, 0x40, 0x80
    avals = [[1, 2], [3, 4]]
    bvals = [[5, 6], [7, 8]]
    lines = []
    for i in range(2):
        for j in range(2):
            r = 1 + 2 * i + j
            lines.append(f"ADDI x{r}, x0, {avals[i][j]}")
    for i in range(2):
        for j in range(2):
            r = 1 + 2 * i + j
            lines.append(f"SW x{r}, {A + 4*(2*i+j)}(x{BASE_REG})")
    for i in range(2):
        for j in range(2):
            r = 5 + 2 * i + j
            lines.append(f"ADDI x{r}, x0, {bvals[i][j]}")
    for i in range(2):
        for j in range(2):
            r = 5 + 2 * i + j
            lines.append(f"SW x{r}, {B + 4*(2*i+j)}(x{BASE_REG})")
    for i in range(2):
        for j in range(2):
            r = 1 + 2 * i + j
            lines.append(f"LW x{r}, {A + 4*(2*i+j)}(x{BASE_REG})")
    for i in range(2):
        for j in range(2):
            r = 5 + 2 * i + j
            lines.append(f"LW x{r}, {B + 4*(2*i+j)}(x{BASE_REG})")

    def a_reg(i, k):
        return 1 + 2 * i + k

    def b_reg(k, j):
        return 5 + 2 * k + j

    reg = 9
    expected = {}
    for i in range(2):
        for j in range(2):
            p0, p1 = reg, reg + 1
            lines.append(f"MUL x{p0}, x{a_reg(i,0)}, x{b_reg(0,j)}")
            lines.append(f"MUL x{p1}, x{a_reg(i,1)}, x{b_reg(1,j)}")
            s = reg + 2
            lines.append(f"ADD x{s}, x{p0}, x{p1}")
            lines.append(f"SW x{s}, {C + 4*(2*i+j)}(x{BASE_REG})")
            expected[C + 4 * (2 * i + j)] = (
                avals[i][0] * bvals[0][j] + avals[i][1] * bvals[1][j]
            ) & 0xFFFFFFFF
            reg += 3

    return _finalize("\n".join(lines) + "\n"), expected, DONE_OFFSET, DONE_VALUE, {}


def memcpy(n=16):
    """Worst-case candidate: copy src[] -> dst[] word by word. Deliberately
    80-90% LW/SW -- src[] is PRE-SEEDED by the test harness (via `seed`,
    applied to data memory before the timed run starts) rather than
    built in-kernel with ADDI+SW, so the measured instruction stream is
    just the copy itself: 2 instructions/element (LW, SW), both memory
    ops, with only the fixed 4-instruction LUI/DONE/halt overhead diluting
    the ratio. src[] at 0x00, dst[] at 0x40 (n<=16 keeps the two regions
    from overlapping each other or DONE_OFFSET)."""
    assert n <= 16, "memcpy: n>16 would make src[]/dst[] overlap at these offsets"
    SRC, DST = 0x00, 0x40
    seed = {SRC + 4 * i: (1000 + 7 * i) & 0xFFFFFFFF for i in range(n)}
    lines = []
    for i in range(n):
        lines.append(f"LW x{1+i}, {SRC + 4*i}(x{BASE_REG})")
    for i in range(n):
        lines.append(f"SW x{1+i}, {DST + 4*i}(x{BASE_REG})")
    expected = {DST + 4 * i: seed[SRC + 4 * i] for i in range(n)}
    return _finalize("\n".join(lines) + "\n"), expected, DONE_OFFSET, DONE_VALUE, seed


def independent_alu(n=16):
    """Best-case candidate: n totally independent ALU results (no loads
    at all, so no load-use stalls; every result depends only on
    constants, never on another result), stored to r[] at 0x00. The
    easiest possible scheduling problem for QUADRA's packer -- every
    bundle it fills is a free win, and the compile-time-distinct store
    addresses are provably non-aliasing, so stores pack freely too."""
    R = 0x00
    lines = []
    expected = {}
    for i in range(n):
        v = (i * 3 + 7) & 0xFFF
        lines.append(f"ADDI x{1+i}, x0, {v}")
    for i in range(n):
        lines.append(f"SW x{1+i}, {R + 4*i}(x{BASE_REG})")
        v = (i * 3 + 7) & 0xFFF
        expected[R + 4 * i] = v & 0xFFFFFFFF
    return _finalize("\n".join(lines) + "\n"), expected, DONE_OFFSET, DONE_VALUE, {}


def sequential_sum(n=8):
    """Second worst-case candidate: s = a[0]+a[1]+...+a[n-1] via a
    STRICTLY SERIAL accumulation chain (acc_k depends on acc_{k-1} --
    unlike dot_product's tree reduction, there is no independent work at
    any step). This is the inverse bet from memcpy: not memory-bound,
    but ILP-starved -- the packer cannot bundle more than 1 add/cycle's
    worth of this chain no matter how wide the machine is, so it should
    show QUADRA's speedup collapsing toward the baseline's own scalar
    rate. a[] at 0x00, result at RESULT."""
    A = 0x00
    RESULT = 0x1F0
    avals = [2 + i for i in range(n)]
    lines = []
    for i in range(n):
        lines.append(f"ADDI x{1+i}, x0, {avals[i]}")
    for i in range(n):
        lines.append(f"SW x{1+i}, {A + 4*i}(x{BASE_REG})")
    for i in range(n):
        lines.append(f"LW x{1+i}, {A + 4*i}(x{BASE_REG})")

    acc = n + 1
    lines.append(f"ADD x{acc}, x{1}, x0")
    for i in range(1, n):
        lines.append(f"ADD x{acc+1}, x{acc}, x{1+i}")
        acc += 1
    lines.append(f"SW x{acc}, {RESULT}(x{BASE_REG})")
    expected_val = sum(avals) & 0xFFFFFFFF
    return _finalize("\n".join(lines) + "\n"), {RESULT: expected_val}, DONE_OFFSET, DONE_VALUE, {}


KERNELS = {
    "vector_add": vector_add,
    "dot_product": dot_product,
    "fir4": fir4,
    "matmul2x2": matmul2x2,
    "memcpy": memcpy,
    "independent_alu": independent_alu,
    "sequential_sum": sequential_sum,
}
