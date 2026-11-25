#!/usr/bin/env python3
"""K167 unit: the rename's second read of the victim's lease set, after the pin.

The real host_victim_lease_moved and the real xput decision block of server_raft_host_rename_at run against a stub lease set:
 - no lease at the first read, an OPEN edge planted between that read and the pin: the recheck answers STALE, the attempt is dropped;
 - the retried attempt reads the lease at the decision and takes the xput branch (row kept at nlink 0, reaped at the last close);
 - no lease at either read: OK; a failed read is the result; the recheck sits after host_ug_pin and before the drop in the real function.
Mutants (each must fail): the recheck dropped from the call site; the recheck answering OK for a lease; the call site ahead of the pin.
EFS_RAFT_HOST_SOURCE=<old raft_host.c> is the negative control (the helper is missing)."""
from pathlib import Path
import os, subprocess, sys, tempfile
import csrc
s = csrc.module('raft_host')
def cut(src, start, end):
    i = src.index(start)
    return src[i:src.index(end, i)]
helper = cut(s, 'static int host_victim_lease_moved(', '\n}\n') + '\n}\n'
decide = cut(s, 'if (nrow.nlink <= 1) {\n            int held = efs_lease_any', '        } else\n            xput = 1;') + '        } else\n            xput = 1;'
fn = s[s.index('server_raft_host_rename_at('):]
site = fn[fn.index('rc = host_ug_pin(h, &ug, &hint);'):]
site = site[:site.index('goto rename_done;')]
PRE = r'''
#include "efs/common.h"
#include <assert.h>
#include <stdint.h>
#include <stdlib.h>
struct efs_kv { int unused; };
struct efs_raft_host { struct efs_kv *kv; };
struct efs_meta_row { uint64_t ino, generation; uint32_t nlink; };
static int lease, lease_rc, reads;
static int efs_lease_any(struct efs_kv *kv, uint64_t ino, uint64_t gen) { (void)kv; (void)ino; (void)gen; reads++; return lease_rc ? lease_rc : lease; }
'''
def build(helper, decide, tail=''):
    return PRE + helper + r'''
static int attempt(struct efs_raft_host *h, int plant, int *xput_out)
{
    struct efs_meta_row nrow = {7, 1, 1}; int rc = EFS_OK, xput = 0;
    ''' + decide + r'''
    if (plant) lease = 1;                                     /* the OPEN edge applies between the first read and the pin */
    if (rc == EFS_OK && !xput) rc = host_victim_lease_moved(h, &nrow);
    *xput_out = xput; return rc;
}
int main(void)
{
    struct efs_kv kv; struct efs_raft_host h = {&kv}; int x;
    assert(attempt(&h, 0, &x) == EFS_OK && !x);              /* no lease at either read */
    lease = 0; assert(attempt(&h, 1, &x) == EFS_ERR_STALE && !x);   /* edge between the read and the pin: dropped */
    assert(attempt(&h, 0, &x) == EFS_OK && x == 1);          /* the retry sees the lease: xput */
    lease = 0; lease_rc = EFS_ERR_IO; assert(attempt(&h, 0, &x) == EFS_ERR_IO); /* a failed read is the result */
    return 0;
}
'''
def run(src, name):
    d = tempfile.mkdtemp(); c = Path(d) / 'a.c'; c.write_text(src)
    r = subprocess.run(['cc', '-I', str(csrc.root / 'include'), '-o', d + '/a', str(c)], capture_output=True, text=True)
    if r.returncode: return 'build: ' + r.stderr[-300:]
    return subprocess.run([d + '/a'], stderr=subprocess.DEVNULL).returncode
def order_ok(site):
    return 'host_ug_pin(' in site and 'host_victim_lease_moved(h, &nrow)' in site and site.index('host_ug_pin(') < site.index('host_victim_lease_moved(')
good = run(build(helper, decide), 'good')
fails = []
if good != 0: fails.append('real code: %s' % (good,))
if not order_ok(site): fails.append('call site order')
m1 = run(build(helper, decide).replace('rc = host_victim_lease_moved(h, &nrow);', ';'), 'm1')
m2 = run(build(helper.replace('held ? EFS_ERR_STALE', 'held ? EFS_OK'), decide), 'm2')
k = site.index('host_victim_lease_moved'); m3 = order_ok(site[k:] + site[:k])
for n, ok in (('dropped recheck', m1 != 0), ('lease answers OK', m2 != 0), ('call before the pin', not m3)):
    if not ok: fails.append('mutant survived: ' + n)
if fails:
    print('FAIL', fails); sys.exit(1)
print('PASS k167 recheck: STALE for an edge after the first read, retry takes xput, 3 mutants killed')
