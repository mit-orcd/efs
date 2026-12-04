#!/usr/bin/env python3
"""clientflush piece 4: two sketches of the flush of fsync()/close(), run against
tests/test_flush_foreign_put_fail.py. Evidence for the design note, not a fix: src/ is not changed; each sketch edits
temporary copies of src/client/write.c and src/client/put_window.c and runs the harness on them.

--rule step1 (default): K249 alone, today's window wait kept. Per inode, a PUT that fails and leaves its chunk to send
again is counted while a flush of that inode holds a pin (put_window.c: put_win_flush_begin/_failed_since/_end,
put_win_failed). Here only dcache_flush_keep counts (after its re-dirty, before dcache_flush_complete closes the
window); a fix counts at every failure exit that re-dirties (write.c 8930, 8951, 9003, 9330, 9356, and 9398-9470
under the shard mutex before the close). devel's sequence (pass, wait, second pass) becomes one round;
another round runs only when this inode's count moved during the round, and only while efs_wait_over (B after the
later of the flush's start and the operation's last event, or the thread deadline) is false; without a scope also
within the first wait's 8 s. With no failed PUT it runs exactly devel's sequence. Required: every case passes.

--rule first: the first note's rule (need per entry chunk, done when object_seq >= need), kept as it was reviewed, to
show it fails the cases the review named (e: D1, h: D2, i: D4).

Usage: python3 scripts/evidence/clientflush/flush_rule_sketch.py [--rule step1|first] [--mutants] [cases]
--mutants: also run each mutant of the rule; each must make the harness fail (killed).
"""
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
write = (ROOT / 'src/client/write.c').read_text()
pw = (ROOT / 'src/client/put_window.c').read_text()

FLUSH = r'''/* SKETCH (clientflush piece 4): PUT the chunks the flush needs that are dirty; *left counts
 * the needed chunks not yet landed at the pass's start, *stole the PUTs it sent. */
static int dcache_flush_needed_pass(efs_ino_t ino, const uint32_t *cis, const uint64_t *need, int n,
                                    int *left, int *stole)
{
    struct flush_pipe pipe;

    flush_pipe_init(&pipe);
    *left = *stole = 0;
    for (int i = 0; i < n && pipe.rc == EFS_OK; i++) {
        if (dcache_landed_seq(ino, cis[i]) >= need[i])
            continue;
        (*left)++;
        if (efs_client_rpc_deadline_ms() && efs_client_rpc_past_deadline()) {
            pipe.rc = EFS_ERR_BUSY;
            break;
        }
        uint8_t *copy = NULL;
        uint32_t len = 0, end = 0, doff = 0, dlen = 0;
        uint64_t bg = 0, seq = 0;
        struct efs_chunk_entry obs;
        int have_obs = 0;
        int st = dcache_steal_dirty(ino, cis[i], &copy, &len, &bg, &seq, &end, &doff, &dlen, &obs, &have_obs);
        if (st < 0 && dcache_retire_gone(ino, cis[i], st))
            continue;
        if (st < 0)
            pipe.rc = st;
        else if (st > 0) {
            (*stole)++;
            if (flush_pipe_add(&pipe, ino, cis[i], copy, len, bg, seq, end, doff, dlen,
                               have_obs ? &obs : NULL) != EFS_OK)
                break;
        }
    }
    (void)flush_pipe_drain(&pipe);
    return pipe.rc;
}

int efs_dcache_flush_ino(efs_ino_t ino)
{
    EFS_METRIC_SCOPE(EM_FLUSH);
    uint32_t *cis = NULL;
    uint64_t *need = NULL;
    int n = dcache_entry_needs(ino, &cis, &need);
    int rc = EFS_OK;

    if (n < 0)
        return n;
    uint64_t moved = efs_wait_now_ms();
    for (;;) {
        uint64_t seen = put_win_close_count();
        int left, stole, still = 0;
        rc = dcache_flush_needed_pass(ino, cis, need, n, &left, &stole);
        if (rc != EFS_OK)
            break;
        for (int i = 0; i < n; i++)
            still += dcache_landed_seq(ino, cis[i]) < need[i];
        if (!still)
            break;
        if (still < left)
            moved = efs_wait_now_ms(); /* a needed chunk landed: progress (D64) */
        if (efs_wait_now_ms() - moved >= EFS_WAIT_B_MS) {
            rc = EFS_ERR_BUSY;
            break;
        }
        int w = put_win_wait_close(ino, seen, 8000u);
        if (w < 0) {
            fprintf(stderr, "dcache-flush-fail ino=%llu stage=put-window rc=%d\n",
                    (unsigned long long)ino, w);
            rc = w;
            break;
        }
        if (w == 0 && !stole) { /* needed, not landed, nothing closed, none dirty, none in a PUT: by reading, never */
            rc = EFS_ERR_IO;
            break;
        }
    }
    free(cis);
    free(need);
    return rc;
}
'''

