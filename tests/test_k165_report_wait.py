#!/usr/bin/env python3
"""K165 unit: the real server_raft_host_report wait (B2) with the real host_report_blocked.

A REPORT refused BUSY at the apply's "wait" phase is run again only when no record of the request still meets an exclusive intent:
 - K148: before the first wait on a shard the intents of a dead issuer there are resolved (host_recover_dead_issuers, once);
 - none blocked at the first look (the BUSY came from elsewhere): BUSY at once, no wait, no rerun;
 - a record blocked (any record, not the first one only): wait for the next apply of THAT record's group, again and again, and run
   the request once when nothing is blocked (not once per wake: every rerun is a proposed entry in every replica's log);
 - resolution between blocked check and view needs no later apply; a changed authority gets its own view;
 - the bound: no wait starts after the read grant; BUSY goes to the client with no rerun;
 - a phase other than "wait", or a failed wait, leaves the reply as it is.
Mutants (each must fail): rerun on every wake; the first record only; no first look; no bound; the bound restarted on every rerun;
no early recovery; early recovery on every wake; always the inode shard;
and the removal of the final predicate, of its same-shard check and of the remembered block.
EFS_RAFT_HOST_SOURCE=<old raft_host.c> is the negative control."""
from pathlib import Path
import os, shlex, subprocess, sys, tempfile
import csrc
from sanitize_env import cflags, wrap
root = Path(__file__).resolve().parents[1]
s = csrc.module('raft_host')
a = s.index('static int host_report_blocked(')
FN = s[a:s.index('/* ---- W155 · REPORT receipts')]
PRE = r'''
#include "efs/common.h"
#include "efs/protocol.h"
#include "efs/kv_key.h"
#include "efs/meta_apply.h"
#include <assert.h>
#define host_read_mark(h,s) ((void)0)
#define host_read_mark_group(h,g) ((void)0)
#define host_read_mark_all() ((void)0)
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#define HOST_READ_TRIES 4
#define HOST_TICK_US 100000ull
struct host_view { int has; uint64_t applied; };
struct efs_raft_host { struct efs_kv *kv; int gv; };
static struct efs_raft_host H0, *g_host = &H0;
static struct { int proposed; const char *phase; struct efs_receipt_stale { uint64_t ino; } stale; } host_report_note;
struct efs_receipt_stale_dummy;
static uint64_t clock_us;
static uint64_t now_us_(void) { return clock_us; }
static int race, race_blocked, race_group, race_waits, race_last_group, race_views;
static uint64_t race_applied[2];
static int n_once, n_wait, wait_fail_at = -1, unblock_after = 0, unblock2 = 0, blocked_ino = 0, waits_group[64], tick_us = 0;
static int kind = 2, recover_finds, recover_ends, recover_us, ended, n_rec, next_ino; static uint32_t rec_shard, rec_first, dead_shard;
static int host_recover_dead_issuers(struct efs_raft_host *h, uint32_t sh, uint64_t end) { (void)h; assert(end == 1000 + (uint64_t)HOST_READ_TRIES * HOST_TICK_US);
    if (!n_rec++) rec_first = sh;
    clock_us += (uint64_t)recover_us; /* a drive that does not return at once */
    rec_shard = sh;
    if (dead_shard) { if (sh != dead_shard) return 0; race_blocked = 0; ended = 1; return 1; }
    if (recover_ends) { if (next_ino) { blocked_ino = next_ino; next_ino = 0; } else ended = 1; }
    return recover_finds; }
static int efs_report_blocked(struct efs_kv *kv, efs_ino_t ino, uint32_t ci) { (void)kv; (void)ci; if (race) return race_blocked && ino == (efs_ino_t)blocked_ino ? race_group : 0; return !ended && blocked_ino && ino == (efs_ino_t)blocked_ino && (n_wait < unblock_after || (n_once >= 2 && n_wait < unblock2)) ? kind : 0; }
uint32_t efs_kv_lane_shard(efs_ino_t ino, uint8_t lane) { return (uint32_t)ino * 2u + lane; }
static uint8_t efs_raft_shard_group(uint32_t sh) { return (uint8_t)(sh & 1); }
static void host_view_get(int *gv, uint8_t g, struct host_view *v) { (void)gv; v->has = 1;
    if (race) {
        race_views++;
        /* Another record of the same group is under an intent by the final predicate. */
        if (race == 5) { if (next_ino) { blocked_ino = next_ino; next_ino = 0; } v->applied = ++race_applied[g]; return; }
        /* Apply the resolving entry after blocked was observed, before the view
         * is sampled. No later apply exists: waiting for applied+1 must fail. */
        if (race == 1) { race_blocked = 0; race_applied[g]++; }
        v->applied = race_applied[g];
        /* Also cover resolve immediately after sampling: the sampled floor
         * must allow the already-applied entry to satisfy an ensuing wait. */
        if (race == 2) { race_blocked = 0; race_applied[g]++; }
        /* The blocked record may move between inode and lane authorities. */
        if (race == 4 && race_group == 2) { race_group = 1; race_applied[g]++; }
        return;
    }
    v->applied = (uint64_t)n_wait; }
static int host_wait_applied(struct efs_raft_host *h, uint8_t g, uint64_t idx, int *hint) { (void)h; (void)hint;
    if (race) {
        race_waits++; race_last_group = g;
        /* Resolution after the final predicate check, at wait entry. */
        if (race == 3 || race == 4) { race_blocked = 0; race_applied[g]++; }
        return race_applied[g] >= idx ? EFS_OK : EFS_ERR_BUSY;
    }
    if (n_wait == wait_fail_at) {
        return EFS_ERR_BUSY;
    }
    assert(n_wait < 64);
    waits_group[n_wait++] = g;
    clock_us += (uint64_t)tick_us;
    return EFS_OK;
}
static int busy_runs = 1;
/* K121 repack (server_raft_host_report's STALE loop): the first stale_runs replies are STALE; the row is at row_epoch,
 * which rises by epoch_step at each run; a cut record is refused by the authority check. */
static int stale_runs, epoch_step, cut_record;
static uint64_t row_epoch = 2;
static int host_hosts(struct efs_raft_host *p, uint8_t g) { (void)p; (void)g; return 1; }
static int host_read_index(struct efs_raft_host *p, uint8_t g, int *hint) { (void)p; (void)g; (void)hint; return EFS_OK; }
static int host_publish_authority(struct efs_raft_host *p, const struct efs_chunk_rec *r, const struct efs_meta_row *row, uint64_t claim, uint64_t *epoch)
{ (void)p; (void)row; (void)claim; *epoch = r->publish_epoch; return cut_record ? EFS_ERR_STALE : EFS_OK; }
static void efs_telemetry_log(int l, const char *f, ...) { (void)l; (void)f; }
int efs_meta_apply_get_inode(struct efs_kv *kv, efs_ino_t ino, struct efs_meta_row *out) { (void)kv; (void)ino; memset(out, 0, sizeof(*out)); out->content_epoch = row_epoch; return EFS_OK; }
static int host_report_repacking; /* K664: set around a repack pass */
static unsigned host_reads_enter(void){return 0;} static void host_reads_leave(const unsigned *h){(void)h;} 
static void host_report_once(const struct efs_chunk_rec *r, uint32_t c, const struct efs_ino_size_rec *ir, uint32_t ic, uint32_t f, const struct efs_opid *se, const struct efs_report_pubid *pu, struct efs_msg_inode_reply *out)
{ (void)r; (void)c; (void)ir; (void)ic; (void)f; (void)se; (void)pu; n_once++; row_epoch += (uint64_t)epoch_step; clock_us += (uint64_t)(stale_runs ? tick_us : 0); if (n_once <= stale_runs) { out->status = EFS_INODE_RPC_STALE; host_report_note.phase = "wait"; } else if (n_once <= busy_runs) { out->status = EFS_INODE_RPC_BUSY; host_report_note.phase = "wait"; } else { out->status = EFS_INODE_RPC_OK; host_report_note.phase = NULL; } }
'''
MAIN = r'''
static void reset(void) { kind = 2; recover_finds = recover_ends = recover_us = ended = n_rec = next_ino = 0; rec_shard = rec_first = dead_shard = 0; race = race_blocked = race_waits = race_views = 0; race_last_group = -1; race_group = 2; race_applied[0] = race_applied[1] = 10; n_once = n_wait = 0; wait_fail_at = -1; unblock_after = 0; unblock2 = 0; blocked_ino = 0; clock_us = 1000; tick_us = 1000; busy_runs = 1; host_report_note.phase = NULL; stale_runs = epoch_step = cut_record = 0; row_epoch = 2; }
int main(void)
{
    struct efs_chunk_rec recs[3]; struct efs_msg_inode_reply out;
    memset(recs, 0, sizeof(recs)); recs[0].ino = 10; recs[1].ino = 11; recs[2].ino = 11; recs[1].chunk_index = 1; recs[2].chunk_index = 3;
    reset(); memset(&out, 0, sizeof(out));                                    /* no record blocked at the first look: BUSY at once */
    server_raft_host_report(recs, 3, NULL, 0, 0, NULL, NULL, &out);
    assert(out.status == EFS_INODE_RPC_BUSY && n_once == 1 && n_wait == 0);
    {   /* K121: a STALE answer is run again once per rise of the row's epoch, and only for a record another group's
         * lane holds, captured before it and not cut */
        struct efs_chunk_rec old; memset(&old, 0, sizeof(old));
        old.ino = 11; old.publish_epoch = 1; old.publish_flags = EFS_CHUNK_REC_F_CAPTURED_EPOCH;
        while (efs_raft_shard_group(efs_kv_lane_shard(11, old.chunk_index % EFS_META_LANES)) ==
               efs_raft_shard_group(efs_kv_inode_shard(11)))
            old.chunk_index++;
        reset(); busy_runs = 0; stale_runs = 1; server_raft_host_report(&old, 1, NULL, 0, 0, NULL, NULL, &out);
        assert(out.status == EFS_INODE_RPC_OK && n_once == 2);
        reset(); busy_runs = 0; stale_runs = 100; server_raft_host_report(&old, 1, NULL, 0, 0, NULL, NULL, &out);
        assert(out.status == EFS_INODE_RPC_STALE && n_once == 2);      /* the epoch did not rise again: to the client */
        reset(); busy_runs = 0; stale_runs = 100; cut_record = 1; server_raft_host_report(&old, 1, NULL, 0, 0, NULL, NULL, &out);
        assert(out.status == EFS_INODE_RPC_STALE && n_once == 1);
        reset(); busy_runs = 0; stale_runs = 100; row_epoch = 1; server_raft_host_report(&old, 1, NULL, 0, 0, NULL, NULL, &out);
        assert(n_once == 1);                                           /* captured at the row's epoch: an ordinary loser */
        reset(); busy_runs = 0; stale_runs = 1000; epoch_step = 1; tick_us = 90000;  /* a shrink under every run: the bound ends it */
        server_raft_host_report(&old, 1, NULL, 0, 0, NULL, NULL, &out);
        assert(out.status == EFS_INODE_RPC_STALE && n_once >= 3 && n_once <= 6);
        printf("K121 repack loop: once per epoch rise, bounded PASS\n");
    }
    reset(); memset(&out, 0, sizeof(out)); blocked_ino = 11; unblock_after = 3;     /* the SECOND record is blocked: wait on its lane group, rerun once */
    server_raft_host_report(recs, 3, NULL, 0, 0, NULL, NULL, &out);
    assert(out.status == EFS_INODE_RPC_OK && n_once == 2 && n_wait == 3);
    assert(waits_group[0] == efs_raft_shard_group(efs_kv_lane_shard(11, 1)));
    reset(); memset(&out, 0, sizeof(out)); blocked_ino = 11; unblock_after = 1000; tick_us = 150000;   /* never unblocks: the bound ends it, no rerun */
    server_raft_host_report(recs, 3, NULL, 0, 0, NULL, NULL, &out);
    assert(out.status == EFS_INODE_RPC_BUSY && n_once == 1 && n_wait >= 1 && n_wait <= 4);
    reset(); memset(&out, 0, sizeof(out)); blocked_ino = 11; unblock_after = 3; unblock2 = 9; busy_runs = 2; tick_us = 60000;   /* the rerun meets the intent again: the bound is the request's, not each loop's */
    server_raft_host_report(recs, 3, NULL, 0, 0, NULL, NULL, &out);
    assert(out.status == EFS_INODE_RPC_BUSY && n_once == 2 && n_wait == 7);
    reset(); memset(&out, 0, sizeof(out)); blocked_ino = 11; unblock_after = 1000; wait_fail_at = 1;    /* a failed wait leaves the BUSY */
    server_raft_host_report(recs, 3, NULL, 0, 0, NULL, NULL, &out);
    assert(out.status == EFS_INODE_RPC_BUSY && n_once == 1 && n_wait == 1);
    reset(); memset(&out, 0, sizeof(out)); blocked_ino = 11; unblock_after = 2; busy_runs = 0;   /* not BUSY: nothing to wait for */
    server_raft_host_report(recs, 3, NULL, 0, 0, NULL, NULL, &out);
    assert(out.status == EFS_INODE_RPC_OK && n_once == 1 && n_wait == 0);
    reset(); memset(&out, 0, sizeof(out)); blocked_ino = 11; unblock_after = 1000; recover_finds = recover_ends = 1;   /* K148: a dead issuer's intent: resolved here, no wait, one rerun */
    server_raft_host_report(recs, 3, NULL, 0, 0, NULL, NULL, &out);
    assert(out.status == EFS_INODE_RPC_OK && n_once == 2 && n_wait == 0 && n_rec == 1 && rec_shard == efs_kv_lane_shard(11, 1));
    reset(); memset(&out, 0, sizeof(out)); blocked_ino = 11; unblock_after = 1000; kind = 1; recover_finds = recover_ends = 1;   /* the inode row's intent: the inode's shard */
    server_raft_host_report(recs, 3, NULL, 0, 0, NULL, NULL, &out);
    assert(out.status == EFS_INODE_RPC_OK && n_rec == 1 && rec_shard == efs_kv_inode_shard(11));
    reset(); memset(&out, 0, sizeof(out)); blocked_ino = 11; unblock_after = 3;     /* nothing of a dead issuer: asked once, then the waits as before */
    server_raft_host_report(recs, 3, NULL, 0, 0, NULL, NULL, &out);
    assert(out.status == EFS_INODE_RPC_OK && n_once == 2 && n_wait == 3 && n_rec == 1);
    reset(); memset(&out, 0, sizeof(out)); blocked_ino = 11; unblock_after = 1000; recover_finds = 1; tick_us = 150000;   /* a drive that ends nothing: not asked again, the bound ends it */
    server_raft_host_report(recs, 3, NULL, 0, 0, NULL, NULL, &out);
    assert(out.status == EFS_INODE_RPC_BUSY && n_rec == 1 && n_wait >= 1 && n_wait <= 4);
    reset(); memset(&out, 0, sizeof(out)); blocked_ino = 11; unblock_after = 1000; recover_finds = 1; recover_us = 30000000;   /* a drive that runs past the bound is not cut; if it ends nothing the BUSY goes out when it returns */
    server_raft_host_report(recs, 3, NULL, 0, 0, NULL, NULL, &out);
    assert(out.status == EFS_INODE_RPC_BUSY && n_once == 1 && n_wait == 0 && n_rec == 1 && clock_us == 30001000);
    reset(); memset(&out, 0, sizeof(out)); blocked_ino = 11; unblock_after = 1000; recover_finds = recover_ends = 1; recover_us = 30000000;   /* ... and if it ends the intent the request runs again and is answered, past the bound */
    server_raft_host_report(recs, 3, NULL, 0, 0, NULL, NULL, &out);
    assert(out.status == EFS_INODE_RPC_OK && n_once == 2 && n_wait == 0 && n_rec == 1 && clock_us == 30001000);
    reset(); memset(&out, 0, sizeof(out)); blocked_ino = 11; next_ino = 10; unblock_after = 1000; recover_finds = recover_ends = 1;   /* a second shard after the first is done: recovered too, no wait */
    recs[0].chunk_index = 0;
    server_raft_host_report(recs, 3, NULL, 0, 0, NULL, NULL, &out);
    assert(out.status == EFS_INODE_RPC_OK && n_once == 2 && n_wait == 0 && n_rec == 2);
    assert(rec_first == efs_kv_lane_shard(11, 1) && rec_shard == efs_kv_lane_shard(10, 0));
    reset(); memset(&out, 0, sizeof(out)); race = 5; blocked_ino = 11; next_ino = 10; race_blocked = 1; race_group = 2;   /* two shards of ONE group: the second, first seen at the final predicate, is recovered before any wait */
    recs[0].chunk_index = 1; dead_shard = efs_kv_lane_shard(10, 1);
    assert(efs_raft_shard_group(dead_shard) == efs_raft_shard_group(efs_kv_lane_shard(11, 1)) && dead_shard != efs_kv_lane_shard(11, 1));
    server_raft_host_report(recs, 3, NULL, 0, 0, NULL, NULL, &out);
    assert(out.status == EFS_INODE_RPC_OK && n_once == 2 && race_waits == 0 && n_rec == 2);
    assert(rec_first == efs_kv_lane_shard(11, 1) && rec_shard == dead_shard);
    /* Deterministic schedules: resolve before/after the view, at wait entry,
     * and after the blocked authority changes. No unrelated apply is supplied. */
    for (int schedule = 1; schedule <= 4; schedule++) {
        reset(); memset(&out, 0, sizeof(out)); race = schedule;
        blocked_ino = schedule == 4 ? 10 : 11; race_blocked = 1;
        recs[0].chunk_index = 1;
        server_raft_host_report(recs, 3, NULL, 0, 0, NULL, NULL, &out);
        if (out.status != EFS_INODE_RPC_OK || n_once != 2) {
            fprintf(stderr, "race schedule %d: status=%u once=%d waits=%d (no later apply)\n",
                    schedule, out.status, n_once, race_waits);
            return 1;
        }
        assert(race_waits <= 1);
        if (schedule == 1 || schedule == 2) assert(race_waits == 0);
        if (schedule == 4) {
            int inode_group = efs_raft_shard_group(efs_kv_inode_shard(10));
            assert(inode_group != efs_raft_shard_group(efs_kv_lane_shard(10, 1)));
            assert(race_views == 2 && race_last_group == inode_group);
        }
    }
    puts("K165 report wait: PASS");
    return 0;
}
'''
def run(fn, report=False, pre=PRE, main=MAIN):
    with tempfile.TemporaryDirectory(prefix='efs-k165-rw-', dir=os.environ.get('TMPDIR')) as d:
        p = Path(d); (p / 't.c').write_text(pre + fn + main)
        c = subprocess.run(shlex.split(os.environ.get('CC', 'cc')) + cflags() + ['-std=gnu11', '-Wall', '-Wextra', '-Werror', '-Wno-unused-function',
                           '-I' + str(root / 'include'), str(p / 't.c'), '-o', str(p / 't')], capture_output=True, text=True)
        if c.returncode:
            sys.exit(c.stderr)
        result = subprocess.run(wrap() + [str(p / 't')], capture_output=True, text=True)
        output = result.stdout + result.stderr
        if any(marker in output for marker in ['ERROR: AddressSanitizer:', 'runtime error:', 'WARNING: ThreadSanitizer:']):
            sys.exit(output)
        if report:
            print(output, end='')
        return result.returncode
