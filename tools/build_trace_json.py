"""
Builds the compact per-kernel trace JSON the retirement-log viewer artifact
consumes, from the raw per-cycle dumps verif/cocotb/test_trace_capture.py
produces in verif/bench/trace_raw/<kernel>.json.

Each raw dump has two independent pieces, both ground truth, that this
script correlates:
  - bundle_slots: the packer's own scheduled Bundle objects (mnemonic/rd/
    rs1/rs2/imm/raw-word per slot) -- what instruction is at each bundle
    address, and its actual encoded machine word.
  - cycles: for every clock cycle, if_addr (what's being FETCHED this
    cycle) and the dbg_wb_i ports (what's retiring/committing this cycle).

Fetch and retire are the same event offset by a fixed pipeline latency
(IF->ID->EX->MEM->WB, SPEC.md Secs 2-6) for any cycle that isn't a branch
flush, so instead of hardcoding that latency from the spec text, this
empirically finds it per kernel: the offset L that makes "bundle fetched
at cycle t-L" and "bundle slots retiring at cycle t" (dbg_wb's rd's) agree
almost everywhere is the real latency. All 12 captured kernels agree on
L=4 (confirmed by this script's own cross-kernel check), matching the
5-stage IF/ID/EX/MEM/WB pipeline -- a nice independent confirmation that
the spec's stage count is what's actually built, not just assumed here.

Output: verif/bench/trace_json/<kernel>.json -- one record per cycle, one
sub-record per bundle slot (mnemonic/disassembly/raw hex/write-back, or
null during pipeline fill/drain). Full 32-register state is NOT stored
per cycle (the client reconstructs "current value" by replaying writes
forward from zero, same convention as the reference viewers this was
modeled after) -- keeps the file an order of magnitude smaller.
"""

import glob
import json
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
RAW_DIR = os.path.join(_HERE, "..", "verif", "bench", "trace_raw")
OUT_DIR = os.path.join(_HERE, "..", "verif", "bench", "trace_json")

_PACKER_DIR = os.path.join(_HERE, "..", "packer")
if _PACKER_DIR not in sys.path:
    sys.path.insert(0, _PACKER_DIR)
from packer import isa  # noqa: E402

ABI_NAMES = [
    "zero", "ra", "sp", "gp", "tp", "t0", "t1", "t2",
    "s0", "s1", "a0", "a1", "a2", "a3", "a4", "a5",
    "a6", "a7", "s2", "s3", "s4", "s5", "s6", "s7",
    "s8", "s9", "s10", "s11", "t3", "t4", "t5", "t6",
]


def _disasm(slot):
    """objdump-style operand order: R/I-type ALU = rd,rs1,rs2/imm;
    load = rd,imm(rs1); store = rs2,imm(rs1); branch = rs1,rs2,imm;
    JAL = rd,imm; JALR = rd,imm(rs1); U-type = rd,imm; NOP = bare."""
    m = slot["mnemonic"]
    rd, rs1, rs2, imm = slot["rd"], slot["rs1"], slot["rs2"], slot["imm"]
    lo = m.lower()
    if m == "NOP":
        return "nop"
    if m in isa.R_TYPE_ALU:
        return f"{lo} x{rd}, x{rs1}, x{rs2}"
    if m in isa.I_TYPE_ALU:
        return f"{lo} x{rd}, x{rs1}, {imm}"
    if m in isa.U_TYPE_ALU:
        return f"{lo} x{rd}, 0x{imm & 0xFFFFF:x}"
    if m in isa.LOADS:
        return f"{lo} x{rd}, {imm}(x{rs1})"
    if m in isa.STORES:
        return f"{lo} x{rs2}, {imm}(x{rs1})"
    if m in isa.BRANCHES:
        return f"{lo} x{rs1}, x{rs2}, {imm}"
    if m == "JAL":
        return f"{lo} x{rd}, {imm}"
    if m == "JALR":
        return f"{lo} x{rd}, {imm}(x{rs1})"
    return f"{lo} rd=x{rd} rs1=x{rs1} rs2=x{rs2} imm={imm}"


