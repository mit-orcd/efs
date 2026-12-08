#!/usr/bin/env python3
"""K257 probe: usage: probe.py TREE. Patches TREE/src/client/write.c (a scratch copy, never committed) so each
fsync()/close() flush prints how many snapshots it uploaded itself, how long efs_dcache_flush_ino() took and how long
its own pass spent taking snapshots."""
import sys
from pathlib import Path

p = Path(sys.argv[1]) / 'src/client/write.c'
s = p.read_text()


def sub(old, new):
    global s
    assert s.count(old) == 1, old
    s = s.replace(old, new)


sub('static void flush_pipe_init(struct flush_pipe *p)\n{',
    'static __thread unsigned k257_n;\nstatic __thread uint64_t k257_steal_ns;\n'
    'static uint64_t k257_ns(void){struct timespec t;clock_gettime(CLOCK_MONOTONIC,&t);'
    'return (uint64_t)t.tv_sec*1000000000u+(uint64_t)t.tv_nsec;}\n'
    'static void flush_pipe_init(struct flush_pipe *p)\n{')
# the owned pass's own take (close(), fsync()): the one steal followed by the put_win_flush_again branch
sub('        st = dcache_steal_dirty(ino, ci, &copy, &len, &bg, &seq, &end, &doff, &dlen, &obs, &have_obs);\n        if (st < 0 && !dcache_retire_gone',
    '        uint64_t k257_a = k257_ns();\n'
    '        st = dcache_steal_dirty(ino, ci, &copy, &len, &bg, &seq, &end, &doff, &dlen, &obs, &have_obs);\n'
    '        k257_steal_ns += k257_ns() - k257_a;\n        if (st < 0 && !dcache_retire_gone')
sub('    j->flush_put = 1;\n    j->flush_buf = copy;', '    k257_n++;\n    j->flush_put = 1;\n    j->flush_buf = copy;')
sub('    put_win_flush_begin(&r, ino);\n',
    '    put_win_flush_begin(&r, ino);\n    uint64_t k257_t = efs_wait_now_ms();\n    k257_n = 0;\n    k257_steal_ns = 0;\n')
sub('    efs_wait_end(&loop, NULL);\n    put_win_flush_end(&r);\n',
    '    efs_wait_end(&loop, NULL);\n    put_win_flush_end(&r);\n'
    '    if (k257_n)\n        fprintf(stderr, "k257 flush chunks=%u ms=%llu steal_us=%llu\\n", k257_n, '
    '(unsigned long long)(efs_wait_now_ms() - k257_t), (unsigned long long)(k257_steal_ns / 1000));\n')
p.write_text(s)
