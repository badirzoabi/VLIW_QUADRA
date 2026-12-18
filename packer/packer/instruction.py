"""
Instruction IR used as the packer's input/output representation.

The packer's job (SPEC.md Section 7) is scheduling, not assembly syntax,
so the input to `pack()` is a plain Python list of `Instruction` objects
-- the "sequential RV32I instruction stream" the task describes -- rather
than raw bytes. Control-flow targets are represented symbolically (a
`target_label` string resolved against other instructions' `labels`)
because the whole point of the packer is that final addresses are not
known until *after* scheduling (SPEC.md Section 1: "the packer/assembler
must resolve all PC-relative immediates using each instruction's final,
post-packing address").

A tiny line-oriented assembly parser (`parse_asm`) is provided as a
convenience for building test programs / CLI usage; it is not itself
part of the packer contract.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import FrozenSet, Optional

from . import isa
from .isa import OpClass

_REG_ALIASES = {"zero": 0, "ra": 1, "sp": 2, "gp": 3, "tp": 4}
for _i in range(32):
    _REG_ALIASES.setdefault(f"x{_i}", _i)
# a0-a7 -> x10-x17, t0-t6 -> x5-x7,x28-x31, s0-s11 -> x8-x9,x18-x27 (common ABI names)
for _i, _n in enumerate(range(10, 18)):
    _REG_ALIASES[f"a{_i}"] = _n
for _i, _n in enumerate([5, 6, 7, 28, 29, 30, 31]):
    _REG_ALIASES[f"t{_i}"] = _n
for _i, _n in enumerate([8, 9] + list(range(18, 28))):
    _REG_ALIASES[f"s{_i}"] = _n


def reg(name_or_num) -> int:
    if isinstance(name_or_num, int):
        return name_or_num
    name_or_num = name_or_num.strip().lower()
    if name_or_num in _REG_ALIASES:
        return _REG_ALIASES[name_or_num]
    raise ValueError(f"Unknown register: {name_or_num!r}")


@dataclass
class Instruction:
    mnemonic: str
    rd: Optional[int] = None
    rs1: Optional[int] = None
    rs2: Optional[int] = None
    imm: Optional[int] = None                 # raw constant immediate (meaning is mnemonic-dependent)
    target_label: Optional[str] = None        # for BRANCH/JAL/AUIPC: symbolic target this instruction refers to
    labels: FrozenSet[str] = field(default_factory=frozenset)  # label(s) naming *this* instruction
    uid: Optional[int] = None                 # stable identity for tests/debugging (original program index)

    # --- filled in by the packer after scheduling ---
    bundle_index: Optional[int] = field(default=None, compare=False)
    slot_index: Optional[int] = field(default=None, compare=False)
    is_branch_target: bool = field(default=False, compare=False)  # someone branches/jumps to this instr

    def __post_init__(self):
        self.mnemonic = self.mnemonic.upper()

    @property
    def op_class(self) -> OpClass:
        return isa.classify(self.mnemonic)

    @property
    def is_mem(self) -> bool:
        return self.op_class.is_mem

    @property
    def is_branch_or_jump(self) -> bool:
        return self.op_class.is_branch_or_jump

    @property
    def is_load(self) -> bool:
        return self.op_class is OpClass.LOAD

    @property
    def is_store(self) -> bool:
        return self.op_class is OpClass.STORE

    @property
    def is_nop(self) -> bool:
        return self.op_class is OpClass.NOP

    @property
    def final_address(self) -> Optional[int]:
        if self.bundle_index is None or self.slot_index is None:
            return None
        return self.bundle_index * isa.BUNDLE_BYTES + self.slot_index * 4

    def def_regs(self) -> FrozenSet[int]:
        """Registers this instruction writes (excluding x0, which is a no-op write)."""
        cls = self.op_class
        rd = self.rd
        if cls in (OpClass.ALU, OpClass.LOAD):
            pass  # rd as given
        elif cls is OpClass.JUMP:
            pass  # JAL/JALR write rd (link register)
        else:
            rd = None  # STORE, BRANCH, NOP write nothing
        if rd is None or rd == isa.X0:
            return frozenset()
        return frozenset({rd})

    def use_regs(self) -> FrozenSet[int]:
        """Registers this instruction reads (excluding x0, which is always 0)."""
        cls = self.op_class
        regs = set()
        if cls is OpClass.ALU:
            if self.mnemonic in isa.R_TYPE_ALU:
                regs.update([self.rs1, self.rs2])
            elif self.mnemonic in isa.I_TYPE_ALU:
                regs.add(self.rs1)
            # LUI/AUIPC: no register sources (AUIPC uses PC, not a GPR)
        elif cls is OpClass.LOAD:
            regs.add(self.rs1)  # base register
        elif cls is OpClass.STORE:
            regs.update([self.rs1, self.rs2])  # base register + store-data register
        elif cls is OpClass.BRANCH:
            regs.update([self.rs1, self.rs2])
        elif cls is OpClass.JUMP:
            if self.mnemonic == "JALR":
                regs.add(self.rs1)
            # JAL: target is PC-relative, no register source
        return frozenset(r for r in regs if r is not None and r != isa.X0)

    def __repr__(self):
        parts = [self.mnemonic]
        if self.rd is not None:
            parts.append(f"rd=x{self.rd}")
        if self.rs1 is not None:
            parts.append(f"rs1=x{self.rs1}")
        if self.rs2 is not None:
            parts.append(f"rs2=x{self.rs2}")
        if self.imm is not None:
            parts.append(f"imm={self.imm}")
        if self.target_label:
            parts.append(f"->{self.target_label}")
        if self.labels:
            parts.append(f"labels={sorted(self.labels)}")
        return "<" + " ".join(parts) + f" uid={self.uid}>"


def make_nop(uid: Optional[int] = None) -> Instruction:
    return Instruction(mnemonic="NOP", uid=uid)


# --- minimal assembly text parser (convenience only, not packer-contract) ---

def parse_asm(text: str) -> list:
    """Parse a tiny RV32I-subset assembly dialect into Instruction objects.

    Syntax per non-blank, non-comment line:
        [label:] MNEM operands...
    Multiple labels may precede one instruction on separate lines; a bare
    `label:` line attaches to the next real instruction. `#` starts a
    line comment. Branch/JAL operands' last field is a label name.
    """
    instrs = []
    pending_labels = []
    uid = 0
    for raw in text.splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        if line.endswith(":") and " " not in line:
            pending_labels.append(line[:-1])
            continue
        # allow "label: MNEM ..." on one line
        if ":" in line.split()[0]:
            lbl, line = line.split(":", 1)
            pending_labels.append(lbl.strip())
            line = line.strip()
        toks = line.replace(",", " ").split()
        mnem = toks[0].upper()
        args = toks[1:]
        instr = _parse_one(mnem, args, uid)
        if pending_labels:
            instr.labels = frozenset(pending_labels)
            pending_labels = []
        instrs.append(instr)
        uid += 1
    if pending_labels:
        raise ValueError(f"Trailing label(s) with no instruction: {pending_labels}")
    return instrs


def _parse_one(mnem: str, args, uid: int) -> Instruction:
    cls = isa.classify(mnem)
    if mnem == "NOP":
        return Instruction(mnemonic="NOP", uid=uid)
    if mnem in isa.R_TYPE_ALU:
        rd, rs1, rs2 = args
        return Instruction(mnem, rd=reg(rd), rs1=reg(rs1), rs2=reg(rs2), uid=uid)
    if mnem in isa.I_TYPE_ALU:
        rd, rs1, imm = args
        return Instruction(mnem, rd=reg(rd), rs1=reg(rs1), imm=int(imm), uid=uid)
    if mnem in ("LUI",):
        rd, imm = args
        return Instruction(mnem, rd=reg(rd), imm=int(imm), uid=uid)
    if mnem == "AUIPC":
        rd = args[0]
        target = args[1] if len(args) > 1 else None
        imm = None
        if target is not None and not target.lstrip("-").isdigit():
            return Instruction(mnem, rd=reg(rd), target_label=target, uid=uid)
        return Instruction(mnem, rd=reg(rd), imm=int(target) if target else 0, uid=uid)
    if mnem in isa.LOADS:
        # LW rd, imm(rs1)
        rd, memop = args
        off, base = memop.rstrip(")").split("(")
        return Instruction(mnem, rd=reg(rd), rs1=reg(base), imm=int(off), uid=uid)
    if mnem in isa.STORES:
        # SW rs2, imm(rs1)
        rs2, memop = args
        off, base = memop.rstrip(")").split("(")
        return Instruction(mnem, rs1=reg(base), rs2=reg(rs2), imm=int(off), uid=uid)
    if mnem in isa.BRANCHES:
        rs1, rs2, target = args
        return Instruction(mnem, rs1=reg(rs1), rs2=reg(rs2), target_label=target, uid=uid)
    if mnem == "JAL":
        rd, target = args
        return Instruction(mnem, rd=reg(rd), target_label=target, uid=uid)
    if mnem == "JALR":
        rd, memop = args
        off, base = memop.rstrip(")").split("(")
        return Instruction(mnem, rd=reg(rd), rs1=reg(base), imm=int(off), uid=uid)
    raise ValueError(f"parse_asm: don't know how to parse {mnem!r} {args!r}")
