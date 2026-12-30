#!/usr/bin/env python3
"""K136: the leader fills the abort hint of a publication-stage PREPARE, and only the leader does.

host_propose_hinted and host_stage_hint_one are cut out of raft_host.c and compiled with stubs for everything
they call. What reaches host_propose_impl (the one function that appends to the log) is captured byte for byte:
- a PREPARE and a TXN_BATCH of PREPAREs proposed by the group's leader carry the hint (the value
  efs_meta_pub_stage_abort_hint wrote) in the trailer of EVERY stage item, same length, caller's buffer untouched;
- a follower, an entry host_propose_impl refuses (host_tag_bad), an incompatible group and a PREPARE of another
  kind or without a stage trailer reach host_propose_impl unchanged and the leader's read is never made.
Mutants this must kill: the filled copy is dropped (cmd = cp), only the first batch item is filled, the role
check is gone, the refusal gate is gone.
"""
from pathlib import Path
import os, shlex, subprocess, tempfile
import csrc
root = Path(__file__).resolve().parents[1]
s = csrc.module('raft_host')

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
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "efs/meta_cmd.h"
#include "efs/meta_apply.h"
#include "efs/kv_key.h"
#include "efs/txn.h"
#include "efs/raft.h"
struct efs_raft_host { void *kv; pthread_mutex_t mu; };
static int role_leader = 1, tag_bad, incompatible;
static int hint_calls, impl_calls;
static uint8_t seen[1024];
static uint32_t seen_len;
static int host_tag_bad(uint8_t g, const uint8_t *c, uint32_t n) { (void)g; (void)c; (void)n; return tag_bad; }
static int host_group_incompatible(struct efs_raft_host *h, uint8_t g) { (void)h; (void)g; return incompatible; }
static void *group_raft(struct efs_raft_host *h, uint8_t g) { (void)h; (void)g; return (void *)1; }
static int efs_raft_role_stub(void *r) { (void)r; return role_leader ? EFS_RAFT_LEADER : EFS_RAFT_FOLLOWER; }
#define efs_raft_role(r) efs_raft_role_stub(r)
static int host_stage_hint_coord(void *u, const struct efs_txid *t, uint32_t c, int *d) { (void)u; (void)t; (void)c; (void)d; return 0; }
int efs_meta_pub_stage_abort_hint(struct efs_kv *kv, const uint8_t *k, uint32_t kl, const struct efs_txid *self,
                                  efs_txn_coord_fn coord, void *ctx, uint8_t out[16])
{ (void)kv; (void)k; (void)kl; (void)self; (void)coord; (void)ctx; hint_calls++; memset(out, 0xAB, 16); return 0; }
static int host_propose_impl(struct efs_raft_host *h, uint8_t g, const uint8_t *cmd, uint32_t clen, uint64_t *idx,
                             uint64_t *term, int *lh, int local_only)
{ (void)h; (void)g; (void)idx; (void)term; (void)lh; (void)local_only;
  impl_calls++; seen_len = clen; memcpy(seen, cmd, clen); return 0; }
