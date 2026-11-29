#!/usr/bin/env python3
"""K190 evidence only, never merged: make a built tree's member say which records a REPORT lost late, and hold them.

late_loss_hooks.py TREE: rewrite TREE/src/server/raft_host.c and TREE/src/meta/meta_apply/pub_stage.c (devel
35329a2ce, or the K190 branch with ordered sets), then build tests/faults/efsd. Every edit anchors on exact text and fails if the anchor is not there exactly once.

A record is reported here when its REPORT did not publish it after the size claims left the member: refused at apply
(kind 1), its unit refused STALE at commit (kind 2), its batch proposal failed (kind 3), its unit's commit failed with
another code, BUSY in practice (kind 4), or its unit was not attempted because an earlier part of the same REPORT had
failed (kind 5), or it was handed to the batch and this member has applied it neither well nor badly (kind 6: its
entry was replaced by a leader change, or the wait for it failed). A kind 5 or 6 whose REPORT failed while packing,
before the claims left, has late=0. The coordinating member logs, per such record:
  k190ev lost kind= ino= ci= lo= hi= gen= claim= before= after= late= moved= alone= phase= nrec= rc=
lo/hi are the file bytes of the record (its span, else its chunk); claim the largest size the REPORT's commands carried
when they left (after the rule's cut on the rule branch); before/after the file size the member reads before the first
proposal and after the last; moved=1 when before <= lo, claim > lo and after > lo; alone=1 when moved and after <=
claim, so no larger claim of another REPORT shows in it (a smaller one cannot be told apart). phase is the REPORT's
failed phase. `k190ev stored ... ms=` names the delay until the same mount's next record of that chunk is applied.
With K190EV_HOLD naming a file that holds `arm KIND`, the first late and alone loss of that kind replaces it with
`held ...` (KIND 0: any kind) and every later REPORT whose first record is of that file is answered BUSY until the
file is removed. With K190EV_HOLD set, `k190ev claim ino= uuid= claim=` is logged each time a mount's largest
published claim of a file rises (batch apply: every member; units and ordered sets: the coordinating member). With
K190EV_RETIRE set, each TXN_RETIRE logs `k190ev retire age_ms=` (since the transaction id was minted) `queued= full=`
(the finisher's queue and the hand-offs it dropped). With K190EV_APPLY naming a file that holds `arm`, the next whole-image record handed to a batch whose
claim reaches past its chunk has its expected base changed (and its unconditional mark cleared) in the command itself,
so every member refuses it at apply alike; the file then holds `done ...`. On the ordered branch the same change is
also made to a record of a set before its PREPARE (the dry publish refuses it): one with more of the file behind it in
the REPORT, and with K190EV_APPLY_LATER set only in a set that follows another of that file in that REPORT.
With K190EV_DECIDE_LATER (ordered branch) EFS_FAULT_DECIDE_LOST waits for the DECIDE of a set that follows a
decided set of the same file REPORT.
K190EV_SETMAX=N (ordered branch) caps a set at N commands (512 in the build), so that a REPORT has several sets; each
file REPORT that lost a record logs `k190ev ordered ino= stored= lost= first_lost_ci=` (ordered branch only). With
K190EV_RESOLVE naming a file that holds `arm`, the next staged record whose claim reaches past its chunk (with
K190EV_RESOLVE_ODD: in an odd chunk) is named in the file, and every member then refuses its stage at RESOLVE COMMIT:
a stage that cannot apply. With K190EV_CLAIM naming a file that holds `INO BYTES`, every record command of
that file handed to a batch or prepared in a set claims at most BYTES (all members apply the same command).
"""
import sys
from pathlib import Path

