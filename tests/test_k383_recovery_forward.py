#!/usr/bin/env python3
"""K383: recovery's degraded-mark check and mark writes (chunk and packed segment) are forwarded on 4+ members. A forward whose
connection drops must be retried; a local KV read error, or the peer's own EFS_ERR_IO, still ends the
mark in FAILED. Sliced from the real sources: rv_mark and its transient test (recovery.c), the check and
mark wrappers, host_bg_propose, pack_propose and submit's DEGRADED_CHECK block (raft_host.c), and the
segment mark down to it (segment_rebuild.c). Also extracted: the chunk encoder from put_upload.c. Decode, routing, application,
segment state, wait, failure and host_remote_cmd are simulated
(a dropped connection is its return of IO with the reply still zeroed, as host_rpc_submit leaves it)."""
import os, shutil, subprocess, sys, tempfile, shlex
from pathlib import Path

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / 'tests'))
from sanitize_env import cflags, timeout

upload = (root / 'src/server/put_upload.c').read_text()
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


#include "efs/put_upload.h"
''' + cut(upload, 'static void put_wr64(', 'static uint64_t put_rd64(') \
    + cut(upload, 'void server_degraded_mark_encode(', 'int server_degraded_mark_decode(') + r'''
/* One fixed target per kind. Compare independently constructed wire images
 * before allowing the simulated peer to change its state. */
static const struct efs_meta_degraded chunk = {
    .ino = 42, .inode_gen = 3, .object_gen = 9, .chunk_index = 4, .lane = 1,
    .missing_mask = 2, .nodes = {1, 3, 4}, .checksums = {{11}, {22}, {33}}
};
static const uint8_t wire[EFS_REBUILD_MARK_LEN] = {
    [7]=42, [15]=3, [23]=9, [27]=4, [28]=1, [29]=2, [33]=1, [37]=3, [41]=4,
    [42]=11, [42+EFS_SUM_SIZE]=22, [42+2*EFS_SUM_SIZE]=33
};
enum fault { NONE, LOCAL_IO, PEER_CHECK, PEER_WRITE, RETRY_IO, CHECK_DROP,
             BEFORE, AFTER, ORDINARY };
