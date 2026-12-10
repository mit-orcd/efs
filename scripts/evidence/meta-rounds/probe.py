#!/usr/bin/env python3
"""Metadata round counter: test-build-only probes. usage: probe.py TREE. Edits a scratch copy of devel 63c910575
(never the product). Every process appends `<CLOCK_MONOTONIC ns> <tid> <event>` lines to $EFS_MR_DIR/<program>.<pid>.log
(unset: nothing is written). Also adds to efs-bench a direct-client rename driver, run when EFS_MR_OP is set.
Each replaced text must occur exactly once."""
import sys
from pathlib import Path

HDR = r'''#ifndef MR_PROBE_H
#define MR_PROBE_H
unsigned long long mr_ns(void);
void mr_log(const char *fmt, ...) __attribute__((format(printf, 1, 2)));
extern __thread const char *mr_site;
extern __thread int mr_line;
#endif
'''

# Defined once, in protocol.c, which every binary links.
IMPL = r'''#include "efs/mr_probe.h"
#include <fcntl.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <time.h>
#include <unistd.h>
#include <errno.h>
#include <netinet/in.h>
#include <sys/socket.h>
#include <sys/syscall.h>
__thread const char *mr_site;
__thread int mr_line;
unsigned long long mr_ns(void)
{
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return (unsigned long long)t.tv_sec * 1000000000ull + (unsigned long long)t.tv_nsec;
}
void mr_log(const char *fmt, ...)
{
    static int fd = -2;
    int f = __atomic_load_n(&fd, __ATOMIC_ACQUIRE);
    if (f == -2) {
        const char *dir = getenv("EFS_MR_DIR");
        char p[512];
        extern char *program_invocation_short_name;
        f = -1;
        if (dir) {
            snprintf(p, sizeof(p), "%s/%s.%d.log", dir, program_invocation_short_name, (int)getpid());
            f = open(p, O_WRONLY | O_CREAT | O_APPEND | O_CLOEXEC, 0644);
        }
        int want = -2;
        if (!__atomic_compare_exchange_n(&fd, &want, f, 0, __ATOMIC_ACQ_REL, __ATOMIC_ACQUIRE)) {
            if (f >= 0)
                close(f);
            f = want;
        }
    }
    if (f < 0)
        return;
    int saved = errno;
    char line[600];
    int n = snprintf(line, sizeof(line), "%llu %ld ", mr_ns(), (long)syscall(SYS_gettid));
    va_list ap;
    va_start(ap, fmt);
    n += vsnprintf(line + n, sizeof(line) - n - 1, fmt, ap);
    va_end(ap);
    if (n > (int)sizeof(line) - 2)
        n = sizeof(line) - 2;
    while (n && line[n - 1] == '\n')
        n--;
    line[n++] = '\n';
    if (write(f, line, n) < 0) {
    }
    errno = saved;
}
static void mr_msg(const char *what, int fd, unsigned type)
{
    /* raft log traffic and heartbeats are periodic: not part of an operation's own steps */
    if (type == 0 || type == 1 || type == 93 || type == 94)
        return;
    struct sockaddr_in a;
    socklen_t l = sizeof(a), l2 = sizeof(a);
    unsigned peer = 0, mine = 0;
    if (!getpeername(fd, (struct sockaddr *)&a, &l))
        peer = ntohs(a.sin_port);
    if (!getsockname(fd, (struct sockaddr *)&a, &l2))
        mine = ntohs(a.sin_port);
    mr_log("%s type=%u peer=%u mine=%u", what, type, peer, mine);
}
'''

