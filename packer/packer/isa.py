"""
Minimal RV32I (+ MUL, from RV32M) instruction-set definitions used by the
QUADRA packer.

QUADRA introduces **no new encoding** (SPEC.md Section 1): every packed
bundle word is a plain, unmodified 32-bit RV32I instruction. This module
only needs enough of the real RV32I encoding to:

  1. classify each mnemonic into the packer-relevant categories
     (ALU-class / MEM-class(load|store) / BRANCH-class(cond|jump) / NOP),
  2. know each instruction's register def/use fields, and
  3. encode/decode the handful of PC-relative immediate fields (B-type,
     J-type, U-type) the packer must recompute after scheduling
     (SPEC.md Section 1 / Section 7 invariant 5).

This is deliberately not a full RV32I assembler/encoder for every
instruction in the ISA (that's out of scope for "the packer" per the
task) -- it covers the subset of mnemonics exercised by the packer and
its test suite, which is the full RV32I integer/branch/jump/load/store
set plus MUL (explicitly called out in SPEC.md Section 0/4/7 as
ALU-class, supported on all 4 ALUs).
"""

from __future__ import annotations

from enum import Enum, auto
from typing import Optional

X0 = 0  # hardwired-zero register, per SPEC.md Section 3.

NOP_WORD = 0x00000013  # ADDI x0, x0, 0 -- the packer's padding instruction.

# Single source of truth for the bundle's width, in slots and in bytes
# (SPEC.md Section 1: "4 unmodified, standard 32-bit RV32I instruction
# words"). Every other module that needs this (bundle.py's base_address,
# instruction.py's final_address, packer.py/relaxed_packer.py's
# scheduling) imports it from here rather than re-deriving or
# re-hardcoding it -- the RTL side has the equivalent single source of
# truth in quadra_pkg.sv's BUNDLE_BYTES.
SLOTS_PER_BUNDLE = 4
BUNDLE_BYTES = SLOTS_PER_BUNDLE * 4  # = 16


class OpClass(Enum):
    """Packer-relevant instruction classification (SPEC.md Sections 1, 4, 7)."""

    ALU = auto()       # register-register or register-immediate ALU op, incl. MUL
    LOAD = auto()       # MEM-class, read
    STORE = auto()      # MEM-class, write
    BRANCH = auto()     # conditional branch (BEQ/BNE/BLT/BGE/BLTU/BGEU)
    JUMP = auto()       # unconditional jump-and-link (JAL/JALR)
    NOP = auto()

    @property
    def is_mem(self) -> bool:
        return self in (OpClass.LOAD, OpClass.STORE)

    @property
    def is_branch_or_jump(self) -> bool:
        return self in (OpClass.BRANCH, OpClass.JUMP)


# Mnemonic -> OpClass, per SPEC.md Section 1 ("branch/jump opcode
# (BEQ/BNE/BLT/BGE/BLTU/BGEU/JAL/JALR)") and Section 4 ("add/sub/and/or/
# xor/sll/srl/sra/slt/sltu/mul").
R_TYPE_ALU = {"ADD", "SUB", "AND", "OR", "XOR", "SLL", "SRL", "SRA", "SLT", "SLTU", "MUL"}
I_TYPE_ALU = {"ADDI", "ANDI", "ORI", "XORI", "SLLI", "SRLI", "SRAI", "SLTI", "SLTIU"}
U_TYPE_ALU = {"LUI", "AUIPC"}  # write rd, no register sources; AUIPC is PC-relative.
LOADS = {"LB", "LH", "LW", "LBU", "LHU"}
STORES = {"SB", "SH", "SW"}
BRANCHES = {"BEQ", "BNE", "BLT", "BGE", "BLTU", "BGEU"}
JUMPS = {"JAL", "JALR"}

_CLASS_OF = {}
for _m in R_TYPE_ALU | I_TYPE_ALU | U_TYPE_ALU:
    _CLASS_OF[_m] = OpClass.ALU
for _m in LOADS:
    _CLASS_OF[_m] = OpClass.LOAD
for _m in STORES:
    _CLASS_OF[_m] = OpClass.STORE
for _m in BRANCHES:
    _CLASS_OF[_m] = OpClass.BRANCH
for _m in JUMPS:
    _CLASS_OF[_m] = OpClass.JUMP
_CLASS_OF["NOP"] = OpClass.NOP


