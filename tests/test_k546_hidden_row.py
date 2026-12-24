#!/usr/bin/env python3
"""K546: a member whose own store lacks a live file's inode row must not call the file deleted.

Compiles server_raft_host_inode_reaped (raft_host.c) over stubs of one member's store. A file whose row was ever
written by a transaction has a version key; with the row hidden on this member, its store looks exactly like that of
a deleted file, while the group's other voters still hold the row. Red on devel: the function asks nobody else.
peer_has_row is what another voter would answer; host_peer_inode_present is a name for that query, which a fix may
change. Cases: the voter has the row (red on devel); the file is absent everywhere (control, green on devel).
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
static int peer_has_row;
__attribute__((unused)) static int host_peer_inode_present(efs_ino_t i) { (void)i; return peer_has_row; }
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
    int dead = 0, rc, bad = 0;
    peer_has_row = 1;
    rc = server_raft_host_inode_reaped(1000, &dead);
    if (rc == EFS_OK && dead) { puts("FAIL live file, row hidden on this member: judged deleted"); bad = 1; }
    peer_has_row = 0;
    rc = server_raft_host_inode_reaped(1000, &dead);
    if (rc != EFS_OK || !dead) { puts("FAIL file absent on every voter: not judged deleted"); bad = 1; }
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
