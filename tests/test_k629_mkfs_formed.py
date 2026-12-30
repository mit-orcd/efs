#!/usr/bin/env python3
"""K629: efs-mgmt raft-mkfs that meets the automatic formation is refused for a cluster that is formed. RED until fixed.

A request that reads `formed` unset takes the not-formed branch and polls host_formation_ready for up to 20 s. If the
automatic formation completes meanwhile, the promised state is gone, the poll never succeeds, `formed` is not read
again and the reply is EFS_ERR_UNFORMED. This compiles server_raft_host_mkfs itself (cut from raft_host.c) over stubs:
the first readiness look sets `formed` and answers not ready, as a formation completing between the two does.
Run by hand: python3 tests/test_k629_mkfs_formed.py"""
import subprocess
import tempfile
from pathlib import Path

SRC = (Path(__file__).resolve().parents[1] / 'src/server/raft_host.c').read_text()
a = SRC.index('void server_raft_host_mkfs(')
FUNC = SRC[a:SRC.index('\n}\n', a) + 3]

STUBS = r'''
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#define EFS_OK 0
enum { EFS_ERR_NOT_PRIMARY = -15, EFS_ERR_NET = -7, EFS_ERR_UNFORMED = -29 };
#define EFS_RAFT_GROUP_SHARD 0
#define EFS_RAFT_MAX_PEERS 64
#define EFS_FORMATION_MIN 3u
#define HOST_CAND_FRESH_US 3000000ull
#define EFS_MSG_RAFT_MKFS 1
#define EFS_MSG_RAFT_MKFS_REPLY 2
#define EFS_MEMBER_SEED 1
#define EFS_MEMBER_PROMISED 2
struct efs_msg_raft_mkfs_reply { int32_t rc, leader_hint; uint64_t index, salt; };
struct efs_membership { int count; };
struct efs_raft { int unused; };
struct store { struct { int state; struct efs_membership members; } mstore; };
struct efs_raft_host {
    int formed, n, raft_id, mb_force, mb_ncand;
    uint64_t salt, mb_cand_us[4];
    pthread_mutex_t mu, mb_mu;
    pthread_cond_t mb_cv;
    struct store *s;
    struct efs_membership members;
};
static struct efs_raft_host *g_host;
static int forms_during_look, never_forms, looks, proposed;
static int host_accepting(struct efs_raft_host *h) { (void)h; return 1; }
static int host_hosts(struct efs_raft_host *h, int g) { (void)h; (void)g; return 1; }
static uint32_t group_voters(int g, int n) { (void)g; (void)n; return 7; }
static int hosts_group(int r, uint32_t v) { (void)r; (void)v; return 0; }
static int host_inode_rpc_peer(struct efs_raft_host *h, int r, int t, const void *q, int l, int rt, void *o, size_t n)
{ (void)h; (void)r; (void)t; (void)q; (void)l; (void)rt; (void)o; (void)n; return -1; }
static uint64_t now_us_(void) { return 1; }
#define efs_telemetry_log(level, ...) fprintf(stderr, __VA_ARGS__)
#define usleep(us) ((void)0)
static int host_form(struct efs_raft_host *h, const struct efs_membership *w, int *hint)
{ proposed = w->count; *hint = 0; return h->formed ? EFS_OK : EFS_ERR_UNFORMED; }
static int host_formation_ready(struct efs_raft_host *h, struct efs_membership *w, char *missing, size_t cap)
{
    w->count = 7;  /* a candidate set that must never be proposed over a formed cluster */
    looks++;
    if (forms_during_look)
        h->formed = 1;  /* the automatic formation completes: no promised state from here on */
    snprintf(missing, cap, "no formation proposal yet");
    return 0;
}
static struct efs_raft *group_raft(struct efs_raft_host *h, int g) { (void)h; (void)g; return 0; }
static int efs_raft_leader_hint(struct efs_raft *r) { (void)r; return -1; }
static uint64_t efs_raft_applied(struct efs_raft *r) { (void)r; return 0; }
static uint64_t efs_raft_commit_index(struct efs_raft *r) { (void)r; return 0; }
'''

MAIN = r'''
static int call(int formed_at_entry, int during)
{
    static struct store s;
    struct efs_raft_host h = { .formed = formed_at_entry, .n = 4, .s = &s, .members = { 4 },
                               .mu = PTHREAD_MUTEX_INITIALIZER, .mb_mu = PTHREAD_MUTEX_INITIALIZER,
                               .mb_cv = PTHREAD_COND_INITIALIZER };
    struct efs_msg_raft_mkfs_reply out;
    forms_during_look = during;
    looks = 0;
    g_host = &h;
    server_raft_host_mkfs(&out);
    return out.rc;
}
int main(void)
{
    int formed = call(1, 0), never = call(0, 0), met = call(0, 1);
    printf("formed at entry: rc=%d\nnever formed: rc=%d\nformed during the wait: rc=%d after %d looks\n",
           formed, never, met, looks);
    /* K629: over a formed cluster only its own committed membership is proposed, never the waiting set */
    if (met == EFS_OK && proposed != 4) return 1;
    if (formed != EFS_OK || never != EFS_ERR_UNFORMED) return 2;
    return met == EFS_OK ? 0 : 1;
}
'''

with tempfile.TemporaryDirectory() as d:
    c, exe = Path(d) / 'k629.c', Path(d) / 'k629'
    c.write_text(STUBS + FUNC + MAIN)
    subprocess.run(['cc', '-std=gnu11', '-Wall', '-Wno-unused-function', '-o', str(exe), str(c), '-pthread'], check=True)
    r = subprocess.run([str(exe)], capture_output=True, text=True, timeout=60)
print(r.stdout.strip())
assert r.returncode != 2, 'a control case failed: the stubs no longer match server_raft_host_mkfs'
assert r.returncode == 0, 'K629: raft-mkfs refused a cluster that formed during its wait'
print('K629 raft-mkfs meets the automatic formation: PASS')
