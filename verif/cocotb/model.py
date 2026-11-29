"""
Tiny architectural-only RV32I/M functional reference model.

Used as the scoreboard for the randomized test (test_random.py). It only
models final architectural state (register file + byte-addressable memory)
after executing a straight-line sequence of bundles in program order --
it is deliberately NOT cycle-accurate and does NOT model the pipeline,
forwarding network, or branch-flush protocol (those get dedicated,
hand-computed-expectation directed tests in test_ex.py / test_branch_flush.py
/ test_edge_cases.py, where cycle timing is exactly what's under test).

Rationale for "architectural-only is enough" here: SPEC.md section 6 states
writes commit in strict program order with no cross-bundle WAW, and section 7
lists the packer-trusted invariants that guarantee a bundle's own 4 slots are
mutually independent. So as long as the *stimulus generator* (test_random.py)
honors those same invariants (which it must -- generating a program that
violates them tests undefined behavior, not a DUT bug), executing slot 0..3
of each bundle in turn, in bundle order, for architectural effect only,
reproduces exactly what the hardware is specified to compute, regardless of
pipeline timing.

Only the subset of RV32I/M this test suite's generator actually emits is
decoded here (ALU-class ops, loads, stores). No branches/jumps -- the
randomized test is a straight-line program by construction.
"""

from isa import OP, OP_IMM, LOAD, STORE, LUI_OP, sign_extend, MASK32


class Memory:
    def __init__(self):
        self.words = {}  # word-aligned addr -> 32-bit value

    def read(self, addr):
        return self.words.get(addr & ~0x3 & MASK32, 0)

    def write(self, addr, value):
        self.words[addr & ~0x3 & MASK32] = value & MASK32


class RefModel:
    def __init__(self):
        self.regs = [0] * 32
        self.mem = Memory()

    def _get(self, r):
        return 0 if r == 0 else self.regs[r]

    def _set(self, r, v):
        if r != 0:
            self.regs[r] = v & MASK32

    def exec_word(self, word):
        opcode = word & 0x7F
        rd = (word >> 7) & 0x1F
        funct3 = (word >> 12) & 0x7
        rs1 = (word >> 15) & 0x1F
        rs2 = (word >> 20) & 0x1F
        funct7 = (word >> 25) & 0x7F

        if opcode == OP:
            a = self._get(rs1)
            b = self._get(rs2)
            a_s = sign_extend(a, 32)
            b_s = sign_extend(b, 32)
            if funct3 == 0b000 and funct7 == 0b0000000:
                res = a + b
            elif funct3 == 0b000 and funct7 == 0b0100000:
                res = a - b
            elif funct3 == 0b000 and funct7 == 0b0000001:
                res = a_s * b_s
            elif funct3 == 0b001:
                res = a << (b & 0x1F)
            elif funct3 == 0b010:
                res = 1 if a_s < b_s else 0
            elif funct3 == 0b011:
                res = 1 if (a & MASK32) < (b & MASK32) else 0
            elif funct3 == 0b100:
                res = a ^ b
            elif funct3 == 0b101 and funct7 == 0b0000000:
                res = (a & MASK32) >> (b & 0x1F)
            elif funct3 == 0b101 and funct7 == 0b0100000:
                res = a_s >> (b & 0x1F)
            elif funct3 == 0b110:
                res = a | b
            elif funct3 == 0b111:
                res = a & b
            else:
                raise ValueError(f"unhandled OP funct3={funct3:03b} funct7={funct7:07b}")
            self._set(rd, res)

        elif opcode == OP_IMM:
            imm = sign_extend((word >> 20) & 0xFFF, 12)
            a = self._get(rs1)
            a_s = sign_extend(a, 32)
            if funct3 == 0b000:
                res = a + imm
            elif funct3 == 0b111:
                res = a & imm
            elif funct3 == 0b110:
                res = a | imm
            elif funct3 == 0b100:
                res = a ^ imm
            elif funct3 == 0b010:
                res = 1 if a_s < imm else 0
            else:
                raise ValueError(f"unhandled OP_IMM funct3={funct3:03b}")
            self._set(rd, res)

        elif opcode == LOAD:
            imm = sign_extend((word >> 20) & 0xFFF, 12)
            addr = (self._get(rs1) + imm) & MASK32
            if funct3 == 0b010:  # LW
                self._set(rd, self.mem.read(addr))
            else:
                raise ValueError(f"unhandled LOAD funct3={funct3:03b}")

        elif opcode == STORE:
            imm_hi = (word >> 25) & 0x7F
            imm_lo = (word >> 7) & 0x1F
            imm = sign_extend((imm_hi << 5) | imm_lo, 12)
            addr = (self._get(rs1) + imm) & MASK32
            if funct3 == 0b010:  # SW
                self.mem.write(addr, self._get(rs2))
            else:
                raise ValueError(f"unhandled STORE funct3={funct3:03b}")

        elif opcode == LUI_OP:
            # li()/li_bundles() (used to materialize base-pointer registers
            # wider than a 12-bit immediate) expands to LUI+ADDI -- the
            # reference model needs to execute the LUI half too.
            self._set(rd, (word & 0xFFFFF000) & MASK32)

        else:
            raise ValueError(f"unhandled opcode {opcode:07b}")

    def exec_bundle(self, bundle_val):
        from isa import bundle_words

        for w in bundle_words(bundle_val):
            self.exec_word(w)

    def exec_program(self, bundles):
        for b in bundles:
            self.exec_bundle(b)