BENCH = r'''#include "efs/mr_probe.h"
#include "efs/raft.h"
#include "efs/kv_key.h"
static unsigned mr_grp(efs_ino_t i) { return efs_raft_shard_group(efs_kv_inode_shard(i)); }
/* EFS_MR_OP=same|xgroup|sgroup: rename() of EFS_MR_N files (after 20 warm-up) from one directory to an absent name in
 * the same directory, in a directory of the other metadata group, or in another directory of the same group.
 * The source directory is in group EFS_MR_SRCGRP. EFS_MR_START_NS: CLOCK_MONOTONIC time at which to begin. */
static int mr_direct(const char *op, unsigned long long id)
{
    int warm = 20, n = atoi(getenv("EFS_MR_N")), total = warm + n;
    int gap = getenv("EFS_MR_GAP_US") ? atoi(getenv("EFS_MR_GAP_US")) : 0;
    unsigned srcg = getenv("EFS_MR_SRCGRP") ? (unsigned)atoi(getenv("EFS_MR_SRCGRP")) : 0;
    unsigned long long start = getenv("EFS_MR_START_NS") ? strtoull(getenv("EFS_MR_START_NS"), NULL, 10) : 0;
    int same = !strcmp(op, "same"), cross = !strcmp(op, "xgroup");
    char name[64], to[64];
    efs_ino_t a = 0, b = 0;
    /* Directly under the root: a directory nested deeper stays on its parent's shard, so only these spread over
     * both groups. "dirs": make 12 such directories, mode 0777, for the mount driver, and print their inodes. */
    if (!strcmp(op, "dirs")) {
        for (int i = 0; i < 12; i++) {
            snprintf(name, sizeof(name), "mr-dirs-%d", i);
            printf("MR_DIR %s %llu\n", name,
                   (unsigned long long)efs_client_create(EFS_ROOT_INO, name, S_IFDIR | 0777, 0, 0));
        }
        return 0;
    }
    for (int i = 0; i < 64 && !b; i++) {
        snprintf(name, sizeof(name), "mr-%s-%llu-d%d", op, id, i);
        efs_ino_t d = efs_client_create(EFS_ROOT_INO, name, S_IFDIR | 0755, 0, 0);
        if (!d)
            break;
        printf("MR_DIR %s %llu g%u\n", name, (unsigned long long)d, mr_grp(d));
        if (!a) {
            if (mr_grp(d) == srcg)
                a = d;
        } else if (cross ? mr_grp(d) != srcg : mr_grp(d) == srcg)
            b = d;
        if (same && a)
            b = a;
    }
    efs_ino_t *ino = calloc((size_t)total, sizeof(*ino));
    for (int i = 0; b && i < total; i++) {
        snprintf(name, sizeof(name), "f%d", i);
        if (!(ino[i] = efs_client_create(a, name, S_IFREG | 0644, 0, 0)))
            b = 0;
    }
    if (!b) {
        printf("MR_FAIL setup\n");
        return 1;
    }
    printf("MR_READY a=%llu g%u b=%llu g%u\n", (unsigned long long)a, mr_grp(a), (unsigned long long)b, mr_grp(b));
    fflush(stdout);
    sleep(2);
    while (start && mr_ns() < start)
        usleep(1000);
    int fail = 0;
    unsigned long long t0 = 0;
    for (int i = 0; i < total; i++) {
        snprintf(name, sizeof(name), "f%d", i);
        snprintf(to, sizeof(to), "g%d", i);
        if (i == warm)
            t0 = mr_ns();
        mr_log("op begin %s i=%d warm=%d sg=%u dg=%u cg=%u", op, i, i < warm, mr_grp(a), mr_grp(b), mr_grp(ino[i]));
        int rc = efs_client_rename_at(ino[i], a, name, b, to);
        mr_log("op end %s i=%d rc=%d", op, i, rc);
        fail += rc != 0;
        if (gap)
            usleep((useconds_t)gap);
    }
    unsigned long long t1 = mr_ns();
    printf("MR_DONE op=%s n=%d fail=%d start_ns=%llu end_ns=%llu per_s=%.1f\n", op, n, fail, t0, t1,
           n / ((t1 - t0) / 1e9));
    return fail != 0;
}

static int run_meta_bench(const char *seed, const char *export_name,
'''


