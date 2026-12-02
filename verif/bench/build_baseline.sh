#!/bin/bash
set -e
cd ~/qproj_build/baseline/riscv-simple-sv/testbench/pipeline
rm -rf bench_build
verilator -Wno-fatal +define+M_MODULE -I.. -I../../core/common -I../../core/pipeline \
    --cc --exe --build -Mdir bench_build \
    ../../core/pipeline/toplevel.sv \
    bench_main.cpp \
    --top-module toplevel -o bench_testbench
cp bench_build/bench_testbench .
echo BUILD_OK
