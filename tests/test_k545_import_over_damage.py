#!/usr/bin/env python3
"""K545: an import that was running when the store was found damaged finishes without ending the failed state.

Compiles the end of a finished import (the halt-healing block) and host_store_failed (raft_host.c) over stubs. A halt
for an entry this build could not apply heals with the image (W130/K6); a damaged store's halt does not.
"""
import subprocess, tempfile
from pathlib import Path

import csrc

s = (csrc.root / 'src/server/raft_host.c').read_text()
a = s.index('        /* W130/K6: an image that covers the halt point')
heal = s[a:s.index('        pthread_mutex_unlock(&h->snap_mu);', a)]
a = s.index('static int host_store_failed(')
failed = s[a:s.index('\n}\n', a) + 3]
C = r'''
#include <stdint.h>
#include <stdio.h>
#include "efs/common.h"
#define HOST_NGROUPS 2
struct host_group { int hosted; void *r; int damaged_row, incompatible, halt_txn; uint64_t import_incl, incompat_index; unsigned group; };
struct efs_raft_host { struct host_group g[HOST_NGROUPS]; };
static int efs_raft_apply_failed(const void *r) { (void)r; return 0; }
static void efs_telemetry_log(int l, const char *f, ...) { (void)l; (void)f; }
@FAILED@
static void finished(struct host_group *g)
{
@HEAL@
}
int main(void)
{
    struct efs_raft_host h = {0};
    struct host_group *g = &h.g[0];
    int bad = 0;
    for (int damaged = 0; damaged < 2; damaged++) {
        *g = (struct host_group){.hosted = 1, .damaged_row = 1, .incompatible = 1, .import_incl = 9, .incompat_index = 5,
                                 .halt_txn = damaged ? EFS_ERR_STORE : 0};
        finished(g);
        if (host_store_failed(&h) != damaged || g->incompatible != damaged) {
            printf("FAIL damaged=%d: store_failed=%d halted=%d\n", damaged, host_store_failed(&h), g->incompatible);
            bad = 1;
        }
    }
    return bad;
}
'''
with tempfile.TemporaryDirectory() as d:
    src = Path(d) / 't.c'
    src.write_text(C.replace('@FAILED@', failed).replace('@HEAL@', heal))
    subprocess.run(['cc', '-std=c11', '-w', '-I', str(csrc.root / 'include'), '-o', d + '/t', str(src)], check=True)
    p = subprocess.run([d + '/t'], timeout=60)
    print('PASS' if not p.returncode else 'FAIL', 'test_k545_import_over_damage')
    raise SystemExit(p.returncode)
