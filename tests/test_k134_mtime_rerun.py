#!/usr/bin/env python3
"""K134 unit: the real host_regular_mtime wrapper around a stub attempt.
 - one STALE then OK answers OK (no BUSY reaches the client, exactly two attempts); two STALEs answer BUSY (K128, exactly two
   attempts, never three); OK and a non-STALE error (BUSY, IO) are one attempt and pass through unchanged.
Mutants (each must fail): no rerun; rerun until OK (three attempts); the STALE to BUSY mapping dropped.
EFS_RAFT_HOST_SOURCE=<old raft_host.c> is the negative control."""
from pathlib import Path
import shutil, subprocess, sys, tempfile
import csrc
s = csrc.module('raft_host')
i = s.index('static int host_regular_mtime(')
fn = s[i:s.index('\n}\n', i) + 3]
PRE = r'''
#include "efs/common.h"
#include <assert.h>
#include <stdint.h>
struct efs_raft_host { int u; }; struct efs_meta_utimens { int u; }; struct efs_opid_req { int u; };
typedef uint64_t efs_ino_t;
static int script[4], calls;
static int host_regular_mtime_once(struct efs_raft_host *h, efs_ino_t ino, const struct efs_meta_utimens *u, const struct efs_opid_req *q, int *hint)
{ (void)h; (void)ino; (void)u; (void)q; (void)hint; return script[calls++]; }
'''
MAIN = r'''
static int go(int a, int b, int c) { struct efs_raft_host h; struct efs_meta_utimens u; struct efs_opid_req q; int hint = 0;
    script[0] = a; script[1] = b; script[2] = c; calls = 0; return host_regular_mtime(&h, 1, &u, &q, &hint); }
int main(void)
{
    assert(go(EFS_ERR_STALE, EFS_OK, EFS_OK) == EFS_OK && calls == 2);
    assert(go(EFS_ERR_STALE, EFS_ERR_STALE, EFS_OK) == EFS_ERR_BUSY && calls == 2);
    assert(go(EFS_OK, 9, 9) == EFS_OK && calls == 1);
    assert(go(EFS_ERR_BUSY, 9, 9) == EFS_ERR_BUSY && calls == 1);
    assert(go(EFS_ERR_IO, 9, 9) == EFS_ERR_IO && calls == 1);
    return 0;
}
'''
def run(f):
    d = tempfile.mkdtemp(); c = Path(d) / 'a.c'; c.write_text(PRE + f + MAIN)
    try: return _run(d, c)
    finally: shutil.rmtree(d, ignore_errors=True)
def _run(d, c):
    r = subprocess.run(['cc', '-I', str(csrc.root / 'include'), '-o', d + '/a', str(c)], capture_output=True, text=True)
    if r.returncode: print(r.stderr[-400:]); return -1
    return subprocess.run([d + '/a'], stderr=subprocess.DEVNULL).returncode
fails = []
if run(fn) != 0: fails.append('real code')
rr = 'rc = host_regular_mtime_once(h, ino, u, q, hint);\n    return'
muts = (('no rerun', fn.replace('    if (rc == EFS_ERR_STALE)\n        rc = host_regular_mtime_once(h, ino, u, q, hint);\n', '')),
        ('rerun until OK', fn.replace('    if (rc == EFS_ERR_STALE)\n        rc = host_regular_mtime_once', '    while (rc == EFS_ERR_STALE)\n        rc = host_regular_mtime_once')),
        ('no BUSY mapping', fn.replace('return rc == EFS_ERR_STALE ? EFS_ERR_BUSY : rc;', 'return rc;')))
for n, m in muts:
    if m == fn: fails.append('mutant did not apply: ' + n)
    elif run(m) == 0: fails.append('mutant survived: ' + n)
if fails: print('FAIL', fails); sys.exit(1)
print('PASS k134 mtime rerun: one STALE then OK answers OK, two STALEs answer BUSY, 3 mutants killed')
