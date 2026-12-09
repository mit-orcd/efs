#!/usr/bin/env python3
"""K269: patch a SCRATCH copy of the tree so efsd writes one CSV row per locally answered GETATTR. usage: probe.py TREE

Rows go to $K269_OUT.<pid> (nothing without K269_OUT). K269_COARSE=1 keeps only the handler, proof and apply clocks, to
measure what the fine clocks add. When $K269_OUT.compact exists, each member flushes and compacts its KV once, before
the next GETATTR it answers (probe only: the product has no such command). Every anchor must match exactly once."""
import sys
from pathlib import Path

HEADER = r'''#ifndef EFS_K269_H
#define EFS_K269_H
#include <stdint.h>
#include <stdlib.h>
#include <time.h>
#include <pthread.h>
#define K269_FIELDS(X) X(gets) X(get_miss) X(get_ns) X(scans) X(scan_ns) X(probes) X(preads) X(pread_ns) \
    X(rdlocks) X(rdwait_ns) X(hold_ns) X(cmu) X(cmuwait_ns) X(coords) X(coord_ns) X(proof_ns) \
    X(reduce_ns) X(collect2_ns) X(lanes) X(tries)
struct k269 {
#define K269_DECL(f) uint64_t f;
    K269_FIELDS(K269_DECL)
    uint64_t hold_from;
};
__attribute__((weak)) __thread struct k269 k269_t;
__attribute__((weak)) int k269_coarse = -1;
static inline uint64_t k269_ns(void)
{
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return (uint64_t)t.tv_sec * 1000000000ull + (uint64_t)t.tv_nsec;
}
static inline uint64_t k269_fns(void) /* fine clock: 0 in a coarse run */
{
    if (k269_coarse < 0)
        k269_coarse = getenv("K269_COARSE") != NULL;
    return k269_coarse ? 0 : k269_ns();
}
static inline void k269_mutex(pthread_mutex_t *mu)
{
    uint64_t a = k269_fns();
    pthread_mutex_lock(mu);
    k269_t.cmuwait_ns += k269_fns() - a;
    k269_t.cmu++;
}
#endif
'''

REC = r'''/* K269 probe */
static FILE *k269_out;
static void k269_open(void)
{
    const char *p = getenv("K269_OUT");
    char path[512];
    if (!p)
        return;
    snprintf(path, sizeof(path), "%s.%d", p, (int)getpid());
    k269_out = fopen(path, "w");
    if (!k269_out)
        return;
#define K269_HEAD(f) fprintf(k269_out, ",pre_" #f ",ap_" #f);
    fprintf(k269_out, "ino,node,lead,uncached,rc,total_ns,cpu_ns,apply_ns,apply_cpu_ns,keys,emitted,tombs,iters");
    K269_FIELDS(K269_HEAD)
    fprintf(k269_out, "\n");
}
static uint64_t k269_cpu(void)
{
    struct timespec t;
    clock_gettime(CLOCK_THREAD_CPUTIME_ID, &t);
    return (uint64_t)t.tv_sec * 1000000000ull + (uint64_t)t.tv_nsec;
}
static void k269_compact(struct efs_kv *kv)
{
    static int done;
    const char *p = getenv("K269_OUT");
    char path[512];
    if (!p || __atomic_load_n(&done, __ATOMIC_RELAXED))
        return;
    snprintf(path, sizeof(path), "%s.compact", p);
    if (access(path, F_OK) || __atomic_exchange_n(&done, 1, __ATOMIC_RELAXED))
        return;
    uint64_t a = k269_ns();
    int f = efs_kv_lsm_flush(kv), c = efs_kv_lsm_compact(kv);
    fprintf(stderr, "k269-compact flush=%d compact=%d ms=%llu\n", f, c, (unsigned long long)((k269_ns() - a) / 1000000));
}

'''


