#!/usr/bin/env python3
"""K238 timing probe. probe.py TREE [--lean]: patch a scratch copy of the source in place (never the repository).

--lean is not a probe but the K238 experiment: efs_txn_resolve() zeroes only the head of its 248 KB accumulator.
--only-lean applies the experiment alone, without timing lines (the unprobed build "fix").
--no-probe --defer: idea 1 alone (build "defer"); --only-lean --defer: both experiments (build "fixdefer").

Lines go to the file named by K238_TRACE (unset: nothing is written), one write() each, times in CLOCK_MONOTONIC us
of that host. First field is the kind, second the thread id:
 server  H report phases   S one set's PREPARE   D its DECIDE and RESOLVE   F forward (sender)   U forward (receiver)
         Q local proposal   A one apply (with the RESOLVE split)   K pump woke waiters
 client  C FUSE callback   W wait for a publication slot   P REPORT RPC
reduce.py reads them. Each anchor must occur exactly once or nothing is written.
"""
import sys
from pathlib import Path

HDR = r'''#ifndef K238_H
#define K238_H
#include <fcntl.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <sys/syscall.h>
#include <time.h>
#include <unistd.h>
static __attribute__((unused)) uint64_t k238_now(void)
{
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return (uint64_t)t.tv_sec * 1000000u + (uint64_t)t.tv_nsec / 1000u;
}
static __attribute__((unused, format(printf, 2, 3))) void k238_log(char kind, const char *fmt, ...)
{
    static int fd = -2;
    char b[1024];
    int n;
    va_list ap;
    if (fd == -2) {
        const char *p = getenv("K238_TRACE");
        fd = p ? open(p, O_WRONLY | O_APPEND | O_CREAT, 0644) : -1;
    }
    if (fd < 0)
        return;
    n = snprintf(b, sizeof(b), "%c %ld ", kind, (long)syscall(SYS_gettid));
    va_start(ap, fmt);
    n += vsnprintf(b + n, sizeof(b) - (size_t)n - 1, fmt, ap);
    va_end(ap);
    if (n > (int)sizeof(b) - 2)
        n = (int)sizeof(b) - 2;
    b[n++] = '\n';
    if (write(fd, b, (size_t)n) != n)
        fd = -1;
}
/* RESOLVE apply: 0 stage scan, 1 publish, 2 stage get/del, 3 intent scan, 4 version reads, 5 KV batch (staged),
 * 6 stage records, 7 KV items, 8 RESOLVE commands, 9 accumulator calloc and free, 10 whole efs_meta_apply_txn_resolve */
extern __thread uint64_t k238_acc[11];
#endif
'''

edits = {}


def sub(path, old, new, count=1):
    edits.setdefault(path, []).append((old, new, count))


RH = 'src/server/raft_host.c'
TX = 'src/meta/txn.c'
PS = 'src/meta/meta_apply/pub_stage.c'
WR = 'src/client/write.c'
IR = 'src/client/inode_rpc.c'
FM = 'src/client/efs_fuse/main.c'

