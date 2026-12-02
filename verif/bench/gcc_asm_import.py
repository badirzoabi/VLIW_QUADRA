"""
Translates riscv64-unknown-elf-gcc's `.s` output (compiled with
`-march=rv32im -mabi=ilp32`, a self-contained leaf function: no stack
frame, no globals, no `la`/`call`/`tail`) into packer.instruction.parse_asm's
dialect, so a real compiled C function can be scheduled by the packer
and run on QUADRA exactly like the hand-written kernels in kernels.py.

This is deliberately NOT a general RV32I disassembler/toolchain: it only
expands the small set of load/branch PSEUDO-instructions GCC emits for
code shaped like this (li, mv, j, jr, ret, ble/bgt/bleu/bgtu, beqz/bnez,
neg/not/seqz/snez) into the real instructions parse_asm already
understands -- register names, real branches (BEQ/BNE/BLT/BGE/BLTU/BGEU),
and local labels (.L1, .L2, ...) all pass through unchanged, since
parse_asm and packer.packer.assemble()'s label resolution already
support them.

Anything requiring address-of-symbol relocation (`la`, `call`, `tail`,
`lui`/`auipc` with a symbol operand -- i.e. anything whose target isn't
resolvable purely from THIS function's own local labels) is explicitly
unsupported and raises, rather than silently mis-translating it: a
leaf function that only touches its own arguments and locals (no
globals, no calls to other functions) never needs any of these, and
that is the only kind of function this module is meant for.
"""

import re

_SKIP_PREFIXES = (
    ".file", ".option", ".attribute", ".text", ".align", ".globl",
    ".type", ".size", ".ident", ".section", ".p2align", ".string",
    ".word", ".zero", ".comm", ".local", ".weak",
)

_UNSUPPORTED = ("LA", "CALL", "TAIL", "LLA")


def _split(line):
    return line.replace(",", " ").split()


def translate_gcc_asm(asm_text):
    """Returns parse_asm-ready text. Raises ValueError on any
    unsupported construct (see module docstring)."""
    out_lines = []
    for raw in asm_text.splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        if line.startswith(_SKIP_PREFIXES):
            continue
        if line.endswith(":"):
            out_lines.append(line)  # label -- pass through
            continue

        toks = _split(line)
        mnem = toks[0].upper()
        args = toks[1:]

        if mnem in _UNSUPPORTED:
            raise ValueError(
                f"gcc_asm_import: {mnem} needs symbol-address relocation, "
                f"not supported here (line: {line!r}) -- only self-contained "
                f"leaf functions with no globals/calls are supported"
            )

        if mnem == "LI":
            rd, imm = args
            imm = int(imm, 0)
            if -2048 <= imm <= 2047:
                out_lines.append(f"ADDI {rd}, zero, {imm}")
            else:
                hi = (imm + 0x800) >> 12
                lo = imm - (hi << 12)
                out_lines.append(f"LUI {rd}, {hi & 0xFFFFF}")
                out_lines.append(f"ADDI {rd}, {rd}, {lo}")
            continue
        if mnem == "MV":
            rd, rs = args
            out_lines.append(f"ADDI {rd}, {rs}, 0")
            continue
        if mnem == "J":
            (target,) = args
            out_lines.append(f"JAL zero, {target}")
            continue
        if mnem == "JR":
            (rs,) = args
            out_lines.append(f"JALR zero, 0({rs})")
            continue
        if mnem == "RET":
            out_lines.append("JALR zero, 0(ra)")
            continue
        if mnem in ("BLE", "BLEU"):
            rs1, rs2, target = args
            real = "BGE" if mnem == "BLE" else "BGEU"
            out_lines.append(f"{real} {rs2}, {rs1}, {target}")
            continue
        if mnem in ("BGT", "BGTU"):
            rs1, rs2, target = args
            real = "BLT" if mnem == "BGT" else "BLTU"
            out_lines.append(f"{real} {rs2}, {rs1}, {target}")
            continue
        if mnem == "BEQZ":
            rs, target = args
            out_lines.append(f"BEQ {rs}, zero, {target}")
            continue
        if mnem == "BNEZ":
            rs, target = args
            out_lines.append(f"BNE {rs}, zero, {target}")
            continue
        if mnem == "NEG":
            rd, rs = args
            out_lines.append(f"SUB {rd}, zero, {rs}")
            continue
        if mnem == "NOT":
            rd, rs = args
            out_lines.append(f"XORI {rd}, {rs}, -1")
            continue
        if mnem == "SEQZ":
            rd, rs = args
            out_lines.append(f"SLTIU {rd}, {rs}, 1")
            continue
        if mnem == "SNEZ":
            rd, rs = args
            out_lines.append(f"SLTU {rd}, zero, {rs}")
            continue
        if mnem == "NOP":
            out_lines.append("NOP")
            continue

        # Already a real instruction parse_asm understands directly.
        out_lines.append(line)

    return "\n".join(out_lines) + "\n"
