#!/usr/bin/env python3
"""Add the fsync()/DATA_COMMIT timing probe to a SCRATCH copy of the tree
(never to src/ in Git). Page: docs/status/2026-12/fsync-data-commit-20261208.md

Usage: python3 probe.py <scratch-tree>     then: make all efsd

Client: one `FSC` line per fsync() on efs-fuse's stderr:
  FSC ino= tid=<caller thread> at=<CLOCK_REALTIME s at handler entry> pre=<before the flush> total= flush= report= commit= stripes= jobs= hist= other= rc=
      [n=<node> rtt= srv= wait=<roots waited> shared=<roots already asked> cov= join=
       send=<monotonic us> need=<newest PUT ACK to prove> tgt=<COMMIT target>]...
  (times in us; cov: an earlier successful COMMIT to the node was sent after
  every pending fragment's PUT ACK; join: one still in flight was.)
Server: the DATA_COMMIT reply carries the time spent waiting for root
barriers and the two root counts (a probe-only wire change).
"""
import pathlib, sys

tree = pathlib.Path(sys.argv[1])


def sub(path, old, new, count=1):
    p = tree / path
    s = p.read_text()
    assert s.count(old) == count, (path, old, s.count(old))
    p.write_text(s.replace(old, new))


sub('include/efs/protocol.h', '''    uint32_t history;     /* efs_data_commit_history entries that follow */
    uint32_t reserved;
};''', '''    uint32_t history;     /* efs_data_commit_history entries that follow */
    uint32_t reserved;
    uint32_t p_srv_us, p_waited, p_shared, p_pad;
};''')

# ---- server ----
sub('src/server/store.c', '''static uint64_t put_sync_commit_ask(struct put_sync_root *r)
{
    pthread_mutex_lock(&r->mu);''', '''static __thread uint32_t p_waited, p_shared;
void probe_commit_counts(uint32_t *w, uint32_t *s)
{
    *w = p_waited; *s = p_shared; p_waited = p_shared = 0;
}
static uint64_t put_sync_commit_ask(struct put_sync_root *r)
{
    pthread_mutex_lock(&r->mu);
    if (r->cur_frags || r->inflight_frags) {
        p_waited++;
        /* another waiter's barrier: already asked for, or already running */
        if (r->cur_frags ? r->want_now : 1) p_shared++;
    }''')
sub('src/server/handler.c', '''            if (reply.head.rc == EFS_OK)
                reply.head.rc = server_put_sync_commit(g_server, &reply.head.roots);''', '''            if (reply.head.rc == EFS_OK) {
                struct timespec a, b;
                clock_gettime(CLOCK_MONOTONIC, &a);
                reply.head.rc = server_put_sync_commit(g_server, &reply.head.roots);
                clock_gettime(CLOCK_MONOTONIC, &b);
                reply.head.p_srv_us = (uint32_t)((b.tv_sec - a.tv_sec) * 1000000 +
                                                 (b.tv_nsec - a.tv_nsec) / 1000);
                extern void probe_commit_counts(uint32_t *, uint32_t *);
                probe_commit_counts(&reply.head.p_waited, &reply.head.p_shared);
            }''')

# ---- client: flush / REPORT split ----
sub('src/client/efs_fuse/append.c', '''    if(profile)t2=stats_now_ms();
    rc = efs_dcache_flush_ino(ino);''', '''    if(profile)t2=stats_now_ms();
    rc = efs_dcache_flush_ino(ino);
    uint64_t p_r0 = probe_us();''')
sub('src/client/efs_fuse/append.c', '''        rc = efs_client_report_dirty_ino(ino, 1);
    append_unlock(ino);
    if(profile) {''', '''        rc = efs_client_report_dirty_ino(ino, 1);
    probe_report_us += probe_us() - p_r0;
    append_unlock(ino);
    if(profile) {''')