# ---- server: scopes that log when they end
sub(RH, 'static int host_apply(void *app, uint64_t index, uint64_t term,\n',
    '''#include "k238.h"
struct k238_ap { uint64_t t0, begin, end, index; unsigned group, c0, c1, n; };
static __thread struct k238_ap *k238_cur;
static __thread int k238_applied;
static __thread uint64_t k238_set[8]; /* S/D stamps of this thread's set */
static void k238_ap_end(struct k238_ap *a)
{
    k238_log('A', "g=%u i=%llu c=%u:%u n=%u t0=%llu t1=%llu begin=%llu end=%llu ss=%llu pub=%llu sg=%llu is=%llu ver=%llu kvb=%llu stages=%llu items=%llu res=%llu alloc=%llu whole=%llu",
             a->group, (unsigned long long)a->index, a->c0, a->c1, a->n, (unsigned long long)a->t0,
             (unsigned long long)k238_now(), (unsigned long long)a->begin, (unsigned long long)a->end,
             (unsigned long long)k238_acc[0], (unsigned long long)k238_acc[1], (unsigned long long)k238_acc[2],
             (unsigned long long)k238_acc[3], (unsigned long long)k238_acc[4], (unsigned long long)k238_acc[5],
             (unsigned long long)k238_acc[6], (unsigned long long)k238_acc[7], (unsigned long long)k238_acc[8],
             (unsigned long long)k238_acc[9], (unsigned long long)k238_acc[10]);
    k238_applied = 1;
    k238_cur = NULL;
}
struct k238_fwd { uint64_t t0; char kind; unsigned group, c0, c1; const uint64_t *idx; };
static void k238_fwd_end(struct k238_fwd *f)
{
    k238_log(f->kind, "g=%u c=%u:%u i=%llu t0=%llu t1=%llu", f->group, f->c0, f->c1,
             (unsigned long long)(f->idx ? *f->idx : 0), (unsigned long long)f->t0, (unsigned long long)k238_now());
}
static int host_apply(void *app, uint64_t index, uint64_t term,
''')
sub(RH, '    EFS_METRIC_SCOPE(EM_APPLY);\n    struct host_group *g = app;\n    struct efs_raft_host *h = g->host;\n',
    '''    EFS_METRIC_SCOPE(EM_APPLY);
    struct host_group *g = app;
    struct efs_raft_host *h = g->host;
    memset(k238_acc, 0, sizeof(k238_acc));
    struct k238_ap kap __attribute__((cleanup(k238_ap_end))) = { k238_now(), 0, 0, index, g->group,
        cmd && clen ? cmd[0] : 0, cmd && clen > 1 ? cmd[1] : 0,
        cmd && clen > 3 && cmd[0] == EFS_MD_CMD_TXN_BATCH ? (unsigned)(cmd[2] << 8 | cmd[3]) : 1 };
    k238_cur = &kap;
''')
sub(RH, '    int scope_rc=efs_kv_lsm_apply_begin(h->kv);\n',
    '    int scope_rc=efs_kv_lsm_apply_begin(h->kv);\n    kap.begin = k238_now() - kap.t0;\n')
sub(RH, '        int committed=efs_kv_lsm_apply_end(h->kv,ret==EFS_OK?&cursor:NULL);\n',
    '''        uint64_t k238_e0 = k238_now();
        int committed=efs_kv_lsm_apply_end(h->kv,ret==EFS_OK?&cursor:NULL);
        if (k238_cur) k238_cur->end = k238_now() - k238_e0;
''')
sub(RH, '        host_publish_hosted_and_wake(h);\n',
    '''        host_publish_hosted_and_wake(h);
        if (k238_applied) { k238_applied = 0; k238_log('K', "t=%llu", (unsigned long long)k238_now()); }
''')
sub(RH, '''                          struct efs_msg_raft_mkfs_reply *rep,int prefer_rid)
{
    if(host_cmd_resendable(cmd,clen))''', '''                          struct efs_msg_raft_mkfs_reply *rep,int prefer_rid)
{
    struct k238_fwd kf __attribute__((cleanup(k238_fwd_end))) = { k238_now(), 'F', group,
        cmd && clen ? cmd[0] : 0, cmd && clen > 1 ? cmd[1] : 0, rep ? &rep->index : NULL };
    if(host_cmd_resendable(cmd,clen))''')
sub(RH, '''    struct efs_raft_host *h = g_host;
    const uint8_t *cmd;
    uint8_t storage_finish_cmd[HOST_SESS_CREATE_LEN];''', '''    struct efs_raft_host *h = g_host;
    const uint8_t *cmd;
    struct k238_fwd ku __attribute__((cleanup(k238_fwd_end))) = { k238_now(), 'U', payload && plen ? payload[0] : 0,
        payload && plen > 1 ? payload[1] : 0, payload && plen > 2 ? payload[2] : 0, out ? &out->index : NULL };
    uint8_t storage_finish_cmd[HOST_SESS_CREATE_LEN];''')
