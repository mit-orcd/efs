#!/usr/bin/env python3
"""K423: the band of a member's `used` that the heartbeat announces (src/server/pack_band.h, the packer's own
quota fractions): a member going from 45 to 85% of its quota and back announces at every 5% step from 50 to 80
(seven bands, seven changes up and seven down), nothing below 50% or above 80%. The real header, compiled; no daemon."""
import os, subprocess, tempfile
from pathlib import Path
root = Path(__file__).resolve().parents[1]
prog = r'''
#include <stdio.h>
#include "pack_band.h"
int main(void) {
    const unsigned long long q = 1000;
    int last = efs_pack_used_band(0, q), changes = 0;
    printf("up:");
    for (unsigned long long u = 450; u <= 850; u++) {
        int b = efs_pack_used_band(u, q);
        if (b != last) { printf(" %llu.%llu%%=%d", u / 10, u % 10, b); changes++; last = b; }
    }
    printf("\ndown:");
    for (unsigned long long u = 850; u >= 450; u--) {
        int b = efs_pack_used_band(u, q);
        if (b != last) { printf(" %llu.%llu%%=%d", u / 10, u % 10, b); changes++; last = b; }
    }
    printf("\nchanges %d\nover: %d %d unlimited: %d\n", changes, efs_pack_used_band(2000, q), efs_pack_used_band(q, q), efs_pack_used_band(900, 0));
    return 0;
}
'''
with tempfile.TemporaryDirectory(dir=os.environ.get('TMPDIR')) as d:
    src = Path(d) / 'b.c'
    src.write_text(prog)
    subprocess.run(['cc', '-std=c99', '-Wall', '-Werror', '-I', str(root / 'src/server'), str(src), '-o', str(Path(d) / 'b')], check=True)
    out = subprocess.run([str(Path(d) / 'b')], check=True, capture_output=True, text=True).stdout
print(out, end='')
up = ['50.0%=1', '55.0%=2', '60.0%=3', '65.0%=4', '70.0%=5', '75.0%=6', '80.0%=7']
down = ['79.9%=6', '74.9%=5', '69.9%=4', '64.9%=3', '59.9%=2', '54.9%=1', '49.9%=0']
lines = out.splitlines()
assert lines[0] == 'up: ' + ' '.join(up), lines[0]
assert lines[1] == 'down: ' + ' '.join(down), lines[1]
assert lines[2] == 'changes 14' and lines[3] == 'over: 7 7 unlimited: 0', lines[2:]
print('K423 band: 45 to 85% announces at each 5% step up and down: PASS')
