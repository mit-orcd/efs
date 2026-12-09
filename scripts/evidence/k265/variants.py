#!/usr/bin/env python3
"""K265 what-if builds on an already probed SCRATCH tree (never commit the result): variants.py TREE oneq|front

oneq   one FIFO for all 64 pool workers instead of one queue per worker
front  oneq, and a demand job goes ahead of queued read-ahead"""
import sys
from pathlib import Path

p = Path(sys.argv[1]) / 'src/client/read.c'
s = p.read_text()


def sub(old, new, count=1):
    global s
    assert s.count(old) == count, (old, s.count(old))
    s = s.replace(old, new)


sub('#define GET_POOL_QDEPTH 32\n', '#define GET_POOL_QDEPTH 2048 /* K265 what-if: 64 x 32 */\n')
sub('    int si = (int)(intptr_t)arg;\n    for (;;) {\n        struct chunk_get_job *job;\n        int was_full;\n',
    '    int self = (int)(intptr_t)arg, si = 0;\n    for (;;) {\n        struct chunk_get_job *job;\n        int was_full;\n')
sub('__atomic_store_n(&k265_worker[si]', '__atomic_store_n(&k265_worker[self]', 2)
sub('__atomic_load_n(&k265_worker[si], __ATOMIC_RELAXED)', '0', 2)  # jobs ahead: the shared queue length
sub('        unsigned si = (base + i) % (unsigned)g_get_pool.nworkers;\n', '        unsigned si = 0;\n        (void)base;\n')
sub('    si = (int)((unsigned)__sync_fetch_and_add(&g_get_pool.rr, 1) %\n               (unsigned)g_get_pool.nworkers);\n', '    si = 0;\n')
if sys.argv[2] == 'front':
    sub('        g_get_sh[si].q[g_get_sh[si].tail] = &jobs[i];\n        g_get_sh[si].tail = (g_get_sh[si].tail + 1) % GET_POOL_QDEPTH;\n',
        '        g_get_sh[si].head = (g_get_sh[si].head + GET_POOL_QDEPTH - 1) % GET_POOL_QDEPTH;\n        g_get_sh[si].q[g_get_sh[si].head] = &jobs[i];\n')
p.write_text(s)