def wrap(name, ret, params, args, log, pre=''):
    """The renamed original plus a logging wrapper that takes its name."""
    return ('static %s %s(%s)\n{\n    unsigned long long mr_t0 = mr_ns();\n%s    %s mr_r = %s_mr(%s);\n'
            '    %s;\n    return mr_r;\n}\n\n' % (ret, name, params, pre, ret, name, args, log))


US = '(mr_ns() - mr_t0) / 1000'
PROPOSE = wrap('host_propose_impl', 'int',
               'struct efs_raft_host *h, uint8_t group, const uint8_t *cmd, uint32_t clen, uint64_t *idx,\n'
               '                        uint64_t *term, int *leader_hint, int local_only',
               'h, group, cmd, clen, idx, term, leader_hint, local_only',
               'mr_log("prop group=%u cmd=%u sub=%u count=%u forwarded=%d idx=%llu rc=%d us=%llu", group, clen ? cmd[0] : 0, '
               'clen > 1 ? cmd[1] : 0, clen > 3 && cmd[0] == EFS_MD_CMD_TXN_BATCH ? (cmd[2] << 8 | cmd[3]) : 1, '
               'mr_forwards != mr_f0, (unsigned long long)(idx ? *idx : 0), mr_r, ' + US + ')',
               '    unsigned mr_f0 = mr_forwards;\n')
FWD = wrap('host_remote_cmd_impl', 'int',
           'struct efs_raft_host *h, uint8_t group, const uint8_t *cmd, uint32_t clen,\n'
           '                           struct efs_msg_raft_mkfs_reply *rep, int prefer_rid',
           'h, group, cmd, clen, rep, prefer_rid',
           'mr_forwards++; mr_log("fwd group=%u cmd=%u sub=%u rc=%d us=%llu", group, clen ? cmd[0] : 0, clen > 1 ? cmd[1] : 0, '
           'mr_r, ' + US + ')')
WAIT = wrap('host_wait_applied_mode', 'int',
            'struct efs_raft_host *h, uint8_t group, uint64_t idx, int *leader_hint, int own',
            'h, group, idx, leader_hint, own',
            'mr_log("wait group=%u idx=%llu own=%d rc=%d us=%llu", group, (unsigned long long)idx, own, mr_r, ' + US + ')')

LOCK = r'''static __thread unsigned mr_forwards;
static int mr_lock(pthread_mutex_t *m, const char *fn, const char *expr)
{
    if (!pthread_mutex_trylock(m))
        return 0;
    unsigned long long t0 = mr_ns();
    int rc = pthread_mutex_lock(m);
    unsigned long long us = (mr_ns() - t0) / 1000;
    if (us >= 20)
        mr_log("lockwait fn=%s m=%s us=%llu", fn, expr, us);
    return rc;
}
#define pthread_mutex_lock(m) mr_lock((m), __func__, #m)

'''

