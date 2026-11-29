"""
Minimal RV32I/RV32M instruction encoder + QUADRA bundle builder.

Written directly from SPEC.md Section 1 (bundle/instruction encoding) and the
plain RV32I spec it says it reuses unmodified. No RTL was consulted.

Every helper returns a 32-bit unsigned Python int (the raw instruction word).
`bundle()` packs up to 4 words into a 128-bit int using the layout documented
in verif/DUT_INTERFACE.md: slot0 = bits[31:0] ... slot3 = bits[127:96].
"""

MASK32 = 0xFFFFFFFF

NOP_WORD = 0x00000013  # ADDI x0, x0, 0  -- SPEC.md section 1


def _u(val, bits):
    return val & ((1 << bits) - 1)


def _simm(val, bits):
    """Encode a signed Python int into `bits` bits (two's complement)."""
    return val & ((1 << bits) - 1)


# ---------------------------------------------------------------- R-type ----
def _r_type(funct7, rs2, rs1, funct3, rd, opcode):
    return (
        (_u(funct7, 7) << 25)
        | (_u(rs2, 5) << 20)
        | (_u(rs1, 5) << 15)
        | (_u(funct3, 3) << 12)
        | (_u(rd, 5) << 7)
        | _u(opcode, 7)
    )


OP = 0b0110011
OP_IMM = 0b0010011
LOAD = 0b0000011
STORE = 0b0100011
BRANCH = 0b1100011
JAL_OP = 0b1101111
JALR_OP = 0b1100111
AUIPC_OP = 0b0010111
LUI_OP = 0b0110111


def add(rd, rs1, rs2):
    return _r_type(0b0000000, rs2, rs1, 0b000, rd, OP)


def sub(rd, rs1, rs2):
    return _r_type(0b0100000, rs2, rs1, 0b000, rd, OP)


def sll(rd, rs1, rs2):
    return _r_type(0b0000000, rs2, rs1, 0b001, rd, OP)


def slt(rd, rs1, rs2):
    return _r_type(0b0000000, rs2, rs1, 0b010, rd, OP)


def sltu(rd, rs1, rs2):
    return _r_type(0b0000000, rs2, rs1, 0b011, rd, OP)


def xor(rd, rs1, rs2):
    return _r_type(0b0000000, rs2, rs1, 0b100, rd, OP)


def srl(rd, rs1, rs2):
    return _r_type(0b0000000, rs2, rs1, 0b101, rd, OP)


def sra(rd, rs1, rs2):
    return _r_type(0b0100000, rs2, rs1, 0b101, rd, OP)


def or_(rd, rs1, rs2):
    return _r_type(0b0000000, rs2, rs1, 0b110, rd, OP)


def and_(rd, rs1, rs2):
    return _r_type(0b0000000, rs2, rs1, 0b111, rd, OP)


def mul(rd, rs1, rs2):
    # RV32M, all 4 ALUs support it per SPEC.md "Resolved" section.
    return _r_type(0b0000001, rs2, rs1, 0b000, rd, OP)


# ---------------------------------------------------------------- I-type ----
def _i_type(imm, rs1, funct3, rd, opcode):
    return (
        (_u(_simm(imm, 12), 12) << 20)
        | (_u(rs1, 5) << 15)
        | (_u(funct3, 3) << 12)
        | (_u(rd, 5) << 7)
        | _u(opcode, 7)
    )


def addi(rd, rs1, imm):
    return _i_type(imm, rs1, 0b000, rd, OP_IMM)


def andi(rd, rs1, imm):
    return _i_type(imm, rs1, 0b111, rd, OP_IMM)


def ori(rd, rs1, imm):
    return _i_type(imm, rs1, 0b110, rd, OP_IMM)


def xori(rd, rs1, imm):
    return _i_type(imm, rs1, 0b100, rd, OP_IMM)


def slti(rd, rs1, imm):
    return _i_type(imm, rs1, 0b010, rd, OP_IMM)


def nop():
    return NOP_WORD


def lb(rd, rs1, imm):
    return _i_type(imm, rs1, 0b000, rd, LOAD)


def lh(rd, rs1, imm):
    return _i_type(imm, rs1, 0b001, rd, LOAD)


def lw(rd, rs1, imm):
    return _i_type(imm, rs1, 0b010, rd, LOAD)


def lbu(rd, rs1, imm):
    return _i_type(imm, rs1, 0b100, rd, LOAD)


def lhu(rd, rs1, imm):
    return _i_type(imm, rs1, 0b101, rd, LOAD)


def jalr(rd, rs1, imm):
    return _i_type(imm, rs1, 0b000, rd, JALR_OP)


# ---------------------------------------------------------------- S-type ----
def _s_type(imm, rs2, rs1, funct3, opcode):
    imm_f = _simm(imm, 12)
    imm_hi = (imm_f >> 5) & 0x7F
    imm_lo = imm_f & 0x1F
    return (
        (imm_hi << 25)
        | (_u(rs2, 5) << 20)
        | (_u(rs1, 5) << 15)
        | (_u(funct3, 3) << 12)
        | (imm_lo << 7)
        | _u(opcode, 7)
    )


