#!/usr/bin/env python3
"""K329: a redo of a rights change resumes at the commit that failed (host_delegation_sync, sliced).
The member answering a redo may be another one than the first call's: it knows only its applied state."""
from pathlib import Path
import subprocess, tempfile
import csrc
root = Path(__file__).resolve().parents[1]
s = csrc.module('raft_host')
a = s.index('static int host_delegation_sync(')
body = s[a:s.index('\n}', a) + 2]
code = r'''
#include "efs/common.h"
#include "efs/delegation.h"
#include "efs/meta_cmd.h"
#include <assert.h>
#define host_read_mark(h,s) ((void)0)
#define host_read_mark_group(h,g) ((void)0)
#define host_read_mark_all() ((void)0)
#include <stdio.h>
#include <string.h>
struct efs_raft_host {struct efs_kv *kv;};
static int hosts_other = 1, applied, step_rc[4], steps, step_cmd[4], step_group[4];
void efs_delegation_mirror_command(efs_ino_t i, uint64_t g, const struct efs_delegation *d, uint8_t c[EFS_MD_DELEG_MIRROR_LEN])
{(void)i;(void)g;(void)d;memset(c, 0, EFS_MD_DELEG_MIRROR_LEN);c[0] = EFS_MD_CMD_SESSION;c[1] = EFS_MD_SESS_DELEG_MIRROR;}
int efs_delegation_mirror_proof(struct efs_kv *kv, const uint8_t *c)
{(void)kv;assert(c[1] == EFS_MD_SESS_DELEG_SYNC);return applied ? EFS_OK : EFS_ERR_STALE;}
static int host_hosts(struct efs_raft_host *h, uint8_t g){(void)h;assert(g == 2);return hosts_other;}
static int host_delegation_step(struct efs_raft_host *h, uint8_t g, const uint8_t *c)
{
    (void)h;
    step_cmd[steps] = c[1];step_group[steps] = g;
    int rc = step_rc[steps++];
    if (c[1] == EFS_MD_SESS_DELEG_MIRROR && (rc == EFS_OK || rc == EFS_ERR_BUSY))
        applied = 1; /* a commit that answered busy at the apply wait lands later */
    return rc;
}
''' + body + r'''
static int run(void)
{
    struct efs_raft_host h = {0};struct efs_delegation d = {0};
    steps = 0;
    return host_delegation_sync(&h, 0, 5, 1, &d);
}
static void reset(void){applied = 0;hosts_other = 1;memset(step_rc, 0, sizeof(step_rc));steps = 0;}
int main(void)
{
    reset(); /* a first attempt: both commits, the other group first, then the file's */
    assert(!run() && steps == 2 && step_cmd[0] == EFS_MD_SESS_DELEG_MIRROR && step_group[0] == 2 &&
           step_cmd[1] == EFS_MD_SESS_DELEG_SYNC && step_group[1] == 0);
    /* the second commit failed; a redo, here on whatever member answers it, finds the first applied */
    assert(applied);
    assert(!run() && steps == 1 && step_cmd[0] == EFS_MD_SESS_DELEG_SYNC && step_group[0] == 0);
    reset();step_rc[1] = EFS_ERR_BUSY; /* first call: mirror ok, sync busy */
    assert(run() == EFS_ERR_BUSY && steps == 2);
    memset(step_rc, 0, sizeof(step_rc)); /* redo: one commit instead of two */
    assert(!run() && steps == 1 && step_cmd[0] == EFS_MD_SESS_DELEG_SYNC);
    reset();step_rc[0] = EFS_ERR_BUSY; /* the first commit answered busy at the apply wait, and landed after */
    assert(run() == EFS_ERR_BUSY && steps == 1);
    memset(step_rc, 0, sizeof(step_rc));
    assert(!run() && steps == 1 && step_cmd[0] == EFS_MD_SESS_DELEG_SYNC); /* the abandoned commit is not proposed again */
    reset();hosts_other = 0;applied = 1; /* the other group is not hosted here: nothing to read, both commits */
    assert(!run() && steps == 2 && step_cmd[0] == EFS_MD_SESS_DELEG_MIRROR);
    reset();step_rc[0] = EFS_ERR_NOT_PRIMARY; /* failure of the first commit ends the call */
    assert(run() == EFS_ERR_NOT_PRIMARY && steps == 1);
    puts("K329 rights change: a redo resumes at the commit that failed, from applied state alone PASS");
}
'''
with tempfile.TemporaryDirectory(prefix='efs-k329-resume-') as d:
    p = Path(d) / 't.c'; p.write_text(code)
    subprocess.run(['cc', '-std=gnu11', '-Wall', '-Wextra', '-Werror', '-I' + str(root / 'include'), str(p), '-o', str(p.with_suffix(''))], check=True)
    subprocess.run([str(p.with_suffix(''))], check=True)
