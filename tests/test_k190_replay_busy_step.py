#!/usr/bin/env python3
"""K190: a replay that ends BUSY names the step that answered it, on the failed path only.

Compiles the production replay_busy_step() over stubs: BUSY prints one replay-busy line with the step, any other
answer (OK, STALE, IO) prints nothing and returns unchanged. The four exits of dcache_replay_stale_ex_budgeted
(allocation, fetch, verdict, put) are each checked in the source to return through it.
"""
from pathlib import Path
import re, subprocess, tempfile

root = Path(__file__).resolve().parents[1]
src = (root / 'src/client/write.c').read_text()
m = re.search(r'^static int replay_busy_step\([^;]+?\)\n\{', src, re.M)
assert m
fn = src[m.start():src.index('\n}', m.end()) + 2]
a = src.index('static int dcache_replay_stale_ex_budgeted(efs_ino_t ino, uint32_t ci, int absent)\n{')
body = src[a:src.index('static int dcache_replay_stale_ex(efs_ino_t', a)]
for step in ('alloc', 'fetch', 'verdict', 'put'):
    assert 'replay_busy_step(ino, ci, "%s"' % step in body, step
assert body.count('replay_busy_step(') == 5, 'two allocation exits, fetch, verdict, put'
code = r'''
#include <stdio.h>
#include <stdint.h>
#include <string.h>
#include <assert.h>
typedef uint64_t efs_ino_t;
#define EFS_ERR_BUSY (-13)
''' + fn + r'''
int main(void)
{
    assert(replay_busy_step(7, 3, "fetch", EFS_ERR_BUSY) == EFS_ERR_BUSY);
    assert(replay_busy_step(7, 3, "put", 0) == 0);
    assert(replay_busy_step(7, 3, "put", -5) == -5);
    assert(replay_busy_step(7, 3, "put", -17) == -17);
    return 0;
}
'''
with tempfile.TemporaryDirectory() as d:
    c = Path(d) / 't.c'
    c.write_text(code)
    subprocess.run(['cc', '-o', d + '/t', str(c)], check=True)
    r = subprocess.run([d + '/t'], capture_output=True, text=True, check=True)
lines = [l for l in r.stderr.splitlines() if l]
assert lines == ['replay-busy ino=7 ci=3 step=fetch: the replay ended BUSY at this step'], lines
print('PASS: one BUSY names its step; OK, IO and STALE print nothing')
