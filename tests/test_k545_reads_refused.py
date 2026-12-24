#!/usr/bin/env python3
"""K545: a member whose apply has failed answers no linearizable read, in any group (the groups share one store).

Compiles host_read_index (raft_host.c) over stubs: the read proof itself succeeds, and one group's core reports a
failed apply. Red without the check: the group that had nothing left to apply still answers from the failed store.
"""
import subprocess, tempfile
from pathlib import Path

import csrc

s = csrc.module('raft_host')
a = s.index('static int host_store_failed(') if 'static int host_store_failed(' in s else None
b = s.index('static int host_read_index(struct efs_raft_host *h,uint8_t group,int *hint)\n{')
fn = s[b if a is None else a:s.index('\n}\n', b) + 3]

C = r'''
#include <stdint.h>
#include <stdio.h>
#include "efs/common.h"
#define HOST_NGROUPS 2
struct efs_raft { int failed; };
struct host_group { struct efs_raft *r; int hosted; };
struct efs_raft_host { struct host_group g[HOST_NGROUPS]; int rp; };
__attribute__((unused)) static int efs_raft_apply_failed(const struct efs_raft *r) { return r->failed; }
static int read_proof_read(int *rp, uint8_t g, int *hint) { (void)rp; (void)g; (void)hint; return EFS_OK; }
@FN@
int main(void)
{
    struct efs_raft sound = {0}, sick = {0};
    struct efs_raft_host h = {{{&sound, 1}, {&sick, 1}}, 0};
    int hint = -1, bad = 0;
    if (host_read_index(&h, 1, &hint) != EFS_OK) { puts("FAIL a sound member refused a read"); bad = 1; }
    sick.failed = 1;
    if (host_read_index(&h, 1, &hint) == EFS_OK) { puts("FAIL failed member answered in the idle group"); bad = 1; }
    if (host_read_index(&h, 2, &hint) == EFS_OK) { puts("FAIL failed member answered in the failed group"); bad = 1; }
    return bad;
}
'''

with tempfile.TemporaryDirectory() as d:
    src = Path(d) / 't.c'
    src.write_text(C.replace('@FN@', fn))
    subprocess.run(['cc', '-std=c99', '-D_GNU_SOURCE', '-I', str(csrc.root / 'include'), '-o', d + '/t', str(src)],
                   check=True)
    p = subprocess.run([d + '/t'])
    print('PASS' if not p.returncode else 'FAIL', 'test_k545_reads_refused')
    raise SystemExit(p.returncode)
