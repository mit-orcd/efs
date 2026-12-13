#!/usr/bin/env python3
"""K383: recovery's degraded-mark check and mark writes (chunk and packed segment) are forwarded on 4+ members. A forward whose
connection drops must be retried; a local KV read error, or the peer's own EFS_ERR_IO, still ends the
mark in FAILED. Sliced from the real sources: rv_mark and its transient test (recovery.c), the check and
mark wrappers, host_bg_propose, pack_propose and submit's DEGRADED_CHECK block (raft_host.c), and the
segment mark down to it (segment_rebuild.c). Stubbed: host_remote_cmd
(a dropped connection is its return of IO with the reply still zeroed, as host_rpc_submit leaves it)."""
import os, shutil, subprocess, sys, tempfile, shlex
from pathlib import Path

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / 'tests'))
from sanitize_env import cflags, timeout

recovery = (root / 'src/server/recovery.c').read_text()
segment = (root / 'src/server/segment_rebuild.c').read_text()
host = (root / 'src/server/raft_host.c').read_text()


def cut(src, start, end):
    a = src.index(start)
    return src[a:src.index(end, a + len(start))]


code = r'''
#include <assert.h>
#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "efs/meta_apply.h"
#include "efs/meta_cmd.h"
#include "efs/pack_mapping.h"
#include "efs/protocol.h"
struct efs_raft;
struct efs_raft_host { pthread_mutex_t mu; int running; };
static struct efs_raft_host the_host = {PTHREAD_MUTEX_INITIALIZER, 1}, *g_host = &the_host;

/* the script of one scenario */
static int hosted, local_rc, peer_rc, drop_check, drop_mark, have_mark;
static int failed, waits, checks, marks, seg_bit;

static void server_degraded_mark_encode(uint8_t *m, const struct efs_meta_degraded *d)
{ (void)d; memset(m, 0, EFS_REBUILD_MARK_LEN); }
static int server_degraded_mark_decode(const uint8_t *m, struct efs_meta_degraded *d)
{ (void)m; memset(d, 0, sizeof(*d)); return EFS_OK; }
static uint8_t degraded_mark_group(const struct efs_meta_degraded *d) { (void)d; return 2; }
static int host_hosts(struct efs_raft_host *h, uint8_t g) { (void)h; (void)g; return hosted; }
static int host_degraded_check(struct efs_raft_host *h, const uint8_t *cmd, uint32_t clen, uint8_t g, int *hint)
{ (void)h; (void)cmd; (void)clen; (void)g; (void)hint; return local_rc; }
static int host_remote_cmd(struct efs_raft_host *h, uint8_t g, const uint8_t *cmd, uint32_t clen,
                           struct efs_msg_raft_mkfs_reply *rep, int prefer)
{
    (void)h; (void)g; (void)clen; (void)prefer;
    memset(rep, 0, sizeof(*rep));
    rep->leader_hint = -1;
    int check = cmd[0] == EFS_MD_REQ_DEGRADED_CHECK;
    if (cmd[0] == EFS_MD_CMD_PACK_DEGRADED) seg_bit = 1; /* applied only if the reply below is OK */
    int *drop = check ? &drop_check : &drop_mark;
    check ? checks++ : marks++;
    if (*drop) { (*drop)--; seg_bit &= 2; return EFS_ERR_IO; }
    rep->rc = peer_rc ? peer_rc : check ? (have_mark ? EFS_OK : EFS_ERR_NOT_FOUND) : EFS_OK;
    if (seg_bit == 1) seg_bit = rep->rc == EFS_OK ? 2 : 0;
    return rep->rc;
}
/* this member neither hosts a replica of the mark's group nor leads it */
static struct efs_raft *group_raft(struct efs_raft_host *h, uint8_t g) { (void)h; (void)g; return NULL; }
#define EFS_RAFT_LEADER 1
#define efs_raft_role(r) 0
#define efs_raft_leader(r) (-1)
static int host_group_retired(struct efs_raft_host *h, uint8_t g) { (void)h; (void)g; return 0; }
static int host_propose_hinted(struct efs_raft_host *h, uint8_t g, const uint8_t *c, uint32_t n,
                               uint64_t *i, uint64_t *t, void *x, int y)
{ (void)h; (void)g; (void)c; (void)n; (void)i; (void)t; (void)x; (void)y; abort(); }
static int host_wait_settled(struct efs_raft_host *h, uint8_t g, uint64_t i, uint64_t t, void *x)
{ (void)h; (void)g; (void)i; (void)t; (void)x; abort(); }
#define host_wait_verdict host_wait_settled
static int host_wait_applied_own(struct efs_raft_host *h, uint8_t g, uint64_t i, void *x)
{ (void)h; (void)g; (void)i; (void)x; return EFS_OK; }
static int host_bg_propose(struct efs_raft_host *h, uint8_t group, const uint8_t *cmd, uint32_t clen, int verdict);
''' + cut(host, 'static int host_bg_propose(struct efs_raft_host *h, uint8_t group,\n                           const uint8_t *cmd, uint32_t clen, int verdict)\n{',
          'static int host_gc_propose(') + r'''
/* server_raft_host_submit, its DEGRADED_CHECK block only */
static void server_raft_host_submit(const uint8_t *payload, uint32_t plen, struct efs_msg_raft_mkfs_reply *out)
{
    struct efs_raft_host *h = g_host;
    const uint8_t *cmd = payload + 1;
    uint32_t clen = plen - 1;
    uint8_t group = payload[0];
    int hint = -1, rc;
    memset(out, 0, sizeof(*out));
''' + cut(host, '    if(clen && cmd[0]==EFS_MD_REQ_DEGRADED_CHECK) {', '    if(clen && cmd[0]==EFS_MD_REQ_PUT_ORPHAN_PROOF) {') + r'''
}
''' + cut(host, 'int server_raft_host_degraded_check(', 'static int host_degraded_check(') \
    + cut(host, 'int server_raft_host_recovery_mark(', '/* W64') \
    + cut(host, 'int server_raft_host_pack_propose(', '/* Keep fresh metadata proofs') \
    + cut(segment, 'static void sr_put64(', 'static uint32_t sr_get32(') \
    + cut(segment, 'static int sr_propose(', '/* Mark fragment fi of a segment') + r'''
''' + cut(recovery, 'struct rv_seg {', '\n};') + r'''
};
static struct { pthread_mutex_t mu; uint64_t forward_logged_ms; struct rv_seg *segs; uint32_t nsegs, capsegs; struct efs_recovery_stats st; struct efs_meta_degraded *marks;
                uint32_t nmarks, capmarks; } rv = {.mu = PTHREAD_MUTEX_INITIALIZER};
#define RV_ADD(field, n) do { pthread_mutex_lock(&rv.mu); rv.st.field += (n); pthread_mutex_unlock(&rv.mu); } while (0)
#define RV_RETRY_MS 500u
#define rv_fail(...) (failed++, -1)
#define rv_reason(...) ((void)0)
#define rv_now_ms() 1u
#define RV_FORWARD_LOG_MS 10000u
#define efs_telemetry_log(...) ((void)0)
#define server_fault_crash_point(p) ((void)0)
static int server_put_sync_void_all(const char *w) { (void)w; return EFS_OK; }
static int rv_wait(unsigned ms) { (void)ms; return ++waits > 20; } /* a stuck retry ends the scenario */
static int rv_grow(void **a, uint32_t n, uint32_t *cap, size_t one)
{ if (n < *cap) return 0; void *p = realloc(*a, (n + 8) * one); if (!p) return -1; *a = p; *cap = n + 8; return 0; }
''' + cut(recovery, 'static int rv_transient(int rc)', 'static int rv_fail(') \
    + cut(recovery, 'static int rv_note_mark(', '/* Is this store\'s fragment') + r'''
/* the segment's row as this member reads it: the mark is there once a forward was answered OK */
static int rv_seg_state(const struct rv_seg *g, uint32_t *mask)
{ *mask = seg_bit == 2 ? 1u << g->fi : 0; return EFS_OK; }
#define rv_seg_unrecoverable(g, m, l) ((void)0)
''' + cut(recovery, 'static int rv_seg_mark(', '/* A packed segment fragment the metadata places here') + r'''
static int bad;
static void run(const char *name, int want_rc, int want_failed, uint64_t want_already, uint64_t want_marked)
{
    uint64_t dropped = drop_check + drop_mark;
    struct efs_meta_degraded d = {0};
    d.missing_mask = 1;
    memset(&rv.st, 0, sizeof(rv.st));
    failed = waits = 0;
    int rc = rv_mark(&d, 0);
    int ok = rc == want_rc && failed == want_failed && rv.st.already_marked == want_already &&
             rv.st.marked == want_marked && rv.st.forward_failures == dropped;
    printf("%s: %s: rc %d, %s, already_marked %llu, marked %llu, retries %d\n", ok ? "PASS" : "FAIL", name,
           rc, failed ? "FAILED" : "running", (unsigned long long)rv.st.already_marked,
           (unsigned long long)rv.st.marked, waits);
    bad += !ok;
    hosted = local_rc = peer_rc = drop_check = drop_mark = have_mark = 0;
}
static void run_segment(const char *name, int want_rc, int want_failed)
{
    struct rv_seg g = {.group = 2, .fi = 0, .id = 7, .gen = 1};
    memset(&rv.st, 0, sizeof(rv.st));
    failed = waits = seg_bit = 0;
    uint64_t dropped = drop_mark;
    int rc = rv_seg_mark(&g);
    int ok = rc == want_rc && failed == want_failed && rv.st.segments_marked == !want_failed &&
             rv.st.forward_failures == dropped;
    printf("%s: %s: rc %d, %s, segments marked %llu\n", ok ? "PASS" : "FAIL", name, rc,
           failed ? "FAILED" : "running", (unsigned long long)rv.st.segments_marked);
    bad += !ok;
    peer_rc = drop_mark = 0;
}
int main(void)
{
    have_mark = 1; drop_check = 1;
    run("connection drops during the forwarded check", 0, 0, 1, 0);
    drop_mark = 1;
    run("connection drops during the forwarded mark", 0, 0, 0, 1);
    hosted = 1; local_rc = EFS_ERR_IO;
    run("local KV read error in the check", -1, 1, 0, 0);
    peer_rc = EFS_ERR_IO;
    run("the peer answers EFS_ERR_IO", -1, 1, 0, 0);
    drop_mark = 1;
    run_segment("connection drops during the forwarded segment mark", 0, 0);
    peer_rc = EFS_ERR_IO;
    run_segment("the peer answers EFS_ERR_IO to the segment mark", -1, 1);
    drop_mark = 1; /* any other sender of a segment mark keeps IO */
    int other = server_segment_mark_commit(2, 7, 1, 0, 0);
    printf("%s: a dropped segment mark that is not recovery's: rc %d\n", other == EFS_ERR_IO ? "PASS" : "FAIL", other);
    bad += other != EFS_ERR_IO;
    free(rv.marks);
    free(rv.segs);
    return bad != 0;
}
'''

d = Path(tempfile.mkdtemp(prefix='efs-k383-'))
try:
    (d / 't.c').write_text(code)
    cc = shlex.split(os.environ.get('CC', 'cc'))
    subprocess.run(cc + ['-std=gnu11', '-D_GNU_SOURCE', '-g', '-I' + str(root / 'include'),
                         '-I' + str(root / 'src/common')] + cflags() + [str(d / 't.c'), '-lpthread', '-o', str(d / 't')],
                   check=True)
    sys.exit(subprocess.run([str(d / 't')], timeout=timeout(30)).returncode)
finally:
    shutil.rmtree(d)