WAIT = r'''
/* SKETCH (clientflush piece 4): closes of any window, under put_win_mu. */
static uint64_t put_win_closes;
uint64_t put_win_close_count(void)
{
    pthread_mutex_lock(&put_win_mu);
    uint64_t v = put_win_closes;
    pthread_mutex_unlock(&put_win_mu);
    return v;
}

/* 1: a window closed since `seen`; 0: none closed and no window of ino is open; EFS_ERR_BUSY at the bound. */
int put_win_wait_close(efs_ino_t ino, uint64_t seen, unsigned max_ms)
{
    const uint64_t end = efs_wait_current() ? 0 : efs_wait_now_ms() + max_ms;
    struct efs_wait wait;
    int rc = 0;

    pthread_mutex_lock(&put_win_mu);
    efs_wait_begin(&wait);
    for (;;) {
        if (put_win_closes != seen) { /* first: a close since `seen` may have re-dirtied or landed a needed chunk */
            rc = 1;
            break;
        }
        int open = 0;
        for (struct put_win *w = put_wins; w && !open; w = w->next)
            open = w->ino == ino;
        if (!open)
            break;
        if (end && efs_wait_now_ms() >= end) {
            rc = EFS_ERR_BUSY;
            break;
        }
        int slept = efs_wait_cond(&wait, &put_win_cv, &put_win_mu, NULL, end);
        if (slept != EFS_OK) {
            rc = slept;
            break;
        }
    }
    efs_wait_end(&wait, NULL);
    pthread_mutex_unlock(&put_win_mu);
    return rc;
}
'''

