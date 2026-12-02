#!/bin/bash
# Reproduces the exact compile that produced c_kernels.py's pinned
# _MEDIAN_GCC_ASM string. Not run by the test suite itself -- the
# translated output is checked in so CI doesn't need the RISC-V
# toolchain installed; run this manually to refresh it from source if
# median.c (riscv-tests' benchmarks/median, BSD-3-Clause) ever changes.
set -e
WORK=$(mktemp -d)
cat > "$WORK/median.c" << 'EOF'
void median( int n, int input[], int results[] )
{
  int A, B, C, i;
  results[0]   = 0;
  results[n-1] = 0;
  for ( i = 1; i < (n-1); i++ ) {
    A = input[i-1];
    B = input[i];
    C = input[i+1];
    if ( A < B ) {
      if ( B < C )
        results[i] = B;
      else if ( C < A )
        results[i] = A;
      else
        results[i] = C;
    }
    else {
      if ( A < C )
        results[i] = A;
      else if ( C < B )
        results[i] = B;
      else
        results[i] = C;
    }
  }
}
EOF
riscv64-unknown-elf-gcc -S -O1 -march=rv32im -mabi=ilp32 "$WORK/median.c" -o "$WORK/median.s"
cat "$WORK/median.s"
rm -rf "$WORK"