(tree / 'src/client/probe_fsc.h').write_text('''#include <stdint.h>
#include <time.h>
static inline uint64_t probe_us(void)
{
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return (uint64_t)t.tv_sec * 1000000 + t.tv_nsec / 1000;
}
extern __thread uint64_t probe_report_us, probe_entry_us;
extern __thread int probe_tid;
extern __thread struct timespec probe_entry_at;
extern __thread char probe_commit_line[2048];
extern __thread unsigned probe_stripes, probe_jobs, probe_hist, probe_other;
''')
for f in ('src/client/efs_fuse/append.c', 'src/client/efs_fuse/write.c',
          'src/client/efs_fuse/ll_run.c', 'src/client/data_commit.c'):
    p = tree / f
    s = p.read_text()
    i = s.index('#include ')
    inc = '#include "probe_fsc.h"\n' if f.endswith('data_commit.c') else '#include "../probe_fsc.h"\n'
    p.write_text(s[:i] + inc + s[i:])

# ---- client: COMMIT jobs ----
sub('src/client/data_commit.c', '''static pthread_mutex_t commit_mu = PTHREAD_MUTEX_INITIALIZER;''', '''static pthread_mutex_t commit_mu = PTHREAD_MUTEX_INITIALIZER;
__thread uint64_t probe_report_us, probe_entry_us;
__thread int probe_tid;
__thread struct timespec probe_entry_at;
__thread char probe_commit_line[2048];
__thread unsigned probe_stripes, probe_jobs, probe_hist, probe_other;
static uint64_t p_proven[64], p_flying[64]; /* under commit_mu: highest COMMIT target */''')
sub('src/client/data_commit.c', '''    uint32_t nhist;
};''', '''    uint32_t nhist;
    uint64_t p_rtt;
    uint32_t p_srv, p_waited, p_shared;
    int p_cov, p_join;
    uint64_t p_send, p_need;
};''')
sub('src/client/data_commit.c', '''            int sent = efs_conn_send_msg(conn, EFS_MSG_DATA_COMMIT, NULL, 0);''', '''            uint64_t p_t0 = j->p_send = probe_us();
            int sent = efs_conn_send_msg(conn, EFS_MSG_DATA_COMMIT, NULL, 0);''')
sub('src/client/data_commit.c', '''                    j->epoch = r->boot_epoch;
                } else {''', '''                    j->epoch = r->boot_epoch;
                    j->p_rtt = probe_us() - p_t0;
                    j->p_srv = r->p_srv_us;
                    j->p_waited = r->p_waited;
                    j->p_shared = r->p_shared;
                } else {''')
sub('src/client/data_commit.c', '''    efs_client_rpc_set_deadline_ms(saved);
    pthread_mutex_lock(&j->group->mu);''', '''    efs_client_rpc_set_deadline_ms(saved);
    pthread_mutex_lock(&commit_mu);
    if (j->rc == EFS_OK && j->target > p_proven[j->node]) p_proven[j->node] = j->target;
    pthread_mutex_unlock(&commit_mu);
    pthread_mutex_lock(&j->group->mu);''')
sub('src/client/data_commit.c', '''        jobs[n] = (struct commit_job){ .node = node, .target = target[node],
                                       .deadline = deadline, .rc = EFS_ERR_NET, .group = &group };''', '''        jobs[n] = (struct commit_job){ .node = node, .target = target[node],
                                       .deadline = deadline, .rc = EFS_ERR_NET, .group = &group };
        {
            uint64_t mine = 0; /* the newest PUT ACK this call needs proven */
            for (uint32_t k = 0; k < ns; k++)
                for (int i = 0; i < EFS_NUM_FRAGMENTS; i++)
                    if (snap[k].state[i] == FRAG_PENDING && snap[k].nodes[i] == node &&
                        snap[k].seq[i] > mine)
                        mine = snap[k].seq[i];
            pthread_mutex_lock(&commit_mu);
            jobs[n].p_need = mine;
            jobs[n].p_cov = mine <= p_proven[node];
            jobs[n].p_join = !jobs[n].p_cov && mine <= p_flying[node];
            if (target[node] > p_flying[node]) p_flying[node] = target[node];
            pthread_mutex_unlock(&commit_mu);
        }''')
