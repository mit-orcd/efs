#!/usr/bin/env python3
"""Measurement arms for what limits a mount's uploads after K333. SCRATCH exports only, never the repo.

usage: limits_arms.py TREE ARM     (apply after status_probe.py; rebuild efs-fuse only, keep the stock efsd)
  pool128   128 upload threads in the put pool instead of 64
  admit4    up to 4 ticket admission batches in flight per Raft group instead of 1. The sender's progress watch
            is dropped, so a queued thread is renewed only by answered batches: not a design, a ceiling.
"""
import sys
from pathlib import Path

tree, arm = Path(sys.argv[1]), sys.argv[2]


def sub(path, old, new):
    p = tree / path
    s = p.read_text()
    assert s.count(old) == 1, f'{path}: {s.count(old)} of {old!r}'
    p.write_text(s.replace(old, new))


if arm == 'pool128':
    # the pool only: EFS_WRITE_PIPELINE itself also sizes a 64-bit slot map and cannot grow
    W = 'src/client/write.c'
    sub(W, '} g_put_sh[EFS_WRITE_PIPELINE];\n', '} g_put_sh[128];\n')
    sub(W, '    pthread_t tids[EFS_WRITE_PIPELINE];\n    int nworkers;\n', '    pthread_t tids[128];\n    int nworkers;\n')
    sub(W, '        uint32_t n = EFS_WRITE_PIPELINE;\n        for (i = 0; i < n; i++) {\n            pthread_mutex_init(&g_put_sh', '        uint32_t n = 128;\n        for (i = 0; i < n; i++) {\n            pthread_mutex_init(&g_put_sh')
elif arm == 'admit4':
    O = 'src/client/put_ticket_owner.c'
    # a thread whose ticket another sender has taken waits for it (with one sender that could not happen)
    sub(O, '        if (g_admit.sending[g]) {\n', '        if (me.taken || g_admit.sending[g] >= 4) {\n')
    sub(O, '        g_admit.sending[g] = 1;\n', '        g_admit.sending[g]++;\n')
    sub(O, '        efs_watch_set(&g_admit.sender[g], efs_wait_record(), &g_admit.answered);\n', '')
    sub(O, '        g_admit.sending[g] = 0;\n', '        g_admit.sending[g]--;\n')
    sub(O, '        efs_watch_drop(&g_admit.sender[g]); /* before the sender can leave */\n', '')
else:
    sys.exit(f'unknown arm {arm}')
print(arm, 'applied to', tree)
