#!/usr/bin/env python3
"""K282, scratch builds only (never commit the result): usage: instr.py src/server/raft_host.c
Logs each truncate-sweep round (active lanes, GC passes, wall time) and, on a tree whose TRUNC_SWEEP carries a lane
mask, each sweep entry's apply that took over 1 ms."""
import sys
p = sys.argv[1]
s = open(p).read()
a = '        target = hist.entries[at].epoch;\n        swept++;\n'
assert s.count(a) == 1
s = s.replace(a, a + '''        static struct { efs_ino_t ino; uint64_t target, t0; unsigned passes; } k282;
        if (k282.ino != c.ino[i] || k282.target != target) {
            k282.ino = c.ino[i]; k282.target = target; k282.t0 = now_us_(); k282.passes = 0;
        }
        k282.passes++;
''')
a = 'wr64be(cmd + 17, target);\n            if(host_gc_propose(h, ig, cmd, 25)==EFS_OK)result.progress++;\n'
assert s.count(a) == 1
s = s.replace(a, '''wr64be(cmd + 17, target);
            if(host_gc_propose(h, ig, cmd, 25)==EFS_OK) {
                result.progress++;
                fprintf(stderr, "k282-round lanes=%d passes=%u ms=%llu hist=%u\\n", __builtin_popcountll(row.active_lanes),
                        k282.passes, (unsigned long long)((now_us_() - k282.t0) / 1000), hist.count);
            }
''')
if 'int rc, any = 0, refused = EFS_OK;' in s:
    loop = '''    for (uint8_t lane = 0; lane < EFS_META_LANES; lane++) {
        if (!(lanes & (1ull << lane)))
            continue;
        rc = efs_meta_apply_trunc_sweep('''
    end = '    return any ? EFS_OK : refused;\n'
    assert s.count(loop) == 1 and s.count(end) == 1
    s = s.replace(loop, '    uint64_t k282t = now_us_();\n' + loop)
    s = s.replace(end, '''    k282t = now_us_() - k282t;
    if (k282t > 1000)
        fprintf(stderr, "k282-apply lanes=%d us=%llu\\n", __builtin_popcountll(lanes), (unsigned long long)k282t);
''' + end)
open(p, 'w').write(s)