sub('src/client/data_commit.c', '''    for (int i = 0; i < n; i++)
        free(jobs[i].hist);
    pthread_mutex_destroy(&group.mu);
    if (marked > 8)''', '''    probe_stripes = ns;
    probe_jobs = (unsigned)n;
    probe_hist = by_history;
    {
        size_t at = 0;
        for (int i = 0; i < n && at < sizeof(probe_commit_line) - 128; i++)
            at += (size_t)snprintf(probe_commit_line + at, sizeof(probe_commit_line) - at,
                " n=%u rtt=%llu srv=%u wait=%u shared=%u cov=%d join=%d send=%llu need=%llu tgt=%llu",
                (unsigned)jobs[i].node, (unsigned long long)jobs[i].p_rtt, jobs[i].p_srv,
                jobs[i].p_waited, jobs[i].p_shared, jobs[i].p_cov, jobs[i].p_join,
                (unsigned long long)jobs[i].p_send, (unsigned long long)jobs[i].p_need,
                (unsigned long long)jobs[i].target);
    }
    for (int i = 0; i < n; i++)
        free(jobs[i].hist);
    pthread_mutex_destroy(&group.mu);
    if (marked > 8)''')
sub('src/client/data_commit.c', '''                snap[k].ino = 0; /* proven and retired by another fsync */''', '''                snap[k].ino = 0; /* proven and retired by another fsync */
                probe_other++;''')

# ---- client: one line per fsync ----
sub('src/client/efs_fuse/ll_run.c', '''    t_req = req;
    rc = efs_fuse_fsync_ino(ino, datasync, fi);''', '''    t_req = req;
    probe_tid = fuse_req_ctx(req)->pid;
    rc = efs_fuse_fsync_ino(ino, datasync, fi);''')
sub('src/client/efs_fuse/write.c', '''    /* K171: one record for the flush and the proof, so one cancel ends both. */''', '''    probe_entry_us = probe_us();
    clock_gettime(CLOCK_REALTIME, &probe_entry_at);
    /* K171: one record for the flush and the proof, so one cancel ends both. */''')
sub('src/client/efs_fuse/write.c', '''    t0 = stats_now_ms();
    efs_ino_t file = efs_file_ino(fi, (efs_ino_t)ino);''', '''    t0 = stats_now_ms();
    uint64_t p0 = probe_us(), p1, p2;
    probe_report_us = 0;
    probe_commit_line[0] = 0;
    probe_stripes = probe_jobs = probe_hist = probe_other = 0;
    efs_ino_t file = efs_file_ino(fi, (efs_ino_t)ino);''')
sub('src/client/efs_fuse/write.c', '''    rc = efs_file_sync_error(fi, file, was_stalled, rc);
    /* Published is not durable''', '''    rc = efs_file_sync_error(fi, file, was_stalled, rc);
    p1 = probe_us();
    /* Published is not durable''')
sub('src/client/efs_fuse/write.c', '''    t1 = stats_now_ms();
    if (rc == EFS_ERR_QUOTA) {
        efs_fuse_log_err("fsync", rc, ino, 0, 0, NULL);''', '''    t1 = stats_now_ms();
    p2 = probe_us();
    if (!strcmp(caller, "fsync"))
        fprintf(stderr, "FSC ino=%llu tid=%d at=%lld.%06ld pre=%llu total=%llu flush=%llu report=%llu commit=%llu "
                "stripes=%u jobs=%u hist=%u other=%u rc=%d%s\\n", (unsigned long long)file,
                probe_tid, (long long)probe_entry_at.tv_sec, probe_entry_at.tv_nsec / 1000,
                (unsigned long long)(p0 - probe_entry_us), (unsigned long long)(p2 - probe_entry_us),
                (unsigned long long)(p1 - p0 - probe_report_us),
                (unsigned long long)probe_report_us, (unsigned long long)(p2 - p1),
                probe_stripes, probe_jobs, probe_hist, probe_other, rc, probe_commit_line);
    if (rc == EFS_ERR_QUOTA) {
        efs_fuse_log_err("fsync", rc, ino, 0, 0, NULL);''')
print('probe applied to', tree)
