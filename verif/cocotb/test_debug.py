import cocotb
from cocotb.triggers import RisingEdge, ReadOnly

import isa
from harness import Harness


@cocotb.test()
async def test_debug_store(dut):
    h = Harness(dut)
    h.start_clock()
    h.start_memory_drivers()
    await h.reset()

    prog = [
        isa.bundle(isa.addi(9, 0, 0x55)),
        isa.bundle(),
        isa.bundle(),
        isa.bundle(isa.sw(0, 9, 0x2000)),
        isa.bundle(),
        isa.bundle(),
        isa.bundle(),
        isa.bundle(),
    ]
    h.load_program(prog, base_addr=0x0)

    for cyc in range(12):
        await RisingEdge(dut.clk)
        await ReadOnly()
        we0 = int(dut.dmem_we_0.value)
        addr0 = int(dut.dmem_addr_0.value)
        wdata0 = int(dut.dmem_wdata_0.value)
        wbv0 = int(dut.dbg_wb_valid_0.value)
        wbrd0 = int(dut.dbg_wb_rd_0.value)
        wbd0 = int(dut.dbg_wb_data_0.value)
        print(f"cyc={cyc} if_addr={int(dut.if_addr.value):#x} we0={we0} addr0={addr0:#x} wdata0={wdata0:#x} wbv0={wbv0} wbrd0={wbrd0} wbd0={wbd0:#x}")

    print("write_log:", h.write_log)