sub(RH, '''                        uint64_t *term, int *leader_hint, int local_only)
{
    uint8_t *cp = NULL;
    int rc;
''', '''                        uint64_t *term, int *leader_hint, int local_only)
{
    uint8_t *cp = NULL;
    int rc;
    struct k238_fwd kq __attribute__((cleanup(k238_fwd_end))) = { k238_now(), 'Q', group,
        clen ? cmd[0] : 0, clen > 1 ? cmd[1] : 0, idx };
''')
# ---- server: the set's rounds
sub(RH, '''/* DECIDE COMMIT at the coordinator, then RESOLVE COMMIT on every part''', '''static void k238_refs(char *b, size_t cap, const struct host_idx_ref *r, int n)
{
    size_t at = 0;
    b[0] = 0;
    for (int i = 0; i < n && at + 32 < cap; i++)
        at += (size_t)snprintf(b + at, cap - at, "%s%u:%llu", i ? "," : "", r[i].group, (unsigned long long)r[i].idx);
}
/* DECIDE COMMIT at the coordinator, then RESOLVE COMMIT on every part''')
sub(RH, '''    rc = host_propose_wait(h, efs_raft_shard_group(coord), dcmd ? dcmd : cmd, (uint32_t)n, hint);
    n = 0;
''', '''    k238_set[4] = k238_now();
    rc = host_propose_wait(h, efs_raft_shard_group(coord), dcmd ? dcmd : cmd, (uint32_t)n, hint);
    k238_set[5] = k238_now();
    n = 0;
''')
sub(RH, '''    rc=host_command_cohort_end(&cohort,rc,hint);
    if (rc == EFS_OK)
        rc = host_wait_refs(h, refs, n, hint);
    /* Every RESOLVE verdict is OK''', '''    rc=host_command_cohort_end(&cohort,rc,hint);
    k238_set[6] = k238_now();
    if (rc == EFS_OK)
        rc = host_wait_refs(h, refs, n, hint);
    {
        char rb[256];
        k238_refs(rb, sizeof(rb), refs, n);
        k238_log('D', "coord=%u parts=%u d0=%llu d1=%llu rsub=%llu rdone=%llu refs=%s rc=%d", efs_raft_shard_group(coord),
                 (unsigned)parts->n, (unsigned long long)k238_set[4], (unsigned long long)k238_set[5],
                 (unsigned long long)k238_set[6], (unsigned long long)k238_now(), rb, rc);
    }
    /* Every RESOLVE verdict is OK''')
sub(RH, '''    rc = host_pub_unit_stage(h, u, nunits, session, pubid, &batch, hint, &s);
    if (!s.began || s.hooked) {
        host_txn_batch_drop(&batch);''', '''    k238_set[0] = k238_now();
    rc = host_pub_unit_stage(h, u, nunits, session, pubid, &batch, hint, &s);
    k238_set[1] = k238_now();
    if (!s.began || s.hooked) {
        host_txn_batch_drop(&batch);''')
sub(RH, '''    host_txn_batch_drop(&batch);
    /* A forwarded PREPARE may answer STALE/BUSY''', '''    host_txn_batch_drop(&batch);
    k238_set[2] = k238_now();
    /* A forwarded PREPARE may answer STALE/BUSY''')
sub(RH, '''    host_turn_release_mine(); /* K211: the PREPARE verdicts are known */
''', '''    host_turn_release_mine(); /* K211: the PREPARE verdicts are known */
    {
        char rb[256];
        k238_refs(rb, sizeof(rb), refs, k);
        k238_log('S', "stages=%u parts=%u t0=%llu staged=%llu psub=%llu pdone=%llu refs=%s rc=%d", stages,
                 (unsigned)parts.n, (unsigned long long)k238_set[0], (unsigned long long)k238_set[1],
                 (unsigned long long)k238_set[2], (unsigned long long)k238_now(), rb, rc);
    }
''')
sub(RH, '        host_report_note.phase = fail_phase;\n        host_report_note.fail_rc = fail_rc;\n',
    '''        host_report_note.phase = fail_phase;
        host_report_note.fail_rc = fail_rc;
        k238_log('H', "pub=%llu n=%u me=%d lead=%d%d t0=%llu t1=%llu admit=%llu pack=%llu submit=%llu sync=%llu wait=%llu units=%llu rc=%d",
                 (unsigned long long)(pubid ? pubid->seq : 0), count, h->raft_id + 1,
                 h->g[0].r && efs_raft_role(h->g[0].r) == EFS_RAFT_LEADER,
                 h->g[1].r && efs_raft_role(h->g[1].r) == EFS_RAFT_LEADER,
                 (unsigned long long)report_begin_us, (unsigned long long)now_us_(),
                 (unsigned long long)(report_admitted_us - report_begin_us), (unsigned long long)(t_fin0 - report_admitted_us),
                 (unsigned long long)(t_submitted - t_fin0), (unsigned long long)(t_synced - t_submitted),
                 (unsigned long long)(t_waited - t_synced), (unsigned long long)(t_fin1 - t_waited), rc);
''')

