#!/usr/bin/env python3
"""K545: a member whose store fails with I/O errors takes no snapshot image into it, and says so.

Compiles the head of host_snap_chunk (raft_host.c) over stubs: with apply failed the chunk is answered STORE, "takes no image" (K507's
answer for a damaged store) before any file is opened; otherwise it goes on. K507's halt answers STORE on its own too.
"""
import subprocess, tempfile
from pathlib import Path

import csrc

s = (csrc.root / 'src/server/raft_host.c').read_text()
a = s.index('static int host_snap_chunk(')
b = s.index('    /* Retry of the chunk that closed the file', a)
C = r'''
#include <stdint.h>
#include <stdio.h>
#include "efs/common.h"
struct efs_raft_host { int kv; };
struct host_group { struct efs_raft_host *host; void *r; unsigned group; int halt_txn; }; /* halt_txn: K507's */
static int failed, lines;
static int efs_raft_apply_failed(const void *r) { (void)r; return failed; }
static void efs_telemetry_log(int l, const char *f, ...) { (void)l; (void)f; lines++; }
@FN@
    return 99; /* went on */
}
int main(void)
{
    struct efs_raft_host h = {1};
    struct host_group g = {&h, 0, 1};
    int ok = host_snap_chunk(&g, 5, 1, 0, 0, 0, 0) == 99 && !lines;
    g.halt_txn = EFS_ERR_STORE; /* K507's condition alone */
    ok = ok && host_snap_chunk(&g, 5, 1, 0, 0, 0, 0) == EFS_ERR_STORE && !lines;
    g.halt_txn = 0;
    failed = 1; /* K545's condition alone */
    int a = host_snap_chunk(&g, 5, 1, 0, 0, 0, 0), b = host_snap_chunk(&g, 5, 1, 0, 0, 0, 1);
    ok = ok && a == EFS_ERR_STORE && b == EFS_ERR_STORE && lines == 1;
    if (!ok) printf("FAIL rc=%d,%d lines=%d\n", a, b, lines);
    return !ok;
}
'''
with tempfile.TemporaryDirectory() as d:
    src = Path(d) / 't.c'
    src.write_text(C.replace('@FN@', s[a:b]))
    subprocess.run(['cc', '-std=c11', '-w', '-I', str(csrc.root / 'include'), '-o', d + '/t', str(src)], check=True)
    p = subprocess.run([d + '/t'], timeout=60)
    print('PASS' if not p.returncode else 'FAIL', 'test_k545_image_refused')
    raise SystemExit(p.returncode)
