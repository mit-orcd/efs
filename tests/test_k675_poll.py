#!/usr/bin/env python3
"""K675: a mount's parked recall request learns of the fence (src/server/raft_host.c), cut out of the source.

A fence's refusal applied after the request's check of the refusal row and before it parks, or while it is parked (also
for two mounts at once), answers FENCED at once; a refusal row that cannot be read fails the request."""
import os, re, subprocess, sys, tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'tests'))
from sanitize_env import cflags, wrap
SRC = (ROOT / 'src/server/raft_host.c').read_text()
a = SRC.index('static pthread_mutex_t deleg_park_mu')
b = SRC.index('\n}\n', SRC.index('static int host_delegation_poll(')) + 3
park = SRC[a:b]
apply_case = re.search(r'    case EFS_MD_SESS_FENCE_LOC: \{.*?\n    \}\n', SRC, re.S).group(0)
# What applying the refusal does: the counter the apply moves, then the pump's publisher after the cycle. Before K675
# the apply does nothing. K675_WAKE=kick: the mount's own kick instead, which holds one mount and is lost when early.
bump = re.search(r'__atomic_add_fetch\(&deleg_refusals[^;]*;', apply_case)
woken = 'host_delegation_wake(0)'
if os.environ.get('K675_WAKE') == 'kick':
    bump, woken = None, 'host_delegation_kick(id)'
bump = bump[0] if bump else ''

PROGRAM = r'''
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>
typedef uint64_t efs_ino_t;
struct efs_opid { uint8_t client_uuid[16]; uint32_t session_epoch; uint64_t seq; };
struct efs_raft_host { void *kv; };
#define EFS_OK 0
#define EFS_ERR_IO (-2)
#define EFS_ERR_BUSY (-3)
#define EFS_ERR_FENCED (-4)
#define EFS_SESSION_BITS 4096
#define EFS_RAFT_GROUP_SHARD 0
#define HOST_DELEGATION_PARK_MS 900
static uint64_t deleg_refusals;
static uint8_t efs_raft_shard_group(uint32_t s) { (void)s; return EFS_RAFT_GROUP_SHARD; }
static int host_accepting(struct efs_raft_host *h) { (void)h; return 1; }
static int host_hosts(struct efs_raft_host *h, uint8_t g) { (void)h; (void)g; return 1; }
static uint64_t efs_delegation_changes(void) { return 0; }
static int row = EFS_ERR_BUSY, rows_read, refuse_at_first_read; /* row: what the refusal row says */
static const struct efs_opid *who;
static int efs_session_cleanup_floor(void *kv, uint32_t shard, const uint8_t *uuid, uint32_t epoch)
{ (void)kv; (void)shard; (void)uuid; (void)epoch; return __atomic_load_n(&row, __ATOMIC_ACQUIRE); }
static void apply(const struct efs_opid *id);
static int efs_delegation_next(void *kv, int g, const struct efs_opid *id, efs_ino_t *file, uint64_t *gen)
{
    (void)kv; (void)g; (void)gen;
    *file = 0;
    __atomic_add_fetch(&rows_read, 1, __ATOMIC_ACQ_REL);
    if (refuse_at_first_read) { /* after the check, before the park */
        refuse_at_first_read = 0;
        apply(id);
    }
    return EFS_OK;
}
''' + park + r'''
static void apply(const struct efs_opid *id)
{
    (void)id;
    __atomic_store_n(&row, EFS_OK, __ATOMIC_RELEASE);
    ''' + bump + r'''
    ''' + woken + r''';
}
static double now(void) { struct timespec t; clock_gettime(CLOCK_MONOTONIC, &t); return t.tv_sec + t.tv_nsec / 1e9; }
static struct efs_raft_host host;
struct poll { struct efs_opid id; int rc; double took; };
static void *run(void *arg)
{
    struct poll *p = arg;
    efs_ino_t file = 0;
    uint64_t gen = 0, seen = host_delegation_published();
    double t = now();
    p->rc = host_delegation_poll(&host, EFS_RAFT_GROUP_SHARD, &p->id, &seen, 1, &file, &gen);
    p->took = now() - t;
    return NULL;
}
static int check(const char *name, int ok, int rc, double took)
{
    printf("%s: %s (rc %d, %.1f s)\n", ok ? "PASS" : "FAIL", name, rc, took);
    return !ok;
}
int main(void)
{
    int bad = 0;
    struct poll p = {.id = {.client_uuid = {1}, .session_epoch = 1, .seq = 1}};
    refuse_at_first_read = 1;
    run(&p);
    bad += check("refused between the check and the park", p.rc == EFS_ERR_FENCED && p.took < 0.5, p.rc, p.took);

    row = EFS_ERR_BUSY;
    rows_read = 0;
    struct poll two[2] = {p, {.id = {.client_uuid = {2}, .session_epoch = 1, .seq = 1}}};
    pthread_t t[2];
    for (int i = 0; i < 2; i++)
        pthread_create(&t[i], NULL, run, &two[i]);
    while (__atomic_load_n(&rows_read, __ATOMIC_ACQUIRE) < 2)
        usleep(1000);
    usleep(100000);
    __atomic_store_n(&row, EFS_OK, __ATOMIC_RELEASE);
    for (int i = 0; i < 2; i++) { /* each mount's session is fenced by a command of its own */
        struct efs_opid *id = &two[i].id;
        (void)id;
        ''' + bump + r'''
        ''' + woken + r''';
    }
    for (int i = 0; i < 2; i++) {
        pthread_join(t[i], NULL);
        bad += check("refused while parked, two mounts", two[i].rc == EFS_ERR_FENCED && two[i].took < 0.5,
                     two[i].rc, two[i].took);
    }

    row = EFS_ERR_IO;
    rows_read = 0;
    struct efs_opid id = p.id;
    efs_ino_t file = 0;
    uint64_t gen = 0, seen = host_delegation_published();
    int rc = host_delegation_poll(&host, EFS_RAFT_GROUP_SHARD, &id, &seen, 0, &file, &gen);
    bad += check("unreadable refusal row fails the request", rc == EFS_ERR_IO && !rows_read, rc, 0);

    row = EFS_ERR_BUSY;
    rc = host_delegation_poll(&host, EFS_RAFT_GROUP_SHARD, &id, &seen, 0, &file, &gen);
    bad += check("no refusal: answered", rc == EFS_OK, rc, 0);
    return bad != 0;
}
'''

with tempfile.TemporaryDirectory() as tmp:
    src, exe = Path(tmp, 't.c'), Path(tmp, 't')
    src.write_text(PROGRAM)
    cc = os.environ.get('CC', 'cc')
    subprocess.run([cc, '-std=gnu11', '-O1', '-pthread', *cflags(), '-o', str(exe), str(src)], check=True)
    rc = subprocess.run(wrap() + [str(exe)]).returncode
sys.exit(1 if rc else 0)