# ---- server: inside the RESOLVE apply
sub(TX, 'static int txn_resolve_acc(struct res_acc *pa, struct efs_kv *kv,\n',
    '#include "k238.h"\n__thread uint64_t k238_acc[11];\nstatic int txn_resolve_acc(struct res_acc *pa, struct efs_kv *kv,\n')
sub(TX, '    rc = txn_scan_kinds(kv, shard, res_cb, pa);\n    if (pa->rc != EFS_OK)\n',
    '''    uint64_t k0 = k238_now();
    rc = txn_scan_kinds(kv, shard, res_cb, pa);
    uint64_t k1 = k238_now();
    k238_acc[3] += k1 - k0;
    if (pa->rc != EFS_OK)
''')
sub(TX, '    if (pa->n == 0)\n        return EFS_OK;\n    return efs_kv_batch(kv, pa->it, pa->n);\n', '''    k0 = k238_now();
    k238_acc[4] += k0 - k1;
    k238_acc[7] += pa->n;
    if (pa->n == 0)
        return EFS_OK;
    rc = efs_kv_batch(kv, pa->it, pa->n);
    k238_acc[5] += k238_now() - k0;
    return rc;
''')
sub(PS, 'static int pub_stage_commit(struct efs_kv *kv, const struct efs_txid *t,\n',
    '#include "k238.h"\nstatic int pub_stage_commit(struct efs_kv *kv, const struct efs_txid *t,\n')
sub(PS, '    rc = publish_inner_as(kv, &p, &del, &self);\n    if (rc == EFS_OK) {\n', '''    uint64_t k0 = k238_now();
    rc = publish_inner_as(kv, &p, &del, &self);
    uint64_t k1 = k238_now();
    k238_acc[1] += k1 - k0;
    k238_acc[6]++;
    if (rc == EFS_OK) {
''')
sub(PS, '        rc = efs_kv_get(kv, sk, 24, probe, &pl);\n        if (rc == EFS_ERR_NOT_FOUND)\n',
    '''        rc = efs_kv_get(kv, sk, 24, probe, &pl);
        k238_acc[2] += k238_now() - k1;
        if (rc == EFS_ERR_NOT_FOUND)
''')
sub(PS, '    a->t = *t;\n    rc = pub_stage_scan(kv, shard & EFS_KV_SHARD_MASK, a);\n', '''    a->t = *t;
    uint64_t k0 = k238_now();
    rc = pub_stage_scan(kv, shard & EFS_KV_SHARD_MASK, a);
    k238_acc[0] += k238_now() - k0;
    k238_acc[8]++;
''')

sub(TX, '''    struct res_acc *a = calloc(1, sizeof(*a));
    int rc;

    if (!a)
        return EFS_ERR_NOMEM;
    rc = txn_resolve_acc(a, kv, t, shard, decision);''', '''    uint64_t ka = k238_now();
    struct res_acc *a = calloc(1, sizeof(*a));
    int rc;

    if (!a)
        return EFS_ERR_NOMEM;
    k238_acc[9] += k238_now() - ka;
    rc = txn_resolve_acc(a, kv, t, shard, decision);''')
sub(TX, '''    if (a->it != a->first_it)
        free(a->it);
    free(a);
    return rc;
}''', '''    if (a->it != a->first_it)
        free(a->it);
    ka = k238_now();
    free(a);
    k238_acc[9] += k238_now() - ka;
    return rc;
}''')
sub(PS, '''int efs_meta_apply_txn_resolve(struct efs_kv *kv''', '''static void k238_whole(uint64_t *t0) { k238_acc[10] += k238_now() - *t0; }
int efs_meta_apply_txn_resolve(struct efs_kv *kv''')
sub(PS, '    a->t = *t;\n    uint64_t k0 = k238_now();\n', '    a->t = *t;\n    uint64_t kw __attribute__((cleanup(k238_whole))) = k238_now();\n    uint64_t k0 = k238_now();\n')