static enum fault fault;
static int failed, waits, invalid, dropped, applied, present;
static char path[64];
static size_t used;
static void event(char c)
{
    if (used + 1 >= sizeof(path)) abort();
    path[used++] = c;
    path[used] = 0;
}
static int server_degraded_mark_decode(const uint8_t *m, struct efs_meta_degraded *d)
{
    if (memcmp(m, wire, sizeof(wire))) { invalid = 1; return EFS_ERR_INVAL; }
    *d = chunk;
    return EFS_OK;
}
static uint8_t degraded_mark_group(const struct efs_meta_degraded *d) { (void)d; return 2; }
static int host_hosts(struct efs_raft_host *h, uint8_t g) { (void)h; (void)g; return fault == LOCAL_IO; }
static int host_degraded_check(struct efs_raft_host *h, const uint8_t *cmd, uint32_t clen, uint8_t g, int *hint)
{
    (void)h; (void)hint;
    event('L');
    if (g != 2 || clen != 1 + sizeof(wire) || cmd[0] != EFS_MD_REQ_DEGRADED_CHECK ||
        memcmp(cmd + 1, wire, sizeof(wire))) invalid = 1;
    return EFS_ERR_IO;
}
static int host_remote_cmd(struct efs_raft_host *h, uint8_t g, const uint8_t *cmd, uint32_t clen,
                           struct efs_msg_raft_mkfs_reply *rep, int prefer)
{
    (void)h; (void)prefer;
    memset(rep, 0, sizeof(*rep));
    rep->leader_hint = -1;
    int check = clen && cmd[0] == EFS_MD_REQ_DEGRADED_CHECK;
    int pack = clen && cmd[0] == EFS_MD_CMD_PACK_DEGRADED;
    event(check ? 'C' : pack ? 'P' : 'M');
    uint8_t expected[21] = {EFS_MD_CMD_PACK_DEGRADED, 2, EFS_MD_PACK_DEGRADED_MARK,
        [10]=7, [18]=1, [19]=2, [20]=fault == ORDINARY ? 0 : EFS_PACK_DEGRADED_R_RECOVERY};
    if (g != 2 || (pack ? clen != sizeof(expected) || memcmp(cmd, expected, sizeof(expected))
                        : clen != 1 + sizeof(wire) || (!check && cmd[0] != EFS_MD_CMD_RECOVERY_MARK) ||
                          memcmp(cmd + 1, wire, sizeof(wire)))) {
        invalid = 1;
        return rep->rc = EFS_ERR_INVAL;
    }
    if (!dropped && (check ? fault == CHECK_DROP :
                     fault == BEFORE || fault == RETRY_IO || fault == ORDINARY)) {
        dropped++;
        return EFS_ERR_IO; /* no reply and no application */
    }
    if (check ? fault == PEER_CHECK : fault == PEER_WRITE || fault == RETRY_IO)
        return rep->rc = EFS_ERR_IO;
    if (check)
        return rep->rc = present ? EFS_OK : EFS_ERR_NOT_FOUND;
    present = 1;
    applied++;
    if (fault == AFTER && !dropped) {
        dropped++;
        return EFS_ERR_IO; /* installed, reply lost */
    }
    return rep->rc = EFS_OK;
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
static int rv_history_voided; /* K299: unused here, every mark below passes void_history 0 */
static int server_raft_host_inode_reaped(efs_ino_t i, int *d) { (void)i; *d = 0; return EFS_OK; }
static int rv_wait(unsigned ms)
{
    event('W');
    if (ms != RV_RETRY_MS) invalid = 1;
    return ++waits > 2; /* bound an unexpected retry loop */
}
static int rv_grow(void **a, uint32_t n, uint32_t *cap, size_t one)
{ if (n < *cap) return 0; void *p = realloc(*a, (n + 8) * one); if (!p) return -1; *a = p; *cap = n + 8; return 0; }
''' + cut(recovery, 'static int rv_transient(int rc)', 'static int rv_fail(') \
    + cut(recovery, 'static int rv_note_mark(', '/* Is this store\'s fragment') + r'''

static const struct rv_seg segment_target = {
    .group = 2, .fi = 1, .id = 7, .gen = 1, .geometry = 3, .sum = {44}
};
static int target(const struct rv_seg *g)
{
    return g->group == 2 && g->id == 7 && g->gen == 1 && g->fi == 1 &&
           g->geometry == segment_target.geometry &&
           !memcmp(g->sum, segment_target.sum, sizeof(g->sum));
}
static int rv_seg_state(const struct rv_seg *g, uint32_t *mask)
{
    event('S');
    if (!target(g)) invalid = 1;
    *mask = present ? 2 : 0;
    return EFS_OK;
}
#define rv_seg_unrecoverable(g, m, l) ((void)0)
''' + cut(recovery, 'static int rv_seg_mark(', '/* A packed segment fragment the metadata places here') + r'''

static int bad;
enum outcome { MARKED, ALREADY, HARD, OTHER };
static void run(const char *name, int pack, enum fault inject, int existing,
                const char *want, enum outcome end)
{
    fault = inject;
    present = existing;
    used = path[0] = failed = waits = invalid = dropped = applied = 0;
    rv.nmarks = rv.nsegs = 0;
    memset(&rv.st, 0, sizeof(rv.st));
    struct rv_seg g = segment_target;
    struct efs_meta_degraded d = chunk;
    int rc = end == OTHER ? server_segment_mark_commit(2, 7, 1, 1, 0)
                          : pack ? rv_seg_mark(&g) : rv_mark(&d, 0);
    int success = end == MARKED || end == ALREADY;
    int retry = strchr(want, 'W') != NULL;
    int ok = rc == (end == OTHER ? EFS_ERR_IO : end == HARD ? -1 : 0) &&
             failed == (end == HARD) && !invalid && !strcmp(path, want) &&
             waits == retry && dropped == (retry || end == OTHER) &&
             rv.st.forward_failures == retry && present == success &&
             applied == (success && !existing) &&
             rv.st.marked == (!pack && end == MARKED) &&
             rv.st.already_marked == (!pack && end == ALREADY) &&
             rv.st.segments_marked == (pack && end == MARKED) &&
             rv.st.segments_already_marked == (pack && end == ALREADY) &&
             rv.nmarks == (!pack && success) && rv.nsegs == (pack && success) &&
             rv.st.segments_waiting == rv.nsegs;
    if (rv.nmarks) {
        uint8_t queued[EFS_REBUILD_MARK_LEN];
        server_degraded_mark_encode(queued, &rv.marks[0]);
        ok = ok && !memcmp(queued, wire, sizeof(wire));
    }
    if (rv.nsegs) ok = ok && target(&rv.segs[0]);
    printf("%s: %s path=%s rc=%d failed=%d invalid=%d drops=%d apply=%d present=%d queue=%u/%u\n",
           ok ? "PASS" : "FAIL", name, path, rc, failed, invalid, dropped, applied, present,
           rv.nmarks, rv.nsegs);
    bad += !ok;
}
int main(void)
{
    /* C check, M mark, S segment read, P pack proposal, W wait, L local read. */
    run("chunk success", 0, NONE, 0, "CM", MARKED);
    run("chunk existing", 0, NONE, 1, "C", ALREADY);
    run("check drop existing", 0, CHECK_DROP, 1, "CWC", ALREADY);
    run("check drop absent", 0, CHECK_DROP, 0, "CWCM", MARKED);
    run("chunk drop before", 0, BEFORE, 0, "CMWCM", MARKED);
    run("chunk drop after", 0, AFTER, 0, "CMWC", ALREADY);
    run("local KV IO", 0, LOCAL_IO, 0, "L", HARD);
    run("peer check IO", 0, PEER_CHECK, 0, "C", HARD);
    run("peer mark IO", 0, PEER_WRITE, 0, "CM", HARD);
    run("peer retry IO", 0, RETRY_IO, 0, "CMWCM", HARD);
    run("segment success", 1, NONE, 0, "SPS", MARKED);
    run("segment existing", 1, NONE, 1, "S", ALREADY);
    run("segment drop before", 1, BEFORE, 0, "SPWSPS", MARKED);
    run("segment drop after", 1, AFTER, 0, "SPWS", ALREADY);
    run("peer segment IO", 1, PEER_WRITE, 0, "SP", HARD);
    run("peer segment retry IO", 1, RETRY_IO, 0, "SPWSP", HARD);
    run("ordinary segment drop", 1, ORDINARY, 0, "P", OTHER);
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
