#!/usr/bin/env python3
"""K372 fix 1b (server): a seal that answers a receipt carries the receipt's inode and generation.

The real server_raft_host_retained_abandon is sliced out of src/server/raft_host.c and compiled. Its callees are
stubs: the seal's verdict, the receipt lookup (host_opid_replay), the receipt-to-reply helper (host_opid_reply_ino)
and the inode row read. Cases: a receipt that created the name (inode 7, generation 1) and one that says it existed
(EXIST). Red before the fix: the reply has no inode and no generation for the created receipt."""
import os
import re
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "src", "server", "raft_host.c")

PRELUDE = r"""
#include "efs/protocol.h"
#include "efs/opid.h"
#include "efs/kv_key.h"
#include <stdio.h>
#define host_read_mark(h,s) ((void)0)
#define host_read_mark_group(h,g) ((void)0)
#define host_read_mark_all() ((void)0)
#include <string.h>
#include <stdint.h>
struct efs_meta_row { uint64_t generation; };
struct efs_raft_host { void *kv; };
static struct efs_raft_host *g_host;
static struct efs_raft_host the_host;
static int seal_rc, host_ok = 1, hosts = 1, replay_hit = 1;
static struct efs_opid_reply receipt;
static int host_accepting(struct efs_raft_host *h) { (void)h; return host_ok; }
static int host_hosts(struct efs_raft_host *h, uint8_t group) { (void)h; (void)group; return hosts; }
static uint8_t efs_raft_shard_group(uint32_t shard) { return (uint8_t)(shard & 1); }
int efs_opid_req_valid(const struct efs_opid_req *q) { (void)q; return 1; }
static int host_abandon_seal(struct efs_raft_host *h, uint32_t shard, const struct efs_opid_req *q, int *hint)
{ (void)h; (void)shard; (void)q; (void)hint; return seal_rc; }
static void host_abandon_map(int rc, int hint, struct efs_msg_retained_abandon_reply *out);
static void host_retained_abandon_forward(struct efs_raft_host *h, const struct efs_msg_retained_abandon *request,
    struct efs_msg_retained_abandon_reply *out, uint8_t group)
{ (void)h; (void)request; (void)out; (void)group; }
static int host_opid_replay(struct efs_raft_host *h, uint32_t shard, const struct efs_opid_req *q, struct efs_opid_reply *out)
{ (void)h; (void)shard; (void)q; if (replay_hit) *out = receipt; return replay_hit; }
/* the real helper: the status follows the receipt's rc; an OK receipt fills the inode from the row */
static void host_opid_reply_ino(struct efs_raft_host *h, efs_ino_t parent, const char *name,
    const struct efs_opid_reply *rep, uint8_t covered, struct efs_msg_inode_reply *out)
{
    (void)h; (void)parent; (void)name; (void)covered;
    memset(out, 0, sizeof(*out));
    if (rep->rc == EFS_ERR_EXIST) { out->status = EFS_INODE_RPC_EXIST; return; }
    if (rep->rc != EFS_OK || !rep->ino) { out->status = EFS_INODE_RPC_ERROR; return; }
    out->status = EFS_INODE_RPC_OK;
    out->inode.ino = rep->ino;
}
static int efs_meta_apply_get_inode(void *kv, efs_ino_t ino, struct efs_meta_row *row)
{ (void)kv; (void)ino; row->generation = 1; return EFS_OK; }
static void set_inode_rc(struct efs_msg_inode_reply *out, int rc, int hint)
{ (void)hint; out->status = rc == EFS_ERR_NOT_PRIMARY ? EFS_INODE_RPC_NOT_PRIMARY : EFS_INODE_RPC_ERROR; }
static void host_fault_hold_file_unused(void) {}
"""

MAIN = r"""
static int fails;
#define CHECK(c, m) do { if (!(c)) { fprintf(stderr, "FAIL %s: %s\n", __func__, m); fails++; } } while (0)
static void abandon(struct efs_msg_retained_abandon_reply *out)
{
    struct efs_msg_retained_abandon req;
    memset(&req, 0, sizeof(req));
    req.kind = EFS_RETAINED_OP_CREATE; req.shard = 3; req.q.ack = 1; req.q.id.seq = 2; req.q.id.session_epoch = 9;
    server_raft_host_retained_abandon(&req, out);
}
int main(void)
{
    struct efs_msg_retained_abandon_reply out;
    g_host = &the_host;
    /* a receipt that created the name: the seal answers OK with the inode and its generation */
    seal_rc = EFS_OK; replay_hit = 1; memset(&receipt, 0, sizeof(receipt));
    receipt.rc = EFS_OK; receipt.ino = 7; receipt.seq = 2;
    abandon(&out);
    CHECK(out.known == 1 && out.sealed == 0, "created: known, not sealed");
    CHECK(out.rpc.status == EFS_INODE_RPC_OK, "created: status OK");
    CHECK(out.rpc.inode.ino == 7, "created: inode from the receipt");
    CHECK(out.generation == 1, "created: generation from the receipt");
    /* a receipt that says the name existed: EXIST, no inode */
    receipt.rc = EFS_ERR_EXIST; receipt.ino = 0;
    abandon(&out);
    CHECK(out.known == 1 && out.rpc.status == EFS_INODE_RPC_EXIST, "exists: known, status EXIST");
    /* a seal applied now: sealed, no receipt read */
    seal_rc = EFS_ERR_STALE;
    abandon(&out);
    CHECK(out.known == 1 && out.sealed == 1, "sealed now");
    if (fails) { fprintf(stderr, "%d failure(s)\n", fails); return 1; }
    printf("test_k372_abandon_receipt: PASS\n");
    return 0;
}
"""


def slice_function(text, header):
    start = text.index(header)
    depth = 0
    seen = False
    for i in range(start, len(text)):
        c = text[i]
        if c == "{":
            depth += 1
            seen = True
        elif c == "}":
            depth -= 1
            if seen and depth == 0:
                return text[start:i + 1]
    raise SystemExit("slice: unbalanced braces for " + header)


def main():
    with open(SRC, encoding="utf-8") as f:
        text = f.read()
    # host_abandon_map is the real mapping (it is sliced, not stubbed)
    amap = slice_function(text, "static void host_abandon_map(")
    receipt = slice_function(text, "static void host_abandon_receipt(")
    handler = slice_function(text, "void server_raft_host_retained_abandon(")
    src = PRELUDE + amap + "\n" + receipt + "\n" + handler + "\n" + MAIN
    with tempfile.TemporaryDirectory() as d:
        c = os.path.join(d, "abandon_receipt.c")
        exe = os.path.join(d, "abandon_receipt")
        with open(c, "w") as f:
            f.write(src)
        subprocess.run(["cc", "-std=gnu11", "-Wall", "-Werror=implicit-function-declaration",
                        "-I", os.path.join(ROOT, "include"), "-I", os.path.join(ROOT, "src", "common"),
                        "-o", exe, c], check=True)
        return subprocess.run([exe]).returncode


if __name__ == "__main__":
    sys.exit(main())