# ---- client
sub(WR, '#define PUB_REFUSED (-3)\n', '''#define PUB_REFUSED (-3)
#include "k238.h"
__thread int k238_cb;
struct k238_w { uint64_t t0; int report; };
static void k238_w_end(struct k238_w *w)
{
    uint64_t t1 = k238_now();
    if (t1 - w->t0 >= 20)
        k238_log('W', "report=%d cb=%d t0=%llu t1=%llu", w->report, k238_cb,
                 (unsigned long long)w->t0, (unsigned long long)t1);
}
''')
sub(WR, '    struct pub_queued me = { NULL, ino, report, 0 };\n',
    '''    struct k238_w kw __attribute__((cleanup(k238_w_end))) = { k238_now(), report };
    struct pub_queued me = { NULL, ino, report, 0 };
''')
sub(IR, 'int efs_client_rpc_report_dirty_pub(efs_export_id_t export_id,\n', '''#include "k238.h"
extern __thread int k238_cb;
struct k238_p { uint64_t t0, pub; uint32_t n; int sync; };
static void k238_p_end(struct k238_p *p)
{
    k238_log('P', "pub=%llu n=%u sync=%d cb=%d t0=%llu t1=%llu", (unsigned long long)p->pub, p->n, p->sync, k238_cb,
             (unsigned long long)p->t0, (unsigned long long)k238_now());
}
int efs_client_rpc_report_dirty_pub(efs_export_id_t export_id,
''')
sub(IR, '''    rpc_tl_sent = 0; /* W155: what this call sends, for report-resolve */
    rpc_tl_lost = 0;
''', '''    struct k238_p kp __attribute__((cleanup(k238_p_end))) = { k238_now(), pubid ? pubid->seq : 0, count, sync };
    rpc_tl_sent = 0; /* W155: what this call sends, for report-resolve */
    rpc_tl_lost = 0;
''')
sub(FM, 'static void ll_write(fuse_req_t req, fuse_ino_t ino, const char *buf,\n', '''#include "k238.h"
extern __thread int k238_cb;
struct k238_c { uint64_t t0; int op; };
static void k238_c_end(struct k238_c *c)
{
    k238_cb = 0;
    k238_log('C', "op=%d t0=%llu t1=%llu", c->op, (unsigned long long)c->t0, (unsigned long long)k238_now());
}
#define K238_CB(o) struct k238_c kc __attribute__((cleanup(k238_c_end))) = { k238_now(), o }; k238_cb = o
static void ll_write(fuse_req_t req, fuse_ino_t ino, const char *buf,
''')
sub(FM, '                     size_t size, off_t off, struct fuse_file_info *fi)\n{\n    EFS_METRIC_SCOPE(EM_FUSE_WRITE);\n',
    '                     size_t size, off_t off, struct fuse_file_info *fi)\n{\n    K238_CB(1);\n    EFS_METRIC_SCOPE(EM_FUSE_WRITE);\n')
sub(FM, '                         off_t off, struct fuse_file_info *fi)\n{\n    EFS_METRIC_SCOPE(EM_FUSE_WRITE);\n',
    '                         off_t off, struct fuse_file_info *fi)\n{\n    K238_CB(1);\n    EFS_METRIC_SCOPE(EM_FUSE_WRITE);\n')
sub(FM, 'static void ll_flush(fuse_req_t req, fuse_ino_t ino, struct fuse_file_info *fi)\n{\n',
    'static void ll_flush(fuse_req_t req, fuse_ino_t ino, struct fuse_file_info *fi)\n{\n    K238_CB(3);\n')
sub(FM, '                     struct fuse_file_info *fi)\n{\n    EFS_METRIC_SCOPE(EM_FUSE_FSYNC);\n',
    '                     struct fuse_file_info *fi)\n{\n    K238_CB(2);\n    EFS_METRIC_SCOPE(EM_FUSE_FSYNC);\n')


# The experiment: no calloc of the 248 KB accumulator. res_add() then has to clear val/vlen, which a DEL leaves unset.
LEAN = [(TX, '    struct res_acc *a = calloc(1, sizeof(*a));\n    int rc;\n',
         '    struct res_acc *a = malloc(sizeof(*a));\n    int rc;\n    if (a)\n        memset(a, 0, offsetof(struct res_acc, first_it));\n'),
        (TX, '    a->it[n].klen = klen;\n    a->n++;\n',
         '    a->it[n].klen = klen;\n    a->it[n].val = NULL;\n    a->it[n].vlen = 0;\n    a->n++;\n')]