def sb(rs1, rs2, imm):
    return _s_type(imm, rs2, rs1, 0b000, STORE)


def sh(rs1, rs2, imm):
    return _s_type(imm, rs2, rs1, 0b001, STORE)


def sw(rs1, rs2, imm):
    return _s_type(imm, rs2, rs1, 0b010, STORE)


# ---------------------------------------------------------------- B-type ----
def _b_type(imm, rs2, rs1, funct3, opcode):
    # imm is a byte offset, must be even, range [-4096, 4094]
    assert imm % 2 == 0
    imm_f = _simm(imm, 13)
    bit12 = (imm_f >> 12) & 1
    bit11 = (imm_f >> 11) & 1
    bits10_5 = (imm_f >> 5) & 0x3F
    bits4_1 = (imm_f >> 1) & 0xF
    return (
        (bit12 << 31)
        | (bits10_5 << 25)
        | (_u(rs2, 5) << 20)
        | (_u(rs1, 5) << 15)
        | (_u(funct3, 3) << 12)
        | (bits4_1 << 8)
        | (bit11 << 7)
        | _u(opcode, 7)
    )


def beq(rs1, rs2, imm):
    return _b_type(imm, rs2, rs1, 0b000, BRANCH)


def bne(rs1, rs2, imm):
    return _b_type(imm, rs2, rs1, 0b001, BRANCH)


def blt(rs1, rs2, imm):
    return _b_type(imm, rs2, rs1, 0b100, BRANCH)


def bge(rs1, rs2, imm):
    return _b_type(imm, rs2, rs1, 0b101, BRANCH)


def bltu(rs1, rs2, imm):
    return _b_type(imm, rs2, rs1, 0b110, BRANCH)


def bgeu(rs1, rs2, imm):
    return _b_type(imm, rs2, rs1, 0b111, BRANCH)


# ---------------------------------------------------------------- U-type ----
def _u_type(imm, rd, opcode):
    return (_u(imm, 20) << 12) | (_u(rd, 5) << 7) | _u(opcode, 7)


def lui(rd, imm20):
    return _u_type(imm20, rd, LUI_OP)


def auipc(rd, imm20):
    return _u_type(imm20, rd, AUIPC_OP)


def li(rd, imm32):
    """Standard RV32I 'load immediate' 2-instruction idiom: LUI + ADDI.
    Needed because I/S/B-type immediates (including LW/SW offsets) are
    only 12 bits -- any test address/constant wider than +/-2047 must be
    materialized into a register this way first, never passed directly
    as an LW/SW offset from x0. Returns (lui_word, addi_word); the two
    must land in different bundles (ADDI depends on LUI's result -- 1
    bundle apart is enough, covered by MEM_FWD)."""
    imm32 &= MASK32
    lo = imm32 & 0xFFF
    lo_signed = lo - 0x1000 if (lo & 0x800) else lo
    hi = (imm32 - lo_signed) & MASK32
    hi20 = (hi >> 12) & 0xFFFFF
    return lui(rd, hi20), addi(rd, rd, lo_signed)


def li_bundles(rd, imm32):
    """li(), wrapped as 2 ready-to-splice bundles (LUI then ADDI, each
    alone in its own bundle -- ADDI depends on LUI's result, so they
    must land in different bundles; 1 apart is within MEM_FWD range)."""
    lui_w, addi_w = li(rd, imm32)
    return [bundle(lui_w), bundle(addi_w)]


# ---------------------------------------------------------------- J-type ----
def jal(rd, imm):
    assert imm % 2 == 0
    imm_f = _simm(imm, 21)
    bit20 = (imm_f >> 20) & 1
    bits10_1 = (imm_f >> 1) & 0x3FF
    bit11 = (imm_f >> 11) & 1
    bits19_12 = (imm_f >> 12) & 0xFF
    word = (
        (bit20 << 31)
        | (bits10_1 << 21)
        | (bit11 << 20)
        | (bits19_12 << 12)
        | (_u(rd, 5) << 7)
        | _u(JAL_OP, 7)
    )
    return word


# ----------------------------------------------------------- bundle helper --
BUNDLE_BYTES = 16


def bundle(slot0=None, slot1=None, slot2=None, slot3=None):
    """Pack up to 4 raw instruction words into a 128-bit bundle int.
    Any slot left as None is padded with NOP, per SPEC.md section 1."""
    words = [slot0, slot1, slot2, slot3]
    val = 0
    for i, w in enumerate(words):
        w = NOP_WORD if w is None else (w & MASK32)
        val |= w << (32 * i)
    return val


def branch_alone_bundle(branch_word):
    """Lone branch/jump bundle: branch/jump always in slot0, 1-3 are NOP."""
    return bundle(slot0=branch_word)


def bundle_words(bundle_val):
    """Inverse of bundle(): 128-bit int -> list of 4 32-bit words."""
    return [(bundle_val >> (32 * i)) & MASK32 for i in range(4)]


def sign_extend(value, bits):
    value &= (1 << bits) - 1
    if value & (1 << (bits - 1)):
        value -= 1 << bits
    return value
