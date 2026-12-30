#!/usr/bin/env python3
"""K342: the REPORT pre-hold pass stamps cross-group lanes with one commit wait per lane group.

Executes the production pass, host_bootstrap_lane and the command cohort against both leader placements. A new file's
64 records touch 32 cross-group lanes; one propose-and-wait per lane put seconds in front of the log hold. The submit
handler's propose-without-wait condition is cut from the source, so a forwarded stamp waits on the leader exactly when
the handler would.
"""
from pathlib import Path
import os, re, shlex, subprocess, tempfile
import csrc
from sanitize_env import cflags, wrap

root = Path(__file__).resolve().parents[1]
s = csrc.module('raft_host', 'K342_LANE_SOURCE')


def fn(name):
    m = re.search(r'^(?:__attribute__\(\(noinline\)\)\n)?static int ' + name + r'\([^;]+?\)\n\{', s, re.M)
    assert m, name
    return s[m.start():s.index('\n}', m.end()) + 2] + '\n'


block = s[s.index('        /* D25: stamp every cross-group lane'):s.index('        /* The row cache is bounded at')]
cohort = s[s.index('#define HOST_CMD_COHORT_MAX'):s.index('static int host_report_release(struct efs_raft_host *h, int held);',
                                                          s.index('#define HOST_CMD_COHORT_MAX'))]
no_wait = re.search(r'\} else if \((clen >= 1 && [^{]*?EFS_MD_CMD_PUBLISH[^{]*?)\) \{\n\s*/\* Same as the local', s).group(1)
helper = fn('host_stamp_lanes') if 'static int host_stamp_lanes(' in s else ''

