#!/usr/bin/env python3
"""K175 measurement lines for a throw-away tree copy (never a product change). usage: obs_patch.py TREE
Every line gets the product's own millisecond log stamp (src/common/log_ts.c, written synchronously).
Client (EFS_K175_LAT=1): `k175-fuse op=LOOKUP|CREATE us= rc=` for each whole FUSE callback; `k175-lat type= attempts=
busy= status= us=` for each metadata RPC call that returned a reply (a call that ran out already prints retry-stop).
Server, when 100 ms or more: `k175-scanwait us= rc=` (a tree from before the fix: a reduction scan callback, inside the
KV read section, asking for a decision) or `k175-askwait us= rc=` (a fixed tree: the same ask, after the scan),
`k175-wrwait us=` (a KV writer waiting for view_rw), `k175-rdwait us=` (a new KV reader waiting behind it).
Each of these is followed by `k175-bt kind= frames` of the waiting thread (resolve with addr2line). Also, every time,
`k175-statbusy` when getattr gives up after EFS_META_STAT_TRIES unstable collects."""
import sys
from pathlib import Path

tree = Path(sys.argv[1])


def patch(rel, old, new):
    p = tree / rel
    s = p.read_text()
    assert s.count(old) == 1, (rel, old)
    p.write_text(s.replace(old, new))


patch('src/client/inode_rpc.c', """    unsigned long long us;

    if (status != EFS_INODE_RPC_OK || t0 == 0)
        return;
""", """    unsigned long long us;

    if (t0 && getenv("EFS_K175_LAT"))
        fprintf(stderr, "k175-lat type=%u attempts=%d busy=%d status=%d us=%llu\\n",
                type, attempt + 1, saw_busy, status, rpc_prof_now_us() - t0);
    if (status != EFS_INODE_RPC_OK || t0 == 0)
        return;
""")
def timed_ask(rel, call, kind):
    patch(rel, call, """{
            struct timespec k0, k1;
            clock_gettime(CLOCK_MONOTONIC, &k0);
    """ + call + """        clock_gettime(CLOCK_MONOTONIC, &k1);
            long long us = (k1.tv_sec - k0.tv_sec) * 1000000ll + (k1.tv_nsec - k0.tv_nsec) / 1000;
            if (us >= 100000) {
                fprintf(stderr, "k175-""" + kind + """wait us=%lld rc=%d\\n", us, rc);
                K175_BT(\"""" + kind + """\");
            }
        }
""")


if 'rc = decide_visible(a->coord' in (tree / 'src/meta/txn.c').read_text():
    timed_ask('src/meta/txn.c', "    rc = decide_visible(a->coord, a->ctx, &t, &p, &dec);\n", 'scan')
else:
    timed_ask('src/meta/txn.c', "        rc = decide_visible(coord, ctx, &t, &p, &dec);\n", 'ask')
patch('src/meta/meta_apply/attr.c', """    return EFS_ERR_BUSY;
}

/* Push a per-lane update""", """    fputs("k175-statbusy\\n", stderr);
    return EFS_ERR_BUSY;
}

/* Push a per-lane update""")
patch('src/kv/kv_lsm_internal.h', """        pthread_rwlock_wrlock(&l->view_rw);
        pthread_mutex_lock(&l->peek_mu);
        o->yielded = 0;
""", """        if (pthread_rwlock_trywrlock(&l->view_rw)) {
            struct timespec k0, k1;
            clock_gettime(CLOCK_MONOTONIC, &k0);
            pthread_rwlock_wrlock(&l->view_rw);
            clock_gettime(CLOCK_MONOTONIC, &k1);
            long long us = (k1.tv_sec - k0.tv_sec) * 1000000ll + (k1.tv_nsec - k0.tv_nsec) / 1000;
            if (us >= 100000) {
                fprintf(stderr, "k175-wrwait us=%lld\\n", us);
                K175_BT("wr");
            }
        }
        pthread_mutex_lock(&l->peek_mu);
        o->yielded = 0;
""")
patch('src/kv/kv_lsm_internal.h', """    pthread_rwlock_rdlock(&l->view_rw);
    r->depth = 1;
""", """    if (pthread_rwlock_tryrdlock(&l->view_rw)) {
        struct timespec k0, k1;
        clock_gettime(CLOCK_MONOTONIC, &k0);
        pthread_rwlock_rdlock(&l->view_rw);
        clock_gettime(CLOCK_MONOTONIC, &k1);
        long long us = (k1.tv_sec - k0.tv_sec) * 1000000ll + (k1.tv_nsec - k0.tv_nsec) / 1000;
        if (us >= 100000) {
            fprintf(stderr, "k175-rdwait us=%lld\\n", us);
            K175_BT("rd");
        }
    }
    r->depth = 1;
""")
BT = """#include <execinfo.h>
#include <stdio.h>
#include <stdlib.h>
#include <time.h>
#define K175_BT(kind) do { void *f_[24]; int n_ = backtrace(f_, 24); char **s_ = backtrace_symbols(f_, n_); \\
    if (s_) { flockfile(stderr); fprintf(stderr, "k175-bt kind=%s", kind); \\
        for (int i_ = 0; i_ < n_; i_++) fprintf(stderr, " %s", s_[i_]); \\
        fputc('\\n', stderr); funlockfile(stderr); free(s_); } } while (0)
"""
for rel in ('src/meta/txn.c', 'src/kv/kv_lsm_internal.h'):
    p = tree / rel
    s = p.read_text()
    at = s.index('#include')
    p.write_text(s[:at] + BT + s[at:])
for rel, op, call, rc in (('src/client/efs_fuse/ll_run.c', 'LOOKUP', "    rc = efs_fuse_lookup_at(parent, name, &e);\n", 'rc'),
                          ('src/client/efs_fuse/main.c', 'CREATE', "    ll_create_run(req, parent, name, mode, fi);\n", '0')):
    patch(rel, call, """    {
        struct timespec k0, k1;
        clock_gettime(CLOCK_MONOTONIC, &k0);
""" + call + """        clock_gettime(CLOCK_MONOTONIC, &k1);
        if (getenv("EFS_K175_LAT"))
            fprintf(stderr, "k175-fuse op=""" + op + """ us=%lld rc=%d\\n",
                    (k1.tv_sec - k0.tv_sec) * 1000000ll + (k1.tv_nsec - k0.tv_nsec) / 1000, """ + rc + """);
    }
""")
    p = tree / rel
    s = p.read_text()
    at = s.index('#include')
    p.write_text(s[:at] + "#include <stdio.h>\n#include <stdlib.h>\n#include <time.h>\n" + s[at:])
print('patched', tree)