STRUCT = r"""
/* SKETCH step 1 (K249): one flush of fsync()/close() while it runs, on its own stack. */
struct put_win_flush {
    struct put_win_flush *next;
    efs_ino_t ino;
    int capturing;          /* until the entry set is complete: every failure of the inode counts */
    int nomem;
    uint32_t *set, nset, capset;       /* chunks dirty or in a PUT when the flush began */
    uint32_t *failed, nfailed, capfailed; /* of those, failed and not yet sent again by this flush */
};
"""
STEP1_PW = STRUCT + r"""
/* SKETCH step 1 (clientflush piece 4, K249). A flush of fsync()/close() links a record (its stack) for its inode,
 * captures the chunks dirty or in a PUT at its start (the set), and learns of each failed PUT of one of them
 * (put_win_failed at every failure exit) and of each close of their windows (put_win_close). Under put_win_mu,
 * which failure exits already take under the shard mutex (put_win_close at write.c 9398). */
static struct put_win_flush *put_win_flushes;
int put_win_test_nomem; /* test seam: the next record allocation fails */
static int put_win_flush_has(const struct put_win_flush *r, uint32_t ci)
{
    for (uint32_t i = 0; i < r->nset; i++)
        if (r->set[i] == ci)
            return 1;
    return 0;
}
static int put_win_grow(uint32_t **a, uint32_t *n, uint32_t *cap, uint32_t ci)
{
    if (*n == *cap) {
        uint32_t ncap = *cap ? *cap * 2 : 8;
        uint32_t *g = put_win_test_nomem ? NULL : realloc(*a, (size_t)ncap * sizeof(**a));
        put_win_test_nomem = 0;
        if (!g)
            return EFS_ERR_NOMEM;
        *a = g;
        *cap = ncap;
    }
    (*a)[(*n)++] = ci;
    return EFS_OK;
}
static void put_win_flush_add_locked(struct put_win_flush *r, uint32_t ci)
{
    if (!put_win_flush_has(r, ci) && put_win_grow(&r->set, &r->nset, &r->capset, ci) != EFS_OK)
        r->nomem = 1;
}
void put_win_flush_begin(struct put_win_flush *r, efs_ino_t ino)
{
    memset(r, 0, sizeof(*r));
    r->ino = ino;
    r->capturing = 1;
    pthread_mutex_lock(&put_win_mu);
    r->next = put_win_flushes;
    put_win_flushes = r;
    pthread_mutex_unlock(&put_win_mu);
}
/* The capture: a chunk dirty when its shard is read (the caller holds that shard's mutex) */
void put_win_flush_add(struct put_win_flush *r, uint32_t ci)
{
    pthread_mutex_lock(&put_win_mu);
    put_win_flush_add_locked(r, ci);
    pthread_mutex_unlock(&put_win_mu);
}
/* ... and every chunk of the inode in a window, before and after the shard walk. */
void put_win_flush_add_windows(struct put_win_flush *r)
{
    pthread_mutex_lock(&put_win_mu);
    for (const struct put_win *w = put_wins; w; w = w->next)
        if (w->ino == r->ino)
            put_win_flush_add_locked(r, w->ci);
    pthread_mutex_unlock(&put_win_mu);
}
int put_win_flush_captured(struct put_win_flush *r)
{
    pthread_mutex_lock(&put_win_mu);
    r->capturing = 0;
    int rc = r->nomem ? EFS_ERR_NOMEM : EFS_OK;
    pthread_mutex_unlock(&put_win_mu);
    return rc;
}
void put_win_flush_end(struct put_win_flush *r)
{
    pthread_mutex_lock(&put_win_mu);
    for (struct put_win_flush **at = &put_win_flushes; *at; at = &(*at)->next)
        if (*at == r) {
            *at = r->next;
            break;
        }
    pthread_mutex_unlock(&put_win_mu);
    free(r->set);
    free(r->failed);
}
/* A chunk of the set that failed and waits to be sent again; 0 none. A record that ran out of memory fails. */
int put_win_flush_next(struct put_win_flush *r, uint32_t *ci)
{
    pthread_mutex_lock(&put_win_mu);
    int rc = r->nomem ? EFS_ERR_NOMEM : r->nfailed ? 1 : 0;
    if (rc == 1)
        *ci = r->failed[--r->nfailed];
    pthread_mutex_unlock(&put_win_mu);
    return rc;
}
/* The chunk's PUT by this flush is recorded: its later failures carry no byte from before the flush. */
void put_win_flush_done(struct put_win_flush *r, uint32_t ci)
{
    pthread_mutex_lock(&put_win_mu);
    for (uint32_t i = 0; i < r->nset; i++)
        if (r->set[i] == ci) {
            r->set[i] = r->set[--r->nset];
            break;
        }
    pthread_mutex_unlock(&put_win_mu);
}
/* A failure exit, before its window closes, with the chunk dirty again or the shard mutex held until it is. */
void put_win_failed(efs_ino_t ino, uint32_t ci)
{
    pthread_mutex_lock(&put_win_mu);
    for (struct put_win_flush *r = put_win_flushes; r; r = r->next) {
        if (r->ino != ino)
            continue;
        if (r->capturing)
            put_win_flush_add_locked(r, ci);
        if (!put_win_flush_has(r, ci))
            continue;
        int pending = 0;
        for (uint32_t i = 0; i < r->nfailed; i++)
            pending |= r->failed[i] == ci;
        if (!pending && put_win_grow(&r->failed, &r->nfailed, &r->capfailed, ci) != EFS_OK)
            r->nomem = 1;
    }
    pthread_mutex_unlock(&put_win_mu);
}
/* The first round's window wait, as put_win_wait (put_win_wait_range), for the windows of chunks in the set only: a
 * window of a chunk first written after the call began (K171 in shape 3: a later chunk whose PUTs keep failing)
 * neither keeps it waiting nor renews it. */
int put_win_flush_wait(struct put_win_flush *r, unsigned max_ms)
{
    const uint64_t end = efs_wait_current() ? 0 : efs_wait_now_ms() + max_ms;
    struct efs_wait wait;
    struct efs_progress holders;
    unsigned left, before = 0;
    int rc = 0;

    pthread_mutex_lock(&put_win_mu);
    const uint64_t entry = put_win_order;
    efs_wait_begin(&wait);
    for (;;) {
        int open = 0;
        efs_progress_set(&holders, &put_win_cv);
        left = 0;
        for (struct put_win *w = put_wins; w; w = w->next) {
            if (w->ino != r->ino || !put_win_flush_has(r, w->ci))
                continue;
            open = 1;
            if (w->order > entry)
                continue;
            left++;
            if (w->watch.rec)
                efs_progress_merge(&holders, w->watch.rec, &put_win_cv);
        }
        if (!open)
            break;
        rc = 1;
        if (left < before) /* one of them closed */
            efs_wait_moved(&wait, efs_wait_now_ms());
        before = left;
        if (end && efs_wait_now_ms() >= end) {
            rc = EFS_ERR_BUSY;
            break;
        }
        int slept = efs_wait_cond(&wait, &put_win_cv, &put_win_mu, &holders, end);
        if (slept != EFS_OK) {
            rc = slept;
            break;
        }
    }
    efs_wait_end(&wait, &holders);
    pthread_mutex_unlock(&put_win_mu);
    return rc;
}
/* Wait for the windows of one chunk open now to close; a window opened later neither keeps it waiting nor renews it.
 * For a chunk whose landing is recorded: its PUT marks the chunk for the REPORT (write.c 7016) after the record
 * (6982-6987) and before its window closes. 0 none was open, 1 waited, or EFS_ERR_BUSY. */
int put_win_wait_ci_open(efs_ino_t ino, uint32_t ci, unsigned max_ms)
{
    const uint64_t end = efs_wait_current() ? 0 : efs_wait_now_ms() + max_ms;
    struct efs_wait wait;
    struct efs_progress holders;
    unsigned left, before = 0;
    int rc = 0;

    pthread_mutex_lock(&put_win_mu);
    const uint64_t entry = put_win_order;
    efs_wait_begin(&wait);
    for (;;) {
        efs_progress_set(&holders, &put_win_cv);
        left = 0;
        for (struct put_win *w = put_wins; w; w = w->next)
            if (w->ino == ino && w->ci == ci && w->order <= entry) {
                left++;
                if (w->watch.rec)
                    efs_progress_merge(&holders, w->watch.rec, &put_win_cv);
            }
        if (!left)
            break;
        rc = 1;
        if (left < before)
            efs_wait_moved(&wait, efs_wait_now_ms());
        before = left;
        if (end && efs_wait_now_ms() >= end) {
            rc = EFS_ERR_BUSY;
            break;
        }
        int slept = efs_wait_cond(&wait, &put_win_cv, &put_win_mu, &holders, end);
        if (slept != EFS_OK) {
            rc = slept;
            break;
        }
    }
    efs_wait_end(&wait, &holders);
    pthread_mutex_unlock(&put_win_mu);
    return rc;
}
static int put_win_wait_range(efs_ino_t ino, uint32_t ci0, uint32_t ci_last, unsigned max_ms);
int put_win_wait_ci(efs_ino_t ino, uint32_t ci, unsigned max_ms)
{
    return put_win_wait_range(ino, ci, ci, max_ms);
}
"""
STEP1_PW_EDITS = []
PROTOS = (STRUCT +
          'void put_win_flush_begin(struct put_win_flush *r, efs_ino_t ino);\n'
          'void put_win_flush_add(struct put_win_flush *r, uint32_t ci);\n'
          'void put_win_flush_add_windows(struct put_win_flush *r);\n'
          'int put_win_flush_captured(struct put_win_flush *r);\n'
          'void put_win_flush_end(struct put_win_flush *r);\n'
          'int put_win_flush_next(struct put_win_flush *r, uint32_t *ci);\n'
          'void put_win_flush_done(struct put_win_flush *r, uint32_t ci);\n'
          'void put_win_failed(efs_ino_t ino, uint32_t ci);\n'
          'int put_win_wait_ci(efs_ino_t ino, uint32_t ci, unsigned max_ms);\n'
          'int put_win_flush_wait(struct put_win_flush *r, unsigned max_ms);\n'
          'int put_win_wait_ci_open(efs_ino_t ino, uint32_t ci, unsigned max_ms);\n')