HELPERS = r'''
/* ---- K190 evidence only: never merged ---- */
/* sets of this file REPORT decided before the one being decided (K190EV_DECIDE_LATER: the lost DECIDE waits for one) */
static __thread uint32_t k190ev_later;
static struct k190ev_rec { uint64_t ino, gen; uint32_t ci, kind; } g_k190ev[8192];
static struct k190ev_pend { uint64_t ino, at_us; uint32_t ci; uint8_t uuid[EFS_OPID_UUID_LEN]; } g_k190pend[8192];
static unsigned g_k190ev_n, g_k190pend_n;
static pthread_mutex_t g_k190ev_mu = PTHREAD_MUTEX_INITIALIZER;
static struct k190ev_rec g_k190push[8192], g_k190ok[8192]; /* handed to a batch; applied well on this member */
static unsigned g_k190push_n, g_k190ok_n;

static void k190ev_put(struct k190ev_rec *ring, unsigned *n, uint64_t ino, uint32_t ci, uint64_t gen)
{
    pthread_mutex_lock(&g_k190ev_mu);
    ring[(*n)++ % 8192u] = (struct k190ev_rec){ino, gen, ci, 1};
    pthread_mutex_unlock(&g_k190ev_mu);
}

static uint64_t k190ev_us(void)
{
    struct timespec ts;

    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (uint64_t)ts.tv_sec * 1000000ull + (uint64_t)ts.tv_nsec / 1000u;
}

static void k190ev_mark(uint64_t ino, uint32_t ci, uint64_t gen, uint32_t kind)
{
    pthread_mutex_lock(&g_k190ev_mu);
    g_k190ev[g_k190ev_n++ % 8192u] = (struct k190ev_rec){ino, gen, ci, kind};
    pthread_mutex_unlock(&g_k190ev_mu);
}

static uint32_t k190ev_take(struct k190ev_rec *ring, uint64_t ino, uint32_t ci, uint64_t gen)
{
    uint32_t kind = 0;

    pthread_mutex_lock(&g_k190ev_mu);
    for (unsigned i = 0; i < 8192u; i++)
        if (ring[i].kind && ring[i].ino == ino && ring[i].ci == ci && ring[i].gen == gen) {
            kind = ring[i].kind;
            ring[i].kind = 0;
        }
    pthread_mutex_unlock(&g_k190ev_mu);
    return kind;
}

static void k190ev_stored(uint64_t ino, uint32_t ci, const uint8_t *uuid)
{
    uint64_t now = k190ev_us(), at = 0;

    pthread_mutex_lock(&g_k190ev_mu);
    for (unsigned i = 0; i < 8192u; i++)
        if (g_k190pend[i].at_us && g_k190pend[i].ino == ino && g_k190pend[i].ci == ci &&
            !memcmp(g_k190pend[i].uuid, uuid, EFS_OPID_UUID_LEN)) {
            at = g_k190pend[i].at_us;
            g_k190pend[i].at_us = 0;
        }
    pthread_mutex_unlock(&g_k190ev_mu);
    if (at)
        efs_telemetry_log(0, "k190ev stored ino=%llu ci=%u ms=%.1f\n", (unsigned long long)ino, ci,
                          (double)(now - at) / 1000.0);
}

/* Whose claim a size comes from: logs each raise of the largest claim this member published per (file, mount). */
static void k190ev_claimed(const struct efs_meta_pub *p, const uint8_t *uuid)
{
    static struct { uint64_t ino, claim; uint8_t uuid[EFS_OPID_UUID_LEN]; } seen[1024];
    static unsigned n;
    unsigned i;

    if (!getenv("K190EV_HOLD"))
        return;
    pthread_mutex_lock(&g_k190ev_mu);
    for (i = 0; i < n && (seen[i].ino != p->ino || memcmp(seen[i].uuid, uuid, EFS_OPID_UUID_LEN)); i++)
        ;
    if (i == n && n < 1024u) {
        seen[n].ino = p->ino;
        memcpy(seen[n++].uuid, uuid, EFS_OPID_UUID_LEN);
    }
    if (i < n && p->new_size > seen[i].claim) {
        char hex[2 * EFS_OPID_UUID_LEN + 1];

        for (unsigned b = 0; b < EFS_OPID_UUID_LEN; b++)
            snprintf(hex + 2 * b, 3, "%02x", uuid[b]);
        seen[i].claim = p->new_size;
        efs_telemetry_log(0, "k190ev claim ino=%llu uuid=%s claim=%llu\n", (unsigned long long)p->ino, hex,
                          (unsigned long long)p->new_size);
    }
    pthread_mutex_unlock(&g_k190ev_mu);
}

static void k190ev_cmds(const uint8_t *cmd, uint32_t len, uint8_t group, uint32_t kind)
{
    for (uint32_t off = 0; off + HOST_REPORT_REC_LEN <= len; off += HOST_REPORT_REC_LEN) {
        struct efs_meta_pub p;

        unpack_publication(cmd + off, &p, 0, 0, group);
        k190ev_mark(p.ino, p.chunk_index, p.candidate_gen, kind);
    }
}
/* 1 once per arming: path held `arm` and now names p's record. */
static int k190ev_arm(const char *path, const struct efs_meta_pub *p)
{
    char word[8] = {0};
    FILE *f;
    int fired = 0;

    pthread_mutex_lock(&g_k190ev_mu);
    if ((f = fopen(path, "r")) != NULL) {
        if (fscanf(f, "%7s", word) != 1)
            word[0] = 0;
        fclose(f);
    }
    if (!strcmp(word, "arm") && (f = fopen(path, "w")) != NULL) {
        fprintf(f, "done %llu %u %llu %llu\n", (unsigned long long)p->ino, p->chunk_index,
                (unsigned long long)p->new_size, (unsigned long long)p->candidate_gen);
        fclose(f);
        fired = 1;
    }
    pthread_mutex_unlock(&g_k190ev_mu);
    return fired;
}

/* K190EV_RESOLVE: arm on the first record whose claim reaches past its chunk; with K190EV_RESOLVE_ODD only an odd
 * chunk, whose lane is on the other metadata group than the inode (an even lane is on the inode's own). */
static void k190ev_resolve_arm(const char *path, const struct efs_meta_pub *p)
{
    if (!p->delta_len && p->new_size > ((uint64_t)p->chunk_index + 1u) * 131072u &&
        (!getenv("K190EV_RESOLVE_ODD") || (p->chunk_index & 1u)))
        (void)k190ev_arm(path, p);
}

/* The base compare applies: not unconditional, and the low byte of expected_gen changed. */
static void k190ev_break(uint8_t *cmd)
{
    size_t q = 29u + EFS_NUM_FRAGMENTS * (4u + EFS_HASH_SIZE) + EFS_OPID_UUID_LEN + 4u; /* candidate_gen */

    cmd[q + 8u + 7u] ^= 0x5au;
    cmd[q + 28u + 16u] &= (uint8_t)~HOST_PUB_F_UNCONDITIONAL;
}
/* A record handed to a batch; with K190EV_APPLY armed, one command is changed so that every member refuses it. */
static const uint8_t *k190ev_push(const uint8_t *cmd, uint32_t clen, uint8_t group, uint8_t *buf)
{
    const char *path = getenv("K190EV_APPLY");
    struct efs_meta_pub p;
    FILE *f;

    if (clen != HOST_REPORT_REC_LEN)
        return cmd;
    unpack_publication(cmd, &p, 0, 0, group);
    k190ev_put(g_k190push, &g_k190push_n, p.ino, p.chunk_index, p.candidate_gen);
    const char *cap = getenv("K190EV_CLAIM");
    unsigned long long ino = 0, most = 0;
    if (cap && (f = fopen(cap, "r")) != NULL) {
        if (fscanf(f, "%llu %llu", &ino, &most) != 2)
            ino = 0;
        fclose(f);
        if (ino == p.ino && p.new_size > most) {
            memcpy(buf, cmd, clen);
            for (unsigned i = 0; i < 8u; i++) /* the claim, big endian at 13 */
                buf[13u + i] = (uint8_t)(most >> (56u - 8u * i));
            return buf;
        }
    }
    if (!path || p.delta_len || p.new_size <= ((uint64_t)p.chunk_index + 1u) * 131072u)
        return cmd;
    if (k190ev_arm(path, &p)) {
        memcpy(buf, cmd, clen);
        k190ev_break(buf);
        cmd = buf;
    }
    return cmd;
}
/* ---- end of K190 evidence ---- */

'''

