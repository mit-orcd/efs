#!/usr/bin/env python3
"""K263 step 2 timing probe: patch a scratch copy of the tree (never committed). usage: probe.py TREE

Adds a request id to the GETCHUNKS request (a wire change: client and members must all be this build), copies it into
the forward, and logs one stderr line per read view (k263v), per pull (k263p) and per GETCHUNKS on the client (k263c)
and on every member that ran it (k263s). K263_TARGET=<node id> in efs-fuse's environment sends the first GETCHUNKS
attempt to that member (the routing experiment). K263_SKIP: see below. Durations in ns; clocks are never compared across hosts."""
import sys
from pathlib import Path

root = Path(sys.argv[1])


def edit(rel, anchor, text, mode='after', after=None):
    """mode: after, before, replace. after: look for the anchor only past this string."""
    path = root / rel
    src = path.read_text()
    at = src.index(after) if after else 0
    i = src.find(anchor, at)
    if i < 0:
        sys.exit('probe: anchor missing in %s: %r' % (rel, anchor))
    new = {'after': anchor + text, 'before': text + anchor, 'replace': text}[mode]
    path.write_text(src[:i] + new + src[i + len(anchor):])


edit('include/efs/protocol.h', 'uint64_t generation; /* zero discovers; otherwise require this FileID */\n',
     '    uint64_t k_id;\n', after='struct efs_msg_inode_getchunks {')

# client
edit('src/client/client_internal.h', 'int efs_client_rpc_getchunks(efs_export_id_t export_id, efs_ino_t ino,', '''#include <time.h>
#include <sys/syscall.h>
#include <unistd.h>
static inline unsigned long long k_ns(void) { struct timespec t; clock_gettime(CLOCK_MONOTONIC, &t); return t.tv_sec * 1000000000ull + t.tv_nsec; }
static inline long k_tid(void) { static __thread long t; if (!t) t = syscall(SYS_gettid); return t; }
''', 'before')

F = 'src/client/inode_rpc.c'
FN = 'int efs_client_rpc_getchunks_fileid('
edit(F, FN, 'static unsigned long long k_seq;\n', 'before')
edit(F, '    req.max = inout_count ? *inout_count : EFS_GETCHUNKS_MAX;\n',
     '    req.k_id = ((unsigned long long)getpid() << 32) | __atomic_add_fetch(&k_seq, 1, __ATOMIC_RELAXED);\n'
     '    unsigned long long kin = k_ns(), kc = 0, ks = 0, kw = 0; unsigned ka = 0, kn = 0;\n', after=FN)
edit(F, '    efs_node_id_t target = 0, skip = 0;\n',
     '    efs_node_id_t target = getenv("K263_TARGET") ? (efs_node_id_t)atoi(getenv("K263_TARGET")) : 0, skip = 0;\n',
     'replace', after=FN)
edit(F, '        int prof = rpc_prof_enabled();\n', '        unsigned long long k0 = k_ns();\n', after=FN)
edit(F, '        unsigned long long t1 = prof ? rpc_prof_now_us() : 0;\n', '        unsigned long long k1 = k_ns();\n', 'before', after=FN)
edit(F, '        unsigned long long t2 = prof ? rpc_prof_now_us() : 0;\n', '        unsigned long long k2 = k_ns();\n', after=FN)
edit(F, '        int rc = efs_conn_recv_msg(conn, &rtype, &payload, &plen);\n',
     '        kc += k1 - k0; ks += k2 - k1; kw += k_ns() - k2; ka++; kn = nid;\n', after=FN)
edit(F, '    efs_client_epoch_note(ino, r->authority_epoch); /* also for an empty reply */\n',
     '    fprintf(stderr, "k263c tid=%ld id=%llx ino=%llu start=%u max=%u n=%u node=%u att=%u conn=%llu send=%llu wait=%llu rpc=%llu\\n",\n'
     '            k_tid(), (unsigned long long)req.k_id, (unsigned long long)ino, start, req.max, n, kn, ka, kc, ks, kw, k_ns() - kin);\n',
     after=FN)

F = 'src/client/ops.c'
FN = 'static int pull_chunks_range('
edit(F, '    uint32_t start = start_ci;\n', '    unsigned long long kp0 = k_ns(), krpc = 0;\n', after=FN)
edit(F, '            int grc = efs_client_rpc_getchunks(', '            unsigned long long kr0 = k_ns();\n', 'before', after=FN)
edit(F, '            if (grc != EFS_OK)\n', '            krpc += k_ns() - kr0;\n', 'before', after=FN)
edit(F, '    map_fresh_mark(ino, start_ci, end_ci, pulled_us);\n',
     '    fprintf(stderr, "k263p tid=%ld ino=%llu start=%u end=%u rpc=%llu total=%llu\\n", k_tid(), (unsigned long long)ino,\n'
     '            start_ci, end_ci, krpc, k_ns() - kp0);\n', after=FN)