NEW_FLUSH = r'''
/* SKETCH step 1: the entry set. A chunk is dirty or in a window at every instant from its take (the window opens
 * before dirty clears, under the shard mutex) to its PUT's end (a failure re-dirties before the window closes, or
 * under the shard mutex after it). So windows before, each shard's dirty chunks under its mutex, windows after;
 * a failure during the capture adds its chunk (put_win_failed). Not compiled by the harness (it has no shards). */
static int dcache_flush_capture(efs_ino_t ino, struct put_win_flush *r)
{
    put_win_flush_add_windows(r);
    for (uint32_t sh = 0; sh < DCACHE_SHARDS; sh++) {
        pthread_mutex_lock(&g_dcache.shard[sh]);
        for (struct dcache_ent *e = g_dcache.dirty_head[sh]; e; e = e->dirty_next)
            if (e->ino == ino && e->dirty && e->data)
                put_win_flush_add(r, e->ci);
        pthread_mutex_unlock(&g_dcache.shard[sh]);
    }
    put_win_flush_add_windows(r);
    return put_win_flush_captured(r);
}

/* SKETCH step 1: send one chunk again, as one step of dcache_flush_ino_pass. *took: this flush took it; *seq: its
 * snapshot. */
static int dcache_flush_ci(efs_ino_t ino, uint32_t ci, int *took, uint64_t *seq_out)
{
    struct flush_pipe pipe;
    uint8_t *copy = NULL;
    uint32_t len = 0, end = 0, doff = 0, dlen = 0;
    uint64_t bg = 0, seq = 0;
    struct efs_chunk_entry obs;
    int have_obs = 0;
    int st = dcache_steal_dirty(ino, ci, &copy, &len, &bg, &seq, &end, &doff, &dlen, &obs, &have_obs);

    *took = st > 0;
    *seq_out = seq;
    if (st < 0)
        return dcache_retire_gone(ino, ci, st) ? EFS_OK : st;
    if (st == 0)
        return EFS_OK;
    flush_pipe_init(&pipe);
    (void)flush_pipe_add(&pipe, ino, ci, copy, len, bg, seq, end, doff, dlen, have_obs ? &obs : NULL);
    (void)flush_pipe_drain(&pipe);
    return pipe.rc;
}

/* K249: devel's sequence first. Then each chunk of the entry set whose PUT failed since the flush began (any
 * flusher's) is sent again by this flush, or waited for in the window of the flusher that took it again; a failure
 * puts it back on the list. A chunk leaves the set once a snapshot taken since the call began is stored (its
 * object_seq), so a failure of later bytes of it, or of a chunk first written after the call began, starts nothing.
 * Bound, checked before each further round: efs_wait_over (in a scope, B after the later of the first round's end,
 * or the operation's recorded stall when nothing advanced since, and the operation's last event; without one, the
 * thread's deadline), and without a scope no further round starts 8 s after the first round ended (a round started
 * before runs its take, its PUT and a wait of at most the time left). NOMEM fails closed. */
int efs_dcache_flush_ino(efs_ino_t ino)
{
    struct put_win_flush r;
    const uint64_t seq0 = dcache_seq_now(); /* every snapshot after it holds the bytes written before the call */
    put_win_flush_begin(&r, ino);
    int rc = dcache_flush_capture(ino, &r);
    if (rc == EFS_OK)
        rc = dcache_flush_ino_seq(ino, &r, 8000u);
    struct efs_wait loop;
    efs_wait_begin(&loop);
    const uint64_t end = efs_wait_now_ms() + 8000u;
    while (rc == EFS_OK) {
        uint32_t ci;
        uint64_t seq;
        int took = 0, w;
        rc = put_win_flush_next(&r, &ci);
        if (rc <= 0)
            break; /* none failed since it was last sent, or NOMEM */
        rc = EFS_OK;
        if (efs_wait_over(&loop) || (!efs_wait_current() && efs_wait_now_ms() >= end)) {
            rc = EFS_ERR_BUSY; /* a fix logs dcache-flush-fail stage=put-retry */
            break;
        }
        uint64_t now = efs_wait_now_ms();
        unsigned left = now < end ? (unsigned)(end - now) : 0u;
        if (dcache_landed_seq(ino, ci) > seq0) {
            put_win_flush_done(&r, ci); /* a snapshot taken since the call began is stored: it holds the bytes */
            w = put_win_wait_ci_open(ino, ci, left); /* its PUT marks it for the REPORT before its window closes (D2) */
            if (w < 0) {
                rc = w;
                break;
            }
            continue;
        }
        rc = dcache_flush_ci(ino, ci, &took, &seq);
        if (rc != EFS_OK)
            break;
        if (took && dcache_landed_seq(ino, ci) >= seq) {
            put_win_flush_done(&r, ci);
            continue;
        }
        /* Not taken: clean, so in another flusher's window when the take looked (the take opens it before dirty
         * clears, under the shard mutex), or stored. Wait for that window: a failure re-dirties the chunk and
         * puts it back on the list, so each further round follows a close of the chunk's window. */
        w = put_win_wait_ci(ino, ci, left);
        if (w < 0) {
            rc = w;
            break;
        }
    }
    efs_wait_end(&loop, NULL);
    put_win_flush_end(&r);
    return rc;
}
'''
STEP1_EDITS = [  # (old, new) in write.c; each must occur once
    ('int efs_dcache_flush_ino(efs_ino_t ino)\n{\n    EFS_METRIC_SCOPE(EM_FLUSH);\n',
     PROTOS + 'static int dcache_flush_ino_seq(efs_ino_t ino, struct put_win_flush *r, unsigned max_ms)\n{\n    EFS_METRIC_SCOPE(EM_FLUSH);\n'),
    ('    w = put_win_wait(ino, 8000u);\n', '    w = put_win_flush_wait(r, max_ms); /* SKETCH: the set\'s windows only */\n'),
    ('    if (w == 1)\n        rc = dcache_flush_ino_pass(ino, 0);\n    return rc;\n}\n',
     '    if (w == 1)\n        rc = dcache_flush_ino_pass(ino, 0);\n    return rc;\n}\n' +
     'static uint64_t dcache_landed_seq(efs_ino_t ino, uint32_t ci); /* object_seq under the shard mutex */\n' + NEW_FLUSH),
    ('            DTRACE(e, "keep-putfail");\n        }\n        pthread_mutex_unlock(mu);',
     '            DTRACE(e, "keep-putfail");\n        }\n'
     '        put_win_failed(ino, ci); /* K249: chunk dirty again, its window not yet closed */\n'
     '        pthread_mutex_unlock(mu);'),
]
STEP1_MUTANTS = [
    ('failure: not counted in dcache_flush_keep', 'write',
     '        put_win_failed(ino, ci); /* K249: chunk dirty again, its window not yet closed */\n', ''),
    ('set: every failure of the inode counts (per inode)', 'pw',
     '        if (r->capturing)\n            put_win_flush_add_locked(r, ci);\n',
     '        put_win_flush_add_locked(r, ci);\n'),
    ('set: never captured (failures only, while capturing)', 'write',
     '    int rc = dcache_flush_capture(ino, &r);\n', '    int rc = EFS_OK;\n'),
    ('set: captured after the first round', 'write',
     '    int rc = dcache_flush_capture(ino, &r);\n    if (rc == EFS_OK)\n        rc = dcache_flush_ino_seq(ino, &r, 8000u);\n',
     '    int rc = dcache_flush_ino_seq(ino, &r, 8000u);\n    if (rc == EFS_OK)\n        rc = dcache_flush_capture(ino, &r);\n'),
    ('set: no windows listed after the shard walk (harness capture)', 'harness',
     '    pthread_mutex_unlock(&mu);\n    put_win_flush_add_windows(r);\n', '    pthread_mutex_unlock(&mu);\n'),
    ('set: a chunk stored since the call began stays in it', 'write',
     '        if (dcache_landed_seq(ino, ci) > seq0) {\n', '        if (0 && dcache_landed_seq(ino, ci) > seq0) {\n'),
    ('rounds: none (devel)', 'write',
     '        if (rc <= 0)\n            break; /* none failed since it was last sent, or NOMEM */\n',
     '        if (rc <= 0 || !(rc = EFS_OK))\n            break;\n'),
    ('stored since the call began: no wait for its open window (D2)', 'write',
     '            w = put_win_wait_ci_open(ino, ci, left); /* its PUT marks it for the REPORT before its window closes (D2) */\n',
     '            w = 0;\n'),
    ('rounds: no wait for the other flusher\'s window', 'write',
     '        w = put_win_wait_ci(ino, ci, left);\n', '        w = 0;\n        (void)left;\n'),
    ('bound: no check before a further round', 'write',
     '        if (efs_wait_over(&loop) || (!efs_wait_current() && efs_wait_now_ms() >= end)) {\n',
     '        if (0) {\n'),
    ('nomem: ignored (devel\'s one round)', 'pw',
     '    int rc = r->nomem ? EFS_ERR_NOMEM : EFS_OK;\n', '    int rc = EFS_OK;\n    r->nomem = 0;\n'),
    ('slot exit (stub): failure counted after the re-dirty, outside the close', 'harness',
     '            failure_note(X);                      /* step 1: counted before the close, with mu held to the re-dirty */\n'
     '            put_win_close(INO, X);                /* 9398: the window closes first */\n'
     '            for (uint64_t t = now_ms(); !ld(&waits_done_pub) && now_ms() - t < 50;) sched_yield();\n'
     '            g_ent[X].dirty = 1;                   /* 9466-9470: then the failed PUT re-dirties */\n',
     '            put_win_close(INO, X);\n'
     '            for (uint64_t t = now_ms(); !ld(&waits_done_pub) && now_ms() - t < 50;) sched_yield();\n'
     '            g_ent[X].dirty = 1;\n'
     '            pthread_mutex_unlock(&mu);\n'
     '            for (uint64_t t = now_ms(); !ld(&flush_returned) && now_ms() - t < 50;) sched_yield();\n'
     '            failure_note(X);\n'
     '            pthread_mutex_lock(&mu);\n'),
]
RULE = 'first' if '--rule=first' in sys.argv or ('--rule' in sys.argv and sys.argv[sys.argv.index('--rule') + 1] == 'first') else 'step1'


