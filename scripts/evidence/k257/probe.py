#!/usr/bin/env python3
"""K257 probe: usage: probe.py TREE. Patches TREE/src/client/write.c (a scratch copy, never committed) so each
fsync()/close() flush prints how many snapshots it uploaded itself and how long efs_dcache_flush_ino() took."""
import sys
from pathlib import Path

p = Path(sys.argv[1]) / 'src/client/write.c'
s = p.read_text()


def sub(old, new):
    global s
    assert s.count(old) == 1, old
    s = s.replace(old, new)


sub('static void flush_pipe_init(struct flush_pipe *p)\n{',
    'static __thread unsigned k257_n;\nstatic void flush_pipe_init(struct flush_pipe *p)\n{')
sub('    j->flush_put = 1;\n    j->flush_buf = copy;', '    k257_n++;\n    j->flush_put = 1;\n    j->flush_buf = copy;')
sub('    put_win_flush_begin(&r, ino);\n',
    '    put_win_flush_begin(&r, ino);\n    uint64_t k257_t = efs_wait_now_ms();\n    k257_n = 0;\n')
sub('    efs_wait_end(&loop, NULL);\n    put_win_flush_end(&r);\n',
    '    efs_wait_end(&loop, NULL);\n    put_win_flush_end(&r);\n'
    '    if (k257_n)\n        fprintf(stderr, "k257 flush chunks=%u ms=%llu\\n", k257_n, '
    '(unsigned long long)(efs_wait_now_ms() - k257_t));\n')
p.write_text(s)
