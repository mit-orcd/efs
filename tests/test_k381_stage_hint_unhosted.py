#!/usr/bin/env python3
"""K381: count unhosted coordinator refusals only for publication-stage hints.
Exercise the real trailer, decision and routing code with a synthetic stage owner.
"""
from pathlib import Path
import os, subprocess, tempfile
import csrc
from sanitize_env import cflags, wrap, timeout
root = Path(__file__).resolve().parents[1]
s = csrc.module('raft_host') + '\n' + csrc.module('meta_apply')

def function(head):
    a = s.index(head)
    while s.find(';', a) < s.find('{', a):
        a = s.index(head, a + 1)
    return s[a:s.index('\n}', a) + 2]

code = r'''
#include <assert.h>
#define host_read_mark(h,s) ((void)0)
#define host_read_mark_group(h,g) ((void)0)
#define host_read_mark_all() ((void)0)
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
static int g_coord_hint, read_rc, reads, owner_rc, decision = EFS_TXN_ABORT;
static unsigned logs;
static char last_log[256];
#define efs_telemetry_log(level, ...) do { logs++; snprintf(last_log, sizeof(last_log), __VA_ARGS__); } while (0)
static int host_hosts(struct efs_raft_host *h, uint8_t g) { (void)h; return g == EFS_RAFT_GROUP_SHARD || hosts_coord; }
static int host_read_index(struct efs_raft_host *h, uint8_t g, int *hint) { (void)hint; assert(host_hosts(h, g)); reads++; return read_rc; }
static void host_error_note(const char *w, int rc, int hint, void *ra) { (void)w; (void)rc; (void)hint; (void)ra; }
int efs_txn_decision_get(struct efs_kv *kv, uint32_t shard, const struct efs_txid *t, int *d)
{ (void)kv; (void)shard; (void)t; assert(hosts_coord); asked_local++; *d = decision; return EFS_OK; }
static __attribute__((unused)) int host_remote_cmd(struct efs_raft_host *h, uint8_t g, const uint8_t *c, uint32_t n,
                                                   struct efs_msg_raft_mkfs_reply *r, int p)
{ (void)h; (void)g; (void)c; (void)n; (void)r; (void)p; forwarded++; return EFS_ERR_NOT_PRIMARY; }
static __attribute__((unused)) int host_ask_leader(struct efs_raft_host *h, uint8_t g, const uint8_t *c, uint32_t n,
                                                   struct efs_msg_raft_mkfs_reply *r)
{ (void)h; (void)g; (void)c; (void)n; (void)r; forwarded++; return EFS_ERR_NOT_PRIMARY; }
static int pub_stage_owner(struct efs_kv *kv, const uint8_t *k, uint32_t kl, struct efs_txid *owner,
                           struct efs_txn_parts *parts)
{
    (void)kv; (void)k; (void)kl; (void)parts;
    memset(owner->bytes, 0x42, sizeof(owner->bytes));
    return owner_rc;
}
uint32_t efs_txn_coordinator(const struct efs_txid *t, const struct efs_txn_parts *parts)
{ (void)t; (void)parts; return 2; }
''' + '\n'.join(function(head) for head in (
    'int efs_meta_pub_stage_abort_hint(', 'static int host_txn_coord(',
    'static int host_stage_hint_coord(', 'static void host_stage_hint_one(')) + r'''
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
    uint8_t zero[16] = {0}, owner[16], *trailer = cmd + n - 16;
    struct efs_txid t;
    int dec = EFS_TXN_UNDECIDED;
    memset(owner, 0x42, sizeof(owner));
    memcpy(t.bytes, owner, sizeof(owner));

    /* No stage means no coordinator lookup, even with a stale trailer. */
    owner_rc = EFS_ERR_NOT_FOUND;
    memset(trailer, 0xff, 16);
    host_stage_hint_one(&h, cmd, n);
    assert(!memcmp(trailer, zero, 16) && !h.stage_hint_unasked && !logs && !reads && !asked_local);
    owner_rc = EFS_OK;

    /* Ordinary transaction lookups must not contribute to the stage counter. */
    assert(host_txn_coord(&h, &t, 2, &dec) == EFS_ERR_NOT_PRIMARY);
    assert(!h.stage_hint_unasked && !logs && !reads && !asked_local && dec == EFS_TXN_UNDECIDED);

    hosts_coord = 1;
    decision = EFS_TXN_COMMIT;
    host_stage_hint_one(&h, cmd, n);
    assert(reads == 1 && asked_local == 1 && !memcmp(trailer, zero, 16));
    decision = EFS_TXN_ABORT;
    host_stage_hint_one(&h, cmd, n);
    assert(reads == 2 && asked_local == 2 && !memcmp(trailer, owner, 16));
    read_rc = EFS_ERR_NOT_PRIMARY;
    host_stage_hint_one(&h, cmd, n);
    assert(reads == 3 && asked_local == 2 && !memcmp(trailer, zero, 16));
    assert(!h.stage_hint_unasked && !logs && !forwarded);

    hosts_coord = 0;
    read_rc = EFS_OK;
    for (unsigned i = 1; i <= 5; i++) {
        memset(trailer, 0xff, 16);
        host_stage_hint_one(&h, cmd, n);
        assert(h.stage_hint_unasked == i && !memcmp(trailer, zero, 16));
        assert(reads == 3 && asked_local == 2 && !forwarded);
        assert(logs == (i == 1 ? 1u : i < 4 ? 2u : 3u));
    }
    assert(strstr(last_log, "group 2 unhosted") && strstr(last_log, "stage_hint_unasked=4"));
    /* The same owner can be queried normally once the coordinator is hosted. */
    hosts_coord = 1;
    assert(host_txn_coord(&h, &t, 2, &dec) == EFS_OK && dec == EFS_TXN_ABORT);
    assert(reads == 4 && asked_local == 3 && h.stage_hint_unasked == 5 && logs == 3);
    puts("K381 stage hint counts unhosted refusals without a decision PASS");
    return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-k381-') as tmp:
    p, exe = Path(tmp) / 't.c', str(Path(tmp) / 't')
    p.write_text(code)
    subprocess.run([os.environ.get('CC', 'cc'), '-std=gnu11', '-g', '-Wall', '-Wextra', '-Werror', '-Wno-unused-function',
                    *cflags(), '-I' + str(root / 'include'), str(p), '-pthread', '-o', exe], check=True)
    subprocess.run(wrap() + [exe], check=True, timeout=timeout(5))