# Mutants of the rule: (name, where, old, new). 'harness' edits the harness's model of the entry walk,
# which a fix writes in write.c.
MUTANTS = [
    ('set: taken again each round (chases later bytes)', 'write',
     '    for (;;) {\n        uint64_t seen = put_win_close_count();',
     '    for (;;) {\n        free(cis);\n        free(need);\n        n = dcache_entry_needs(ino, &cis, &need);\n'
     '        uint64_t seen = put_win_close_count();'),
    ('set: an in-flight chunk left out (dirty ones only)', 'harness',
     '(g_ent[ci].dirty || ld(&inflight[ci]))', '(g_ent[ci].dirty)'),
    ('need: not raised for a dirty chunk', 'harness',
     'g_ent[ci].snap_seq + (g_ent[ci].dirty ? 1 : 0)', 'g_ent[ci].snap_seq'),
    ('pass: a needed dirty chunk is not PUT again (wait only)', 'write',
     '        int st = dcache_steal_dirty(ino, cis[i],', '        int st = 0;\n        if (0) st = dcache_steal_dirty(ino, cis[i],'),
    ('wait: "none open" answered before "a close since seen"', 'pw',
     '        if (put_win_closes != seen) { /* first', '        if (put_win_closes != seen && 0) { /* first'),
]