def classify(mnemonic: str) -> OpClass:
    mnemonic = mnemonic.upper()
    if mnemonic not in _CLASS_OF:
        raise ValueError(f"Unknown/unsupported mnemonic: {mnemonic!r}")
    return _CLASS_OF[mnemonic]


# --- Immediate field widths (signed), for range-checking after recomputation ---
# B-type branch immediate: 13-bit signed, LSB implicitly 0 (+/-4KiB).
B_IMM_BITS = 13
# J-type (JAL) immediate: 21-bit signed, LSB implicitly 0 (+/-1MiB).
J_IMM_BITS = 21
# U-type (AUIPC/LUI) immediate: supplies bits [31:12] of a 32-bit value.
U_IMM_BITS = 32


def fits_signed(value: int, bits: int) -> bool:
    lo = -(1 << (bits - 1))
    hi = (1 << (bits - 1)) - 1
    return lo <= value <= hi


def fits_unsigned(value: int, bits: int) -> bool:
    return 0 <= value <= (1 << bits) - 1


def sign_extend(value: int, bits: int) -> int:
    mask = (1 << bits) - 1
    value &= mask
    if value & (1 << (bits - 1)):
        value -= 1 << bits
    return value


# --- Minimal word encode/decode for the subset of formats the packer touches ---
# These are standard RV32I encodings (opcode/funct3/funct7 constants below)
# for exactly the mnemonics in _CLASS_OF, used by the packer's self-check /
# test-suite to prove recomputed immediates decode back correctly, and to
# emit real 32-bit instruction words for a packed program.

OPCODE = {
    **{m: 0b0110011 for m in R_TYPE_ALU},
    **{m: 0b0010011 for m in I_TYPE_ALU},
    "LUI": 0b0110111,
    "AUIPC": 0b0010111,
    **{m: 0b0000011 for m in LOADS},
    **{m: 0b0100011 for m in STORES},
    **{m: 0b1100011 for m in BRANCHES},
    "JAL": 0b1101111,
    "JALR": 0b1100111,
}

FUNCT3 = {
    "ADD": 0b000, "SUB": 0b000, "AND": 0b111, "OR": 0b110, "XOR": 0b100,
    "SLL": 0b001, "SRL": 0b101, "SRA": 0b101, "SLT": 0b010, "SLTU": 0b011,
    "MUL": 0b000,
    "ADDI": 0b000, "ANDI": 0b111, "ORI": 0b110, "XORI": 0b100,
    "SLLI": 0b001, "SRLI": 0b101, "SRAI": 0b101, "SLTI": 0b010, "SLTIU": 0b011,
    "LB": 0b000, "LH": 0b001, "LW": 0b010, "LBU": 0b100, "LHU": 0b101,
    "SB": 0b000, "SH": 0b001, "SW": 0b010,
    "BEQ": 0b000, "BNE": 0b001, "BLT": 0b100, "BGE": 0b101, "BLTU": 0b110, "BGEU": 0b111,
    "JALR": 0b000,
}

FUNCT7 = {
    "ADD": 0b0000000, "SUB": 0b0100000, "AND": 0b0000000, "OR": 0b0000000,
    "XOR": 0b0000000, "SLL": 0b0000000, "SRL": 0b0000000, "SRA": 0b0100000,
    "SLT": 0b0000000, "SLTU": 0b0000000, "MUL": 0b0000001,
    "SLLI": 0b0000000, "SRLI": 0b0000000, "SRAI": 0b0100000,
}


def _u(v: int, bits: int) -> int:
    return v & ((1 << bits) - 1)


def _check_reg(label: str, r: Optional[int]) -> None:
    """Register-number validation (packer-side, pre-encode): a field left
    as None (not used by this mnemonic) is fine; anything else must be a
    real 5-bit architectural register number. Without this, an out-of-
    range register number would previously be silently masked by _u(r, 5)
    in the encode calls below instead of surfacing as an error."""
    if r is not None and not (0 <= r <= 31):
        raise ValueError(f"{label} register number {r} out of range (need 0-31)")