if run(FN, report=True) != 0:
    sys.exit('the real server_raft_host_report failed the cases')
print('k165 report wait: real function PASS')
MUT = {
 'rerun on every wake': ('            again = 1;\n', '            again = 1;\n            host_report_once(recs, count, irecs, ino_count, flags, session, pubid, out);\n'),
 'first record only': ('    for (uint32_t i = 0; i < count; i++) {\n        int b;', '    for (uint32_t i = 0; i < (count ? 1u : 0u); i++) {\n        int b;'),
 'no first look': ('        if (!again)\n            return;\n', '        (void)again;\n'),
 'bound restarted per rerun': ('        uint8_t g = 0;\n        int hint = -1, again = 0;', '        uint8_t g = 0;\n        int hint = -1, again = 0;\n        end = now_us_() + (uint64_t)HOST_READ_TRIES * HOST_TICK_US;'),
 'no final predicate': ('if (!host_report_blocked(h, recs, count, &blocked_group, &blocked_shard) || blocked_shard != sh)',
                        'if ((void)blocked_group, (void)blocked_shard, 0)'),
 'ignore changed shard': (' || blocked_shard != sh)', ')'),
 'forget observed block': ('            again = 1;\n            if (sh != recovered)', '            if (sh != recovered)'),
 'no bound': ('            if (now_us_() >= end)\n                return;\n', '            (void)end;\n'),
 'no early recovery': ('                if (host_recover_dead_issuers(h, sh, end))\n', '                if (0)\n'),
 'early recovery on every wake': ('            if (sh != recovered) {', '            if (recovered || sh) {'),
 'recovery of the first shard only': ('            if (sh != recovered) {', '            if (recovered == UINT32_MAX) {'),
 'always the inode shard': ('            *shard = b == 1 ? efs_kv_inode_shard(recs[i].ino)', '            *shard = b ? efs_kv_inode_shard(recs[i].ino)'),
}
for name, (old, new) in MUT.items():
    if old not in FN:
        sys.exit('mutant anchor missing: ' + name)
    if run(FN.replace(old, new, 1)) == 0:
        sys.exit('mutant survived: ' + name)