def build(mutant=None):
    h = (ROOT / 'tests/test_flush_foreign_put_fail.py').read_text()
    for o, n in (('root = Path(__file__).resolve().parents[1]', 'root = Path(%r)' % str(ROOT)),
                 ('sys.path.insert(0, str(Path(__file__).resolve().parent))', 'sys.path.insert(0, %r)' % str(ROOT / 'tests'))):
        assert h.count(o) == 1, o
        h = h.replace(o, n)
    flush = FLUSH
    if mutant and RULE == 'first':
        if mutant[1] == 'write':
            assert flush.count(mutant[2]) == 1, mutant[0]
            flush = flush.replace(mutant[2], mutant[3])
        elif mutant[1] == 'pw':
            pass
        else:
            assert h.count(mutant[2]) == 1, mutant[0]
            h = h.replace(mutant[2], mutant[3])
    if RULE == 'step1':
        w = write
        for old, new in STEP1_EDITS:
            assert w.count(old) == 1, old[:60]
            w = w.replace(old, new)
        p2 = pw
        for old, new in STEP1_PW_EDITS:
            assert p2.count(old) == 1, old[:60]
            p2 = p2.replace(old, new)
        a = p2.index('int put_win_open(')
        p2 = p2[:a] + STEP1_PW + p2[a:]
        if mutant:
            target = {'write': w, 'pw': p2, 'harness': h}[mutant[1]]
            assert target.count(mutant[2]) == 1, mutant[0]
            target = target.replace(mutant[2], mutant[3])
            if mutant[1] == 'write': w = target
            elif mutant[1] == 'pw': p2 = target
            else: h = target
        return w, p2, h
    m = re.search(r'^int efs_dcache_flush_ino\(efs_ino_t ino\)\n\{', write, re.M)
    assert m, 'efs_dcache_flush_ino'
    w = write[:m.start()] + flush + write[write.index('\n}', m.end()) + 2:]
    o = '    efs_cv_broadcast(&put_win_cv);\n    pthread_mutex_unlock(&put_win_mu);\n    efs_buf_pressure_progress();\n}'
    assert pw.count(o) == 1, 'put_win_close tail'
    p2 = pw.replace(o, '    put_win_closes++;\n' + o, 1)
    a = p2.index('int put_win_open(')
    p2 = p2[:a] + 'static uint64_t put_win_closes;\n' + p2[a:]
    wait = WAIT.replace('static uint64_t put_win_closes;\n', '', 1)
    if mutant and mutant[1] == 'pw':
        assert wait.count(mutant[2]) == 1, mutant[0]
        wait = wait.replace(mutant[2], mutant[3])
    return w, p2 + wait, h


