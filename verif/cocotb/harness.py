"""
Shared cocotb testbench harness for QUADRA.

Drives the DUT interface defined in verif/DUT_INTERFACE.md:
  - acts as the instruction memory (combinational response to if_addr) --
    only for verif/stub/quadra_stub.sv and any DUT with no u_imem instance;
    for a real rtl/quadra_imem.sv instance (2026-12-20, LOG.md), a program is
    loaded by poking u_imem's own internal array directly instead (see
    load_program/set_imem below), and nothing drives if_addr/if_data at all
  - acts as the 4-port data memory -- for verif/stub/quadra_stub.sv, via
    the external dmem_* ports (combinational response to dmem_addr_i/
    dmem_re_i; captures writes on dmem_we_i); for
    verif/adapter/quadra_top_adapter.sv (2026-12-19), by poking/peeking
    the real rtl/quadra_mem.sv instance's own internal array directly,
    since that adapter no longer exposes dmem_* ports at all -- see
    set_dmem_word/get_dmem_word below
  - owns clock + reset
  - provides small utilities directed tests reuse (bundle install, PC trace
    capture, debug-port snapshot).

No RTL was read while writing this -- every signal name/timing choice here
traces back to SPEC.md and is documented in DUT_INTERFACE.md.
"""

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import RisingEdge, ReadOnly, NextTimeStep

from isa import NOP_WORD, bundle

CLK_PERIOD_NS = 10
NOP_BUNDLE = bundle()  # all-NOP bundle, used as default imem/fetch-past-end content


