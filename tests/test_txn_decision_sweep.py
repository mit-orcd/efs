#!/usr/bin/env python3
"""K7/R2: the host decision sweeper reaches every live decision.

Compiles the production host_txn_decision_sweep, host_txn_retire,
pack_retire, pack_resolve and apply_txn_cmd from src/server/raft_host.c
against libefs.a and an on-disk KV LSM. host_bg_propose is the only
stand-in: a RESOLVE to the unavailable participant shard fails (its group
has no leader), any other RESOLVE succeeds, and a TXN_RETIRE is applied
through the production apply_txn_cmd on the shared store, which stands for
the coordinator group's replicated state.

Fixture: 40 live COMMIT decisions on one coordinator shard whose second
participant is unavailable, sorted first in key order (more than one
32-record page), then 20 resolvable ones. Before R2 every pass revisited
the same first page and the 20 never retired. Checked:
  1. one leader's passes retire all 20 and keep the 40 live, revisiting
     them on later rounds; the sweep keeps the shard armed while any live
     decision exists, and only a full clean wrap disarms it;
  2. a leadership change part way round (a second host, fresh cursor,
     same replicated store) completes the work;
  3. a cold restart (store closed and reopened, fresh host) does too;
  4. every verdict is still answered and no blocked decision is deleted.
Also checks the retention/recovery-age _Static_assert exists. Not covered:
a running Raft group or cluster (NOTRUN).
"""
from sanitize_env import libefs  # K416: the libefs.a this harness links
from sanitize_env import cflags  # a sanitized libefs.a needs the flags here too
from pathlib import Path
import os, re, shlex, subprocess, tempfile
import csrc
root = Path(__file__).resolve().parents[1]
s = csrc.module('raft_host')

def function(head):
    a = s.index(head)
    while s.find(';', a) < s.find('{', a):
        a = s.index(head, a + 1)
    return s[a:s.index('\n}', a) + 2]

def define_block(head):
    a = s.index(head)
    return s[a:s.index('};', a) + 2] + '\n'

def define(name):
    return re.search(r'^#define %s\b.*$' % name, s, re.M).group(0) + '\n'

sa = s.index('_Static_assert(EFS_TXN_DECISION_RETAIN_NS')
static_assert = s[sa:s.index(';', sa) + 1] + '\n'
assert 'HOST_REC_AGE_NS' in static_assert

