#!/usr/bin/env python3
"""K545: a member whose apply has failed answers no linearizable read, in any group (the groups share one store).

Compiles host_read_index (raft_host.c) over stubs: the read proof itself succeeds, and one group's core reports a
failed apply. Red without the check: the group that had nothing left to apply still answers from the failed store.
The refusal names the group's leader when this member knows one (a new mount that is told no leader asks only this
member and fails), and names nobody when it knows none or only itself.
"""
import subprocess, tempfile
from pathlib import Path

import csrc

s = csrc.module('raft_host')
a = s.index('static int host_store_failed(') if 'static int host_store_failed(' in s else None
b = s.index('static int host_read_index(struct efs_raft_host *h,uint8_t group,int *hint)\n{')
fn = s[b if a is None else a:s.index('\n}\n', b) + 3]


def cut(head):
    i = s.index(head)
    return s[i:s.index('\n}\n', i) + 3]


fn = cut('static int host_halted_hint(') + fn + cut('static int host_read_index_pair(')

C = r'''
#include <stdint.h>
#define host_read_mark(h,s) ((void)0)
#define host_read_mark_group(h,g) ((void)0)
#define host_read_mark_all() ((void)0)
#include <stdio.h>
#include <string.h>
#include <sys/stat.h>
#include "efs/common.h"
#define HOST_NGROUPS 2
struct efs_raft { int failed; };
struct host_group { struct efs_raft *r; int hosted, damaged_row, halt_txn; };
struct efs_raft_host { struct host_group g[HOST_NGROUPS]; int rp; void *kv; int gv, raft_id; };
struct host_view { int leader; };
static int view_leader = -1;
static int host_group_retired(struct efs_raft_host *h, uint8_t g) { (void)h; (void)g; return 0; }
static void host_view_get(const int *gv, uint8_t g, struct host_view *v) { (void)gv; (void)g; v->leader = view_leader; }
struct efs_opid_reply { int rc; uint64_t ino; int64_t extra; };
struct efs_meta_row { int unused; };
struct efs_meta_stat { int unused; };
struct efs_msg_inode_reply { int rc; struct { uint64_t ino, parent; uint32_t mode, nlink; char name[EFS_MAX_NAME]; } inode; };
static int rows_read;
static void set_inode_rc(struct efs_msg_inode_reply *out, int rc, int hint) { (void)hint; out->rc = rc; }
static int efs_meta_apply_get_inode(void *kv, uint64_t ino, struct efs_meta_row *r)
{ (void)kv; (void)ino; (void)r; rows_read++; return EFS_OK; }
static void host_stat_from_row(const struct efs_meta_row *r, struct efs_meta_stat *s) { (void)r; (void)s; }
static void stat_to_inode(const struct efs_meta_stat *s, void *i) { (void)s; (void)i; }
__attribute__((unused)) static int efs_raft_apply_failed(const struct efs_raft *r) { return r->failed; }
static int read_proof_read(int *rp, uint8_t g, int *hint) { (void)rp; (void)g; (void)hint; return EFS_OK; }
static int read_proof_read_pair(int *rp, uint8_t a, uint8_t b, int *hint)
{ (void)rp; (void)a; (void)b; (void)hint; return EFS_OK; }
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
    /* this member is raft id 0; view_leader: the leader it knows of */
    static const struct { int knows, names; const char *what; } arm[] = {
        {2, 2, "a follower that knows the leader"}, {-1, -1, "no leader known"}, {0, -1, "only itself known"}};
    for (unsigned i = 0; i < 3; i++)
        for (int pair = 0; pair < 2; pair++) {
            view_leader = arm[i].knows;
            hint = -1;
            int rc = pair ? host_read_index_pair(&h, 1, 2, &hint) : host_read_index(&h, 1, &hint);
            if (rc != EFS_ERR_NOT_PRIMARY || hint != arm[i].names) {
                printf("FAIL %s%s: rc=%d names %d, wanted %d\n", arm[i].what, pair ? " (two groups)" : "",
                       rc, hint, arm[i].names);
                bad = 1;
            }
        }
    hint = -1;
    struct efs_opid_reply rep = {EFS_OK, 7, 1};
    struct efs_msg_inode_reply out = {0};
    host_remove_reply(&h, 1, "n", &rep, hint, &out);
    if (rows_read || out.rc != EFS_OK || out.inode.ino != 7) { puts("FAIL replayed remove read the failed store"); bad = 1; }
    return bad;
}
'''

a = s.index('static void host_remove_reply(')
fn += s[a:s.index('\n}\n', a) + 3]  # a replayed remove: attributes read with no proof of the inode's group
fn = ('static int host_group_incompatible(struct efs_raft_host *h, uint8_t g) { (void)h; (void)g; return 0; }\n'
      '#define efs_kv_inode_shard(i) 0u\n#define efs_raft_shard_group(s) 0\n') + fn

with tempfile.TemporaryDirectory() as d:
    src = Path(d) / 't.c'
    src.write_text(C.replace('@FN@', fn))
    subprocess.run(['cc', '-std=c99', '-D_GNU_SOURCE', '-I', str(csrc.root / 'include'), '-o', d + '/t', str(src)],
                   check=True)
    p = subprocess.run([d + '/t'])
    print('PASS' if not p.returncode else 'FAIL', 'test_k545_reads_refused')
    raise SystemExit(p.returncode)