F = 'src/client/read.c'
edit(F, 'static int read_open_view(', 'static int read_open_view_k(', 'replace')
edit(F, 'int efs_client_read_refs(', '''static int read_open_view(efs_ino_t ino, uint64_t off, size_t size, struct efs_inode *row, int *leased)
{
    unsigned long long k0 = k_ns();
    int rc = read_open_view_k(ino, off, size, row, leased);
    fprintf(stderr, "k263v tid=%ld ino=%llu off=%llu size=%zu total=%llu rc=%d\\n", k_tid(), (unsigned long long)ino,
            (unsigned long long)off, size, k_ns() - k0, rc);
    return rc;
}

''', 'before')

# the paired GETATTR, and K263_SKIP=1: the paired view asks for no mappings (upper bound of option (c); only for a
# file nothing changes while it is read)
F = 'src/client/inode_rpc.c'
edit(F, 'struct efs_conn *efs_client_rpc_getattr_send(', 'static __thread unsigned long long k_ga;\n', 'before')
edit(F, '    memset(&req, 0, sizeof(req));\n', '    k_ga = k_ns();\n', after='struct efs_conn *efs_client_rpc_getattr_send(')
edit(F, '    efs_client_conn_release(nid, conn);\n', '    fprintf(stderr, "k263g tid=%ld node=%u since_send=%llu\\n", k_tid(), (unsigned)nid, k_ns() - k_ga);\n',
     after='int efs_client_rpc_getattr_recv(')
# the data path asks again for a window nothing marked fresh: with the skip it is held fresh too
edit('src/client/ops.c', '    if (ino && ino == efs_client_strict_ino)\n', '    if (getenv("K263_SKIP"))\n        return 1;\n', 'before')
edit('src/client/read.c', '            int map_rc = efs_client_pull_chunks_range(ino, ci0, ci1);\n',
     '            int map_rc = getenv("K263_SKIP") ? EFS_OK : efs_client_pull_chunks_range(ino, ci0, ci1);\n', 'replace')

# server
F = 'src/server/raft_host.c'
edit(F, 'static int host_read_index(struct efs_raft_host *h,uint8_t group,int *hint)\n{\n    return read_proof_read(&h->rp,group,hint);\n}\n', '''static __thread struct {
    int on, phase, np, att, to;
    unsigned long long id, t0, a1, c1, pr, c2, a2, fwd;
    struct { int phase, group, lead; unsigned long long ns; } p[12];
    unsigned node, ino_group;
} k;
static unsigned long long k_sns(void) { struct timespec t; clock_gettime(CLOCK_MONOTONIC, &t); return t.tv_sec * 1000000000ull + t.tv_nsec; }
#define KT(field, ph, stmt) do { k.phase = (ph); unsigned long long kt_ = k_sns(); stmt; k.field += k_sns() - kt_; } while (0)

static int host_read_index(struct efs_raft_host *h,uint8_t group,int *hint)
{
    if (!k.on)
        return read_proof_read(&h->rp,group,hint);
    struct host_view v;
    host_view_get(&h->gv, group, &v);
    unsigned long long t = k_sns();
    int rc = read_proof_read(&h->rp,group,hint);
    if (k.np < 12) {
        k.p[k.np].phase = k.phase; k.p[k.np].group = group; k.p[k.np].ns = k_sns() - t;
        k.p[k.np].lead = v.has && v.role == EFS_RAFT_LEADER; k.np++;
    }
    return rc;
}

void k263_srv_begin(unsigned long long id)
{
    memset(&k, 0, sizeof(k));
    k.on = 1; k.id = id; k.to = -1; k.t0 = k_sns();
}

void k263_srv_end(unsigned count, unsigned long long computed)
{
    char line[1024];
    int len = snprintf(line, sizeof(line), "k263s id=%llx node=%u ig=%u n=%u att=%d total=%llu send=%llu a1=%llu c1=%llu pr=%llu c2=%llu a2=%llu fwd=%llu to=%d proofs=",
                       k.id, k.node, k.ino_group, count, k.att, computed - k.t0, k_sns() - computed, k.a1, k.c1, k.pr, k.c2, k.a2, k.fwd, k.to);
    for (int i = 0; i < k.np; i++)
        len += snprintf(line + len, sizeof(line) - len, "%d:%d:%d:%llu,", k.p[i].phase, k.p[i].group, k.p[i].lead, k.p[i].ns);
    fprintf(stderr, "%s\\n", line);
    k.on = 0;
}
unsigned long long k263_now(void) { return k_sns(); }
''', 'replace')

