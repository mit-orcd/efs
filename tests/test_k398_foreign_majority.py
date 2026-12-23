#!/usr/bin/env python3
"""K398: a mount fences itself when the members that still answer as the mount's cluster cannot make a majority.

A re-format with fewer members (six to three): the three members left answer as another cluster; the other three
addresses are dark. The old cluster cannot commit with three of six, so a request on the old descriptor must not wait
for the dark half: the mount is fenced at the third foreign answer. One foreign member of three stays refused only."""
from pathlib import Path
import subprocess, sys, tempfile
root = Path(__file__).resolve().parents[1]
s = (root / 'src/client/node_cache.c').read_text()
a = s.index('static void member_declared(')
fn = s[a:s.index('\n}', a) + 2]
code = r'''
#include "client_internal.h"
#include <assert.h>
#include <stdio.h>
struct efs_client g_client;
static int fenced;
void efs_client_cluster_replaced(uint32_t f, uint32_t m){(void)f;(void)m;fenced=1;}
''' + fn + r'''
int main(void){
    /* an address that answers as ours again loses its mark: a later, other foreign member is one again, not two */
    for (int k = 0; k < EFS_MAX_NODES; k++) member_declared(k, EFS_OK);
    fenced = 0;
    g_client.node_count = 3;
    member_declared(0, EFS_ERR_FOREIGN);
    member_declared(0, EFS_OK);
    member_declared(1, EFS_ERR_FOREIGN);
    if (fenced) { puts("FAIL the mark of a member that answers as ours again did not clear"); return 1; }
    static const struct { uint32_t members, foreign; int fence; } t[] = {
        {3,1,0}, {3,2,1}, {4,1,0}, {4,2,1}, {5,2,0}, {5,3,1}, {6,2,0}, {6,3,1}, {6,6,1}, {1,1,1},
    };
    for (unsigned i = 0; i < sizeof t / sizeof *t; i++) {
        for (int k = 0; k < EFS_MAX_NODES; k++) member_declared(k, EFS_OK); /* a fresh view */
        fenced = 0;
        g_client.node_count = t[i].members;
        for (uint32_t k = 0; k < t[i].foreign; k++) member_declared((int)k, EFS_ERR_FOREIGN);
        if (fenced != t[i].fence) {
            printf("FAIL %u members, %u foreign: fenced=%d, want %d\n", t[i].members, t[i].foreign, fenced, t[i].fence);
            return 1;
        }
    }
    puts("PASS test_k398_foreign_majority");
    return 0;
}
'''
with tempfile.TemporaryDirectory() as d:
    p = Path(d) / 't.c'
    p.write_text(code)
    exe = Path(d) / 't'
    subprocess.run(['cc', '-std=gnu11', '-g', '-pthread', '-I' + str(root / 'include'), '-I' + str(root / 'src/client'), str(p), '-o', str(exe)], check=True)
    sys.exit(subprocess.run([str(exe)]).returncode)