''' + function('static void host_stage_hint_one(') + '\n' + function('static int host_propose_hinted(') + r'''
#define KLEN 27u
/* one stage PREPARE: tag, kind, txid, 1 part, shard, klen, key (chunk kind), stage record + zero hint */
static uint32_t prepare(uint8_t *o, uint8_t kind, uint32_t trailer)
{
    uint32_t n = 0, i;
    memset(o, 0, 512);
    o[n++] = EFS_MD_CMD_PREPARE; o[n++] = kind;
    for (i = 0; i < 16; i++) o[n++] = (uint8_t)(0x10 + i);
    o[n++] = 1; o[n++] = 0; o[n++] = 0; o[n++] = 0; o[n++] = 5;
    o[n++] = 0; o[n++] = KLEN;
    o[n + 2] = EFS_KV_KIND_CHUNK; n += KLEN;
    n += trailer;
    return n;
}
static int hinted(const uint8_t *c, uint32_t n, uint32_t at)
{ for (int i = 0; i < 16; i++) if (seen[at + i] != 0xAB) return 0; (void)c; (void)n; return 1; }
int main(void)
{
    struct efs_raft_host h = {(void *)1, PTHREAD_MUTEX_INITIALIZER};
    uint8_t cmd[512], orig[512], batch[1100];
    uint64_t idx, term; int lh;
    uint32_t n = prepare(cmd, EFS_TXN_PUBLISH, EFS_PUB_STAGE_PREPARE_LEN);
    uint32_t hint_at = n - 16;

    memcpy(orig, cmd, n);
    /* leader: the proposed bytes carry the hint, nothing else changes, the caller's buffer is untouched */
    assert(host_propose_hinted(&h, 0, cmd, n, &idx, &term, &lh, 0) == 0);
    assert(impl_calls == 1 && hint_calls == 1 && seen_len == n && hinted(seen, n, hint_at));
    assert(!memcmp(seen, orig, hint_at) && !memcmp(cmd, orig, n));
    /* follower: unchanged, the leader's read is not made */
    role_leader = 0; hint_calls = 0;
    assert(host_propose_hinted(&h, 0, cmd, n, &idx, &term, &lh, 0) == 0);
    assert(hint_calls == 0 && seen_len == n && !memcmp(seen, orig, n));
    role_leader = 1;
    /* refused by the tag gate, and an incompatible group: unchanged, no read */
    tag_bad = 1;
    assert(host_propose_hinted(&h, 0, cmd, n, &idx, &term, &lh, 0) == 0);
    assert(hint_calls == 0 && !memcmp(seen, orig, n));
    tag_bad = 0; incompatible = 1;
    assert(host_propose_hinted(&h, 0, cmd, n, &idx, &term, &lh, 0) == 0);
    assert(hint_calls == 0 && !memcmp(seen, orig, n));
    incompatible = 0;
    /* another PREPARE kind, or one shorter than a stage PREPARE: unchanged, no read */
    {
        uint8_t other[512]; uint32_t m = prepare(other, EFS_TXN_PUBLISH + 1, EFS_PUB_STAGE_PREPARE_LEN);
        assert(host_propose_hinted(&h, 0, other, m, &idx, &term, &lh, 0) == 0);
        assert(hint_calls == 0 && !memcmp(seen, other, m));
        m = prepare(other, EFS_TXN_PUBLISH, 8);
        assert(host_propose_hinted(&h, 0, other, m, &idx, &term, &lh, 0) == 0);
        assert(hint_calls == 0 && !memcmp(seen, other, m));
    }
    /* TXN_BATCH of two stage PREPAREs: both items are filled, framing intact */
    {
        uint32_t at = 0, i;
        batch[at++] = EFS_MD_CMD_TXN_BATCH; batch[at++] = EFS_MD_CMD_PREPARE; batch[at++] = 0; batch[at++] = 2;
        for (i = 0; i < 2; i++) {
            batch[at++] = (uint8_t)(n >> 8); batch[at++] = (uint8_t)n;
            memcpy(batch + at, orig, n); at += n;
        }
        hint_calls = 0;
        assert(host_propose_hinted(&h, 0, batch, at, &idx, &term, &lh, 0) == 0);
        assert(hint_calls == 2 && seen_len == at);
        assert(hinted(seen, at, 4 + 2 + hint_at) && hinted(seen, at, 4 + 2 + n + 2 + hint_at));
        assert(!memcmp(seen, batch, 4 + 2) && !memcmp(seen + 4 + 2 + n, batch + 4 + 2 + n, 2));
        assert(batch[4 + 2 + hint_at] == 0);
    }
    puts("stage hint fill: leader fills every item, follower/refused/other entries unchanged PASS");
    return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-stage-hint-') as d:
    d = Path(d); cc = shlex.split(os.environ.get('CC', 'cc'))
    (d/'t.c').write_text(code)
    subprocess.run(cc + ['-std=gnu11', '-Wall', '-Wextra', '-Werror', '-Wno-unused-function', '-D_GNU_SOURCE',
                         '-I' + str(root/'include'), '-I' + str(root/'src/common'), str(d/'t.c'), '-pthread', '-o', str(d/'t')], check=True)
    subprocess.run([str(d/'t')], check=True, timeout=30)
