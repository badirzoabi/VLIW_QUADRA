#!/usr/bin/env python3
"""
QUADRA packer CLI.

    python3 pack_cli.py code.S -o code_packed.S

Reads a sequential RV32I asm file (packer.instruction.parse_asm's dialect:
plain mnemonics + operands, `label:` lines, `#` comments -- see
packer/packer/instruction.py's parse_asm docstring for the exact grammar),
schedules it into 4-wide VLIW bundles (packer.packer.pack), and writes the
result back out as a flat, re-parseable asm file: exactly 4 instruction
lines per bundle (NOP-padded), one bundle per block. That packed file is
what verif/cocotb's quadra CLI (run_quadra.sh) consumes -- NOT the original
input, which the real RTL never sees directly.

Default output path: <input stem>_packed<input suffix> next to the input
file (code.S -> code_packed.S).
"""

import argparse
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

from packer import parse_asm, pack, render_packed, PackerError  # noqa: E402


def default_output_path(input_path: str) -> str:
    base, ext = os.path.splitext(input_path)
    return f"{base}_packed{ext or '.S'}"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.strip().splitlines()[0])
    ap.add_argument("input", help="input .S file (sequential RV32I asm)")
    ap.add_argument("-o", "--output", default=None,
                     help="output packed .S file (default: <input>_packed.<ext>)")
    args = ap.parse_args(argv)

    with open(args.input, "r") as f:
        text = f.read()

    try:
        instrs = parse_asm(text)
        bundles = pack(instrs)
    except PackerError as e:
        print(f"pack_cli: packer error: {e}", file=sys.stderr)
        return 1
    except ValueError as e:
        print(f"pack_cli: parse error: {e}", file=sys.stderr)
        return 1

    out_path = args.output or default_output_path(args.input)
    with open(out_path, "w") as f:
        f.write(render_packed(bundles))

    n_real = sum(1 for i in instrs if not i.is_nop)
    print(f"pack_cli: {n_real} instructions -> {len(bundles)} bundles "
          f"({len(bundles) * 4} slots, {len(bundles) * 4 - n_real} NOP-padded) -> {out_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