EDITS = {
 'src/common/protocol.c': [
  ('#include "efs/protocol.h"\n', '#define _GNU_SOURCE\n#include "efs/protocol.h"\n' + IMPL),
  ('int efs_conn_send_msg(struct efs_conn *c, uint8_t type, const void *payload,\n                      uint32_t payload_len)\n{\n',
   'int efs_conn_send_msg(struct efs_conn *c, uint8_t type, const void *payload,\n                      uint32_t payload_len)\n{\n    mr_msg("send", c->fd, type);\n'),
  ('int efs_conn_recv_msg(struct efs_conn *c, uint8_t *type, void **payload,\n                      uint32_t *payload_len)\n{\n    if (!c->rc) {\n        int rc = efs_recv_msg(c->fd, type, payload, payload_len);\n        c->last_recv_chan = EFS_CONN_TCP;\n        if (rc == 0)\n            efs_conn_note_ok(c);\n',
   'int efs_conn_recv_msg(struct efs_conn *c, uint8_t *type, void **payload,\n                      uint32_t *payload_len)\n{\n    if (!c->rc) {\n        int rc = efs_recv_msg(c->fd, type, payload, payload_len);\n        c->last_recv_chan = EFS_CONN_TCP;\n        if (rc == 0) {\n            efs_conn_note_ok(c);\n            mr_msg("recv", c->fd, *type);\n        }\n'),
 ],
 'src/server/handler.c': [
  ('        if (!not_running) {\n        switch (type) {\n        case EFS_MSG_HEARTBEAT: {\n',
   '        if (!not_running) {\n        if (type != EFS_MSG_HEARTBEAT && type != EFS_MSG_RAFT && type != EFS_MSG_RAFT_REPLY)\n            mr_log("rx type=%u len=%u fd=%d", type, payload_len, fd);\n        switch (type) {\n        case EFS_MSG_HEARTBEAT: {\n'),
  ('void server_handle_conn(struct efs_conn *conn)\n{\n', '#include "efs/mr_probe.h"\nvoid server_handle_conn(struct efs_conn *conn)\n{\n'),
 ],
 'src/server/read_proof.c': [
  ('static void host_ri_complete(struct host_ri_coal *c,',
   '#include "efs/mr_probe.h"\nstatic __thread int mr_slept, mr_asked, mr_sent;\nstatic void host_ri_complete(struct host_ri_coal *c,'),
  ('static void host_read_request(struct read_proof *rp,uint8_t group,\n                              uint64_t round)\n{\n',
   'static void host_read_request(struct read_proof *rp,uint8_t group,\n                              uint64_t round)\n{\n'),
  ('            read_proof_host_kick(rp->rp_host);return;\n',
   '            mr_asked++;read_proof_host_kick(rp->rp_host);return;\n'),
  ('            uint64_t round=++c->started;\n', '            uint64_t round=++c->started;\n            mr_sent++;\n'),
  ('    host_read_note_begin(rp,group,r);\n    return efs_raft_read_begin(r);\n',
   '    host_read_note_begin(rp,group,r);\n    int mr_rc = efs_raft_read_begin(r);\n    if (mr_rc == EFS_OK)\n        mr_log("ri-round group=%u", group);\n    return mr_rc;\n'),
  ('static int host_read_index_admitted(struct read_proof *rp, uint8_t group,\n                           int *leader_hint,const struct host_read_admission *admission,\n                           uint64_t *proof_index, int proof_only)\n{\n',
   'static int host_read_index_admitted_mr(struct read_proof *rp, uint8_t group,\n                           int *leader_hint,const struct host_read_admission *admission,\n                           uint64_t *proof_index, int proof_only)\n{\n'),
  ('            host_waiter_sleep(rp->rp_gv, group, 3, want, v.stamp, &end,\n',
   '            mr_slept++;\n            host_waiter_sleep(rp->rp_gv, group, 3, want, v.stamp, &end,\n'),
  ('int read_proof_read(struct read_proof *rp,uint8_t group,int *hint)\n{\n',
   wrap('host_read_index_admitted', 'int',
        'struct read_proof *rp, uint8_t group, int *leader_hint,\n    const struct host_read_admission *admission, uint64_t *proof_index, int proof_only',
        'rp, group, leader_hint, admission, proof_index, proof_only',
        'mr_log("ri group=%u role=%s site=%s:%d rc=%d slept=%d asked=%d remote_sent=%d us=%llu", group, '
        'mr_v.role == EFS_RAFT_LEADER ? "leader" : "follower", mr_site ? mr_site : "-", mr_line, mr_r, mr_slept, '
        'mr_asked, mr_sent, ' + US + '); mr_site = 0; mr_line = 0',
        '    struct host_view mr_v;\n    host_view_get(rp->rp_gv, group, &mr_v);\n    mr_slept = mr_asked = mr_sent = 0;\n')
   + 'int read_proof_read(struct read_proof *rp,uint8_t group,int *hint)\n{\n'),
 ],
 'src/server/raft_host.c': [
  ('#include "efs/rdma.h"\n', '#include "efs/rdma.h"\n#include "efs/mr_probe.h"\n#include <pthread.h>\n' + LOCK),
  ('static int host_remote_cmd_impl(struct efs_raft_host *h, uint8_t group,\n                           const uint8_t *cmd, uint32_t clen,\n                           struct efs_msg_raft_mkfs_reply *rep, int prefer_rid)\n{\n    struct timespec end;\n',
   'static int host_remote_cmd_impl_mr(struct efs_raft_host *h, uint8_t group,\n                           const uint8_t *cmd, uint32_t clen,\n                           struct efs_msg_raft_mkfs_reply *rep, int prefer_rid)\n{\n    struct timespec end;\n'),
  ('/* K205: the commands a forwarder may send again', FWD.replace('static int host_remote_cmd_impl(', 'static int host_remote_cmd_impl(', 1) + '/* K205: the commands a forwarder may send again'),
  ('static int host_wait_applied_mode(struct efs_raft_host *h, uint8_t group,\n                                  uint64_t idx, int *leader_hint, int own)\n{\n    struct timespec end;\n',
   'static int host_wait_applied_mode_mr(struct efs_raft_host *h, uint8_t group,\n                                  uint64_t idx, int *leader_hint, int own)\n{\n    struct timespec end;\n'),
  ('static int host_wait_applied(struct efs_raft_host *h, uint8_t group,\n                             uint64_t idx, int *leader_hint)\n{\n',
   WAIT + 'static int host_wait_applied(struct efs_raft_host *h, uint8_t group,\n                             uint64_t idx, int *leader_hint)\n{\n'),
  ('static int host_read_index(struct efs_raft_host *h,uint8_t group,int *hint)\n{\n    return read_proof_read(&h->rp,group,hint);\n}\n',
   'static int host_read_index(struct efs_raft_host *h,uint8_t group,int *hint)\n{\n    return read_proof_read(&h->rp,group,hint);\n}\n#define host_read_index(h,g,i) (mr_site=__func__, mr_line=__LINE__, host_read_index((h),(g),(i)))\n'),
  ('    return read_proof_read_pair(&h->rp,first,second,hint);\n}\n',
   '    return read_proof_read_pair(&h->rp,first,second,hint);\n}\n#define host_read_index_pair(h,a,b,i) (mr_site=__func__, mr_line=__LINE__, host_read_index_pair((h),(a),(b),(i)))\n'),
  ('static int host_propose_impl(struct efs_raft_host *h, uint8_t group,\n                        const uint8_t *cmd, uint32_t clen, uint64_t *idx,\n                        uint64_t *term, int *leader_hint, int local_only)\n{\n    EFS_METRIC_SCOPE(EM_PROPOSE);\n',
   'static int host_propose_impl_mr(struct efs_raft_host *h, uint8_t group,\n                        const uint8_t *cmd, uint32_t clen, uint64_t *idx,\n                        uint64_t *term, int *leader_hint, int local_only)\n{\n    EFS_METRIC_SCOPE(EM_PROPOSE);\n'),
  ('static int host_propose_hinted(struct efs_raft_host *h, uint8_t group, const uint8_t *cmd, uint32_t clen,\n                               uint64_t *idx, uint64_t *term, int *leader_hint, int local_only);\n',
   PROPOSE + 'static int host_propose_hinted(struct efs_raft_host *h, uint8_t group, const uint8_t *cmd, uint32_t clen,\n                               uint64_t *idx, uint64_t *term, int *leader_hint, int local_only);\n'),
  ('    host_verdict_read = 1;\n    return v->rc;\n',
   '    host_verdict_read = 1;\n    if (v->rc != EFS_OK)\n        mr_log("verdict idx=%llu rc=%d", (unsigned long long)idx, v->rc);\n    return v->rc;\n'),
  ('static void set_inode_rc(struct efs_msg_inode_reply *out, int rc, int leader_hint)\n{\n',
   'static void set_inode_rc(struct efs_msg_inode_reply *out, int rc, int leader_hint)\n{\n    if (rc != EFS_OK)\n        mr_log("inode-rc rc=%d hint=%d", rc, leader_hint);\n'),
  ('    if (!h->fin || !h->fin_running)\n        return;\n    pthread_mutex_lock(&h->fin_mu);\n    if (h->fin_n >= HOST_FIN_MAX) {\n',
   '    mr_log("fin-add retire_only=%d parts=%u", retire_only, (unsigned)p->n);\n    if (!h->fin || !h->fin_running)\n        return;\n    pthread_mutex_lock(&h->fin_mu);\n    if (h->fin_n >= HOST_FIN_MAX) {\n'),
  ('        int sync_rc=held ? host_report_release(c->host,held) : EFS_OK;\n',
   '        unsigned long long mr_t0 = mr_ns();\n        int sync_rc=held ? host_report_release(c->host,held) : EFS_OK;\n        if (held)\n            mr_log("fsync what=cohort entries=%u us=%llu", c->n, (mr_ns() - mr_t0) / 1000);\n'),
 ],
 'src/client/inode_rpc.c': [
  ('static int rpc_writer_retry_pause(unsigned attempt)\n{\n    unsigned delay',
   'static int rpc_writer_retry_pause(unsigned attempt)\n{\n    mr_log("client-pause attempt=%u", attempt);\n    unsigned delay'),
  ('static unsigned long long rpc_prof_now_us(void)', '#include "efs/mr_probe.h"\nstatic unsigned long long rpc_prof_now_us(void)'),
 ],
 'src/client/efs_fuse/main.c': [
  ('    g_fuse_se = fuse_session_new(&args, &session_ops, sizeof(session_ops), NULL);\n',
   '    fuse_set_log_func(mr_fuse_log);\n    g_fuse_se = fuse_session_new(&args, &session_ops, sizeof(session_ops), NULL);\n'),
  ('#include "../put_phase.h"\n',
   '#include "../put_phase.h"\n#include "efs/mr_probe.h"\n#include <stdarg.h>\n#include <stdio.h>\n'
   'static void mr_fuse_log(enum fuse_log_level level, const char *fmt, va_list ap)\n{\n    char b[400];\n    vsnprintf(b, sizeof(b), fmt, ap);\n'
   '    if (level == FUSE_LOG_DEBUG)\n        mr_log("fuse %s", b);\n    else\n        fputs(b, stderr);\n}\n'),
 ],
 'src/client/efs_fuse/namespace.c': [
  ('    if (set_m) {\n        rc = efs_client_utimens(ino, msec, nsec);\n',
   '    mr_log("setattr-times ino=%llu unpublished=%d", (unsigned long long)ino, efs_client_ino_has_unpublished_data(ino));\n    if (set_m) {\n        rc = efs_client_utimens(ino, msec, nsec);\n'),
  ('static int efs_fuse_truncate_run(fuse_ino_t ino, off_t size,\n',
   'static int efs_fuse_truncate_run(fuse_ino_t ino, off_t size,\n'),
 ],
 'src/client/efs_bench.c': [
  ('static int run_meta_bench(const char *seed, const char *export_name,\n', BENCH),
  ('    int any_fail = 0;\n    if (need_tree)\n',
   '    if (getenv("EFS_MR_OP"))\n        return mr_direct(getenv("EFS_MR_OP"), id);\n    int any_fail = 0;\n    if (need_tree)\n'),
 ],
}

tree = Path(sys.argv[1])
(tree / 'include/efs/mr_probe.h').write_text(HDR)
for rel, edits in EDITS.items():
    p = tree / rel
    s = p.read_text()
    for old, new in edits:
        assert s.count(old) == 1, (rel, s.count(old), old[:80])
        s = s.replace(old, new)
    if rel == 'src/client/efs_fuse/namespace.c':
        s = '#include "efs/mr_probe.h"\n' + s
    p.write_text(s)
print('probe applied to', tree)