REPORT_HELPERS = r'''
/* ---- K190 evidence only: never merged ---- */
static void k190ev_unit(const struct host_pub_unit *u, uint32_t kind)
{
    for (uint32_t m = 0; m < u->n; m++)
        k190ev_cmds(u->cmd[m], HOST_REPORT_REC_LEN, u->group[m], kind);
}

static void k190ev_unit_stored(const struct host_pub_unit *u, const struct efs_opid *session)
{
    for (uint32_t m = 0; m < u->n; m++) {
        struct efs_meta_pub p;

        unpack_publication(u->cmd[m], &p, 0, 0, u->group[m]);
        k190ev_claimed(&p, session->client_uuid);
        k190ev_stored(p.ino, p.chunk_index, session->client_uuid);
    }
}

static long long k190ev_size(struct efs_raft_host *h, efs_ino_t ino)
{
    struct efs_meta_stat st;
    int rc = efs_meta_apply_getattr(h->kv, ino, host_txn_coord, h, &st);

    return rc == EFS_OK ? (long long)st.size : -1;
}

static int k190ev_held(efs_ino_t ino)
{
    const char *path = getenv("K190EV_HOLD");
    unsigned long long held = 0;
    FILE *f = path ? fopen(path, "r") : NULL;

    if (!f)
        return 0;
    if (fscanf(f, "held %llu", &held) != 1)
        held = 0;
    fclose(f);
    return held == (unsigned long long)ino;
}

/* The largest size the commands of ino carry as they leave. */
static uint64_t k190ev_claim(efs_ino_t ino, const uint8_t *cmd, uint32_t len, uint64_t most)
{
    for (uint32_t off = 0; cmd && off + HOST_REPORT_REC_LEN <= len; off += HOST_REPORT_REC_LEN)
        if (rd64be(cmd + off + 1) == ino && rd64be(cmd + off + 13) > most)
            most = rd64be(cmd + off + 13);
    return most;
}

static void k190ev_report(struct efs_raft_host *h, const struct efs_chunk_rec *recs, uint32_t count,
                          const struct efs_opid *session, long long before, uint64_t claim, const char *phase, int rc)
{
    long long after = -2;

    for (uint32_t i = 0; i < count; i++) {
        const struct efs_chunk_rec *r = &recs[i];
        uint32_t kind = k190ev_take(g_k190ev, r->ino, r->chunk_index, r->chunk_generation);
        uint32_t pushed = k190ev_take(g_k190push, r->ino, r->chunk_index, r->chunk_generation);
        uint32_t ok = k190ev_take(g_k190ok, r->ino, r->chunk_index, r->chunk_generation);

        if (!kind && pushed && !ok)
            kind = 6;
        if (!kind)
            continue;
        if (after == -2)
            after = k190ev_size(h, recs[0].ino);
        long long lo = (long long)r->chunk_index * 131072 + (r->delta_len ? r->delta_off : 0);
        long long hi = lo + (r->delta_len ? r->delta_len : 131072);
        /* the phases in which commands have left; every other one fails while packing */
        int late = (kind != 5 && kind != 6) || !strcmp(phase, "finish") || !strcmp(phase, "log-sync") || !strcmp(phase, "wait") ||
                   !strcmp(phase, "unit");
        int moved = r->ino == recs[0].ino && before >= 0 && before <= lo && (long long)claim > lo && after > lo;
        int alone = moved && after <= (long long)claim;

        efs_telemetry_log(0, "k190ev lost kind=%u ino=%llu ci=%u lo=%lld hi=%lld gen=%llx claim=%llu before=%lld after=%lld late=%d moved=%d alone=%d phase=%s nrec=%u rc=%d\n",
                          kind, (unsigned long long)r->ino, r->chunk_index, lo, hi,
                          (unsigned long long)r->chunk_generation, (unsigned long long)claim, before, after, late,
                          moved, alone, phase, count, rc);
        pthread_mutex_lock(&g_k190ev_mu);
        struct k190ev_pend *p = &g_k190pend[g_k190pend_n++ % 8192u];
        *p = (struct k190ev_pend){.ino = r->ino, .at_us = k190ev_us(), .ci = r->chunk_index};
        memcpy(p->uuid, session->client_uuid, EFS_OPID_UUID_LEN);
        const char *path = late && alone ? getenv("K190EV_HOLD") : NULL;
        char word[8] = {0};
        unsigned want = 0;
        FILE *f = path ? fopen(path, "r") : NULL;
        if (f) {
            if (fscanf(f, "%7s %u", word, &want) != 2)
                word[0] = 0;
            fclose(f);
        }
        if (!strcmp(word, "arm") && (!want || want == kind)) {
            char tmp[4096];
            snprintf(tmp, sizeof(tmp), "%s.tmp", path);
            if ((f = fopen(tmp, "w")) != NULL) {
                fprintf(f, "held %llu %u %lld %lld %llx %lld %lld %llu %u\n", (unsigned long long)r->ino,
                        r->chunk_index, lo, hi, (unsigned long long)r->chunk_generation, before, after,
                        (unsigned long long)claim, kind);
                fclose(f);
                (void)rename(tmp, path);
            }
        }
        pthread_mutex_unlock(&g_k190ev_mu);
    }
}
/* ---- end of K190 evidence ---- */

'''


