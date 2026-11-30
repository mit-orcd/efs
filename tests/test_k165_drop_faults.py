#!/usr/bin/env python3
"""K165 unit: the real host_drop_parts with the real TXN_BATCH builder and frame check, the one release of a rename's pins (a refused
pin, a failed PREPARE, a failed commit guard).

 - the DROPs of a group are ONE entry (a TXN_BATCH of DROPs; a lone shard is a plain DROP): 64 parts on two groups are two
   proposals, not 64 (a non-leader handler's propose is a blocking round to that group's leader), and the frame check the
   apply and the proposal gate share admits every entry; every entry is proposed before the one wait over all of them;
 - a proposal that fails (no leader) is the result, the entries that were proposed are still waited for, and a finisher ABORT is queued;
 - a wait that fails (the DROP lost to a leader change) is the result and a finisher ABORT is queued, so the pin cannot stand;
 - a clean release queues nothing; more parts than EFS_TXN_MAX_PART is refused before anything is proposed.
Mutants (each must fail): one proposal per shard; the wait inside the proposal path; no finisher ABORT after a failed wait; a failed
proposal skips the wait; DROP not admitted by the frame check.
EFS_RAFT_HOST_SOURCE=<old raft_host.c> is the negative control."""
from pathlib import Path
import os, shlex, subprocess, sys, tempfile
import csrc
root = Path(__file__).resolve().parents[1]
s = csrc.module('raft_host')
def cut(start, end):
    i = s.index(start)
    return s[i:s.index(end, i)]
a = s.index('static int host_drop_parts(')
FN = (cut('static uint32_t txn_batch_shard(', 'static int apply_txn_batch_cmd(') +
      cut('#define HOST_TXN_BATCH_BYTES', '#if EFS_FAULTS\n/* K121 test hook (tests/test_k121_late_entry.py)') +
      s[a:s.index('\n}', a) + 2])