FN = 'static void host_fwd_getchunks('
edit(F, FN, 'static void host_fwd_getchunks_k(', 'replace')
edit(F, '    req.generation = generation;\n', '    req.k_id = k.id;\n', after='static void host_fwd_getchunks_k(')
edit(F, '        rid = host_pick_peer(h, groups, ng, skip);\n        if (rid < 0)\n            return;\n',
     '        k.to = rid + 1;\n', after='static void host_fwd_getchunks_k(')
edit(F, '/* REPORT_CHUNKS is variable-length', '''static void host_fwd_getchunks(struct efs_raft_host *h, efs_export_id_t export_id, efs_ino_t ino,
                               uint32_t start, uint32_t max, uint64_t generation,
                               struct efs_msg_inode_getchunks_reply *out,
                               const uint8_t *groups, int ng)
{
    KT(fwd, 4, host_fwd_getchunks_k(h, export_id, ino, start, max, generation, out, groups, ng));
}

''', 'before')

FN = 'void server_raft_host_getchunks('
edit(F, '    ig = efs_raft_shard_group(efs_kv_inode_shard(ino));\n',
     '    k.node = h->s ? h->s->id : 0; k.ino_group = ig;\n', after=FN)
edit(F, '            usleep(1000u * attempt); /* a committed stage resolves within a round */\n',
     '        k.att = (int)attempt + 1;\n', after=FN)
edit(F, '        out->count = 0;\n        rc = efs_meta_get_inode_authority_tx(h->kv, ino, host_txn_coord, h, &row, &hist);\n',
     '        out->count = 0;\n        KT(a1, 0, rc = efs_meta_get_inode_authority_tx(h->kv, ino, host_txn_coord, h, &row, &hist));\n',
     'replace', after=FN)
edit(F, '''            rc = host_getchunks_collect(h, ino, start, group_end, max, cs, &row, &hist,
                                        out, stamp1, &n1, &seen, &pend, &t_ri, &hint, &fwd);
''', '''            KT(c1, 1, rc = host_getchunks_collect(h, ino, start, group_end, max, cs, &row, &hist,
                                        out, stamp1, &n1, &seen, &pend, &t_ri, &hint, &fwd));
''', 'replace', after=FN)
edit(F, '            rc = efs_txn_pending_recheck(&pend, host_txn_coord, h, &moved);\n',
     '            KT(pr, 0, rc = efs_txn_pending_recheck(&pend, host_txn_coord, h, &moved));\n', 'replace', after=FN)
edit(F, '                    rc = host_read_index(h, g, &hint);\n',
     '                    k.phase = 2, rc = host_read_index(h, g, &hint);\n', 'replace', after=FN)
edit(F, '''                rc = host_getchunks_collect(h, ino, start, group_end, max, cs, &row,
                                            &hist, NULL, stamp2, &n2, &seen, &pend,
                                            &t_ri, &hint, &fwd);
''', '''                KT(c2, 3, rc = host_getchunks_collect(h, ino, start, group_end, max, cs, &row,
                                            &hist, NULL, stamp2, &n2, &seen, &pend,
                                            &t_ri, &hint, &fwd));
''', 'replace', after=FN)
edit(F, '''            rc = efs_meta_get_inode_authority_tx(h->kv, ino, host_txn_coord, h,
                                                 &again, &hist_again);
''', '''            KT(a2, 0, rc = efs_meta_get_inode_authority_tx(h->kv, ino, host_txn_coord, h,
                                                 &again, &hist_again));
''', 'replace', after=FN)

F = 'src/server/handler.c'
CASE = 'case EFS_MSG_INODE_GETCHUNKS: {'
edit(F, '                server_raft_host_getchunks(', '''                void k263_srv_begin(unsigned long long);
                k263_srv_begin(req->k_id);
''', 'before', after=CASE)
edit(F, '''            efs_conn_send_msg(conn, EFS_MSG_INODE_GETCHUNKS_REPLY, &r,
                              efs_getchunks_reply_len(r.count));
''', '''            unsigned long long k263_now(void);
            void k263_srv_end(unsigned, unsigned long long);
            unsigned long long kdone = k263_now();
            efs_conn_send_msg(conn, EFS_MSG_INODE_GETCHUNKS_REPLY, &r,
                              efs_getchunks_reply_len(r.count));
            k263_srv_end(r.count, kdone);
''', 'replace', after=CASE)
print('probe applied')