PREP_HELPERS = r'''
/* ---- K190 evidence only: never merged. Before a set's PREPAREs (its id covers the commands as changed here).
 * K190EV_APPLY changes a record with more of the file behind it in this REPORT; with K190EV_APPLY_LATER only in a set
 * that follows another set of the same file in this REPORT (K190EV_SETMAX makes sets small enough for that). ---- */
static __thread uint32_t k190ev_wave_at, k190ev_decided_n; /* sets before this one in its wave; decided before it */

static void k190ev_prep(const struct host_pub_unit *u, uint32_t nunits)
{
    const char *apply = getenv("K190EV_APPLY"), *resolve = getenv("K190EV_RESOLVE");

    if (getenv("K190EV_APPLY_LATER") && !(k190ev_wave_at + k190ev_decided_n))
        apply = NULL;
    for (; u && nunits; u = u->next, nunits--)
        for (uint32_t i = 0; i < u->n; i++) {
            struct efs_meta_pub p;

            unpack_publication(u->cmd[i], &p, 0, 0, u->group[i]);
            const char *cap = getenv("K190EV_CLAIM");
            unsigned long long ino = 0, most = 0;
            FILE *f = cap ? fopen(cap, "r") : NULL;

            if (f) {
                if (fscanf(f, "%llu %llu", &ino, &most) != 2)
                    ino = 0;
                fclose(f);
                if (ino == p.ino && p.new_size > most) {
                    for (unsigned b = 0; b < 8u; b++) /* the claim, big endian at 13 */
                        ((uint8_t *)u->cmd[i])[13u + b] = (uint8_t)(most >> (56u - 8u * b));
                    p.new_size = most;
                }
            }
            int past = p.new_size > ((uint64_t)p.chunk_index + 1u) * 131072u;

            if (p.delta_len)
                continue;
            if (apply && (past || i + 1u < u->n || u->next) && k190ev_arm(apply, &p))
                k190ev_break((uint8_t *)u->cmd[i]);
            else if (resolve)
                k190ev_resolve_arm(resolve, &p);
        }
}
/* ---- end of K190 evidence ---- */

'''

