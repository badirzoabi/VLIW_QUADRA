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
    def branch_slot(self):
        """SPEC.md Section 1 (relaxed 2026-12-22, LOG.md): the slot index
        holding this bundle's branch/jump, if any -- at most one per
        bundle, independent instructions may precede it, nothing may
        follow it. None if the bundle has no branch/jump at all."""
        for i, s in enumerate(self.slots):
            if s.is_branch_or_jump:
                return i
        return None

    @property
    def is_branch_alone(self) -> bool:
        """True iff this bundle's branch/jump (if any) is its only
        occupant -- a narrower case of branch_slot, kept for call sites
        that specifically care about that shape."""
        bs = self.branch_slot
        return bs == 0 and all(s.is_nop for s in self.slots[1:])

    def validate_shape(self) -> None:
        if len(self.slots) != isa.SLOTS_PER_BUNDLE:
            raise AssertionError(
                f"Bundle {self.index} does not have exactly {isa.SLOTS_PER_BUNDLE} slots")
        bs = self.branch_slot
        if bs is not None:
            for s in self.slots[bs + 1:]:
                if not s.is_nop:
                    raise AssertionError(
                        f"Bundle {self.index}: branch/jump at slot {bs} but a later slot has non-NOP {s}")
            for s in self.slots[:bs]:
                if s.is_branch_or_jump:
                    raise AssertionError(
                        f"Bundle {self.index}: more than one branch/jump")

    def encode_words(self):
        words = []
        for slot in self.slots:
            if slot.is_nop:
                words.append(isa.NOP_WORD)
            else:
                words.append(isa.encode(slot.mnemonic, slot.rd, slot.rs1, slot.rs2, slot.imm))
        return words
