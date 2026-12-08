#!/usr/bin/env python3
"""K258 timing probe: patch src/client/write.c of a scratch copy (never committed). usage: probe.py TREE [hold]

efs-fuse then logs one line per dirty-list scan: fn (capture: fsync/close and every efs_dcache_flush_ino(); cis: the
pressure and non-owning passes), ino, loop_ns (all 64 shards, lock waits included), visited, got. With `hold` each
shard's lock hold is timed too (max_hold_ns, sum_hold_ns): 128 more clock reads per scan, so a separate run."""
import sys
from pathlib import Path

path = Path(sys.argv[1]) / 'src/client/write.c'
hold = sys.argv[2:] == ['hold']
src = path.read_text()


def once(text, old, new):
    if text.count(old) != 1:
        sys.exit('probe: anchor not found once: %r' % old)
    return text.replace(old, new)


def patch(sig, fn, edits, ret):
    global src
    a = src.index(sig)
    b = src.index('\n}\n', a)
    body = src[a:b]
    body = body.replace('{\n', '{\n    uint64_t k_v = 0, k_g = 0, k_max = 0, k_sum = 0, k_t0 = k_ns();\n', 1)
    body = once(body, 'e = e->dirty_next)', 'e = e->dirty_next, k_v++)')
    for old, new in edits:
        body = once(body, old, new)
    if hold:
        body = once(body, 'pthread_mutex_lock(&g_dcache.shard[sh]);\n',
                    'pthread_mutex_lock(&g_dcache.shard[sh]);\n        uint64_t k_h = k_ns();\n')
        last = body.rindex('pthread_mutex_unlock(&g_dcache.shard[sh]);')
        body = body[:last] + 'k_h = k_ns() - k_h; k_sum += k_h; if (k_h > k_max) k_max = k_h;\n        ' + body[last:]
    log = ('fprintf(stderr, "k258 fn=%s ino=%%llu loop_ns=%%llu visited=%%llu got=%%llu max_hold_ns=%%llu '
           'sum_hold_ns=%%llu\\n", (unsigned long long)ino, (unsigned long long)(k_ns() - k_t0), (unsigned long long)k_v,\n'
           '            (unsigned long long)k_g, (unsigned long long)k_max, (unsigned long long)k_sum);\n    ') % fn
    body = once(body, ret, log + ret)
    src = src[:a] + body + src[b:]


src = once(src, 'static int dcache_dirty_cis_of(efs_ino_t ino, uint32_t **out)\n{',
           '#include <time.h>\nstatic uint64_t k_ns(void) { struct timespec t; clock_gettime(CLOCK_MONOTONIC, &t); '
           'return t.tv_sec * 1000000000ull + t.tv_nsec; }\n'
           'static int dcache_dirty_cis_of(efs_ino_t ino, uint32_t **out)\n{')
patch('static int dcache_dirty_cis_of(efs_ino_t ino, uint32_t **out)\n{', 'cis',
      [('cis[n++] = e->ci;', 'cis[n++] = e->ci, k_g++;')], '*out = cis;')
patch('static int dcache_flush_capture(efs_ino_t ino, struct put_win_flush *r)\n{', 'capture',
      [('put_win_flush_add(r, e->ci);', 'put_win_flush_add(r, (k_g++, e->ci));')], 'put_win_flush_add_windows(r);\n    return')
path.write_text(src)
print('probe applied' + (' (hold)' if hold else ''))
