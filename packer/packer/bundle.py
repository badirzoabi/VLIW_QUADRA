"""
A packed 4-wide bundle (SPEC.md Section 1): exactly 4 unmodified 32-bit
RV32I words, naturally 16-byte aligned.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import List

from . import isa
from .instruction import Instruction


@dataclass
class Bundle:
    index: int                       # bundle's position in the packed program (0, 1, 2, ...)
    slots: List[Instruction]         # exactly 4 Instructions (slots 0..3); NOP padding included

    @property
    def base_address(self) -> int:
        return self.index * isa.BUNDLE_BYTES

    @property
    def is_branch_alone(self) -> bool:
        """SPEC.md Section 1: bundle_is_branch_alone = is_branch_or_jump_opcode(slot0.opcode)."""
        return self.slots[0].is_branch_or_jump

    def validate_shape(self) -> None:
        if len(self.slots) != isa.SLOTS_PER_BUNDLE:
            raise AssertionError(
                f"Bundle {self.index} does not have exactly {isa.SLOTS_PER_BUNDLE} slots")
        if self.is_branch_alone:
            for s in self.slots[1:]:
                if not s.is_nop:
                    raise AssertionError(
                        f"Bundle {self.index}: slot 0 is branch/jump but slot has non-NOP {s}")
        else:
            for s in self.slots:
                if s.is_branch_or_jump:
                    raise AssertionError(
                        f"Bundle {self.index}: branch/jump {s} outside slot 0")

    def encode_words(self):
        words = []
        for slot in self.slots:
            if slot.is_nop:
                words.append(isa.NOP_WORD)
            else:
                words.append(isa.encode(slot.mnemonic, slot.rd, slot.rs1, slot.rs2, slot.imm))
        return words
