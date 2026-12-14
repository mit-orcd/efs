#!/usr/bin/env python3
# K388 trace, scratch tree only: (1) a mount prints the time from its reply to one WRITE request to the arrival of the
# next request of the same file at the following offset; (2) a member prints what K211's turn found (EFS_RAFT_DBG=1).
def patch(path, anchor, new, before=False):
    t = open(path).read()
    assert t.count(anchor) == 1, anchor
    open(path, 'w').write(t.replace(anchor, new + anchor if before else anchor + new))


p = 'src/client/efs_fuse/ll_run.c'
patch(p, 'void ll_write_buf_run(', '''static struct { fuse_ino_t ino; off_t end; struct timespec at; } k388_gap[64];
''', before=True)
patch(p, '    n = efs_fuse_write_buf(ino, bufv, off, fi);\n', '''    {
        __typeof__(k388_gap[0]) *g = &k388_gap[ino % 64];
        struct timespec now;
        clock_gettime(CLOCK_MONOTONIC, &now);
        if (g->ino == ino && g->end == off)
            fprintf(stderr, "K388 gap ino=%llu off=%lld len=%zu us=%lld\\n", (unsigned long long)ino, (long long)off,
                    fuse_buf_size(bufv), (long long)(now.tv_sec - g->at.tv_sec) * 1000000 +
                    (now.tv_nsec - g->at.tv_nsec) / 1000);
    }
''', before=True)
t = open(p).read()
i = t.index('        fuse_reply_write(req, (size_t)n);\n', t.index('void ll_write_buf_run('))
open(p, 'w').write(t[:i] + '''        k388_gap[ino % 64].ino = ino;
        k388_gap[ino % 64].end = off + n;
        clock_gettime(CLOCK_MONOTONIC, &k388_gap[ino % 64].at);
''' + t[i:])

patch('src/server/raft_host.c',
      '    if (efs_meta_apply_append_state(h->kv, ino, &wm, &frontier, &nopen) != EFS_OK || !wm)\n        return;\n    if (nopen && host_session_holds_open',
      '    if (efs_meta_apply_append_state(h->kv, ino, &wm, &frontier, &nopen) == EFS_OK)\n'
      '        APPLY_LOG("raft-host: k388 turnbegin ino=%llu wm=%llu open=%u\\n", (unsigned long long)ino, (unsigned long long)wm, nopen);\n',
      before=True)
