#!/usr/bin/env python3
"""D253: the fixed-rate schedule and nearest-rank percentiles of efs-bench --meta (src/client/bench_lat.h)."""
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
C = r'''
#include <assert.h>
#include <stdio.h>
#include "bench_lat.h"
int main(void)
{
    assert(bench_slot_ns(5, 0, 1000.0) == 5 && bench_slot_ns(5, 3, 1000.0) == 5 + 3000000);
    uint64_t v[1000];
    for (int i = 0; i < 1000; i++) v[i] = 1000 - i;
    bench_lat_sort(v, 1000);
    assert(bench_pct(v, 1000, 500) == 500 && bench_pct(v, 1000, 999) == 999 && bench_pct(v, 1000, 1000) == 1000);
    assert(bench_pct(v, 1, 500) == 1 && bench_pct(v, 0, 500) == 0);
    puts("D253 bench latency PASS");
    return 0;
}
'''
with tempfile.TemporaryDirectory() as tmp:
    exe = Path(tmp) / 't'
    subprocess.run(['cc', '-std=c99', '-D_GNU_SOURCE', '-Wall', '-Werror', '-I' + str(ROOT / 'src/client'), '-xc', '-',
                    '-o', str(exe)], input=C, text=True, check=True)
    subprocess.run([exe], check=True)
