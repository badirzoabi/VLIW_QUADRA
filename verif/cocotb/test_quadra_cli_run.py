"""
QUADRA CLI runner: loads an already-packed program (packer/pack_cli.py's
output -- parse_asm-dialect text, 4 instructions per bundle) into the
real RTL via the adapter, runs it to completion, and reports cycles and
bundle count. Optionally (default on) also runs the SAME program --
NOP-stripped, flat-assembled -- on the baseline scalar core and diffs
every memory address the baseline wrote against QUADRA's own value at
that address.

Not meant to be invoked directly with `make MODULE=test_quadra_cli_run
sim` by hand -- verif/cocotb/run_quadra.sh (the actual `quadra` CLI most
users should invoke) sets up the environment variables this reads and
wraps the whole WSL/Verilator dance.

Environment variables:
  QUADRA_CLI_PACKED_FILE   path to the packed .S file (required)
  QUADRA_CLI_DONE_ADDR     hex/decimal string (default 0x800001f8)
  QUADRA_CLI_DONE_VAL      decimal (default 1)
  QUADRA_CLI_MAX_CYCLES    decimal (default 200000)
  QUADRA_CLI_BASELINE      "1" to also diff against the baseline core,
                           "0" to skip (default "1")

Data-memory addressing: see run_quadra.sh's header -- data must be
addressed relative to 0x80000000 if baseline comparison is on.
"""

import os
import sys

import cocotb

import isa
from harness import Harness

_BENCH_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "bench"))
if _BENCH_DIR not in sys.path:
    sys.path.insert(0, _BENCH_DIR)

_PACKER_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "packer"))
if _PACKER_DIR not in sys.path:
    sys.path.insert(0, _PACKER_DIR)

from packer import parse_asm, assemble_prepacked  # noqa: E402
import flat_asm  # noqa: E402
import run_baseline_words  # noqa: E402

DEFAULT_DONE_ADDR = 0x800001F8
DEFAULT_DONE_VAL = 1
DEFAULT_MAX_CYCLES = 200000
BASELINE_TEXT_BASE = 0x00400000


def _env_int(name, default):
    v = os.environ.get(name)
    if v is None or v == "":
        return default
    return int(v, 0)


async def _setup(dut):
    h = Harness(dut)
    h.start_clock()
    h.start_memory_drivers()
    await h.reset()
    return h


@cocotb.test()
async def test_quadra_cli_run(dut):
    packed_path = os.environ["QUADRA_CLI_PACKED_FILE"]
    done_addr = _env_int("QUADRA_CLI_DONE_ADDR", DEFAULT_DONE_ADDR)
    done_val = _env_int("QUADRA_CLI_DONE_VAL", DEFAULT_DONE_VAL)
    max_cycles = _env_int("QUADRA_CLI_MAX_CYCLES", DEFAULT_MAX_CYCLES)
    run_baseline = os.environ.get("QUADRA_CLI_BASELINE", "1") == "1"

    with open(packed_path) as f:
        packed_text = f.read()

    # Parsed independently from the flat/baseline copy below -- each path
    # mutates its own Instruction objects' .imm (resolve_addresses_and_
    # immediates / assemble_flat), so they must not share objects.
    instrs = parse_asm(packed_text)
    bundles, words = assemble_prepacked(instrs)
    assert len(words) % 4 == 0
    bundle128_list = [
        isa.bundle(words[i], words[i + 1], words[i + 2], words[i + 3])
        for i in range(0, len(words), 4)
    ]

    h = await _setup(dut)
    h.load_program(bundle128_list, base_addr=0x0)

    cycles = 0
    while h.get_dmem_word(done_addr) != done_val:
        await h.step(1)
        await h.settle()
        cycles += 1
        assert cycles <= max_cycles, (
            f"quadra: DONE flag (addr=0x{done_addr:08x} val={done_val}) "
            f"never observed within {max_cycles} cycles"
        )

    n_instr = sum(1 for i in instrs if not i.is_nop)
    dut._log.info(
        f"QUADRA_CLI_RESULT: cycles={cycles} bundles={len(bundles)} instructions={n_instr}"
    )

    if not run_baseline:
        return

    flat_instrs = [i for i in parse_asm(packed_text) if not i.is_nop]
    flat_words = flat_asm.assemble_flat(flat_instrs, base_addr=BASELINE_TEXT_BASE)

    b_result = run_baseline_words.run_words(
        flat_words, done_addr=done_addr, done_val=done_val, max_cycles=max_cycles,
    )
    dut._log.info(f"QUADRA_CLI_BASELINE_CYCLES: {b_result['cycles']}")

    mismatches = []
    for addr, b_val in b_result["mem"].items():
        q_val = h.get_dmem_word(addr) & 0xFFFFFFFF
        if q_val != (b_val & 0xFFFFFFFF):
            mismatches.append((addr, q_val, b_val))

    if mismatches:
        for addr, q_val, b_val in sorted(mismatches):
            dut._log.info(
                f"QUADRA_CLI_MISMATCH: addr=0x{addr:08x} quadra=0x{q_val:08x} baseline=0x{b_val:08x}"
            )
        raise AssertionError(
            f"quadra vs baseline: {len(mismatches)}/{len(b_result['mem'])} memory "
            f"address(es) differ -- see QUADRA_CLI_MISMATCH lines above"
        )
    else:
        dut._log.info(
            f"QUADRA_CLI_MATCH: all {len(b_result['mem'])} written address(es) match the baseline"
        )