def _find_latency(bundle_slots, cycles, max_latency=12):
    """Picks the offset L maximizing raw hit COUNT, not hit ratio: a
    branchy kernel (the 4 loop kernels) legitimately mismatches on every
    flushed bundle (SPEC.md Sec 8 -- a fetched-then-squashed bundle never
    retires its predicted writes), so 100% agreement is only expected for
    straight-line kernels. The correct L still dominates by raw count,
    since every OTHER kernel-defining cycle (the overwhelming majority)
    agrees only at the true latency."""
    n_bundles = len(bundle_slots)
    best_L, best_hits = None, -1
    for L in range(max_latency + 1):
        hits = 0
        for t in range(L, len(cycles)):
            bpc = cycles[t - L]["pc"]
            bidx = bpc // 16
            if bidx >= n_bundles:
                continue
            slots = bundle_slots[bidx]
            for lane in range(4):
                rd = slots[lane]["rd"]
                if rd in (None, 0):
                    continue
                v, wrd, _ = cycles[t]["wb"][lane]
                if v == 1 and wrd == rd:
                    hits += 1
        if hits > best_hits:
            best_hits, best_L = hits, L
    return best_L


def build_one(name):
    with open(os.path.join(RAW_DIR, f"{name}.json")) as f:
        raw = json.load(f)
    bundle_slots = raw["bundle_slots"]
    cycles = raw["cycles"]
    n_bundles = len(bundle_slots)

    L = _find_latency(bundle_slots, cycles)

    out_cycles = []
    for t, c in enumerate(cycles):
        src_idx = t - L
        # Bundle 0 is always fetched one cycle before capture starts (the
        # harness's h.reset() deliberately returns with if_addr still
        # holding its just-latched reset value, 0 -- see harness.py's own
        # reset() docstring -- so this capture's cycles[0] already reflects
        # bundle 1's fetch, not bundle 0's). src_idx == -1 recovers that
        # one missing sample; anything earlier is genuine pipeline fill.
        if src_idx == -1:
            bpc = 0
        elif src_idx < -1:
            bpc = None
        else:
            bpc = cycles[src_idx]["pc"]

        bidx = None if bpc is None else bpc // 16
        slots = bundle_slots[bidx] if bidx is not None and bidx < n_bundles else None

        out_slots = []
        for lane in range(4):
            v, rd, data = c["wb"][lane]
            s = slots[lane] if slots is not None else None
            if s is None:
                out_slots.append(None)
                continue
            write = [rd, data] if (v == 1 and rd != 0) else None
            out_slots.append(
                {
                    "m": s["mnemonic"],
                    "asm": _disasm(s),
                    "raw": f"{s['raw'] & 0xFFFFFFFF:08x}",
                    "w": write,
                }
            )

        out_cycles.append({"pc": bpc, "slots": out_slots})

    return {"latency": L, "n_bundles": n_bundles, "cycles": out_cycles}


def main():
    os.makedirs(OUT_DIR, exist_ok=True)
    latencies = {}
    for path in sorted(glob.glob(os.path.join(RAW_DIR, "*.json"))):
        name = os.path.splitext(os.path.basename(path))[0]
        trace = build_one(name)
        latencies[name] = trace["latency"]
        with open(os.path.join(OUT_DIR, f"{name}.json"), "w") as f:
            json.dump(trace, f, separators=(",", ":"))
        print(f"{name}: latency={trace['latency']} cycles={len(trace['cycles'])}")

    distinct = set(latencies.values())
    if len(distinct) != 1:
        print(f"WARNING: latency not identical across kernels: {latencies}")
    else:
        print(f"OK: all kernels agree on pipeline latency = {distinct.pop()} cycles")


if __name__ == "__main__":
    main()