def patch(root, rel, old, new, count=1):
    p = root / rel
    s = p.read_text()
    n = s.count(old)
    assert n == count, (rel, old, n)
    p.write_text(s.replace(old, new))


def main(root):
    (root / 'include/efs/k269.h').write_text(HEADER)

    f = 'src/kv/kv_lsm_internal.h'
    patch(root, f, '#include "kv_order.h"\n', '#include "kv_order.h"\n#include "efs/k269.h"\n')
    patch(root, f, '    pthread_rwlock_rdlock(&l->view_rw);\n    r->depth = 1;\n',
          '    uint64_t k0 = k269_fns();\n    pthread_rwlock_rdlock(&l->view_rw);\n    k269_t.hold_from = k269_fns();\n'
          '    k269_t.rdwait_ns += k269_t.hold_from - k0;\n    k269_t.rdlocks++;\n    r->depth = 1;\n')
    patch(root, f, '        r->l = NULL;\n        pthread_rwlock_unlock(&l->view_rw);\n',
          '        r->l = NULL;\n        k269_t.hold_ns += k269_fns() - k269_t.hold_from;\n'
          '        pthread_rwlock_unlock(&l->view_rw);\n')

    f = 'src/kv/kv_lsm.c'
    # the shared lock is dropped around a get's pread
    patch(root, f, '            if (shared)\n                pthread_rwlock_unlock(&l->view_rw);\n            rc = kv_seg_read(',
          '            if (shared) {\n                k269_t.hold_ns += k269_fns() - k269_t.hold_from;\n'
          '                pthread_rwlock_unlock(&l->view_rw);\n            }\n            rc = kv_seg_read(')
    patch(root, f, '            if (shared)\n                pthread_rwlock_rdlock(&l->view_rw);\n            if (rc != EFS_OK) {\n                kv_seg_unpin',
          '            if (shared) {\n                uint64_t k0 = k269_fns();\n                pthread_rwlock_rdlock(&l->view_rw);\n'
          '                k269_t.hold_from = k269_fns();\n                k269_t.rdwait_ns += k269_t.hold_from - k0;\n'
          '            }\n            if (rc != EFS_OK) {\n                kv_seg_unpin')
    patch(root, f, '    struct kv_buf *buf = get_buf();\n    int shared = lsm_rlock(l);\n    rc = lookup(',
          '    struct kv_buf *buf = get_buf();\n    uint64_t g0 = k269_fns();\n    int shared = lsm_rlock(l);\n    rc = lookup(')
    patch(root, f, '    lsm_runlock(l, shared);\n    return rc;\n}\n\nstatic int lsm_del(',
          '    lsm_runlock(l, shared);\n    k269_t.gets++;\n    k269_t.get_miss += rc == EFS_ERR_NOT_FOUND;\n'
          '    k269_t.get_ns += k269_fns() - g0;\n    return rc;\n}\n\nstatic int lsm_del(')
    patch(root, f, '    int shared = lsm_rlock(l);\n    rc = merge_scan(l, 0, prefix, plen, start, slen, cb, user, NULL);\n    lsm_runlock(l, shared);\n',
          '    uint64_t s0 = k269_fns();\n    int shared = lsm_rlock(l);\n    rc = merge_scan(l, 0, prefix, plen, start, slen, cb, user, NULL);\n'
          '    lsm_runlock(l, shared);\n    k269_t.scans++;\n    k269_t.scan_ns += k269_fns() - s0;\n')

    f = 'src/kv/kv_seg.c'
    patch(root, f, '    pthread_mutex_lock(mu);\n', '    k269_mutex(mu);\n', 3)
    patch(root, f, '    if (need_io)\n        *need_io = 0;\n    if (!s || !key',
          '    k269_t.probes++;\n    if (need_io)\n        *need_io = 0;\n    if (!s || !key')
    patch(root, f, 'static int pread_all(int fd, uint8_t *p, uint32_t n, uint64_t off)\n',
          'static int pread_all_k269(int fd, uint8_t *p, uint32_t n, uint64_t off);\n'
          'static int pread_all(int fd, uint8_t *p, uint32_t n, uint64_t off)\n{\n    uint64_t a = k269_fns();\n'
          '    int rc = pread_all_k269(fd, p, n, off);\n    k269_t.pread_ns += k269_fns() - a;\n    k269_t.preads++;\n'
          '    return rc;\n}\nstatic int pread_all_k269(int fd, uint8_t *p, uint32_t n, uint64_t off)\n')

    f = 'src/meta/txn.c'
    patch(root, f, '#include "efs/txn.h"\n', '#include "efs/txn.h"\n#include "efs/k269.h"\n')
    patch(root, f, '    rc = coord(ctx, t, sh, dec);\n    if (rc == EFS_ERR_NOT_FOUND) {',
          '    uint64_t a = k269_fns();\n    rc = coord(ctx, t, sh, dec);\n    k269_t.coord_ns += k269_fns() - a;\n'
          '    k269_t.coords++;\n    if (rc == EFS_ERR_NOT_FOUND) {')

    f = 'src/meta/meta_apply/attr.c'
    patch(root, f, '#include "apply_internal.h"\n', '#include "apply_internal.h"\n#include "efs/k269.h"\n')
    patch(root, f, '        for (i = 0; i < nl; i++) {\n            uint8_t key[EFS_KV_KEY_MAX], val[LANE_VAL];\n            uint32_t kl = 0, vn;\n',
          '        k269_t.lanes = nl;\n        k269_t.tries++;\n'
          '        for (i = 0; i < nl; i++) {\n            uint8_t key[EFS_KV_KEY_MAX], val[LANE_VAL];\n            uint32_t kl = 0, vn;\n')
    patch(root, f, '            rc = efs_txn_reduce_read_value_ex(kv, key, kl, coord, ctx, &red,\n                                               &pend, val, &vn, &value_rc);\n',
          '            uint64_t r0 = k269_fns();\n            rc = efs_txn_reduce_read_value_ex(kv, key, kl, coord, ctx, &red,\n'
          '                                               &pend, val, &vn, &value_rc);\n            k269_t.reduce_ns += k269_fns() - r0;\n')
    patch(root, f, '        /* Second collect: the sequence numbers only. */\n',
          '        uint64_t c0 = k269_fns();\n        /* Second collect: the sequence numbers only. */\n')
    patch(root, f, '        /* K185: the frontier is a size too,', '        k269_t.collect2_ns += k269_fns() - c0;\n        /* K185: the frontier is a size too,')

    f = 'src/server/raft_host.c'
    patch(root, f, '#include "efs/write_extent.h"\n', '#include "efs/write_extent.h"\n#include "efs/k269.h"\n#include <unistd.h>\n')
    patch(root, f, '    return read_proof_read(&h->rp,group,hint);\n}',
          '    uint64_t a=k269_ns();int rc=read_proof_read(&h->rp,group,hint);k269_t.proof_ns+=k269_ns()-a;return rc;\n}')
    patch(root, f, '    return read_proof_read_pair(&h->rp,first,second,hint);\n}',
          '    uint64_t a=k269_ns();int rc=read_proof_read_pair(&h->rp,first,second,hint);k269_t.proof_ns+=k269_ns()-a;return rc;\n}')
    patch(root, f, 'void server_raft_host_getattr(efs_ino_t ino, struct efs_msg_inode_reply *out)\n{',
          REC + 'void server_raft_host_getattr(efs_ino_t ino, struct efs_msg_inode_reply *out)\n{')
    patch(root, f, '    int prof = read_prof_on();\n    uint64_t p0 = prof ? now_us_() : 0, p1 = 0;\n\n    {\n        uint8_t ig = efs_raft_shard_group(efs_kv_inode_shard(ino));\n        hint=host_namespace_leader_hint(h,ig);',
          '    int prof = read_prof_on();\n    uint64_t p0 = prof ? now_us_() : 0, p1 = 0;\n'
          '    static pthread_once_t k269_once = PTHREAD_ONCE_INIT;\n    pthread_once(&k269_once, k269_open);\n'
          '    k269_compact(h->kv);\n    memset(&k269_t, 0, sizeof(k269_t));\n'
          '    uint64_t k_t0 = k269_ns(), k_c0 = k269_cpu();\n\n'
          '    {\n        uint8_t ig = efs_raft_shard_group(efs_kv_inode_shard(ino));\n        hint=host_namespace_leader_hint(h,ig);')
    call = ('    if (rc == EFS_OK)\n        rc = efs_meta_apply_getattr_rev(h->kv, ino, host_txn_read_coord, &txn,\n'
            '                                        &st, &rev, &epoch);\n')
    if 'efs_meta_apply_getattr_cached(' in (root / f).read_text():  # a tree with the K269 reuse
        call = ('    if (rc == EFS_OK)\n        rc = efs_meta_apply_getattr_cached(h->kv, ino, efs_kv_lsm_ino_revision,\n'
                '                                           host_txn_read_coord, &txn, &st, &rev,\n'
                '                                           &epoch);\n')
    tail = ('    if (rc != EFS_OK && txn.unhosted_coordinator) {\n        uint8_t need[2];host_need_both(need);\n'
            '        host_fwd_getattr(')
    patch(root, f, call + tail,
          '    struct k269 k_pre = k269_t;\n    struct efs_kv_scan_stats k_ss;\n    efs_kv_lsm_scan_stats(NULL, 1);\n'
          '    uint64_t k_a0 = k269_ns(), k_ac0 = k269_cpu();\n' + call +
          '    uint64_t k_a1 = k269_ns(), k_ac1 = k269_cpu();\n    efs_kv_lsm_scan_stats(&k_ss, 0);\n' + tail)
    patch(root, f, '        read_prof_add(&g_read_prof.ga_getattr, p2 - p1);\n        read_prof_tick();\n    }\n',
          '        read_prof_add(&g_read_prof.ga_getattr, p2 - p1);\n        read_prof_tick();\n    }\n'
          '    if (k269_out) {\n        uint64_t k_t1 = k269_ns(), k_c1 = k269_cpu();\n        struct host_view k_v0, k_v1;\n'
          '        host_view_get(&h->gv, h->g[0].group, &k_v0);\n        host_view_get(&h->gv, h->g[1].group, &k_v1);\n'
          '        char line[1024];\n        int n = snprintf(line, sizeof(line), "%llu,%u,%d%d,%d,%d,%llu,%llu,%llu,%llu,%llu,%llu,%llu,%llu",\n'
          '            (unsigned long long)ino, (unsigned)(h->s ? h->s->id : 0), k_v0.has && k_v0.role == EFS_RAFT_LEADER,\n'
          '            k_v1.has && k_v1.role == EFS_RAFT_LEADER, uncached != 0, rc, (unsigned long long)(k_t1 - k_t0),\n'
          '            (unsigned long long)(k_c1 - k_c0), (unsigned long long)(k_a1 - k_a0), (unsigned long long)(k_ac1 - k_ac0),\n'
          '            (unsigned long long)k_ss.keys, (unsigned long long)k_ss.emitted, (unsigned long long)k_ss.tombstones,\n'
          '            (unsigned long long)k_ss.segs);\n'
          '#define K269_ROW(f) n += snprintf(line + n, sizeof(line) - n, ",%llu,%llu", (unsigned long long)k_pre.f, \\\n'
          '                                   (unsigned long long)(k269_t.f - k_pre.f));\n'
          '        K269_FIELDS(K269_ROW)\n'
          '        fprintf(k269_out, "%s\\n", line);\n        fflush(k269_out);\n    }\n')


if __name__ == '__main__':
    main(Path(sys.argv[1]))
