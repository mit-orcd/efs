#!/usr/bin/env python3
"""A runtime attach whose check fails never shows a reader a core that goes away.

Compiles attach_replica and host_store_failed (raft_host.c) over stubs. A read thread that does not hold h->mu runs
host_store_failed() while the attach is inside each check; a failed check then frees the core. Red: the group was
published (hosted) before the checks, so the reader held the freed core. Also: a failed check leaves nothing hosted.
"""
import subprocess, tempfile
from pathlib import Path

import csrc
from sanitize_env import cflags

s = csrc.module('raft_host')


def cut(head):
    i = s.index(head)
    return s[i:s.index('\n}\n', i) + 3]


fn = cut('static int host_store_failed(const') + cut('static int attach_replica(')

C = r'''
#include <pthread.h>
#include <semaphore.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <fcntl.h>
#include <unistd.h>
#include "efs/common.h"
#include "efs/kv_lsm.h"
#include "efs/raft.h"
#define HOST_NGROUPS 2
#define HOST_ELECT_BASE 1
#define HOST_HB_TICKS 1
struct efs_raft { int failed; };
struct efs_raft_host;
struct host_group {
    uint8_t group; struct efs_raft *r; int hosted, halt_txn; uint32_t voters; uint64_t applied_saved;
    struct efs_raft_host *host;
};
struct efs_raft_host {
    struct host_group g[HOST_NGROUPS]; void *disk; struct efs_kv *kv; int raft_id, n, gv; uint64_t boot_id, salt;
};
static struct efs_raft_host host;
static int fail_at, freed, stale, told;
#define efs_telemetry_log(m, ...) (told += !!strstr(#__VA_ARGS__, "restart this server"))
static sem_t *entered, *release;
static pthread_t reader;
static int reading;
static int host_store_failed(const struct efs_raft_host *h);
static void *read_thread(void *a) { (void)a; host_store_failed(&host); sem_post(entered); return NULL; }
/* every check runs this: one reader goes as far as it can while the check is running */
static void check_point(void)
{
    if (reading)
        return;
    reading = 1;
    pthread_create(&reader, NULL, read_thread, NULL);
    sem_wait(entered); /* the reader is holding the core, or it is done */
}
int efs_raft_apply_failed(const struct efs_raft *r)
{
    sem_post(entered);
    sem_wait(release);
    if (__atomic_load_n(&freed, __ATOMIC_ACQUIRE))
        stale = 1;
    else
        (void)r->failed;
    return 0;
}
static void *efs_raft_disk_group_stub(void) { return &host; }
#define efs_raft_disk_group(d, g) efs_raft_disk_group_stub()
struct efs_raft *efs_raft_new(const struct efs_raft_cfg *c) { (void)c; return calloc(1, sizeof(struct efs_raft)); }
void efs_raft_free(struct efs_raft *r) { if (!r) return; __atomic_store_n(&freed, 1, __ATOMIC_RELEASE); free(r); }
#define efs_kv_lsm_stats(k, st) (EFS_ERR_IO)
#define efs_kv_lsm_mem_budget(a, b) 0
#define efs_kv_lsm_damaged(k) 0 /* K549: the startup halt has its own daemon test */
#define host_store_damaged(g, w) ((void)0)
#define efs_raft_unapplied_cap(b) 1
#define efs_raft_set_max_unapplied(r, c) ((void)0)
#define efs_raft_arm_durable(r) ((void)0)
#define efs_raft_voters(r) 7u
#define efs_raft_restore_applied(r, i) (check_point(), fail_at == 2 ? EFS_ERR_IO : EFS_OK)
#define efs_raft_applied(r) (fail_at == 3 ? 0u : 5u)
static int load_applied(struct efs_raft_host *h, int gi, uint64_t *idx)
{ (void)h; (void)gi; *idx = 5; check_point(); return fail_at == 1 ? EFS_ERR_IO : EFS_OK; }
static int snap_import_mark_load(struct efs_raft_host *h, struct host_group *g)
{ (void)h; (void)g; check_point(); return fail_at == 4 ? EFS_ERR_IO : EFS_OK; }
#define host_publish_view(v, i, r) ((void)0)
static void *host_send, *host_send_ready, *host_beat_retract, *host_receive_persist, *host_apply, *host_snap_open,
    *host_snap_read, *host_snap_close, *host_snap_chunk, *host_snap_barrier;
@FN@
int main(void)
{
    static const char *what[] = {"none", "load_applied", "restore_applied", "applied behind", "import mark"};
    int bad = 0;
    char a[64], b[64];
    snprintf(a, sizeof(a), "/efs-attach-a-%ld", (long)getpid());
    snprintf(b, sizeof(b), "/efs-attach-b-%ld", (long)getpid());
    entered = sem_open(a, O_CREAT, 0600, 0);
    release = sem_open(b, O_CREAT, 0600, 0);
    sem_unlink(a);
    sem_unlink(b);
    host.disk = &host;
    for (fail_at = 0; fail_at <= 4; fail_at++) {
        memset(host.g, 0, sizeof(host.g));
        freed = stale = reading = told = 0;
        int rc = attach_replica(&host, 0, 7);
        sem_post(release); /* the reader, if it holds the core, looks at it now */
        pthread_join(reader, NULL);
        while (!sem_trywait(entered) || !sem_trywait(release))
            ;
        struct host_group *g = &host.g[0];
        if (stale) { printf("FAIL %s: a reader held a core that the failed attach freed\n", what[fail_at]); bad = 1; }
        if (fail_at && (rc == EFS_OK || g->hosted || g->r || g->voters)) {
            printf("FAIL %s: rc=%d hosted=%d core=%d voters=%u after the failed attach\n", what[fail_at], rc, g->hosted,
                   g->r != NULL, g->voters);
            bad = 1;
        }
        if (told != !!fail_at) { printf("FAIL %s: %d restart lines\n", what[fail_at], told); bad = 1; }
        if (!fail_at && (rc != EFS_OK || !g->hosted || !g->r || g->voters != 7)) {
            printf("FAIL good attach: rc=%d hosted=%d voters=%u\n", rc, g->hosted, g->voters);
            bad = 1;
        }
        if (g->r)
            free(g->r);
    }
    if (!bad)
        puts("K545 attach: no reader sees a core of a failed attach PASS");
    return bad;
}
'''
with tempfile.TemporaryDirectory() as t:
    t = Path(t)
    (t / 't.c').write_text(C.replace('@FN@', fn))
    subprocess.run(['cc', '-std=gnu11', '-D_GNU_SOURCE', '-w', *cflags(), f'-I{csrc.root / "include"}', str(t / 't.c'),
                    '-o', str(t / 't'), '-lpthread'], check=True)
    raise SystemExit(subprocess.run([str(t / 't')], timeout=60).returncode)