ORDERED_HELPERS = r'''
/* ---- K190 evidence only: never merged. The ordered path's records: stored, or lost with the loser's kind. ---- */
static void k190ev_decided(const struct host_pub_set *s, uint32_t n, const struct efs_opid *session)
{
    k190ev_decided_n += n;
    for (uint32_t i = 0; i < n; i++) {
        const struct host_pub_unit *u = s[i].u;

        for (uint32_t m = 0; u && m < s[i].nunits; u = u->next, m++)
            for (uint32_t c = 0; c < u->n; c++) {
                struct efs_meta_pub p;

                unpack_publication(u->cmd[c], &p, 0, 0, u->group[c]);
                k190ev_claimed(&p, session->client_uuid); /* before the RESOLVE makes the size visible */
                k190ev_put(g_k190ok, &g_k190ok_n, p.ino, p.chunk_index, p.candidate_gen);
            }
    }
}

static void k190ev_ordered_done(const struct host_pub_unit *u, const struct efs_opid *session, int ran, int rc)
{
    int first = 1;
    uint32_t stored = 0, lost = 0, lost_ci = 0;
    uint64_t ino = u->ino;

    k190ev_decided_n = 0;
    for (; u; u = u->next)
        for (uint32_t c = 0; c < u->n; c++) {
            struct efs_meta_pub p;

            unpack_publication(u->cmd[c], &p, 0, 0, u->group[c]);
            if (k190ev_take(g_k190ok, p.ino, p.chunk_index, p.candidate_gen)) {
                stored++;
                k190ev_stored(p.ino, p.chunk_index, session->client_uuid);
                continue;
            }
            k190ev_mark(p.ino, p.chunk_index, p.candidate_gen, !ran || !first ? 5u : rc != EFS_OK ? 4u : 2u);
            if (first)
                lost_ci = p.chunk_index;
            first = 0;
            lost++;
        }
    if (lost)
        efs_telemetry_log(0, "k190ev ordered ino=%llu stored=%u lost=%u first_lost_ci=%u\n", (unsigned long long)ino,
                          stored, lost, lost_ci);
}
/* ---- end of K190 evidence ---- */

'''