# Experiment, timing only: a publication set answers once its DECIDE is applied; the unchanged RESOLVE round runs on a
# thread of its own. Nothing makes stat() or an extending truncate wait for it, so this is not a correct filesystem.
DEFER = [(RH, 'static int host_txn_commit_ex(struct efs_raft_host *h, const struct efs_txid *t,\n',
          '''static __thread int k238_pubset, k238_resolve_only;
struct k238_later { struct efs_raft_host *h; struct efs_txid t; struct efs_txn_parts parts; uint32_t coord; };
static void *k238_later_run(void *arg);
static int host_txn_commit_ex(struct efs_raft_host *h, const struct efs_txid *t,
'''),
         (RH, '    rc = host_propose_wait(h, efs_raft_shard_group(coord), dcmd ? dcmd : cmd, (uint32_t)n, hint);\n    n = 0;\n',
          '''    rc = k238_resolve_only ? EFS_OK :
         host_propose_wait(h, efs_raft_shard_group(coord), dcmd ? dcmd : cmd, (uint32_t)n, hint);
    n = 0;
    if (rc == EFS_OK && k238_pubset && !k238_resolve_only) {
        struct k238_later *l = malloc(sizeof(*l));
        pthread_t th;
        if (l) {
            *l = (struct k238_later){ h, *t, *parts, coord };
            if (pthread_create(&th, NULL, k238_later_run, l) == 0) {
                pthread_detach(th);
                return EFS_OK;
            }
            free(l);
        }
    }
'''),
         (RH, '''static int host_txn_commit(struct efs_raft_host *h, const struct efs_txid *t,
                           const struct efs_txn_parts *parts, uint32_t coord,
                           int *hint)
{
    return host_txn_commit_ex(h, t, parts, coord, hint, NULL, 0);
}
''', '''static int host_txn_commit(struct efs_raft_host *h, const struct efs_txid *t,
                           const struct efs_txn_parts *parts, uint32_t coord,
                           int *hint)
{
    return host_txn_commit_ex(h, t, parts, coord, hint, NULL, 0);
}
static void *k238_later_run(void *arg)
{
    struct k238_later *l = arg;
    int hint = -1;
    k238_resolve_only = 1;
    int rc = host_txn_commit(l->h, &l->t, &l->parts, l->coord, &hint);
    if (rc != EFS_OK)
        efs_telemetry_log(0, "k238-defer: resolve rc=%d\\n", rc);
    free(l);
    return NULL;
}
'''),
         (RH, '        rc = host_txn_commit(h, &t, &parts, ish, hint);\n#if EFS_FAULTS\n        host_pub_unit_active = 0;\n',
          '        k238_pubset = 1;\n        rc = host_txn_commit(h, &t, &parts, ish, hint);\n        k238_pubset = 0;\n#if EFS_FAULTS\n        host_pub_unit_active = 0;\n')]


def main():
    tree = Path(sys.argv[1])
    if '--only-lean' in sys.argv[2:] or '--no-probe' in sys.argv[2:]:
        edits.clear()
    if '--lean' in sys.argv[2:] or '--only-lean' in sys.argv[2:]:
        for e in LEAN:
            sub(*e, 1)
    if '--defer' in sys.argv[2:]:
        assert '--only-lean' in sys.argv[2:] or '--no-probe' in sys.argv[2:], '--defer goes with an unprobed tree'
        for e in DEFER:
            sub(*e, 1)
    out = {}
    for path, subs in edits.items():
        text = (tree / path).read_text()
        for old, new, count in subs:
            got = text.count(old)
            assert got == count, f'{path}: anchor found {got} times: {old[:80]!r}'
            text = text.replace(old, new)
        out[path] = text
    if not {'--only-lean', '--no-probe'} & set(sys.argv[2:]):
        out['include/k238.h'] = HDR
    for path, text in out.items():
        (tree / path).write_text(text)
    print('k238 probe applied:', ', '.join(sorted(out)))


if __name__ == '__main__':
    main()
