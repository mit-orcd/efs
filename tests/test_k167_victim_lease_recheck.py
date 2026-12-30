#!/usr/bin/env python3
"""K167 unit: the rename's second read of the victim's lease set, after the pin.

The real host_victim_lease_moved, the real xput decision block and the real call-site statement of server_raft_host_rename_at
(the condition `xist && !xdir && !xput`, inside `if (ug.on)` after host_ug_pin) run against a stub lease set:
 - no lease at the first read, an OPEN edge planted between that read and the pin: STALE, the attempt is dropped;
 - the retried attempt reads the lease at the decision and takes the xput branch: the call site is not entered, OK (a
   rename whose victim row is kept for an open lease is never answered STALE);
 - a directory victim or an absent one never reads the set; a failed read is the result;
 - the recheck sits after host_ug_pin and inside the `if (ug.on)` block of the real function.
Mutants on the product source (each must fail): the call dropped; `!xput` dropped from the condition; `xist` dropped; the helper
answering OK for a lease; the order check (call after host_ug_pin, inside `if (ug.on)`) reads the real function.
EFS_RAFT_HOST_SOURCE=<old raft_host.c> is the negative control (the helper is missing)."""
from pathlib import Path
import re, shutil, subprocess, sys, tempfile
import csrc
s = csrc.module('raft_host')
def cut(src, start, end):
    i = src.index(start)
    return src[i:src.index(end, i)]
helper = cut(s, 'static int host_victim_lease_moved(', '\n}\n') + '\n}\n'
decide = cut(s, 'if (nrow.nlink <= 1) {\n            int held = efs_lease_any', '        } else\n            xput = 1;') + '        } else\n            xput = 1;'
fn = s[s.index('server_raft_host_rename_at('):]
ug = fn[fn.index('if (ug.on) {\n            /* K165: pin the victim'):]
ug = ug[:ug.index('goto rename_done;')]
CALL = re.search(r'if \(rc == EFS_OK && xist[^\n]*\n\s*rc = host_victim_lease_moved\(h, &nrow\);', ug)
PRE = r'''
#include "efs/common.h"
#include <assert.h>
#define host_read_mark(h,s) ((void)0)
#define host_read_mark_group(h,g) ((void)0)
#define host_read_mark_all() ((void)0)
#include <stdint.h>
#include <stdlib.h>
struct efs_kv { int unused; };
struct efs_raft_host { struct efs_kv *kv; };
struct efs_meta_row { uint64_t ino, generation; uint32_t nlink; };
static int lease, lease_rc, reads;
static int efs_lease_any(struct efs_kv *kv, uint64_t ino, uint64_t gen) { (void)kv; (void)ino; (void)gen; reads++; return lease_rc ? lease_rc : lease; }
'''
def build(helper, call):
    return PRE + helper + r'''
static int attempt(struct efs_raft_host *h, int xist, int xdir, int plant, int *xput_out)
{
    struct efs_meta_row nrow = {7, 1, 1}; int rc = EFS_OK, xput = 0;
    if (xist && !xdir) {
        ''' + decide + r'''
    }
    if (plant) lease = 1;                                      /* the OPEN edge applies between the first read and the pin */
    ''' + call + r'''
    *xput_out = xput; return rc;
}
int main(void)
{
    struct efs_kv kv; struct efs_raft_host h = {&kv}; int x;
    assert(attempt(&h, 1, 0, 0, &x) == EFS_OK && !x);                 /* no lease at either read */
    lease = 0; assert(attempt(&h, 1, 0, 1, &x) == EFS_ERR_STALE && !x);   /* edge between the read and the pin: dropped */
    assert(attempt(&h, 1, 0, 0, &x) == EFS_OK && x == 1);             /* the retry sees the lease: xput, never STALE */
    lease = 0; reads = 0; assert(attempt(&h, 1, 1, 1, &x) == EFS_OK && reads == 0);   /* a directory victim: not read */
    reads = 0; assert(attempt(&h, 0, 0, 1, &x) == EFS_OK && reads == 0);              /* no victim: not read */
    lease = 0; lease_rc = EFS_ERR_IO; assert(attempt(&h, 1, 0, 0, &x) == EFS_ERR_IO); /* a failed read is the result */
    return 0;
}
'''
def run(src):
    d = tempfile.mkdtemp()
    try:
        c = Path(d) / 'a.c'; c.write_text(src)
        r = subprocess.run(['cc', '-I', str(csrc.root / 'include'), '-o', d + '/a', str(c)], capture_output=True, text=True)
        if r.returncode: return 'build: ' + r.stderr[-300:]
        return subprocess.run([d + '/a'], stderr=subprocess.DEVNULL).returncode
    finally:
        shutil.rmtree(d, ignore_errors=True)
fails = []
if not CALL: print('FAIL call site not found'); sys.exit(1)
call = CALL.group(0)
if run(build(helper, call)) != 0: fails.append('real code')
pin = ug.index('host_ug_pin(h, &ug, &hint)')
if not (pin < CALL.start()): fails.append('call site is not after host_ug_pin inside the ug.on block')
muts = (('call dropped', build(helper, ';')),
        ('!xput dropped', build(helper, call.replace(' && !xput', ''))),
        ('xist dropped', build(helper, call.replace('xist && ', ''))),
        ('lease answers OK', build(helper.replace('held ? EFS_ERR_STALE', 'held ? EFS_OK'), call)))
for n, src in muts:
    if run(src) == 0: fails.append('mutant survived: ' + n)
if fails:
    print('FAIL', fails); sys.exit(1)
print('PASS k167 recheck: STALE for an edge after the first read, xput never STALE, victim kinds, 4 mutants killed')
