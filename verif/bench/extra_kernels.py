"""
A seventh adversary group: two more real compiled-C integer programs,
at thousands-of-instructions scale like the riscv-tests programs
(rvtests_kernels.py), but from a different source:

- md5sum: Embench-iot's md5.c (https://github.com/embench/embench-iot,
  src/md5sum/md5.c), MIT-licensed. The actual md5() function body is
  kept byte-for-byte as published (c_src/extra/md5_core.c); only the
  surrounding plumbing (calloc_beebs/free_beebs, a bench() entry point)
  is QUADRA's own (c_src/extra/md5_driver.c), standing in for
  Embench's own BEEBS heap harness.
- crc32: a fresh, standard CRC-32 implementation (polynomial
  0xEDB88320 reflected, init/final XOR 0xFFFFFFFF -- the textbook
  zlib/Ethernet/PNG variant), written here rather than imported from
  Embench-iot, since that project's own crc32 file carries a
  GPL-3.0-or-later header and this project has otherwise stayed
  BSD-3-Clause/MIT. Independently checkable against Python's
  zlib.crc32().

Both compiled with `riscv64-unknown-elf-gcc 13.2.0 -S -O1 -march=rv32im
-mabi=ilp32 -ffreestanding -msmall-data-limit=0`, same as the
riscv-tests programs, and linked the same way (c_import.link() --
globals, a real stack frame, and `call` all appear here, same
mini-linker, no new linker features needed). md5's `memcpy` calls are
resolved against the already-pinned riscv-tests mem.s
(c_src/rvtests/qsort/out/mem.s, BSD-3-Clause) rather than writing a
second memcpy -- the exact same object code the qsort/rsort kernels
already link in. Each bench() seeds its own
input via a real loop (matching Embench's own benchmark_body()
convention for md5, same idea for crc32) rather than a pre-seeded
dict, so the seeding work is itself part of the measured code -- same
treatment the loop kernels already get.
"""

import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)
_PACKER_DIR = os.path.abspath(os.path.join(_HERE, "..", "..", "packer"))
if _PACKER_DIR not in sys.path:
    sys.path.insert(0, _PACKER_DIR)

from packer.instruction import parse_asm  # noqa: E402
import kernels as qk  # noqa: E402
import c_import  # noqa: E402

BASE = qk.BASE_HI20 << 12
STACK_TOP = 0xF000
_DIR = os.path.join(_HERE, "c_src", "extra")


def _read(f):
    with open(os.path.join(_DIR, f)) as fh:
        return fh.read()


def _driver(asm, name):
    B = qk.BASE_REG
    driver = f"""LUI x{B}, {qk.BASE_HI20}
LUI sp, {((BASE + STACK_TOP) >> 12) & 0xFFFFF}
JAL ra, bench
LUI x{B}, {qk.BASE_HI20}
    ADDI x{qk.DONE_REG}, x0, {qk.DONE_VALUE}
    SW x{qk.DONE_REG}, {qk.DONE_OFFSET}(x{B})
{qk._REG_DUMP_ASM}
    SW x{qk.DONE_REG}, {qk.DUMP_DONE_OFFSET}(x{B})
halt_{name}:
    BEQ x0, x0, halt_{name}
"""
    return driver + asm


def crc32():
    import zlib
    asm, seed, syms = c_import.link([_read("crc32_bench.s")], BASE)
    instrs = parse_asm(_driver(asm, "crc32"))
    data = bytes(i & 0xFF for i in range(1024))
    expected_crc = zlib.crc32(data) & 0xFFFFFFFF
    expected = {syms["crc_result"] - BASE: expected_crc}
    return instrs, expected, qk.DONE_OFFSET, qk.DONE_VALUE, {}


def _read_mem_s():
    with open(os.path.join(_HERE, "c_src", "rvtests", "qsort", "out", "mem.s")) as fh:
        return fh.read()


def md5sum():
    import hashlib
    asm, seed, syms = c_import.link(
        [_read("md5_core.s"), _read("md5_driver.s"), _read_mem_s()], BASE)
    instrs = parse_asm(_driver(asm, "md5sum"))
    data = bytes(i & 0xFF for i in range(1000))
    digest = hashlib.md5(data).digest()
    expected = {}
    for i, name in enumerate(("h0", "h1", "h2", "h3")):
        word = int.from_bytes(digest[4 * i:4 * i + 4], "little")
        expected[syms[name] - BASE] = word
    return instrs, expected, qk.DONE_OFFSET, qk.DONE_VALUE, seed


EXTRA_KERNELS = {
    "crc32": crc32,
    "md5sum": md5sum,
}
