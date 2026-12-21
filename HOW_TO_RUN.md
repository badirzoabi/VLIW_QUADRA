# How to run a program on QUADRA

End-to-end: pack a plain sequential `.S` file into VLIW bundles, load it
into the real instruction memory, and run it against the real RTL.

## 1. Pack a `.S` file into VLIW bundles

```bash
python3 packer/pack_cli.py code.S -o code_packed.S
```

- Input: plain sequential RV32I assembly (`packer.instruction.parse_asm`'s
  dialect -- plain mnemonics/operands, `label:` lines, `#` comments).
- Output: `code_packed.S` -- a flat, re-parseable file with exactly 4
  instruction lines per bundle (NOP-padded).
- It prints a one-line summary: `N instructions -> M bundles (M*4 slots,
  K NOP-padded) -> code_packed.S`.

If you omit `-o`, it defaults to `<name>_packed.S` next to the input.

## 2. Load it into the real IMEM and run QUADRA (and see the log)

That's what `run_quadra.sh` does -- it's the whole "load into IMEM, run
the real RTL, print results" step in one command. It must run under WSL:

```bash
wsl.exe bash -lc "bash '/mnt/c/Users/Bader/OneDrive - Technion/Desktop/Technion/PROJECT_B/verif/cocotb/run_quadra.sh' 'C:\Users\Bader\OneDrive - Technion\Desktop\Technion\PROJECT_B\code_packed.S'"
```

(The script accepts a Windows-style path directly for the packed file --
it converts it internally.) Optional positional args, in order:
`[done_addr] [done_val] [max_cycles] [baseline:0|1]` (defaults:
`0x800001f8`, `1`, `200000`, `1`).

It prints:

```
---- QUADRA CLI report ----
QUADRA_CLI_RESULT: cycles=... bundles=... instructions=...
QUADRA_CLI_BASELINE_CYCLES: ...        (if baseline comparison is on)
QUADRA_CLI_MATCH: all N written address(es) match the baseline
```

or, on a mismatch, `QUADRA_CLI_MISMATCH: addr=0x... quadra=0x...
baseline=0x...` lines instead. If the sim itself fails, it prints the
last 40 log lines instead.

**One addressing requirement**, only if you leave baseline comparison on
(default): every load/store must address data relative to `0x80000000`
(materialize once via `LUI breg,0x80000` + small offsets off `breg`),
and your program must end by storing the done value to the done address
then branching to itself forever (`done: ... ; J done`). If your program
doesn't follow that convention, pass `0` as the 5th arg to skip the
baseline diff and just get QUADRA's own cycle/bundle count.
