#!/usr/bin/env python3
"""K165 unit: the real server_raft_host_report wait (B2) with the real host_report_blocked.

A REPORT refused BUSY at the apply's "wait" phase is run again only when no record of the request still meets an exclusive intent:
 - K148: before the first wait on a shard the intents of a dead issuer there are resolved (host_recover_dead_issuers, once);
 - none blocked at the first look (the BUSY came from elsewhere): BUSY at once, no wait, no rerun;
 - a record blocked (any record, not the first one only): wait for the next apply of THAT record's group, again and again, and run
   the request once when nothing is blocked (not once per wake: every rerun is a proposed entry in every replica's log);
 - the bound: no wait starts after the read grant; BUSY goes to the client with no rerun;
 - a phase other than "wait", or a failed wait, leaves the reply as it is.
Mutants (each must fail): rerun on every wake; the first record only; no first look; no bound; the bound restarted on every rerun;
no early recovery; early recovery on every wake; no rerun after it; always the inode shard.
EFS_RAFT_HOST_SOURCE=<old raft_host.c> is the negative control."""
from pathlib import Path
import os, shlex, subprocess, sys, tempfile
import csrc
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
static int n_once, n_wait, wait_fail_at = -1, unblock_after = 0, unblock2 = 0, blocked_ino = 0, waits_group[64], tick_us = 0;
static int kind = 2, recover_finds, recover_ends, ended, n_rec; static uint32_t rec_shard;
static int host_recover_dead_issuers(struct efs_raft_host *h, uint32_t sh) { (void)h; n_rec++; rec_shard = sh; if (recover_ends) ended = 1; return recover_finds; }
static int efs_report_blocked(struct efs_kv *kv, efs_ino_t ino, uint32_t ci) { (void)kv; (void)ci; return !ended && blocked_ino && ino == (efs_ino_t)blocked_ino && (n_wait < unblock_after || (n_once >= 2 && n_wait < unblock2)) ? kind : 0; }
uint32_t efs_kv_lane_shard(efs_ino_t ino, uint8_t lane) { return (uint32_t)ino * 2u + lane; }
static uint8_t efs_raft_shard_group(uint32_t sh) { return (uint8_t)(sh & 1); }
static void host_view_get(int *gv, uint8_t g, struct host_view *v) { (void)gv; (void)g; v->has = 1; v->applied = (uint64_t)n_wait; }
static int host_wait_applied(struct efs_raft_host *h, uint8_t g, uint64_t idx, int *hint) { (void)h; (void)idx; (void)hint; if (n_wait == wait_fail_at) return EFS_ERR_BUSY; waits_group[n_wait++] = g; clock_us += (uint64_t)tick_us; return EFS_OK; }
static int busy_runs = 1;
static void host_report_once(const struct efs_chunk_rec *r, uint32_t c, const struct efs_ino_size_rec *ir, uint32_t ic, uint32_t f, const struct efs_opid *se, const struct efs_report_pubid *pu, struct efs_msg_inode_reply *out)
{ (void)r; (void)c; (void)ir; (void)ic; (void)f; (void)se; (void)pu; n_once++; if (n_once <= busy_runs) { out->status = EFS_INODE_RPC_BUSY; host_report_note.phase = "wait"; } else { out->status = EFS_INODE_RPC_OK; host_report_note.phase = NULL; } }
'''
MAIN = r'''
static void reset(void) { kind = 2; recover_finds = recover_ends = ended = n_rec = 0; rec_shard = 0; n_once = n_wait = 0; wait_fail_at = -1; unblock_after = 0; unblock2 = 0; blocked_ino = 0; clock_us = 1000; tick_us = 1000; busy_runs = 1; host_report_note.phase = NULL; }
int main(void)
{
    struct efs_chunk_rec recs[3]; struct efs_msg_inode_reply out;
    memset(recs, 0, sizeof(recs)); recs[0].ino = 10; recs[1].ino = 11; recs[2].ino = 11; recs[1].chunk_index = 1; recs[2].chunk_index = 3;
    reset(); memset(&out, 0, sizeof(out));                                    /* no record blocked at the first look: BUSY at once */
    server_raft_host_report(recs, 3, NULL, 0, 0, NULL, NULL, &out);
    assert(out.status == EFS_INODE_RPC_BUSY && n_once == 1 && n_wait == 0);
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
    puts("K165 report wait: PASS");
    return 0;
}
'''
def run(fn):
    with tempfile.TemporaryDirectory(prefix='efs-k165-rw-', dir=os.environ.get('TMPDIR')) as d:
        p = Path(d); (p / 't.c').write_text(PRE + fn + MAIN)
        c = subprocess.run(shlex.split(os.environ.get('CC', 'cc')) + ['-std=gnu11', '-Wall', '-Wextra', '-Werror', '-Wno-unused-function',
                           '-I' + str(root / 'include'), str(p / 't.c'), '-o', str(p / 't')], capture_output=True, text=True)
        if c.returncode:
            sys.exit(c.stderr)
        return subprocess.run([str(p / 't')], capture_output=True, text=True).returncode
if run(FN) != 0:
    sys.exit('the real server_raft_host_report failed the cases')
print('k165 report wait: real function PASS')
MUT = {
 'rerun on every wake': ('            again = 1;\n        }', '            again = 1;\n            host_report_once(recs, count, irecs, ino_count, flags, session, pubid, out);\n        }'),
 'first record only': ('    for (uint32_t i = 0; i < count; i++) {\n        int b;', '    for (uint32_t i = 0; i < (count ? 1u : 0u); i++) {\n        int b;'),
 'no first look': ('        if (!again)\n            return;\n', '        (void)again;\n'),
 'bound restarted per rerun': ('        uint8_t g = 0;\n        int hint = -1, again = 0;', '        uint8_t g = 0;\n        int hint = -1, again = 0;\n        end = now_us_() + (uint64_t)HOST_READ_TRIES * HOST_TICK_US;'),
 'no bound': ('            if (now_us_() >= end)\n                return;\n', '            (void)end;\n'),
 'no early recovery': ('                if (host_recover_dead_issuers(h, sh)) {', '                if (0) {'),
 'early recovery on every wake': ('            if (sh != recovered) {', '            if (recovered || sh) {'),
 'no rerun after the early recovery': ('                    again = 1; /* it may', '                    (void)0; /* it may'),
 'always the inode shard': ('            *shard = b == 1 ? efs_kv_inode_shard(recs[i].ino)', '            *shard = b ? efs_kv_inode_shard(recs[i].ino)'),
}
for name, (old, new) in MUT.items():
    if old not in FN:
        sys.exit('mutant anchor missing: ' + name)
    if run(FN.replace(old, new, 1)) == 0:
        sys.exit('mutant survived: ' + name)
print('k165 report wait: %d mutants killed PASS' % len(MUT))