code = ''.join(define(n) for n in ('HOST_RETIRE_LEN', 'HOST_REC_AGE_NS', 'HOST_REC_MAX',
                                   'HOST_DEC_SCAN_WORK', 'HOST_PIN_FINISH', 'HOST_DECIDE_MAX')) + r'''
#include "efs/common.h"
#include "efs/kv.h"
#include "efs/kv_key.h"
#include "efs/kv_lsm.h"
#include "efs/meta_cmd.h"
#include "efs/raft.h"
#include "efs/txn.h"
#include "efs/meta_apply.h" /* W77: RESOLVE/RETIRE apply through the publication stages */
#include <assert.h>
#define host_read_mark(h,s) ((void)0)
#define host_read_mark_group(h,g) ((void)0)
#define host_read_mark_all() ((void)0)
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
''' + static_assert + r'''
struct efs_raft_host {
    struct efs_kv *kv;
    uint32_t full_shard;
    struct efs_txid full_txid;
    int gc_running, running;
    uint64_t dec_retired, dec_retire_fail, dec_swept, dec_sweep_fail;
    uint64_t rec_found, rec_aborted, rec_resolved, rec_fail, rec_unknown;
    struct efs_txn_decision_scan dec_scan[EFS_KV_SHARD_MASK + 1];
};
static uint64_t clock_ns;
static uint64_t now_ns(void) { return clock_ns; }
static void host_rec_mark(struct efs_raft_host *h, uint32_t shard) { (void)h; (void)shard; }
static inline void host_rec_note(struct efs_raft_host *h,uint32_t shard){host_rec_mark(h,shard);}
''' + function('static void wr32be(') + function('static uint32_t rd32be(') + \
    function('static void wr64be(') + function('static uint64_t rd64be(') + r'''
#define APPLY_LOG(...) do { if (0) printf(__VA_ARGS__); } while (0)
static unsigned sweep_lines; /* one txn-sweep line per decision the sweeper takes over */
#define efs_telemetry_log(...) (sweep_lines++)
#define COORD 21u
#define BLOCKED 22u
#define OKSH 23u
#define NBLOCK 40
#define NOK 20
static unsigned blocked_tries, resolves, retires;
static int decide_rc; /* K209: what the recovery's DECIDE ABORT answers; EFS_ERR_PROTO: already COMMIT */
/* K209: a scripted answer for one RESOLVE shard; read = it was our own apply's verdict. */
static struct { int rc, read; unsigned sent; } script[64];
static __thread int host_verdict_read;
static int host_bg_propose(struct efs_raft_host *h, uint8_t group, const uint8_t *cmd,
                           uint32_t clen, int verdict);
static int apply_txn_cmd(struct efs_raft_host *h, const uint8_t *cmd, uint32_t clen);
/* K283: the batched try fails, so these cases see the per-shard loop; tests/test_fin_abort_handoff.py runs the batch. */
static int host_resolve_batch(struct efs_raft_host *h, const struct efs_txid *t, const uint32_t *shards,
                              uint32_t n, int decision, int stop)
{
    (void)h; (void)t; (void)shards; (void)n; (void)decision; (void)stop;
    return EFS_ERR_BUSY;
}
/* K148: what a recovery leaves to the finisher. */
static unsigned handed;
static struct { struct efs_txid t; struct efs_txn_parts p; uint32_t coord; int mode; } hand;
static __attribute__((unused)) void host_fin_add(struct efs_raft_host *h, const struct efs_txid *t,
                                                 const struct efs_txn_parts *p, uint32_t coord, int mode)
{
    (void)h;
    handed++;
    hand.t = *t; hand.p = *p; hand.coord = coord; hand.mode = mode;
}
''' + function('static void pack_retire(') + function('static void pack_resolve(') + \
    function('static void host_retire_send(') + \
    function('static void host_txn_retire(') + function('static uint64_t txid_ns(') + \
    define_block('struct host_resolve_miss {') + function('static int host_resolve_send(') + \
    function('static int host_resolve_shards(') + function('static int host_decision_drive(') + \
    function('static uint32_t pack_decide(') + function('static void pack_drop(') + \
    function('static void host_txn_recover_one(') + \
    function('static uint32_t host_txn_decision_sweep(') + function('static int apply_txn_cmd(') + r'''
/* K204: the pins a shrink finds; the row and the pin scan are stand-ins, the decisions are real. */
static struct efs_txid pin_t[HOST_PIN_FINISH];
static struct efs_txn_parts pin_p[HOST_PIN_FINISH];
static uint32_t pin_n;
static int pin_rc, row_rc;
static int stub_row(struct efs_meta_row *row) { memset(row, 0, sizeof(*row)); row->generation = 7; return row_rc; }
static int stub_pins(uint64_t gen, struct efs_txid *t, struct efs_txn_parts *p, uint32_t cap, uint32_t *n)
{
    assert(gen == 7 && cap >= pin_n);
    memcpy(t, pin_t, pin_n * sizeof(*t));
    memcpy(p, pin_p, pin_n * sizeof(*p));
    *n = pin_n;
    return pin_rc;
}
#define efs_meta_apply_get_inode(kv, ino, row) stub_row(row)
#define efs_meta_pub_pins(kv, ino, gen, t, p, cap, n) stub_pins(gen, t, p, cap, n)
#define efs_kv_inode_shard(ino) ((void)(ino), COORD)
''' + function('static void host_pins_finish(') + r'''
#undef efs_meta_apply_get_inode
#undef efs_meta_pub_pins
#undef efs_kv_inode_shard
/* K204: a truncate drives the unfinished transaction of its own request. The decision is the production
 * efs_txn_decide_parts; `decide_lost` stands for a DECIDE whose verdict this member never got. */
struct host_resize_ctx { struct efs_raft_host *host; int *hint; };
static int decide_lost;
static int host_resize_decide(void *user, const struct efs_txid *t, const struct efs_txn_parts *parts, int decision)
{
    struct host_resize_ctx *ctx = user;
    return decide_lost ? EFS_ERR_NOT_PRIMARY :
        efs_txn_decide_parts(ctx->host->kv, efs_txn_coordinator(t, parts), t, parts, decision);
}
''' + function('static int host_trunc_req_key(') + function('static int host_trunc_own_marks(') + r'''
static int real_apply; /* K205: every proposal goes to the production apply, none is scripted */
static int host_bg_propose(struct efs_raft_host *h, uint8_t group, const uint8_t *cmd,
                           uint32_t clen, int verdict)
{
    (void)verdict;
    if (real_apply)
        return apply_txn_cmd(h, cmd, clen);
    if (cmd[0] == EFS_MD_CMD_DECIDE) {
        assert(decide_rc);
        return decide_rc;
    }
    if (cmd[0] == EFS_MD_CMD_RESOLVE) {
        assert(clen == 22);
        uint32_t sh = rd32be(cmd + 17);
        assert(group == efs_raft_shard_group(sh));
        script[sh].sent++;
        if (script[sh].rc) { host_verdict_read = script[sh].read; return script[sh].rc; }
        if (sh == BLOCKED) { blocked_tries++; return EFS_ERR_NOT_PRIMARY; }
        if (sh == OKSH) resolves++;
        return EFS_OK;
    }
    assert(cmd[0] == EFS_MD_CMD_TXN_RETIRE && group == efs_raft_shard_group(COORD));
    retires++;
    return apply_txn_cmd(h, cmd, clen); /* the coordinator group's apply */
}
static int cmp(const void *a, const void *b) { return memcmp(a, b, 16); }
static struct efs_txid ids[NBLOCK + NOK];
static void fixture(struct efs_kv *kv)
{
    struct efs_txn_parts pb = {.n = 2, .shard = {COORD, BLOCKED}};
    struct efs_txn_parts po = {.n = 2, .shard = {COORD, OKSH}};
    uint64_t born = 1000000000000ull, seq = 0;
    int i = 0;
    while (i < NBLOCK + NOK) {
        memcpy(ids[i].bytes, &born, 8); /* host-minted shape: time, then sequence */
        memcpy(ids[i].bytes + 8, &seq, 8);
        born += 1000; seq++;
        if (efs_txn_coordinator(&ids[i], &pb) == COORD && efs_txn_coordinator(&ids[i], &po) == COORD) i++;
    }
    qsort(ids, NBLOCK + NOK, sizeof(ids[0]), cmp);
    for (i = 0; i < NBLOCK + NOK; i++)
        assert(efs_txn_decide_parts(kv, COORD, &ids[i], i < NBLOCK ? &pb : &po, EFS_TXN_COMMIT) == EFS_OK);
}
static void counts(struct efs_kv *kv, uint32_t *live, uint32_t *retired)
{
    assert(efs_txn_decision_count(kv, COORD, live, retired) == EFS_OK);
}
static void verify(struct efs_kv *kv)
{
    uint32_t live, retired;
    counts(kv, &live, &retired);
    assert(live == NBLOCK && retired == NOK);
    for (int i = 0; i < NBLOCK + NOK; i++) {
        uint8_t key[EFS_KV_KEY_MAX], v[EFS_TXN_DECISION_LIVE_MAX];
        uint32_t kl = 0, vl = sizeof(v);
        int dec = 0;
        assert(efs_kv_key_decision(COORD, ids[i].bytes, key, &kl) == EFS_OK);
        assert((efs_kv_get(kv, key, kl, v, &vl) == EFS_OK) == (i < NBLOCK)); /* blocked stay live */
        assert(efs_txn_decision_get(kv, COORD, &ids[i], &dec) == EFS_OK && dec == EFS_TXN_COMMIT);
    }
}
static struct efs_raft_host *host(struct efs_kv *kv)
{
    struct efs_raft_host *h = calloc(1, sizeof(*h));
    assert(h);
    h->kv = kv; h->gc_running = h->running = 1;
    return h;
}
int main(int argc, char **argv)
{
    (void)argc;
    struct efs_kv_lsm_cfg cfg = {EFS_KV_LSM_NOSYNC, 0, 4, 0};
    char a[512], b[512], c[512];
    snprintf(a, sizeof(a), "%s/one", argv[1]);
    snprintf(b, sizeof(b), "%s/lead", argv[1]);
    snprintf(c, sizeof(c), "%s/cold", argv[1]);
    clock_ns = 1000000000000ull + 3600ull * 1000000000ull; /* all decisions an hour old */
    uint32_t live, retired, armed;

    /* 1. One leader. */
    struct efs_kv *kv = efs_kv_lsm_open(a, &cfg); assert(kv);
    fixture(kv);
    struct efs_raft_host *h = host(kv);
    {
        /* The old first-page behaviour retires nothing: a fresh cursor's
         * first page holds only blocked decisions. */
        struct efs_raft_host *probe = host(kv);
        assert(host_txn_decision_sweep(probe, COORD, clock_ns) != 0);
        counts(kv, &live, &retired); assert(live == NBLOCK + NOK && retired == 0 && !retires);
        free(probe);
    }
    for (int pass = 0; pass < 8; pass++) assert(host_txn_decision_sweep(h, COORD, clock_ns) != 0);
    verify(kv);
    assert(retires == NOK && resolves == NOK && h->dec_retired == NOK);
    unsigned tries = blocked_tries;
    uint64_t fails = h->dec_sweep_fail;
    for (int pass = 0; pass < 6; pass++) {
        armed = host_txn_decision_sweep(h, COORD, clock_ns);
        assert(armed); /* blocked live decisions keep the shard armed */
    }
    assert(blocked_tries > tries && h->dec_scan[COORD].wraps >= 3); /* retried every round */
    assert(h->dec_sweep_fail - fails == blocked_tries - tries); /* each failed drive is counted, once */
    verify(kv);
    free(h); efs_kv_lsm_close(kv);

    /* 2. Leadership change part way round: same replicated store, new
     * leader with a fresh cursor. */
    retires = resolves = 0;
    kv = efs_kv_lsm_open(b, &cfg); assert(kv);
    fixture(kv);
    h = host(kv);
    assert(host_txn_decision_sweep(h, COORD, clock_ns)); /* first page only: all blocked */
    counts(kv, &live, &retired); assert(retired == 0);
    free(h);
    h = host(kv); /* the new leader */
    for (int pass = 0; pass < 6; pass++) assert(host_txn_decision_sweep(h, COORD, clock_ns));
    verify(kv);
    free(h); efs_kv_lsm_close(kv);

    /* 3. Cold restart part way round. */
    retires = 0;
    kv = efs_kv_lsm_open(c, &cfg); assert(kv);
    fixture(kv);
    h = host(kv);
    assert(host_txn_decision_sweep(h, COORD, clock_ns));
    free(h); efs_kv_lsm_close(kv);
    kv = efs_kv_lsm_open(c, &cfg); assert(kv);
    h = host(kv);
    for (int pass = 0; pass < 6; pass++) assert(host_txn_decision_sweep(h, COORD, clock_ns));
    verify(kv);
    assert(retires == NOK);

    /* 4. A shard whose live decisions all retire is disarmed only by a
     * clean page that covered the whole prefix from its start. */
    {
        struct efs_kv *mem = efs_kv_mem_create(); assert(mem);
        struct efs_raft_host *m = host(mem);
        struct efs_txn_parts po = {.n = 2, .shard = {COORD, OKSH}};
        assert(efs_txn_decide_parts(mem, COORD, &ids[NBLOCK], &po, EFS_TXN_COMMIT) == EFS_OK);
        unsigned lines = sweep_lines;
        assert(host_txn_decision_sweep(m, COORD, clock_ns) == 1); /* seen and retired */
        assert(m->dec_swept == 1 && sweep_lines == lines + 1);
        assert(host_txn_decision_sweep(m, COORD, clock_ns) == 0); /* full clean page */
        assert(host_txn_decision_sweep(m, 99, clock_ns) == 0);    /* never had any */
        assert(sweep_lines == lines + 1); /* nothing taken over, nothing logged */
        free(m); efs_kv_mem_free(mem);
    }
    /* 5. K204: a shrink finishes the decided publications whose pins it finds, and no others. */
    {
        struct efs_kv *mem = efs_kv_mem_create(); assert(mem);
        struct efs_raft_host *m = host(mem);
        struct efs_txn_parts pb = {.n = 2, .shard = {COORD, BLOCKED}};
        struct efs_txn_parts po = {.n = 2, .shard = {COORD, OKSH}};
        assert(efs_txn_decide_parts(mem, COORD, &ids[0], &pb, EFS_TXN_ABORT) == EFS_OK &&
               efs_txn_decide_parts(mem, COORD, &ids[NBLOCK], &po, EFS_TXN_COMMIT) == EFS_OK);
        pin_t[0] = ids[NBLOCK + 1]; pin_p[0] = po; /* undecided: not ours to finish */
        pin_t[1] = ids[0]; pin_p[1] = pb;          /* decided, a participant unavailable */
        pin_t[2] = ids[NBLOCK]; pin_p[2] = po;     /* decided */
        pin_n = 3; retires = resolves = 0; tries = blocked_tries;
        row_rc = EFS_ERR_NOT_FOUND; host_pins_finish(m, 5);
        row_rc = EFS_OK; pin_rc = EFS_ERR_IO; host_pins_finish(m, 5);
        assert(!resolves && !retires && blocked_tries == tries);
        pin_rc = EFS_OK; host_pins_finish(m, 5);
        assert(resolves == 1 && retires == 1 && blocked_tries == tries + 1);
        counts(mem, &live, &retired); assert(live == 1 && retired == 1);
        free(m); efs_kv_mem_free(mem);
    }
    /* 6. K204: the marks of the same request are decided ABORT and driven; a committed one is driven COMMIT; another
     * request's marks, a transaction with no request identity and a DECIDE without a verdict are left alone. */
    {
        struct efs_kv *mem = efs_kv_mem_create(); assert(mem);
        struct efs_raft_host *m = host(mem);
        struct efs_txn_parts po = {.n = 2, .shard = {COORD, OKSH}};
        struct efs_opid_req mine = {.id = {.client_uuid = {7}, .session_epoch = 3, .seq = 9}}, other = mine;
        static struct efs_meta_pin_plan plan;
        uint8_t key[EFS_KV_KEY_MAX];
        uint32_t kl;
        int hint = -1, have = 0;
        other.id.seq = 10;
        plan.npins = 2;
        for (uint32_t i = 0; i < plan.npins; i++)
            assert(efs_kv_key_lane(OKSH, 5, 7, (uint8_t)(i + 1), plan.pins[i].key, &plan.pins[i].klen) == EFS_OK);
        /* ids[NBLOCK]: the other request's marks on pin 0; ids[NBLOCK + 1]: mine on pin 1. */
        for (int c = 0; c < 2; c++) {
            const struct efs_opid_req *q = c == 0 ? &other : &mine;
            assert(efs_kv_key_trunc_req(OKSH, 5, q->id.client_uuid, q->id.session_epoch, q->id.seq, key, &kl) == EFS_OK);
            assert(efs_txn_prepare_guard(mem, &ids[NBLOCK + c], &po, key, kl, 0) == EFS_OK);
        }
        for (int c = 0; c < 2; c++) {
            const struct efs_meta_mtime_image *im = &plan.pins[c == 0 ? 0 : 1];
            assert(efs_txn_prepare_excl_value(mem, &ids[NBLOCK + c], &po, im->key, im->klen, NULL, EFS_TXN_ABSENT,
                                              EFS_TXN_DEL, NULL, 0) == EFS_OK);
        }
        resolves = retires = 0;
        decide_lost = 0;
        memset(script, 0, sizeof(script));
        script[COORD].rc = EFS_ERR_STALE; /* K209: the drive stops at the first failure */
        assert(host_trunc_own_marks(m, 5, &mine, &plan, &hint) == 1 && script[COORD].sent == 1 &&
               !script[OKSH].sent && !resolves && !retires);
        memset(script, 0, sizeof(script));
        decide_lost = 1;
        assert(!host_trunc_own_marks(m, 5, &mine, &plan, &hint) && !resolves && !retires);
        decide_lost = 0;
        assert(host_trunc_own_marks(m, 5, &mine, &plan, &hint) == 1 && resolves == 1 && retires == 1);
        assert(efs_txn_decision_get(mem, COORD, &ids[NBLOCK + 1], &have) == EFS_OK && have == EFS_TXN_ABORT);
        assert(efs_txn_decision_get(mem, COORD, &ids[NBLOCK], &have) == EFS_ERR_NOT_FOUND);
        /* A different inode is a different request. */
        assert(!host_trunc_own_marks(m, 6, &other, &plan, &hint) && resolves == 1);
        /* The other request's own turn, on a transaction already committed: PROTO, driven COMMIT. */
        assert(efs_txn_decide_parts(mem, COORD, &ids[NBLOCK], &po, EFS_TXN_COMMIT) == EFS_OK);
        plan.npins = 1;
        assert(host_trunc_own_marks(m, 5, &other, &plan, &hint) == 1 && resolves == 2 && retires == 2);
        assert(efs_txn_decision_get(mem, COORD, &ids[NBLOCK], &have) == EFS_OK && have == EFS_TXN_COMMIT);
        free(m); efs_kv_mem_free(mem);
    }
    /* A transaction that holds a pin and carries no identity is not touched. */
    {
        struct efs_kv *mem = efs_kv_mem_create(); assert(mem);
        struct efs_raft_host *m = host(mem);
        struct efs_txn_parts po = {.n = 2, .shard = {COORD, OKSH}};
        struct efs_opid_req mine = {.id = {.client_uuid = {7}, .session_epoch = 3, .seq = 9}};
        static struct efs_meta_pin_plan plan;
        int hint = -1, have = 0;
        plan.npins = 1;
        assert(efs_kv_key_lane(OKSH, 5, 7, 1, plan.pins[0].key, &plan.pins[0].klen) == EFS_OK);
        assert(efs_txn_prepare_excl_value(mem, &ids[NBLOCK + 3], &po, plan.pins[0].key, plan.pins[0].klen, NULL,
                                          EFS_TXN_ABSENT, EFS_TXN_DEL, NULL, 0) == EFS_OK);
        resolves = retires = 0;
        assert(!host_trunc_own_marks(m, 5, &mine, &plan, &hint) && !resolves && !retires);
        assert(efs_txn_decision_get(mem, COORD, &ids[NBLOCK + 3], &have) == EFS_ERR_NOT_FOUND);
        free(m); efs_kv_mem_free(mem);
    }
    /* K209: a refusal by a shard's apply does not keep the shards behind it from their RESOLVE; a shard
     * with no answer leaves the rest of its group (24 and 26 share one, 23 is in the other) for a later
     * pass and the other group still gets its own. Neither retires, and the first failure is returned. */
    {
        const struct { int rc, read, unsent; } k[] = {
            {EFS_ERR_STALE, 0, 0},       /* forwarded or local: no layer before apply gives STALE */
            {EFS_ERR_BUSY, 1, 0},        /* our apply's own verdict */
            {EFS_ERR_PROTO, 1, 0},
            {EFS_ERR_BUSY, 0, 1},        /* admission, apply wait or a forwarded BUSY: no verdict */
            {EFS_ERR_NOT_PRIMARY, 0, 1},
            {EFS_ERR_IO, 0, 1},          /* the forward failed */
        };
        const struct efs_txn_parts p = {.n = 4, .shard = {24, 26, 23, 25}};
        assert(efs_raft_shard_group(24) == efs_raft_shard_group(26) &&
               efs_raft_shard_group(23) != efs_raft_shard_group(24) &&
               efs_raft_shard_group(23) == efs_raft_shard_group(25));
        for (unsigned i = 0; i < sizeof(k) / sizeof(k[0]); i++) {
            memset(script, 0, sizeof(script));
            script[24].rc = k[i].rc; script[24].read = k[i].read;
            script[25].rc = EFS_ERR_NOMEM; script[25].read = 1; /* a later failure is not the one returned */
            retires = 0;
            host_verdict_read = 1; /* left over from an earlier wait: must not count */
            assert(host_decision_drive(h, &ids[0], &p, COORD, EFS_TXN_COMMIT, 0) == k[i].rc);
            assert(script[24].sent == 1 && script[26].sent == (k[i].unsent ? 0u : 1u));
            assert(script[23].sent == 1 && script[25].sent == 1 && !retires);
            /* The recovery scan goes past the same way (its record names 23, the shard it was found on). */
            struct efs_txn_pending_rec rec = {.t = ids[0], .parts = p};
            for (int sh = 23; sh <= 26; sh++) script[sh].sent = 0;
            decide_rc = EFS_ERR_PROTO;
            uint64_t failed = h->rec_fail, done = h->rec_resolved;
            host_txn_recover_one(h, 23, &rec);
            assert(script[24].sent == 1 && script[26].sent == (k[i].unsent ? 0u : 1u));
            assert(script[23].sent == 1 && script[25].sent == 1 && !retires);
            assert(h->rec_fail == failed + 1 && h->rec_resolved == done);
            /* K148: with a shard unanswered, a record the scan will not look at yet goes to the finisher, which
             * follows the new leader; a refusal does not, nor does a record the scan retries itself, nor one
             * found on a shard it does not name (the finisher would retire with that shard unresolved). */
            for (int old = 0; old < 2; old++) {
                uint64_t born = clock_ns - HOST_REC_AGE_NS + (old ? 0 : 1);
                memcpy(rec.t.bytes, &born, 8); /* txid_ns reads host order */
                handed = 0;
                host_txn_recover_one(h, 23, &rec);
                assert(handed == (unsigned)(k[i].unsent && !old));
                if (handed)
                    assert(!memcmp(&hand.t, &rec.t, sizeof(rec.t)) && hand.mode == 0 &&
                           hand.coord == efs_txn_coordinator(&rec.t, &p) && hand.p.n == p.n &&
                           !memcmp(hand.p.shard, p.shard, p.n * sizeof(p.shard[0])));
                handed = 0;
                host_txn_recover_one(h, 22, &rec);
                assert(!handed);
            }
            /* A shrink's pin finish stops at the first failure: nothing behind it is sent (ids[0] is COMMIT). */
            for (int sh = 23; sh <= 26; sh++) script[sh].sent = 0;
            pin_t[0] = ids[0]; pin_p[0] = p; pin_n = 1; row_rc = pin_rc = EFS_OK;
            host_pins_finish(h, 5);
            assert(script[24].sent == 1 && !script[26].sent && !script[23].sent && !script[25].sent && !retires);
        }
        /* K148: no verdict from the coordinator: nothing to hand over. */
        {
            struct efs_txn_pending_rec rec = {.t = ids[0], .parts = p};
            memcpy(rec.t.bytes, &clock_ns, 8);
            decide_rc = EFS_ERR_NOT_PRIMARY;
            handed = 0;
            host_txn_recover_one(h, 23, &rec);
            assert(!handed);
            decide_rc = EFS_ERR_PROTO;
        }
        /* Every shard answers: the recovery scan retires. */
        {
            struct efs_txn_pending_rec rec = {.t = ids[NBLOCK], .parts = {.n = 2, .shard = {COORD, OKSH}}};
            memset(script, 0, sizeof(script));
            retires = 0;
            handed = 0;
            uint64_t done = h->rec_resolved;
            host_txn_recover_one(h, OKSH, &rec);
            assert(!handed);
            assert(script[COORD].sent == 1 && script[OKSH].sent == 1);
            assert(retires == 1 && h->rec_resolved == done + 1);
        }
        memset(script, 0, sizeof(script));
        decide_rc = 0;
    }
    /* K205: a "once" PREPARE that reaches the other group after ABORT writes an intent there. The recovery scan
     * finds it and drops it, whether the verdict's record is live, retired or already reclaimed; the row stays. */
    for (int state = 0; state < 3; state++) {
        struct efs_kv *mem = efs_kv_mem_create(); assert(mem);
        struct efs_raft_host *m = host(mem);
        struct efs_txn_parts po = {.n = 2, .shard = {COORD, 24}};
        struct efs_txid t = {{0}}, later = {{0}};
        uint8_t key[EFS_KV_KEY_MAX], row[EFS_META_LANE_BYTES] = {0}, next[EFS_META_LANE_BYTES] = {0};
        uint8_t wire[9 + 2 * EFS_META_LANE_BYTES], got[EFS_META_LANE_BYTES];
        uint32_t kl = 0, wl = 0, gl = sizeof(got), n = 0;
        int have = 0;
        uint64_t born = 1000000000000ull;
        for (uint64_t seq = 1; ; seq++) {
            wr64be(t.bytes, born); wr64be(t.bytes + 8, seq);
            if (efs_txn_coordinator(&t, &po) == COORD) break;
        }
        for (uint64_t seq = 1; ; seq++) {
            wr64be(later.bytes, born + 100000000000ull); wr64be(later.bytes + 8, seq);
            if (efs_txn_coordinator(&later, &po) == COORD) break;
        }
        row[31] = 1; next[31] = 2;
        assert(efs_raft_shard_group(24) != efs_raft_shard_group(COORD));
        assert(efs_kv_key_lane(24, 5, 7, 1, key, &kl) == EFS_OK && efs_kv_put(mem, key, kl, row, sizeof(row)) == EFS_OK);
        assert(efs_txn_encode_excl_value(wire, sizeof(wire), &wl, row, sizeof(row), EFS_TXN_PUT, next, sizeof(next)) == EFS_OK);
        assert(efs_txn_decide_parts(mem, COORD, &t, &po, EFS_TXN_ABORT) == EFS_OK);
        if (state) assert(efs_txn_retire(mem, COORD, &t, born + 1000000000ull) == EFS_OK);
        if (state == 2) {
            assert(efs_txn_decide_parts(mem, COORD, &later, &po, EFS_TXN_ABORT) == EFS_OK);
            assert(efs_txn_retire(mem, COORD, &later, born + 100000000000ull) == EFS_OK);
        }
        assert(efs_txn_decision_get(mem, COORD, &t, &have) == (state == 2 ? EFS_ERR_STALE : EFS_OK));
        assert(efs_txn_apply_prepare(mem, EFS_TXN_EXCL_VALUE_ONCE, &t, &po, key, kl, wire, wl) == EFS_OK);
        struct efs_txn_pending_rec rec[2];
        assert(efs_txn_scan_pending(mem, 24, rec, 2, &n) == EFS_OK && n == 1 && !memcmp(&rec[0].t, &t, sizeof(t)));
        assert(efs_txn_key_busy(mem, key, kl) == EFS_ERR_BUSY);
        real_apply = 1;
        handed = 0;
        host_txn_recover_one(m, 24, &rec[0]);
        assert(!handed);
        real_apply = 0;
        assert(m->rec_fail == 0 && m->rec_unknown == (state == 2) && m->rec_resolved == (state != 2));
        assert(efs_txn_key_busy(mem, key, kl) == EFS_OK);
        assert(efs_kv_get(mem, key, kl, got, &gl) == EFS_OK && gl == sizeof(row) && !memcmp(got, row, gl));
        assert(efs_txn_scan_pending(mem, 24, rec, 2, &n) == EFS_OK && n == 0);
        free(m); efs_kv_mem_free(mem);
    }
    free(h); efs_kv_lsm_close(kv);
    puts("decision sweep: 40 blocked first, 20 later retire, blocked retried and kept live; "
         "same after a leadership change and a cold restart; retention >= 10x recovery age PASS");
    return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-txn-decision-sweep-') as d:
    d = Path(d); cc = shlex.split(os.environ.get('CC', 'cc')) + cflags()
    flags = ['-std=gnu11', '-Wall', '-Wextra', '-Werror', '-D_GNU_SOURCE', '-I'+str(root/'include'), '-I'+str(root/'src/common')]
    (d/'t.c').write_text(code)
    subprocess.run(cc+flags+[str(d/'t.c'), libefs(), '-pthread', '-lm', '-ldl', '-o', str(d/'t')], check=True)
    subprocess.run([str(d/'t'), str(d)], check=True, timeout=120)
