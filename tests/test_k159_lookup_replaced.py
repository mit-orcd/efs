#!/usr/bin/env python3
"""K159: a LOOKUP whose dentry names an inode that a rename removed before the inode read is
re-read by the server at once, never answered BUSY to a client whose retry sleeps 50 ms.

Compiles the production server_raft_host_lookup wrapper around a stub of one read pass and checks
(1) a replacement seen N < bound times answers OK after N+1 passes, each pass after the first waiting for
the dentry group to apply past what the previous pass read (and not waiting when it already has), (2) a persistent one answers BUSY
once one read grant (HOST_READ_TRIES x HOST_TICK_US, no new number) has passed, (3) a BUSY that is not a replacement is never re-run, (4) both replacement
sites of the real read pass raise the flag."""
import os, re, shlex, subprocess, tempfile
from pathlib import Path
import csrc
s = csrc.module('raft_host')
wrap = s[s.index('void server_raft_host_lookup('):]
wrap = wrap[:wrap.index('\n}\n') + 3]
once = s[s.index('static void host_lookup_once('):]
once = once[:once.index('\n}\n')]
assert once.count('t_lookup_replaced = 1;') == 2, 'both replacement sites (remote inode group, local) raise the flag'
assert 'out->status = EFS_INODE_RPC_BUSY;\n                t_lookup_replaced = 1;' in once
assert 'rc = EFS_ERR_BUSY; /* retry the complete name lookup across replacement */\n        t_lookup_replaced = 1;' in once
src = r'''
#include <assert.h>
#include <stdint.h>
#include <stddef.h>
#define EFS_OK 0
#define EFS_INODE_RPC_BUSY 7
#define EFS_INODE_RPC_OK 0
#define EFS_INODE_RPC_NOT_PRIMARY 9
#define EFS_INODE_RPC_ERROR 1
#define EFS_ERR_NOT_PRIMARY (-15)
#define HOST_READ_TRIES 80
#define HOST_TICK_US 5000
typedef uint64_t efs_ino_t;
struct efs_msg_inode_reply { int status; };
struct efs_msg_inode_lookup_reply { struct efs_msg_inode_reply rpc; };
static void set_inode_rc(struct efs_msg_inode_reply *r, int rc, int hint) { (void)hint; r->status = rc == EFS_ERR_NOT_PRIMARY ? EFS_INODE_RPC_NOT_PRIMARY : EFS_INODE_RPC_ERROR; }
static __thread int t_lookup_replaced;
static __thread uint8_t t_lookup_group;
static __thread uint64_t t_lookup_applied;
struct host_view { int has; uint64_t applied; };
struct efs_raft_host { int gv; };
#define host_accepting(h) ((void)(h),1)
static struct efs_raft_host host_obj, *g_host = &host_obj;
static uint64_t applied_now, clock_us;
static uint64_t now_us_(void) { return clock_us; }
#define PASS_US 20000ull
static int waits, wait_rc, last_wait_idx;
static void host_view_get(int *gv, uint8_t g, struct host_view *v) { (void)gv; (void)g; v->has = 1; v->applied = applied_now; }
static int host_wait_applied(struct efs_raft_host *h, uint8_t g, uint64_t idx, int *hint)
{ (void)h; (void)g; (void)hint; waits++; last_wait_idx = (int)idx; applied_now = idx; clock_us += PASS_US; return wait_rc; }
static int passes, replaced_for, other_busy;
static void host_lookup_once(efs_ino_t parent, const char *name, struct efs_msg_inode_lookup_reply *reply)
{
    (void)parent; (void)name;
    passes++; clock_us += PASS_US;
    t_lookup_group = 3; t_lookup_applied = 10;
    if (other_busy) { reply->rpc.status = EFS_INODE_RPC_BUSY; return; }
    if (passes <= replaced_for) { reply->rpc.status = EFS_INODE_RPC_BUSY; t_lookup_replaced = 1; return; }
    reply->rpc.status = EFS_INODE_RPC_OK;
}
''' + wrap + r'''
static int run(int rep, int other, int *st) {
    struct efs_msg_inode_lookup_reply r = {{0}};
    passes = 0; replaced_for = rep; other_busy = other; waits = 0; wait_rc = 0; applied_now = 10; clock_us = 0;
    server_raft_host_lookup(1, "f", &r); *st = r.rpc.status; return passes;
}
int main(void) {
    int st;
    assert(run(0, 0, &st) == 1 && st == EFS_INODE_RPC_OK);
    assert(run(3, 0, &st) == 4 && st == EFS_INODE_RPC_OK);                         /* replaced 3 times: answered, no BUSY */
    /* a dangling dentry stays BUSY once one read grant (400 ms) has passed: 20 ms per pass and wait here (only the first pass waits: later ones see the group applied), so 19 passes,
     * and the clock stops at the grant plus the wait in progress (never more than 2 grants) */
    assert(run(1000, 0, &st) == 19 && st == EFS_INODE_RPC_BUSY && clock_us >= 400000 && clock_us <= 800000);
    assert(run(0, 1, &st) == 1 && st == EFS_INODE_RPC_BUSY && waits == 0);        /* another BUSY is not re-run */
    assert(run(1, 0, &st) == 2 && waits == 1 && last_wait_idx == 11);              /* waits for the apply past what it read */
    applied_now = 99; passes = 0; replaced_for = 1; other_busy = 0; waits = 0; clock_us = 0;
    { struct efs_msg_inode_lookup_reply r = {{0}}; server_raft_host_lookup(1, "f", &r);
      assert(passes == 2 && waits == 0); }                                         /* already applied past: no wait */
    wait_rc = 2; applied_now = 10; passes = 0; replaced_for = 1; waits = 0; clock_us = 0;      /* the apply wait expired */
    { struct efs_msg_inode_lookup_reply r = {{0}}; server_raft_host_lookup(1, "f", &r);
      assert(passes == 1 && waits == 1 && r.rpc.status == EFS_INODE_RPC_BUSY); }
    return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-k159-') as d:
    p = Path(d) / 't.c'; p.write_text(src)
    subprocess.run(shlex.split(os.environ.get('CC', 'cc')) + ['-std=gnu11', '-Wall', '-Wextra', '-Werror', str(p), '-o', str(p.with_suffix(''))], check=True)
    subprocess.run([str(p.with_suffix(''))], check=True)
print('K159 lookup replaced: server re-reads at once, bounded, only for a replacement PASS')
