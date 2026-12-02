"""
Flat (non-bundled, 4-bytes-per-instruction) assembler for the scalar
baseline core (baseline/riscv-simple-sv). Reuses the SAME Instruction IR
and encoder as the QUADRA packer (packer/packer/instruction.py, isa.py) so
a benchmark kernel is written exactly once and fed to both cores --
eliminating an entire class of "the two kernels quietly diverged" bugs.

packer.packer.resolve_addresses_and_immediates() is bundle-aware (16
bytes/bundle) and can't be reused here: the baseline core has no bundling
at all, so addresses are just base_addr + 4*index. This module is that
same resolve-then-encode pass, specialized for flat addressing.
"""

import os
import sys

_PACKER_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "packer"))
if _PACKER_DIR not in sys.path:
    sys.path.insert(0, _PACKER_DIR)

from packer import isa  # noqa: E402
from packer.isa import OpClass  # noqa: E402


def assemble_flat(instructions, base_addr=0x00400000):
    """Resolve labels/PC-relative immediates for a flat, one-instruction-
    per-4-bytes layout, then encode. Returns a list of 32-bit words, one
    per instruction, in program order."""
    addr_of = {}
    addr = base_addr
    for instr in instructions:
        for label in instr.labels:
            addr_of[label] = addr
        addr += 4

    words = []
    addr = base_addr
    for instr in instructions:
        cls = instr.op_class
        imm = instr.imm
        if instr.target_label is not None:
            target = addr_of[instr.target_label]
            if cls is OpClass.BRANCH or instr.mnemonic == "JAL":
                imm = target - addr
            elif instr.mnemonic == "AUIPC":
                imm = target - addr
            else:
                raise ValueError(f"flat_asm: unexpected target_label on {instr.mnemonic}")
        words.append(isa.encode(instr.mnemonic, instr.rd, instr.rs1, instr.rs2, imm))
        addr += 4
    return words