class Harness:
    def __init__(self, dut):
        self.dut = dut
        self.imem = {}   # byte addr (16B aligned) -> 128-bit bundle int
        self.dmem = {}   # byte addr -> 8-bit value (dmem_* port mode only, see _dmem_port_driver)
        self.write_log = []  # list of dict(cycle, port, addr, data) captured at each posedge
        self._cycle = 0
        self._stop = False
        # verif/adapter/quadra_top_adapter.sv (2026-12-19) instantiates the
        # REAL rtl/quadra_mem.sv directly and no longer exposes dmem_* ports
        # at all -- seeding/checking its data memory means poking/peeking
        # u_mem's own internal `mem[]` array through a hierarchical
        # reference instead. verif/stub/quadra_stub.sv still uses the old
        # external dmem_* ports, so both paths are kept; this flag picks
        # between them once, from whichever ports/instances actually exist
        # on whatever DUT got elaborated.
        self._real_mem = hasattr(self.dut, "u_mem")
        # rtl/quadra_imem.sv (2026-12-20, LOG.md) is a real RTL instance too,
        # same shape as u_mem above -- load_program()/set_imem() poke its
        # `mem[]` array directly instead of populating the self.imem dict,
        # and _imem_driver() (the Python BFM) is skipped entirely.
        self._real_imem = hasattr(self.dut, "u_imem")

    # ---------------------------------------------------------- lifecycle --
    def start_clock(self):
        cocotb.start_soon(Clock(self.dut.clk, CLK_PERIOD_NS, units="ns").start())

    async def reset(self, cycles=4):
        self.dut.rst_n.value = 0
        for _ in range(cycles):
            await RisingEdge(self.dut.clk)
        if self._real_mem:
            # u_mem (rtl/quadra_mem.sv) is a real RTL instance with no
            # reset for its own `mem[]` array (real memory doesn't reset
            # to zero either) -- it persists across @cocotb.test()
            # functions sharing one simulation binary. The old dict-based
            # BFM model implicitly gave every test a fresh, zeroed data
            # memory (a new Harness() = a new empty dict); zero the real
            # array here too so a later test can't see an earlier test's
            # leftover writes at the same addresses (confirmed to happen
            # otherwise -- LOG.md, 2026-12-19). Deliberately placed AFTER
            # the RisingEdge loop above, not back-to-back with the
            # rst_n.value = 0 write below: queuing this many thousands of
            # deferred array-element writes in the exact same scheduling
            # callback as another pending signal write was empirically
            # confirmed to silently drop ALL of them on this cocotb/
            # Verilator combination (LOG.md) -- separating them by real
            # elapsed clock edges avoids it. _mem_array_clear() itself
            # uses setimmediatevalue() (not .value=), which applies
            # synchronously with no deferred-write phase to wait out --
            # an actual await here (even a non-RisingEdge one, tried and
            # reverted, LOG.md) risked letting a real clock edge slip in
            # and breaking every other test's exact cycle-count contract.
            self._mem_array_clear()
        if self._real_imem:
            # Same reasoning and same technique as _mem_array_clear() above,
            # for u_imem's own persistent-across-tests `mem[]` array -- a
            # later test's speculative/soon-to-be-squashed fetch could
            # otherwise transiently read an earlier test's leftover bundle at
            # an address it never itself wrote. NOP_BUNDLE (not 0), to match
            # _imem_driver()'s own default-content convention exactly.
            self._imem_array_clear()
        self.dut.rst_n.value = 1
        # Deliberately do NOT consume another RisingEdge here: doing so
        # would let the DUT run one live (post-reset) cycle before the
        # caller gets control back, silently advancing PC to 16 before
        # any test ever samples it. Control returns with if_addr still
        # reading its just-latched reset value (0); the caller's own
        # first `await RisingEdge(...)` is cycle 0 of normal operation.

    def start_memory_drivers(self):
        if not self._real_imem:
            cocotb.start_soon(self._imem_driver())
        # _real_imem: nothing to drive -- the real quadra_imem.sv instance
        # (u_imem) answers if_addr on its own; load_program()/set_imem()
        # below poke its mem[] array directly instead.
        if not self._real_mem:
            for i in range(4):
                cocotb.start_soon(self._dmem_port_driver(i))
            cocotb.start_soon(self._write_capture())
        # _real_mem: nothing to drive -- the real quadra_mem.sv instance
        # (u_mem) handles its own reads/writes/forwarding internally;
        # set_dmem_word/get_dmem_word below talk to it directly.

    # -------------------------------------------------------- imem driver --
    async def _imem_driver(self):
        dut = self.dut
        # Drive once immediately (covers combinational reads before the
        # first clock edge), then re-drive after every clock edge.
        #
        # Deliberately NOT keyed off Edge(if_addr): if_addr can hold the
        # same value (typically 0) across the whole reset phase and
        # across a test's load_program() call, in which case an
        # Edge-triggered driver would never re-sample the dict after it
        # gets populated, silently serving stale (empty-dict / NOP)
        # content for that address forever. Refreshing on every clock
        # edge instead means the dict is always re-read with its current
        # contents, regardless of when load_program()/set_imem() was
        # called relative to simulation time.
        addr = int(dut.if_addr.value) & 0xFFFFFFF0
        dut.if_data.value = self.imem.get(addr, NOP_BUNDLE)
        while True:
            # ReadOnly() (not a bare RisingEdge) is what actually guarantees
            # if_addr has reached its final, fully-settled post-edge value:
            # an empirically-confirmed case showed a bare `await
            # RisingEdge(clk)` sometimes reading if_addr BEFORE the
            # clocked process's own NBA update to pc had propagated through
            # the combinational `assign if_addr = pc`, serving this cycle's
            # fetch with the PREVIOUS address's content one full cycle late.
            # Writes are forbidden during the read-only phase itself, so the
            # actual `if_data` write is deferred to the NextTimeStep (still
            # well before the following posedge).
            await RisingEdge(dut.clk)
            await ReadOnly()
            addr = int(dut.if_addr.value) & 0xFFFFFFF0
            data = self.imem.get(addr, NOP_BUNDLE)
            await NextTimeStep()
            dut.if_data.value = data

    # -------------------------------------------------------- dmem driver --
    # Byte-addressable, matching rtl/quadra_mem.sv's own `mem` array exactly:
    # that module builds a load's 32-bit `raw` as
    # {mem[a+3], mem[a+2], mem[a+1], mem[a]} for the EXACT requested byte
    # address `a` -- no word-alignment rounding. The adapter's load_word()
    # (verif/adapter/quadra_top_adapter.sv) then extracts bits [7:0]/[15:0]
    # per funct3, assuming `raw` is already correctly byte-positioned this
    # way. Rounding `a` down to a word boundary here (as an earlier version
    # of this driver did) breaks that assumption for any load whose address
    # isn't word-aligned (BUG-006, BUGS.md): e.g. an LBU at a+1 would get
    # byte 0 of the aligned word instead of byte 1. Reads are therefore
    # built byte-by-byte at the exact address; see _read_word()/_write_word_aligned().
    def _read_word(self, addr):
        return (
            self.dmem.get(addr, 0)
            | (self.dmem.get(addr + 1, 0) << 8)
            | (self.dmem.get(addr + 2, 0) << 16)
            | (self.dmem.get(addr + 3, 0) << 24)
        )

    def _write_word_aligned(self, addr, value):
        # Only used by the external set_dmem_word/get_dmem_word seeding and
        # result-checking API, which is always word-granular by convention
        # (the register dump, result offsets, etc.) -- not by the DUT's own
        # store port (see _write_bytes below for that).
        a = addr & 0xFFFFFFFC
        v = value & 0xFFFFFFFF
        for k in range(4):
            self.dmem[a + k] = (v >> (8 * k)) & 0xFF

    def _write_bytes(self, addr, value, width):
        # Exact address, exact width -- matches rtl/quadra_mem.sv's own
        # per-funct3 synchronous write block (SB touches only mem[a], SH
        # only mem[a]/mem[a+1], SW all four), unlike _write_word_aligned
        # above. No alignment rounding: a store's own address is used as-is.
        v = value & 0xFFFFFFFF
        for k in range(width):
            self.dmem[addr + k] = (v >> (8 * k)) & 0xFF

    async def _dmem_port_driver(self, i):
        dut = self.dut
        addr_sig = getattr(dut, f"dmem_addr_{i}")
        rdata_sig = getattr(dut, f"dmem_rdata_{i}")
        a = int(addr_sig.value)
        rdata_sig.value = self._read_word(a)
        while True:
            await RisingEdge(dut.clk)
            await ReadOnly()
            a = int(addr_sig.value)
            data = self._read_word(a)
            await NextTimeStep()
            rdata_sig.value = data

    # ------------------------------------------------------- write capture --
    # Byte-exact, same fix as the read side above (BUG-006, BUGS.md):
    # dmem_swidth_i (verif/adapter/quadra_top_adapter.sv) carries the
    # store's width in bytes (1/2/4 for SB/SH/SW), the same mapping
    # rtl/quadra_mem.sv's own mem_size_bytes() uses -- added specifically
    # so a sub-word store only touches its own byte(s) at its own exact
    # (non-word-rounded) address, instead of overwriting the whole
    # word-aligned chunk the address happened to fall in.
    async def _write_capture(self):
        dut = self.dut
        while True:
            await RisingEdge(dut.clk)
            await ReadOnly()
            for i in range(4):
                we = getattr(dut, f"dmem_we_{i}").value
                if we == 1:
                    a = int(getattr(dut, f"dmem_addr_{i}").value)
                    d = int(getattr(dut, f"dmem_wdata_{i}").value)
                    width = int(getattr(dut, f"dmem_swidth_{i}").value)
                    self._write_bytes(a, d, width)
                    self.write_log.append(
                        {"cycle": self._cycle, "port": i, "addr": a, "data": d}
                    )
            self._cycle += 1

    # ------------------------------------------------------------- helpers --
    def load_program(self, bundles, base_addr=0x0):
        """bundles: list of 128-bit ints. Installed at base_addr, base_addr+16, ..."""
        addr = base_addr
        for b in bundles:
            self.set_imem(addr, b)
            addr += 16

    def set_imem(self, addr, bundle_val):
        a = addr & 0xFFFFFFF0
        if self._real_imem:
            self._imem_array_write(a, bundle_val)
        else:
            self.imem[a] = bundle_val

    # ---------------------------------------------- real-imem (u_imem) access --
    # _real_imem mode only: u_imem is the actual rtl/quadra_imem.sv instance
    # (IMEM_BYTES=65536 -- AW=16, same default as quadra_mem.sv), addressed
    # bundle-at-a-time by if_addr[15:4] (that module's own `mem[if_addr[AW-1:4]]`).
    # setimmediatevalue(), same reasoning as _mem_array_write_word_aligned's
    # own comment above: no clock edge to wait out, and must be visible
    # immediately to both the RTL and the next Python-side read.
    def _imem_array_write(self, addr, bundle_val):
        idx = (addr & 0xFFFF) >> 4
        v = bundle_val & ((1 << 128) - 1)
        self.dut.u_imem.mem[idx].setimmediatevalue(v)

    def _imem_array_clear(self):
        mem = self.dut.u_imem.mem
        for i in range(0x10000 // 16):
            mem[i].setimmediatevalue(NOP_BUNDLE)

    # ---------------------------------------------- real-mem (u_mem) access --
    # _real_mem mode only: u_mem is the actual rtl/quadra_mem.sv instance
    # (MEM_BYTES=65536, AW=16 -- see that file's own header), addressed by
    # its exact byte address with no alignment rounding, same convention as
    # the module's own `mem[a]`/`mem[a+1]`/... Masking to AW bits here
    # mirrors quadra_mem.sv's own `a = addr[AW-1:0]`, not a testbench
    # shortcut -- every kernel/test's actual data footprint is well under
    # 64KB, confirmed before switching the adapter over (LOG.md).
    # setimmediatevalue(), not .value= : these pokes come from the Python
    # side with no clock edge of their own to wait out, and need to be
    # visible to both the real RTL and the next Python-side peek right
    # away -- .value= defers the write to the simulator's next scheduled
    # write-phase, which (confirmed empirically, LOG.md 2026-12-19) can
    # leave a seed/clear write unobserved for an arbitrary number of
    # further cocotb callbacks, or require an extra await to flush that
    # risks letting a real clock edge slip in and desyncing every other
    # test's exact cycle-count contract.
    def _mem_array_write_word_aligned(self, addr, value):
        a = addr & 0xFFFC & 0xFFFF
        v = value & 0xFFFFFFFF
        for k in range(4):
            self.dut.u_mem.mem[(a + k) & 0xFFFF].setimmediatevalue((v >> (8 * k)) & 0xFF)

    def _mem_array_read_word(self, addr):
        a = addr & 0xFFFF
        return (
            int(self.dut.u_mem.mem[a].value)
            | (int(self.dut.u_mem.mem[(a + 1) & 0xFFFF].value) << 8)
            | (int(self.dut.u_mem.mem[(a + 2) & 0xFFFF].value) << 16)
            | (int(self.dut.u_mem.mem[(a + 3) & 0xFFFF].value) << 24)
        )

    def _mem_array_clear(self):
        mem = self.dut.u_mem.mem
        for i in range(0x10000):
            mem[i].setimmediatevalue(0)

    def set_dmem_word(self, addr, value):
        if self._real_mem:
            self._mem_array_write_word_aligned(addr, value)
        else:
            self._write_word_aligned(addr, value)

    def get_dmem_word(self, addr):
        if self._real_mem:
            return self._mem_array_read_word(addr & 0xFFFFFFFC)
        return self._read_word(addr & 0xFFFFFFFC)

    async def step(self, n=1):
        for _ in range(n):
            await RisingEdge(self.dut.clk)

    async def settle(self):
        """Wait for this timestep's NBA updates to finish applying before a
        caller reads a signal/array that was just written at this same
        clock edge -- same issue _imem_driver's own comment documents for
        if_addr (a bare RisingEdge can resume before a clocked process's
        NBA update has propagated), confirmed to also apply to _real_mem's
        get_dmem_word() reading u_mem.mem[] right after a tight
        step()-then-check polling loop (LOG.md, 2026-12-19)."""
        await ReadOnly()

    async def sample_if_addr(self):
        await ReadOnly()
        return int(self.dut.if_addr.value)

    def has_signal(self, name):
        return hasattr(self.dut, name)

    async def read_dbg_wb(self):
        """Return list of 4 (valid, rd, data) tuples for this cycle's WB ports,
        sampled in the ReadOnly phase. Debug-only signals -- see DUT_INTERFACE.md."""
        await ReadOnly()
        out = []
        for i in range(4):
            v = int(getattr(self.dut, f"dbg_wb_valid_{i}").value)
            rd = int(getattr(self.dut, f"dbg_wb_rd_{i}").value)
            data = int(getattr(self.dut, f"dbg_wb_data_{i}").value)
            out.append((v, rd, data))
        return out
