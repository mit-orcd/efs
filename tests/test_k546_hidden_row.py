#!/usr/bin/env python3
"""K546: a member whose own store lacks a live file's inode row must not call the file deleted.

Compiles server_raft_host_inode_reaped (raft_host.c) over stubs of one member's store. A file whose row was ever
written by a transaction has a version key; with the row hidden on this member, its store looks exactly like that of
a deleted file, while the group's other voters still hold the row. Red on devel: the function asks nobody else.
The rule under test: every voter of the group is asked; "present" from any one wins; dead needs every answer that
arrives to say absent and a majority of the group (this member counted) to have answered. peer[] is what the two other
voters would answer and host_peer_inode_answer a name for that query, which a fix may change (it will be batched).
Red on devel: a live file judged deleted, and a verdict with no majority. Controls: the last two cases.
"""
import subprocess, tempfile
from pathlib import Path

import csrc

s = csrc.module('raft_host')
a = s.index('int server_raft_host_inode_reaped(')
fn = s[a:s.index('\n}\n', a) + 3]

C = r'''
#include <stdint.h>
#include <stdio.h>
#include "efs/common.h"
#include "efs/kv_key.h"
struct efs_kv;
struct efs_meta_row { int unused; };
struct efs_raft_host { struct efs_kv *kv; };
static struct efs_raft_host host = { (struct efs_kv *)1 }, *g_host = &host;
static int host_accepting(struct efs_raft_host *h) { (void)h; return 1; }
static int host_hosts(struct efs_raft_host *h, uint8_t g) { (void)h; (void)g; return 1; }
static int host_read_index(struct efs_raft_host *h, uint8_t g, int *hint) { (void)h; (void)g; (void)hint; return EFS_OK; }
/* this member's store: the inode row is not there, the version key is, no intent */
/* a member that learns its store lost a row halts itself, by the entry K507 adds */
struct host_group { int unused; };
static struct host_group slot;
static int halted;
__attribute__((unused)) static struct host_group *group_slot(struct efs_raft_host *h, uint8_t g) { (void)h; (void)g; return &slot; }
__attribute__((unused)) static void host_store_damaged(struct host_group *g) { (void)g; halted = 1; }
/* 1 present, 0 absent, -1 no answer */
static int peer[2];
__attribute__((unused)) static int host_peer_inode_answer(int voter, efs_ino_t i) { (void)i; return peer[voter]; }
static int efs_meta_apply_get_inode(struct efs_kv *kv, efs_ino_t i, struct efs_meta_row *r)
{ (void)kv; (void)i; (void)r; return EFS_ERR_NOT_FOUND; }
static int efs_txn_key_busy(struct efs_kv *kv, const uint8_t *k, uint32_t n) { (void)kv; (void)k; (void)n; return EFS_OK; }
static int efs_txn_ver_get(struct efs_kv *kv, const uint8_t *k, uint32_t n, uint64_t *v)
{ (void)kv; (void)k; (void)n; *v = 1; return EFS_OK; }
int efs_kv_key_inode(uint32_t sh, efs_ino_t i, uint8_t *out, uint32_t *len) { (void)sh; (void)i; out[0] = 0; *len = 1; return EFS_OK; }
uint8_t efs_raft_shard_group(uint32_t sh) { (void)sh; return 1; }
@FN@
int main(void)
{
    static const struct { int a, b, dead; const char *what; } c[] = {
        { 0,  1, 0, "live file: one voter absent, the other present" },
        {-1, -1, 0, "no other voter answers: no majority" },
        { 0,  0, 1, "absent on every voter" },
        { 0, -1, 1, "absent on the one voter that answers: a majority" },
    };
    int bad = 0;
    for (unsigned i = 0; i < sizeof(c) / sizeof(c[0]); i++) {
        int dead = 0, rc;
        peer[0] = c[i].a;
        peer[1] = c[i].b;
        halted = 0;
        rc = server_raft_host_inode_reaped(1000, &dead);
        int lost = c[i].a == 1 || c[i].b == 1; /* a voter has the row this store lost */
        if (halted != lost) { printf("FAIL %s: halted=%d\n", c[i].what, halted); bad = 1; }
        if ((rc == EFS_OK && dead) != c[i].dead) { printf("FAIL %s: dead=%d rc=%d\n", c[i].what, dead, rc); bad = 1; }
    }
    return bad;
}
'''

with tempfile.TemporaryDirectory() as d:
    src = Path(d) / 't.c'
    src.write_text(C.replace('@FN@', fn))
    subprocess.run(['cc', '-std=c99', '-D_GNU_SOURCE', '-I', str(csrc.root / 'include'), '-o', d + '/t', str(src)],
                   check=True)
    p = subprocess.run([d + '/t'])
    print('PASS' if not p.returncode else 'FAIL', 'test_k546_hidden_row')
    raise SystemExit(p.returncode)