code = r'''
#include "efs/protocol.h"
#include "efs/meta_cmd.h"
#include <assert.h>
#define host_read_mark(h,s) ((void)0)
#define host_read_mark_group(h,g) ((void)0)
#define host_read_mark_all() ((void)0)
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#define EFS_META_LANES 64
#define HOST_BOOTSTRAP_LANE_LEN 26
#define EFS_RAFT_LEADER 2
#define efs_kv_lane_shard(ino, lane) ((uint32_t)(lane))
#define efs_kv_inode_shard(ino) 0u
#define efs_raft_shard_group(shard) ((uint8_t)((shard) & 1u))
struct efs_raft {int role; uint32_t voters;};
struct efs_raft_disk {int x;};
struct efs_raft_host {pthread_mutex_t mu; struct efs_raft_disk *disk; struct efs_raft r[2]; void *kv;};
struct host_idx_ref {uint8_t group; uint64_t idx, term;};
struct row {uint64_t generation, content_epoch;};
struct host_report_ic {efs_ino_t ino; struct row row; uint64_t need_act, stamp; int have;};
/* What the cluster holds: stamps applied here, and proposals in a log not yet applied. */
static uint64_t present, pending, seq, pend_at[64];
static int proposals, forwards, holds, waits, leader_waits, fail_at, fail_wait, lose_lane = -1;
static void apply_to(uint64_t idx) {
    for (int l = 0; l < 64; l++)
        if ((pending >> l & 1) && pend_at[l] <= idx) {
            pending &= ~(1ull << l);
            if (l != lose_lane) present |= 1ull << l;
        }
}
static void wr64be(uint8_t *p, uint64_t v) { for (int i = 0; i < 8; i++) p[i] = (uint8_t)(v >> (56 - 8 * i)); }
static int efs_meta_get_lane_epoch(void *kv, efs_ino_t ino, uint64_t gen, uint8_t lane, uint64_t *out) {
    (void)kv; (void)ino; (void)gen; *out = 1;
    return present >> lane & 1 ? EFS_OK : EFS_ERR_NOT_FOUND;
}
static struct efs_raft *group_raft(struct efs_raft_host *h, uint8_t g) { return &h->r[g]; }
static int efs_raft_role(const struct efs_raft *r) { return r->role; }
static uint32_t efs_raft_voters(const struct efs_raft *r) { return r->voters; }
static int efs_raft_disk_sync_hold(struct efs_raft_disk *d) { (void)d; holds++; return EFS_OK; }
static int host_report_release(struct efs_raft_host *h, int held) { (void)h; (void)held; return EFS_OK; }
static int handler_no_wait(const uint8_t *cmd, uint32_t clen) { return ''' + no_wait + r'''; }
static int host_propose_mode(struct efs_raft_host *h, uint8_t g, const uint8_t *cmd, uint32_t n, uint64_t *idx,
                             uint64_t *term, int *hint, int local_only) {
    (void)hint;
    assert(n == HOST_BOOTSTRAP_LANE_LEN && cmd[0] == EFS_MD_CMD_BOOTSTRAP_LANE);
    if (++proposals == fail_at) return EFS_ERR_NOT_PRIMARY;
    *idx = ++seq; *term = 0;
    pending |= 1ull << cmd[17]; pend_at[cmd[17]] = seq;
    if (h->r[g].role != EFS_RAFT_LEADER) {
        assert(!local_only);
        forwards++;
        if (!handler_no_wait(cmd, n)) leader_waits++; /* the leader commits and applies before it answers */
    }
    return EFS_OK;
}
static int host_propose(struct efs_raft_host *h, uint8_t g, const uint8_t *cmd, uint32_t n, uint64_t *idx,
                        uint64_t *term, int *hint) { return host_propose_mode(h, g, cmd, n, idx, term, hint, 0); }
static int host_wait_applied_own(struct efs_raft_host *h, uint8_t g, uint64_t idx, int *hint) {
    (void)h; (void)g; (void)hint;
    waits++;
    if (fail_wait) return EFS_ERR_BUSY;
    apply_to(idx);
    return EFS_OK;
}
static int host_apply_rc(struct efs_raft_host *h, uint8_t g, uint64_t idx, uint64_t term)
{ (void)h; (void)g; (void)idx; (void)term; return EFS_OK; }
static int host_propose_wait(struct efs_raft_host *h, uint8_t g, const uint8_t *cmd, uint32_t n, int *hint) {
    uint64_t idx = 0, term = 0;
    int rc = host_propose(h, g, cmd, n, &idx, &term, hint);
    return rc != EFS_OK ? rc : host_wait_applied_own(h, g, idx, hint);
}
''' + fn('host_wait_ref_groups') + fn('host_wait_refs') + cohort + r'''
/* The production function returns at once for a command that is not a PREPARE. */
static int host_cohort_group_prepare(struct host_command_cohort *c, unsigned first, unsigned *merged, int *hint)
{ (void)hint; assert(c->item[first].cmd[0] != EFS_MD_CMD_PREPARE); *merged = 0; return EFS_OK; }
''' + fn('host_command_cohort_flush') + fn('host_command_cohort_add') + r'''
static void host_command_cohort_begin(struct host_command_cohort *c, struct efs_raft_host *h)
{ memset(c, 0, sizeof(*c)); c->host = h; host_command_capture = c; }
''' + fn('host_command_cohort_end') + fn('host_bootstrap_lane') + helper + r'''
static int pass(struct efs_raft_host *h, const struct efs_chunk_rec *recs, uint32_t count) {
    struct host_report_ic ic[2] = {{.ino = 5, .row = {7, 1}, .have = 1}};
    uint32_t nic = 1, i, k;
    int rc = EFS_OK, hint = -1;
    (void)i; (void)k;
''' + block + r'''
    return rc;
}
static struct efs_chunk_rec recs[128];
static void reset(void) { present = pending = 0; proposals = forwards = holds = waits = leader_waits = fail_at = fail_wait = 0; lose_lane = -1; }
int main(void) {
    static const uint64_t cross = 0xaaaaaaaaaaaaaaaaull; /* odd lanes: the other group */
    struct efs_raft_disk disk;
    struct efs_raft_host h = {.mu = PTHREAD_MUTEX_INITIALIZER, .disk = &disk};
    for (int i = 0; i < 128; i++) { recs[i].ino = 5; recs[i].chunk_index = (uint32_t)i % 64u; }
    for (int split = 0; split < 2; split++) { /* the counts of both placements first, then the checks */
        h.r[0] = (struct efs_raft){EFS_RAFT_LEADER, 7};
        h.r[1] = (struct efs_raft){split ? 0 : EFS_RAFT_LEADER, 7};
        reset();
        (void)pass(&h, recs, 128);
        fprintf(stderr, "split=%d proposals=%d forwards=%d commit_waits=%d (here %d, on the leader %d) log_holds=%d\n",
                split, proposals, forwards, waits + leader_waits, waits, leader_waits, holds);
    }
    for (int split = 0; split < 2; split++) {
        h.r[0] = (struct efs_raft){EFS_RAFT_LEADER, 7};
        h.r[1] = (struct efs_raft){split ? 0 : EFS_RAFT_LEADER, 7};
        reset();
        assert(pass(&h, recs, 128) == EFS_OK);
        assert(present == cross && proposals == 32 && forwards == (split ? 32 : 0));
        assert(waits == 1 && leader_waits == 0);          /* one commit wait per lane group */
        assert(holds == (split ? 0 : 4));                 /* a leading member shares a log sync per eight */
        reset(); present = cross;
        assert(pass(&h, recs, 128) == EFS_OK && !proposals && !waits);
        /* a flush that stops at a failed proposal: no wait, and the retry proposes only what is absent */
        reset(); fail_at = 10;
        assert(pass(&h, recs, 128) == EFS_ERR_NOT_PRIMARY && !waits && proposals == 10);
        apply_to(seq); proposals = fail_at = 0;
        assert(pass(&h, recs, 128) == EFS_OK && proposals == 32 - 9 && waits == 1 && present == cross);
        reset(); fail_wait = 1;
        assert(pass(&h, recs, 128) == EFS_ERR_BUSY);
        reset(); lose_lane = 5; /* a wait that ended with one stamp still absent */
        assert(pass(&h, recs, 128) == EFS_ERR_BUSY);
        /* the single-record path: an answered stamp that is not on this replica is BUSY */
        reset(); lose_lane = 5; int hint = -1;
        assert(host_bootstrap_lane(&h, 5, 7, 5, 1, 1, &hint) == EFS_ERR_BUSY);
        assert(host_bootstrap_lane(&h, 5, 7, 7, 1, 1, &hint) == EFS_OK);
    }
    puts("K342: 32 cross-group lanes, one commit wait per lane group, co-located and split leaders; partial and failed waits BUSY PASS");
}
'''
with tempfile.TemporaryDirectory(prefix='efs-k342-lanes-') as d:
    p = Path(d) / 'test.c'
    p.write_text(code)
    subprocess.run(shlex.split(os.getenv('CC', 'cc')) + ['-std=gnu11', '-Wall', '-Wextra', '-Werror', '-Wno-unused-function',
                   '-pthread', *cflags(), '-I' + str(root / 'include'), str(p), '-o', str(p.with_suffix(''))], check=True)
    subprocess.run(wrap() + [str(p.with_suffix(''))], check=True)