STUCK = r'''
/* ---- K190 evidence only: never merged. A stage that cannot apply: the record K190EV_RESOLVE names is refused by
 * every member (the file is written before the set's PREPAREs are proposed and not changed while the run lasts). */
static int k190ev_stuck(const struct efs_meta_pub *p)
{
    const char *path = getenv("K190EV_RESOLVE");
    unsigned long long ino = 0, claim = 0, gen = 0;
    unsigned ci = 0;
    static unsigned said;
    FILE *f = path ? fopen(path, "r") : NULL;

    if (!f)
        return 0;
    int n = fscanf(f, "done %llu %u %llu %llu", &ino, &ci, &claim, &gen);
    fclose(f);
    if (n != 4 || ino != p->ino || ci != p->chunk_index || gen != p->candidate_gen)
        return 0;
    if (said++ % 1000u == 0)
        fprintf(stderr, "k190ev stuck ino=%llu ci=%u refusal=%u\n", ino, ci, said);
    return 1;
}
/* ---- end of K190 evidence ---- */

'''


def once(text, anchor, new, lo=0, hi=None):
    part = text[lo:hi]
    assert part.count(anchor) == 1, f'anchor found {part.count(anchor)} times: {anchor!r}'
    at = lo + part.index(anchor)
    return text[:at] + new + text[at + len(anchor):]


def body(text, head):
    """The span of the function whose definition starts with head."""
    lo = text.index('\n' + head)
    return lo, text.index('\n}\n', lo) + 3