# K148: the recovery itself (the real function): it starts no record at or after the caller's bound.
a = s.index('static int host_recover_dead_issuers(')
REC = s[a:s.index('/* K194: what a size record claims')]
REC_PRE = r'''
#include "efs/common.h"
#include "efs/raft.h"
#include "efs/txn.h"
#include <assert.h>
#define host_read_mark(h,s) ((void)0)
#define host_read_mark_group(h,g) ((void)0)
#define host_read_mark_all() ((void)0)
#include <stdlib.h>
#include <string.h>
#define HOST_REC_MAX 32u
#define HOST_TXID_NODE (1ull << 63)
#define HOST_DEAD_AGE_NS 5ull
struct efs_raft_host { struct efs_kv *kv; };
static uint64_t clock_us;
static int n_one;
static uint64_t now_us_(void) { return clock_us; }
static uint64_t now_ns(void) { return 1000; }
static uint64_t txid_ns(const struct efs_txid *t) { (void)t; return 0; }
static int host_peer_silent(struct efs_raft_host *h, int peer) { (void)h; (void)peer; return 1; }
int efs_txn_scan_pending(struct efs_kv *kv, uint32_t shard, struct efs_txn_pending_rec *out, uint32_t cap, uint32_t *n)
{ (void)kv; (void)shard; assert(cap >= 3); uint64_t hi = HOST_TXID_NODE;
  for (int i = 0; i < 3; i++) { memset(&out[i], 0, sizeof(out[i])); memcpy(out[i].t.bytes + 8, &hi, 8); }
  *n = 3; return EFS_OK; }
static void host_txn_recover_one(struct efs_raft_host *h, uint32_t shard, const struct efs_txn_pending_rec *rec)
{ (void)h; (void)shard; (void)rec; n_one++; clock_us += 100; }   /* one drive costs 100 us */
'''
REC_MAIN = r'''
int main(void)
{
    struct efs_raft_host h = {0};
    assert(host_recover_dead_issuers(&h, 1, UINT64_MAX) == 3 && n_one == 3);
    n_one = 0; clock_us = 1000;                                                  /* ends during the second drive: no third */
    assert(host_recover_dead_issuers(&h, 1, 1150) == 2 && n_one == 2);
    n_one = 0; clock_us = 1000;                                                  /* already ended: none */
    assert(host_recover_dead_issuers(&h, 1, 1000) == 0 && n_one == 0);
    return 0;
}
'''
if run(REC, pre=REC_PRE, main=REC_MAIN) != 0:
    sys.exit('the real host_recover_dead_issuers failed its bound cases')
old = '        if (now_us_() >= end)\n            break;\n'
assert old in REC, 'mutant anchor missing: no bound between records'
if run(REC.replace(old, '        (void)end;\n'), pre=REC_PRE, main=REC_MAIN) == 0:
    sys.exit('mutant survived: no bound between records')
print('k165 report wait: recovery bound PASS; %d mutants killed PASS' % (len(MUT) + 1))
