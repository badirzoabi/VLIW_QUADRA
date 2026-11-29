"""
Shared cocotb testbench harness for QUADRA.

Drives the DUT interface defined in verif/DUT_INTERFACE.md:
  - acts as the instruction memory (combinational response to if_addr)
  - acts as the 4-port data memory (combinational response to dmem_addr_i /
    dmem_re_i; captures writes on dmem_we_i)
  - owns clock + reset
  - provides small utilities directed tests reuse (bundle install, PC trace
    capture, debug-port snapshot).

No RTL was read while writing this -- every signal name/timing choice here
traces back to SPEC.md and is documented in DUT_INTERFACE.md.
"""

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import RisingEdge, Edge, ReadOnly, Timer

from isa import NOP_WORD, bundle

CLK_PERIOD_NS = 10
NOP_BUNDLE = bundle()  # all-NOP bundle, used as default imem/fetch-past-end content


class Harness:
    def __init__(self, dut):
        self.dut = dut
        self.imem = {}   # byte addr (16B aligned) -> 128-bit bundle int
        self.dmem = {}   # word addr (4B aligned)  -> 32-bit value
        self.write_log = []  # list of dict(cycle, port, addr, data) captured at each posedge
        self._cycle = 0
        self._stop = False

    # ---------------------------------------------------------- lifecycle --
    def start_clock(self):
        cocotb.start_soon(Clock(self.dut.clk, CLK_PERIOD_NS, units="ns").start())

    async def reset(self, cycles=4):
        self.dut.rst_n.value = 0
        for _ in range(cycles):
            await RisingEdge(self.dut.clk)
        self.dut.rst_n.value = 1
        # Deliberately do NOT consume another RisingEdge here: doing so
        # would let the DUT run one live (post-reset) cycle before the
        # caller gets control back, silently advancing PC to 16 before
        # any test ever samples it. Control returns with if_addr still
        # reading its just-latched reset value (0); the caller's own
        # first `await RisingEdge(...)` is cycle 0 of normal operation.

    def start_memory_drivers(self):
        cocotb.start_soon(self._imem_driver())
        for i in range(4):
            cocotb.start_soon(self._dmem_port_driver(i))
        cocotb.start_soon(self._write_capture())

    # -------------------------------------------------------- imem driver --
    async def _imem_driver(self):
        dut = self.dut
        # Drive once immediately, then re-drive on every value change.
        while True:
            addr = int(dut.if_addr.value) & 0xFFFFFFF0
            dut.if_data.value = self.imem.get(addr, NOP_BUNDLE)
            await Edge(dut.if_addr)

    # -------------------------------------------------------- dmem driver --
    async def _dmem_port_driver(self, i):
        dut = self.dut
        addr_sig = getattr(dut, f"dmem_addr_{i}")
        rdata_sig = getattr(dut, f"dmem_rdata_{i}")
        while True:
            a = int(addr_sig.value) & 0xFFFFFFFC
            rdata_sig.value = self.dmem.get(a, 0)
            await Edge(addr_sig)

    # ------------------------------------------------------- write capture --
    async def _write_capture(self):
        dut = self.dut
        while True:
            await RisingEdge(dut.clk)
            await ReadOnly()
            for i in range(4):
                we = getattr(dut, f"dmem_we_{i}").value
                if we == 1:
                    a = int(getattr(dut, f"dmem_addr_{i}").value) & 0xFFFFFFFC
                    d = int(getattr(dut, f"dmem_wdata_{i}").value)
                    self.dmem[a] = d
                    self.write_log.append(
                        {"cycle": self._cycle, "port": i, "addr": a, "data": d}
                    )
            self._cycle += 1

    # ------------------------------------------------------------- helpers --
    def load_program(self, bundles, base_addr=0x0):
        """bundles: list of 128-bit ints. Installed at base_addr, base_addr+16, ..."""
        addr = base_addr
        for b in bundles:
            self.imem[addr] = b
            addr += 16

    def set_imem(self, addr, bundle_val):
        self.imem[addr & 0xFFFFFFF0] = bundle_val

    def set_dmem_word(self, addr, value):
        self.dmem[addr & 0xFFFFFFFC] = value & 0xFFFFFFFF

    def get_dmem_word(self, addr):
        return self.dmem.get(addr & 0xFFFFFFFC, 0)

    async def step(self, n=1):
        for _ in range(n):
            await RisingEdge(self.dut.clk)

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