def run(mutant, args):
    w, p2, h = build(mutant)
    with tempfile.TemporaryDirectory(prefix='efs-flush-sketch-') as d:
        (Path(d) / 'write.c').write_text(w)
        (Path(d) / 'put_window.c').write_text(p2)
        (Path(d) / 'harness.py').write_text(h)
        env = dict(os.environ, WRITER_TEST_SOURCE=str(Path(d) / 'write.c'), PUT_WINDOW_SOURCE=str(Path(d) / 'put_window.c'))
        return subprocess.run([sys.executable, str(Path(d) / 'harness.py')] + args, env=env,
                              capture_output=True, text=True, timeout=600)


args = [a for a in sys.argv[1:] if a not in ('--mutants', '--rule', 'first', 'step1', '--rule=first', '--rule=step1')]
if RULE == 'step1' and not args:
    args = list('abcdefghijkmnopqrstuvwxy')
print('rule: %s' % RULE)
r = run(None, args)
sys.stdout.write(r.stdout)
sys.stderr.write(r.stderr[-3000:])
print('sketch: harness rc=%d' % r.returncode)
rc = r.returncode
if '--mutants' in sys.argv[1:]:
    killed = 0
    for mu in (STEP1_MUTANTS if RULE == 'step1' else MUTANTS):
        r = run(mu, args)
        out = r.stdout + r.stderr
        fails = sorted(set(re.findall(r'^case (\w)\b.*(?:FAIL|never saw)', out, re.M)))
        if not fails:
            fails = ['(no case failed: ' + (out.strip().splitlines() or ['?'])[-1][:120] + ')']
        print('mutant %-58s %s %s' % (mu[0], 'killed' if r.returncode else 'SURVIVED', 'cases ' + ' '.join(fails)))
        killed += r.returncode != 0
    n = len(STEP1_MUTANTS if RULE == 'step1' else MUTANTS)
    print('mutants killed %d/%d' % (killed, n))
    rc = rc or killed != n
sys.exit(rc)
