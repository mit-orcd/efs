#!/usr/bin/env python3
"""K381 red-before: a refused stage abort hint must be forwarded or counted.

host_stage_hint_one and host_txn_coord are cut out of raft_host.c. The stub member hosts group 0 and not the
stranded owner's coordinator group 2. Positive control: with both groups hosted an ABORT owner fills the trailer.
Red on devel: unhosted, host_txn_coord refuses, nothing is asked of another member and nothing is counted.
The fix either asks the coordinator group's leader (host_remote_cmd or host_ask_leader) or bumps
h->stage_hint_unasked; with another name or route, change this cell with it. Single-threaded.
"""
from pathlib import Path
import os, subprocess, tempfile
import csrc
from sanitize_env import cflags, wrap, timeout
root = Path(__file__).resolve().parents[1]
s = csrc.module('raft_host')

def function(head):
    a = s.index(head)
    while s.find(';', a) < s.find('{', a):
        a = s.index(head, a + 1)
    return s[a:s.index('\n}', a) + 2]

code = r'''
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include "efs/meta_cmd.h"
#include "efs/meta_apply.h"
#include "efs/kv_key.h"
#include "efs/txn.h"
#include "efs/raft.h"
#include "efs/protocol.h"
struct efs_raft_host { void *kv; int raft_id; uint64_t stage_hint_unasked; };
static int hosts_coord, forwarded, asked_local;
static int g_coord_hint;
static int host_hosts(struct efs_raft_host *h, uint8_t g) { (void)h; return g == EFS_RAFT_GROUP_SHARD || hosts_coord; }
static int host_read_index(struct efs_raft_host *h, uint8_t g, int *hint) { (void)h; (void)g; (void)hint; return EFS_OK; }
static void host_error_note(const char *w, int rc, int hint, void *ra) { (void)w; (void)rc; (void)hint; (void)ra; }
int efs_txn_decision_get(struct efs_kv *kv, uint32_t shard, const struct efs_txid *t, int *d)
{ (void)kv; (void)shard; (void)t; asked_local++; *d = EFS_TXN_ABORT; return EFS_OK; }
static __attribute__((unused)) int host_remote_cmd(struct efs_raft_host *h, uint8_t g, const uint8_t *c, uint32_t n,
                                                   struct efs_msg_raft_mkfs_reply *r, int p)
{ (void)h; (void)g; (void)c; (void)n; (void)r; (void)p; forwarded++; return EFS_ERR_NOT_PRIMARY; }
static __attribute__((unused)) int host_ask_leader(struct efs_raft_host *h, uint8_t g, const uint8_t *c, uint32_t n,
                                                   struct efs_msg_raft_mkfs_reply *r)
{ (void)h; (void)g; (void)c; (void)n; (void)r; forwarded++; return EFS_ERR_NOT_PRIMARY; }
/* the stranded owner: coordinated on shard 2 (group 2); the verdict handling is the real function's */
int efs_meta_pub_stage_abort_hint(struct efs_kv *kv, const uint8_t *k, uint32_t kl, const struct efs_txid *self,
                                  efs_txn_coord_fn coord, void *ctx, uint8_t out[16])
{
    struct efs_txid owner = {{0x42}};
    int dec = EFS_TXN_UNDECIDED;
    (void)kv; (void)k; (void)kl; (void)self;
    memset(out, 0, 16);
    if (coord(ctx, &owner, 2, &dec) == EFS_OK && dec == EFS_TXN_ABORT)
        memcpy(out, owner.bytes, 16);
    return EFS_OK;
}
''' + function('static int host_txn_coord(') + '\n' + function('static void host_stage_hint_one(') + r'''
#define KLEN 27u
int main(void)
{
    struct efs_raft_host h = {(void *)1, 0, 0};
    uint8_t cmd[512] = {0};
    uint32_t n = 0;

    cmd[n++] = EFS_MD_CMD_PREPARE; cmd[n++] = EFS_TXN_PUBLISH; n += 16;
    cmd[n++] = 1; n += 3; cmd[n++] = 5;
    cmd[n++] = 0; cmd[n++] = KLEN;
    cmd[n + 2] = EFS_KV_KIND_CHUNK; n += KLEN + EFS_PUB_STAGE_PREPARE_LEN;
    assert(efs_raft_shard_group(2) == EFS_RAFT_GROUP_SHARD2);
    hosts_coord = 1;
    host_stage_hint_one(&h, cmd, n);
    assert(asked_local == 1 && cmd[n - 16] == 0x42 && !forwarded && !h.stage_hint_unasked);
    /* the member without the coordinator group */
    memset(cmd + n - 16, 0, 16);
    hosts_coord = 0; asked_local = 0;
    host_stage_hint_one(&h, cmd, n);
    assert(!asked_local); /* it may never decide from its own KV */
    if (!forwarded && !h.stage_hint_unasked) {
        fprintf(stderr, "K381: the refused abort hint was discarded: nothing asked, nothing counted\n");
        return 1;
    }
    puts("K381 stage hint without the coordinator group: forwarded or counted PASS");
    return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-k381-') as tmp:
    p, exe = Path(tmp) / 't.c', str(Path(tmp) / 't')
    p.write_text(code)
    subprocess.run([os.environ.get('CC', 'cc'), '-std=gnu11', '-g', '-Wall', '-Wextra', '-Werror', '-Wno-unused-function',
                    *cflags(), '-I' + str(root / 'include'), str(p), '-pthread', '-o', exe], check=True)
    subprocess.run(wrap() + [exe], check=True, timeout=timeout(5))