PRE = r'''
#include "efs/common.h"
#include "efs/txn.h"
#include "efs/kv_key.h"
#include "efs/meta_cmd.h"
#include "efs/byteorder.h"
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define HOST_FIN_ABORT 2
#define HOST_RETIRE_LEN 29u
#define HOST_NGROUPS 2
static void wr32be(uint8_t *p, uint32_t v) { efs_store_be32(p, v); }
static uint32_t rd32be(const uint8_t *p) { return efs_load_be32(p); }
struct efs_raft_host { int unused; };
struct host_idx_ref { uint8_t group; uint64_t idx; uint64_t term; };
static int n_prop, n_wait, wait_n_last, n_fin, fin_kind, order_ok = 1, fail_prop_at = -1, wait_rc;
static uint8_t prop_group[16]; static uint8_t prop_cmd[16][4096]; static uint32_t prop_len[16];
static void pack_drop(uint8_t *out, const struct efs_txid *t, uint32_t shard) { (void)t; memset(out, 0, 21); out[0] = EFS_MD_CMD_DROP; wr32be(out + 17, shard); }
static int host_propose(struct efs_raft_host *h, uint8_t g, const uint8_t *c, uint32_t n, uint64_t *idx, uint64_t *term, int *hint)
{ (void)h; (void)hint; if (n_wait) order_ok = 0; if (n_prop == fail_prop_at) { n_prop++; return EFS_ERR_NOT_PRIMARY; }
  prop_group[n_prop] = g; prop_len[n_prop] = n; memcpy(prop_cmd[n_prop], c, n); n_prop++; *idx = 1; *term = 1; return EFS_OK; }
static int host_command_cohort_add(struct efs_raft_host *h, struct host_idx_ref *r, const uint8_t *c, uint32_t n, int *hint) { (void)h; (void)r; (void)c; (void)n; (void)hint; abort(); }
static int host_wait_refs(struct efs_raft_host *h, struct host_idx_ref *r, int n, int *hint) { (void)h; (void)r; (void)hint; n_wait++; wait_n_last = n; return wait_rc; }
uint32_t efs_txn_coordinator(const struct efs_txid *t, const struct efs_txn_parts *p) { (void)t; return p->shard[0]; }
static int fin_parts;
static void host_fin_add(struct efs_raft_host *h, const struct efs_txid *t, const struct efs_txn_parts *p, uint32_t c, int k) { (void)h; (void)t; (void)c; n_fin++; fin_kind = k; fin_parts = (int)p->n; }
static void efs_telemetry_log(int l, const char *f, ...) { (void)l; (void)f; }
static uint8_t efs_raft_shard_group(uint32_t sh) { return (uint8_t)(sh & 1); }
'''
MAIN = r'''
static void reset(void) { n_prop = n_wait = wait_n_last = n_fin = fin_kind = fin_parts = 0; order_ok = 1; fail_prop_at = -1; wait_rc = EFS_OK; }
static void frames_ok(void)
{
    for (int i = 0; i < n_prop; i++) {
        int foreign;
        if (prop_cmd[i][0] == EFS_MD_CMD_TXN_BATCH)
            assert(txn_batch_frame_check(prop_cmd[i], prop_len[i], prop_group[i], &foreign) == EFS_OK && !foreign);
        else
            assert(prop_cmd[i][0] == EFS_MD_CMD_DROP && prop_len[i] == 21 && efs_raft_shard_group(rd32be(prop_cmd[i] + 17)) == prop_group[i]);
    }
}
int main(void)
{
    struct efs_raft_host H = {0}; struct efs_txid t; struct efs_txn_parts p; int hint = -1, rc;
    memset(&t, 0, sizeof(t)); memset(&p, 0, sizeof(p));
    p.n = 64; for (int i = 0; i < 64; i++) p.shard[i] = (uint32_t)i;                                                  /* a 64-lane victim, two groups */
    reset(); rc = host_drop_parts(&H, &t, &p, &hint);
    assert(rc == EFS_OK && n_prop == 2 && n_wait == 1 && wait_n_last == 2 && order_ok && n_fin == 0);                   /* one entry per group, then one wait */
    assert(prop_cmd[0][0] == EFS_MD_CMD_TXN_BATCH && prop_cmd[0][1] == EFS_MD_CMD_DROP && ((prop_cmd[0][2] << 8) | prop_cmd[0][3]) == 32);
    frames_ok();
    p.n = 3; reset(); rc = host_drop_parts(&H, &t, &p, &hint);                                                          /* group 0: shards 0, 2 (a batch); group 1: shard 1 (plain) */
    assert(rc == EFS_OK && n_prop == 2 && prop_cmd[0][0] == EFS_MD_CMD_TXN_BATCH && prop_cmd[1][0] == EFS_MD_CMD_DROP);
    frames_ok();
    p.n = 200 > EFS_TXN_MAX_PART ? EFS_TXN_MAX_PART : 200; for (int i = 0; i < p.n; i++) p.shard[i] = (uint32_t)(2 * i);   /* one group, over EFS_MD_TXN_BATCH_MAX: split */
    reset(); rc = host_drop_parts(&H, &t, &p, &hint);
    assert(rc == EFS_OK && n_prop == 2 && n_wait == 1 && wait_n_last == 2);
    frames_ok();
    p.n = 4; for (int i = 0; i < 4; i++) p.shard[i] = (uint32_t)i;
    reset(); fail_prop_at = 1; rc = host_drop_parts(&H, &t, &p, &hint);
    assert(rc == EFS_ERR_NOT_PRIMARY && n_prop == 2 && n_wait == 1 && wait_n_last == 1 && n_fin == 1 && fin_kind == HOST_FIN_ABORT && fin_parts == 4);
    reset(); fail_prop_at = 0; rc = host_drop_parts(&H, &t, &p, &hint);                                                 /* the FIRST group's proposal fails: later groups are never proposed */
    assert(rc == EFS_ERR_NOT_PRIMARY && n_prop == 1 && n_wait == 1 && wait_n_last == 0 && n_fin == 1 && fin_kind == HOST_FIN_ABORT && fin_parts == 4);
    reset(); wait_rc = EFS_ERR_NOT_PRIMARY; rc = host_drop_parts(&H, &t, &p, &hint);                                      /* DROP lost to a leader change */
    assert(rc == EFS_ERR_NOT_PRIMARY && n_wait == 1 && n_fin == 1 && fin_kind == HOST_FIN_ABORT);
    p.n = EFS_TXN_MAX_PART + 1; reset(); rc = host_drop_parts(&H, &t, &p, &hint);
    assert(rc == EFS_ERR_INVAL && n_prop == 0 && n_wait == 0 && n_fin == 0);
    puts("K165 drop: one entry per group, frames admitted, one wait; a failed proposal or wait queues the finisher ABORT; clean release queues nothing PASS");
    return 0;
}
'''
def run(fn):
    with tempfile.TemporaryDirectory(prefix='efs-k165-drop-', dir=os.environ.get('TMPDIR')) as d:
        p = Path(d); (p / 't.c').write_text(PRE + fn + MAIN)
        c = subprocess.run(shlex.split(os.environ.get('CC', 'cc')) + ['-std=gnu11', '-Wall', '-Wextra', '-Werror', '-Wno-unused-function',
                           '-I' + str(root / 'include'), str(p / 't.c'), '-o', str(p / 't')], capture_output=True, text=True)
        if c.returncode:
            sys.exit(c.stderr)
        return subprocess.run([str(p / 't')], capture_output=True, text=True).returncode
if run(FN) != 0:
    sys.exit('the real host_drop_parts failed the cases')
print('k165 drop faults: real function PASS')
MUT = {
 'one proposal per shard': ('        rc = host_txn_batch_add(h, &batch, efs_raft_shard_group(p->shard[i]), cmd, sizeof(cmd), hint);',
                            '        { uint64_t ix, tm; rc = host_propose(h, efs_raft_shard_group(p->shard[i]), cmd, sizeof(cmd), &ix, &tm, hint); }'),
 'wait inside the proposal path': ('    one = host_txn_batch_flush(h, &batch, hint);', '    one = host_txn_batch_flush(h, &batch, hint); (void)host_wait_refs(h, refs, n, hint);'),
 'no finisher ABORT': ('host_fin_add(h, t, p, efs_txn_coordinator(t, p), HOST_FIN_ABORT);', '(void)0;'),
 'failed proposal skips the wait': ('    one = host_wait_refs(h, refs, n, hint);', '    one = rc == EFS_OK ? host_wait_refs(h, refs, n, hint) : rc;'),
 'DROP not admitted by the frame check': ('cmd[1] != EFS_MD_CMD_DROP &&', 'cmd[1] != 0xEE &&'),
}
for name, (old, new) in MUT.items():
    if old not in FN:
        sys.exit('mutant anchor missing: ' + name)
    if run(FN.replace(old, new, 1)) == 0:
        sys.exit('mutant survived: ' + name)
print('k165 drop faults: %d mutants killed PASS' % len(MUT))
