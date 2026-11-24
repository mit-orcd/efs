#!/usr/bin/env python3
"""K165 unit: the real host_drop_parts, the one release of a rename's pins (a refused pin, a failed PREPARE, a failed commit guard).

 - every shard's DROP is proposed before any is waited for, and the wait is one call over all of them;
 - a proposal that fails (no leader) is the result, the DROPs that were proposed are still waited for, and a finisher ABORT is queued;
 - a wait that fails (the DROP lost to a leader change) is the result and a finisher ABORT is queued, so the pin cannot stand;
 - a clean release queues nothing; more parts than EFS_TXN_MAX_PART is refused before anything is proposed.
Mutants (each must fail): the wait inside the proposal loop; no finisher ABORT after a failed wait; a failed proposal skips the wait.
EFS_RAFT_HOST_SOURCE=<old raft_host.c> is the negative control."""
from pathlib import Path
import os, shlex, subprocess, sys, tempfile
import csrc
root = Path(__file__).resolve().parents[1]
s = csrc.module('raft_host')
a = s.index('static int host_drop_parts(')
FN = s[a:s.index('\n}', a) + 2]
PRE = r'''
#include "efs/common.h"
#include "efs/txn.h"
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#define HOST_FIN_ABORT 2
struct efs_raft_host { int unused; };
struct host_idx_ref { uint8_t group; uint64_t idx; uint64_t term; };
static int n_prop, n_wait, wait_n_last, n_fin, fin_kind, order_ok = 1, fail_prop_at = -1, wait_rc;
static void pack_drop(uint8_t *out, const struct efs_txid *t, uint32_t shard) { (void)t; memset(out, 0, 21); out[0] = (uint8_t)shard; }
static int host_propose(struct efs_raft_host *h, uint8_t g, const uint8_t *c, uint32_t n, uint64_t *idx, uint64_t *term, int *hint)
{ (void)h; (void)g; (void)c; (void)n; (void)hint; if (n_wait) order_ok = 0; if (n_prop++ == fail_prop_at) return EFS_ERR_NOT_PRIMARY; *idx = 1; *term = 1; return EFS_OK; }
static int host_wait_refs(struct efs_raft_host *h, struct host_idx_ref *r, int n, int *hint) { (void)h; (void)r; (void)hint; n_wait++; wait_n_last = n; return wait_rc; }
uint32_t efs_txn_coordinator(const struct efs_txid *t, const struct efs_txn_parts *p) { (void)t; return p->shard[0]; }
static void host_fin_add(struct efs_raft_host *h, const struct efs_txid *t, const struct efs_txn_parts *p, uint32_t c, int k) { (void)h; (void)t; (void)p; (void)c; n_fin++; fin_kind = k; }
static void efs_telemetry_log(int l, const char *f, ...) { (void)l; (void)f; }
static uint8_t efs_raft_shard_group(uint32_t sh) { return (uint8_t)(sh & 1 ? 2 : 0); }
'''
MAIN = r'''
static void reset(void) { n_prop = n_wait = wait_n_last = n_fin = fin_kind = 0; order_ok = 1; fail_prop_at = -1; wait_rc = EFS_OK; }
int main(void)
{
    struct efs_raft_host H = {0}; struct efs_txid t; struct efs_txn_parts p; int hint = -1, rc;
    memset(&t, 0, sizeof(t)); memset(&p, 0, sizeof(p)); p.n = 4; for (int i = 0; i < 4; i++) p.shard[i] = (uint32_t)i;
    reset(); rc = host_drop_parts(&H, &t, &p, &hint);
    assert(rc == EFS_OK && n_prop == 4 && n_wait == 1 && wait_n_last == 4 && order_ok && n_fin == 0);                    /* all proposed, then one wait */
    reset(); fail_prop_at = 1; rc = host_drop_parts(&H, &t, &p, &hint);
    assert(rc == EFS_ERR_NOT_PRIMARY && n_prop == 4 && n_wait == 1 && wait_n_last == 3 && n_fin == 1 && fin_kind == HOST_FIN_ABORT);
    reset(); wait_rc = EFS_ERR_NOT_PRIMARY; rc = host_drop_parts(&H, &t, &p, &hint);                                      /* DROP lost to a leader change */
    assert(rc == EFS_ERR_NOT_PRIMARY && n_wait == 1 && n_fin == 1 && fin_kind == HOST_FIN_ABORT);
    p.n = EFS_TXN_MAX_PART + 1; reset(); rc = host_drop_parts(&H, &t, &p, &hint);
    assert(rc == EFS_ERR_INVAL && n_prop == 0 && n_wait == 0 && n_fin == 0);
    puts("K165 drop: all DROPs proposed before one wait; a failed proposal or wait queues the finisher ABORT; clean release queues nothing PASS");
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
 'wait inside the proposal loop': ('        if (one == EFS_OK)\n            n++;', '        if (one == EFS_OK)\n            { n++; (void)host_wait_refs(h, refs, n, hint); }'),
 'no finisher ABORT': ('host_fin_add(h, t, p, efs_txn_coordinator(t, p), HOST_FIN_ABORT);', '(void)0;'),
 'failed proposal skips the wait': ('    one = host_wait_refs(h, refs, n, hint);', '    one = rc == EFS_OK ? host_wait_refs(h, refs, n, hint) : rc;'),
}
for name, (old, new) in MUT.items():
    if old not in FN:
        sys.exit('mutant anchor missing: ' + name)
    if run(FN.replace(old, new, 1)) == 0:
        sys.exit('mutant survived: ' + name)
print('k165 drop faults: %d mutants killed PASS' % len(MUT))