def main():
    f = Path(sys.argv[1]) / 'src/server/raft_host.c'
    t = f.read_text()
    assert 'k190ev' not in t, 'already patched'
    ordered = 'static int host_pub_set_prepare(' in t

    head = '/* Validate the entire envelope before applying any record.'
    t = once(t, head, HELPERS.lstrip('\n') + head)
    lo, hi = body(t, 'static int apply_report_publish_cmd(')
    a = '        if (rc == EFS_ERR_NOT_FOUND) rc = EFS_OK;\n'
    t = once(t, a, a + '        if (rc != EFS_OK) k190ev_mark(p.ino, p.chunk_index, p.candidate_gen, 1);\n'
             '        else {\n            k190ev_claimed(&p, session.client_uuid);\n'
             '            k190ev_stored(p.ino, p.chunk_index, session.client_uuid);\n'
             '            k190ev_put(g_k190ok, &g_k190ok_n, p.ino, p.chunk_index, p.candidate_gen);\n        }\n', lo, hi)
    lo, hi = body(t, 'static int host_pub_batch_push(')
    a = '    if (clen == 0)\n        return EFS_OK;\n'
    t = once(t, a, '    uint8_t k190buf[HOST_REPORT_REC_LEN]; /* K190 evidence */\n'
             '    cmd = k190ev_push(cmd, clen, group, k190buf);\n' + a, lo, hi)

    lo, hi = body(t, 'static int host_pub_batch_propose(')
    if 'entry, n + prefix' in t[lo:hi]:     # the rule branch: one call proposes the whole buffer
        a = '        if (rc != EFS_OK) {\n            b->len = 0;\n'
        t = once(t, a, '        if (rc != EFS_OK) {\n            k190ev_cmds(b->buf + prefix + at, b->len - at, '
                 'b->group, 3);\n            b->len = 0;\n', lo, hi)
    else:                                   # devel: one entry a call
        a = '    b->len = 0;\n    if (rc != EFS_OK)\n        return rc;\n'
        t = once(t, a, '    if (rc != EFS_OK)\n        k190ev_cmds(b->buf + prefix, b->len, b->group, 3);\n' + a,
                 lo, hi)

    # retire: how long after its mint a decision (and its pin) is retired, and the finisher's backlog; both trees
    lo, hi = body(t, 'static void host_txn_retire(')
    a = '    rc = host_bg_propose(h, efs_raft_shard_group(coord), cmd, HOST_RETIRE_LEN, 0);\n'
    t = once(t, a, a + '    if (getenv("K190EV_RETIRE")) /* K190 evidence */\n'
             '        efs_telemetry_log(0, "k190ev retire age_ms=%.1f rc=%d queued=%u full=%llu\\n",\n'
             '                          (double)(now_ns() - efs_txid_ns(t)) / 1e6, rc, h->fin_n,\n'
             '                          (unsigned long long)__atomic_load_n(&h->fin_full, __ATOMIC_RELAXED));\n', lo, hi)

    head = 'static void host_report_once('
    at = t.rindex('\n/*', 0, t.index('\n' + head)) + 1
    t = t[:at] + REPORT_HELPERS.lstrip('\n') + t[at:]
    # the unit helpers are used by host_pub_units_publish, which may come before host_report_once's comment
    lo, hi = body(t, 'static int host_pub_units_publish(')
    assert t.index('static void k190ev_unit(') > hi or t.index('static void k190ev_unit(') < lo
    if t.index('static void k190ev_unit(') > lo:
        t = once(t, '\nstatic int host_pub_units_publish(',
                 '\nstatic void k190ev_unit(const struct host_pub_unit *u, uint32_t kind);\n'
                 'static void k190ev_unit_stored(const struct host_pub_unit *u, const struct efs_opid *session);\n'
                 'static int host_pub_units_publish(')
        lo, hi = body(t, 'static int host_pub_units_publish(')
    a = '                if (one == EFS_ERR_STALE)\n                    ++*lost;\n'
    t = once(t, a, '                if (one == EFS_OK)\n                    k190ev_unit_stored(x, session);\n'
             '                else if (one != EFS_ERR_STALE)\n                    k190ev_unit(x, 4);\n'
             '                if (one == EFS_ERR_STALE)\n                    k190ev_unit(x, 2), ++*lost;\n', lo, hi)
    lo, hi = body(t, 'static int host_pub_units_publish(')
    a = '            __atomic_fetch_add(&h->obs_pub_set_splits, 1, __ATOMIC_RELAXED);\n'
    t = once(t, a, a + '            k190split = 1;\n', lo, hi)
    lo, hi = body(t, 'static int host_pub_units_publish(')
    a = '        if (go && rc == EFS_OK && urc == EFS_ERR_STALE && nset > 1) {\n'
    t = once(t, a, '        int k190split = 0;\n' + a, lo, hi)
    lo, hi = body(t, 'static int host_pub_units_publish(')
    a = '        if (urc == EFS_ERR_STALE)\n            ++*lost;\n        else if (urc != EFS_OK)\n' \
        '            rc = urc;\n'
    t = once(t, a, '        if (!go || rc != EFS_OK || !k190split) {\n'
             '            for (x = u, m = 0; m < nset && x; x = x->next, m++) {\n'
             '                if (!go || rc != EFS_OK)\n                    k190ev_unit(x, 5);\n'
             '                else if (urc == EFS_OK)\n                    k190ev_unit_stored(x, session);\n'
             '                else\n                    k190ev_unit(x, urc == EFS_ERR_STALE ? 2u : 4u);\n'
             '            }\n        }\n' + a, lo, hi)

    lo, hi = body(t, head)
    a = '    if (count == 0) {\n        out->status = EFS_INODE_RPC_OK;\n        return;\n    }\n'
    t = once(t, a, a + '    if (recs && k190ev_held(recs[0].ino)) { /* K190 evidence */\n'
             '        set_inode_rc(out, EFS_ERR_BUSY, -1);\n        return;\n    }\n', lo, hi)
    lo, hi = body(t, head)
    a = '        if (h->disk && count > 1 && rc == EFS_OK) {\n'
    t = once(t, a, '        long long k190_before = rc == EFS_OK ? k190ev_size(h, recs[0].ino) : -1;\n' + a, lo, hi)
    lo, hi = body(t, head)
    a = '        host_report_note.phase = fail_phase;\n'
    t = once(t, a, '        k190ev_report(h, recs, count, session, k190_before, k190_claim, fail_phase, rc);\n' + a, lo, hi)
    lo, hi = body(t, head)
    a = '        t_fin0 = now_us_();\n'
    t = once(t, a, '        uint64_t k190_claim = 0; /* K190 evidence: nothing left unproposed in these shapes */\n'
             '        for (int n = 0; n < HOST_NGROUPS; n++)\n'
             '            k190_claim = k190ev_claim(recs[0].ino, bat[n].buf ? bat[n].buf + (session ? HOST_REPORT_PREFIX_LEN : 0u)\n'
             '                                      : NULL, bat[n].len, k190_claim);\n'
             '        for (struct host_pub_unit *u = units; u; u = u->next)\n'
             '            for (uint32_t m = 0; m < u->n; m++)\n'
             '                k190_claim = k190ev_claim(recs[0].ino, u->cmd[m], HOST_REPORT_REC_LEN, k190_claim);\n'
             + ('        for (struct host_pub_unit *u = ordered; u; u = u->next)\n'
                '            for (uint32_t m = 0; m < u->n; m++)\n'
                '                k190_claim = k190ev_claim(recs[0].ino, u->cmd[m], HOST_REPORT_REC_LEN, k190_claim);\n'
                if ordered else '') + a, lo, hi)
    if ordered:
        a = '/* K32: how many units from u on publish as one set (at least one). */'
        t = once(t, a, PREP_HELPERS.lstrip('\n') + a)
        a = '    s->ish = ish;\n'
        t = once(t, a, a + '    k190ev_prep(s->u, s->nunits); /* K190 evidence */\n')
        a = '/* ---- K190: a REPORT raises no file'
        t = once(t, a, ORDERED_HELPERS.lstrip('\n') + a)
        lo, hi = body(t, 'static int host_pub_wave(')
        a = '    rc = host_pub_sets_resolve(h, sets, c, hint);\n'
        t = once(t, a, '    k190ev_decided(sets, c, session); /* K190 evidence */\n' + a, lo, hi)
        lo, hi = body(t, 'static int host_pub_wave(')
        a = '        sets[prepared].rc = host_pub_set_prepare('
        t = once(t, a, '        k190ev_wave_at = prepared; /* K190 evidence */\n' + a, lo, hi)
        lo, hi = body(t, 'static uint32_t host_pub_set_len(')
        a = 'n + x->n <= HOST_PUB_SET_MAX'
        t = once(t, a, 'n + x->n <= (getenv("K190EV_SETMAX") ? (uint32_t)atoi(getenv("K190EV_SETMAX")) : HOST_PUB_SET_MAX)',
                 lo, hi)
        lo, hi = body(t, 'static int host_pub_ordered_publish(')
        a = ('        if (go && rc == EFS_OK)\n'
             '            rc = host_pub_file_publish(h, u, cs, session, pubid, lost, hint);\n')
        t = once(t, a, '        int k190ran = go && rc == EFS_OK; /* K190 evidence */\n' + a +
                 '        k190ev_ordered_done(u, session, k190ran, rc);\n', lo, hi)
        lo, hi = body(t, 'static int host_pub_wave(')
        a = '        *lost_rc = host_pub_set_decide(h, &sets[c], hint);\n'
        t = once(t, a, '        k190ev_later = k190ev_decided_n + c; /* K190 evidence */\n' + a +
                 '        k190ev_later = 0;\n', lo, hi)
        lo, hi = body(t, 'static int host_decide_lost_fault(')
        a = '    fd = open(ready, O_WRONLY | O_CREAT | O_EXCL, 0600);\n'
        t = once(t, a, '    if (getenv("K190EV_DECIDE_LATER") && !k190ev_later)\n        return 0;\n' + a, lo, hi)
    else:
        a = '    host_staged_slot(&t)->records = 0; /* K199: a resend repeats the txid and counts from zero */\n'
        t = once(t, a, a + '    for (x = u, m = 0; getenv("K190EV_RESOLVE") && x && m < nunits; x = x->next, m++) /* K190 evidence */\n'
                 '        for (i = 0; i < x->n; i++) {\n'
                 '            struct efs_meta_pub p;\n'
                 '            unpack_publication(x->cmd[i], &p, 0, 0, x->group[i]);\n'
                 '            k190ev_resolve_arm(getenv("K190EV_RESOLVE"), &p);\n'
                 '        }\n')
    p = Path(sys.argv[1]) / 'src/meta/meta_apply/pub_stage.c'
    text = p.read_text()
    a = '/* COMMIT of one stage.'
    text = once(text, a, '#include <stdio.h>\n#include <stdlib.h>\n' + STUCK.lstrip('\n') + a)
    lo, hi = body(text, 'static int pub_stage_commit(')
    a = '    rc = publish_inner_as(kv, &p, &del, &self);\n'
    text = once(text, a, '    if (k190ev_stuck(&p)) /* K190 evidence */\n        return EFS_ERR_STALE;\n' + a, lo, hi)
    p.write_text(text)
    print(f'patched {p}')
    f.write_text(t)
    print(f'patched {f}')


if __name__ == '__main__':
    main()