def encode(mnemonic: str, rd: Optional[int], rs1: Optional[int], rs2: Optional[int],
           imm: Optional[int]) -> int:
    """Encode one instruction to its 32-bit RV32I word. Best-effort: covers
    exactly the mnemonic set this module classifies."""
    m = mnemonic.upper()
    if m == "NOP":
        return NOP_WORD
    op = OPCODE[m]
    cls = classify(m)
    _check_reg("rd", rd)
    _check_reg("rs1", rs1)
    _check_reg("rs2", rs2)
    if m in R_TYPE_ALU:
        f3, f7 = FUNCT3[m], FUNCT7[m]
        return (_u(f7, 7) << 25) | (_u(rs2, 5) << 20) | (_u(rs1, 5) << 15) | \
               (_u(f3, 3) << 12) | (_u(rd, 5) << 7) | op
    if m in I_TYPE_ALU:
        f3 = FUNCT3[m]
        if m in ("SLLI", "SRLI", "SRAI"):
            if not (0 <= imm <= 31):
                raise ValueError(f"{m} shift amount {imm} out of range (need 0-31)")
            f7 = FUNCT7[m]
            imm_field = (_u(f7, 7) << 5) | _u(imm, 5)
        else:
            if not fits_signed(imm, 12):
                raise ValueError(f"{m} immediate {imm} out of 12-bit signed range")
            imm_field = _u(imm, 12)
        return (imm_field << 20) | (_u(rs1, 5) << 15) | (_u(f3, 3) << 12) | \
               (_u(rd, 5) << 7) | op
    if m in ("LUI", "AUIPC"):
        # U-type immediate is a raw, UNSIGNED 20-bit field (it fills bits
        # [31:12] of the result directly, per imm_u() -- unlike I/S/B/J's
        # sign-extended fields). packer.py's AUIPC resolution already
        # produces imm in this exact unsigned 0..0xFFFFF range (it masks
        # with `& 0xFFFFF` after its own signed-delta range check); a
        # directly-specified LUI immediate (e.g. BASE_HI20 in a kernel)
        # follows the same convention.
        if not fits_unsigned(imm, 20):
            raise ValueError(f"{m} immediate {imm} out of unsigned 20-bit range")
        return (_u(imm, 20) << 12) | (_u(rd, 5) << 7) | op
    if m in LOADS:
        if not fits_signed(imm, 12):
            raise ValueError(f"{m} immediate {imm} out of 12-bit signed range")
        f3 = FUNCT3[m]
        return (_u(imm, 12) << 20) | (_u(rs1, 5) << 15) | (_u(f3, 3) << 12) | \
               (_u(rd, 5) << 7) | op
    if m in STORES:
        if not fits_signed(imm, 12):
            raise ValueError(f"{m} immediate {imm} out of 12-bit signed range")
        f3 = FUNCT3[m]
        imm_u = _u(imm, 12)
        imm_hi, imm_lo = (imm_u >> 5) & 0x7F, imm_u & 0x1F
        return (imm_hi << 25) | (_u(rs2, 5) << 20) | (_u(rs1, 5) << 15) | \
               (_u(f3, 3) << 12) | (imm_lo << 7) | op
    if m in BRANCHES:
        f3 = FUNCT3[m]
        if not fits_signed(imm, B_IMM_BITS) or imm & 1:
            raise ValueError(f"{m} immediate {imm} out of range/misaligned")
        iu = _u(imm, B_IMM_BITS)
        b12 = (iu >> 12) & 1
        b10_5 = (iu >> 5) & 0x3F
        b4_1 = (iu >> 1) & 0xF
        b11 = (iu >> 11) & 1
        return (b12 << 31) | (b10_5 << 25) | (_u(rs2, 5) << 20) | (_u(rs1, 5) << 15) | \
               (_u(f3, 3) << 12) | (b4_1 << 8) | (b11 << 7) | op
    if m == "JAL":
        if not fits_signed(imm, J_IMM_BITS) or imm & 1:
            raise ValueError(f"JAL immediate {imm} out of range/misaligned")
        iu = _u(imm, J_IMM_BITS)
        b20 = (iu >> 20) & 1
        b10_1 = (iu >> 1) & 0x3FF
        b11 = (iu >> 11) & 1
        b19_12 = (iu >> 12) & 0xFF
        return (b20 << 31) | (b10_1 << 21) | (b11 << 20) | (b19_12 << 12) | \
               (_u(rd, 5) << 7) | op
    if m == "JALR":
        if not fits_signed(imm, 12):
            raise ValueError(f"JALR immediate {imm} out of 12-bit signed range")
        f3 = FUNCT3[m]
        return (_u(imm, 12) << 20) | (_u(rs1, 5) << 15) | (_u(f3, 3) << 12) | \
               (_u(rd, 5) << 7) | op
    raise ValueError(f"encode(): unsupported mnemonic {m!r}")
