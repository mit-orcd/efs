#!/usr/bin/env python3
"""K171 rule B (D80), a measurement sketch, not the fix: the flush of close()/fsync() uploads its own copy of each chunk
of the entry set and waits only for those uploads and their marks, not for every window of the file.

Evidence only: it rewrites src/client/write.c, put_window.c and put_window.h of the tree given (a scratch copy), never
this repository's. Each edit must match exactly once, or the script stops.

What the sketch changes (design note: docs/status/2026-12/k171-rule-b-20261204.md):
  - put_window: a window can be "owned" (opened by a take of this flush); put_win_set_owned / put_win_is_owned, and
    put_win_flush_keys (the entry set as an array).
  - the landing (dcache_put_now_budgeted): an owned snapshot is skipped only when a newer snapshot is already recorded
    (object_seq > its seq), not when a newer one was taken (dcache_snapshot_superseded); so a rewriter's later takes
    cannot overtake the call's copy.
  - efs_dcache_flush_ino: round 1 (pass, put_win_wait over every window of the inode, pass) becomes the owned pass:
    each chunk of the set not stored since the call began is taken by the flush (a clean whole chunk in another
    flusher's window is marked dirty first), uploaded as owned, then each stored chunk's mark is waited for
    (put_win_wait_marked). A chunk the take cannot copy (a clean partial chunk without a base) falls back to the wait
    for its windows open at that moment (put_win_wait_ci_open). K249's further rounds stay; their takes are owned too.
  - counting lines on stderr: 'ruleb-force', 'ruleb-owned-put', 'ruleb-flush' (one per flush, with the set size,
    owned uploads, forced chunks, fallbacks and duration).
Who gets it: efs_append_flush_report sets a thread-local for the callers close, fsync and o_sync; efs_dcache_flush_ino
runs the owned pass only on such a thread, so also for the REPORT's held-unit flush inside the call, and today's round 1
for every other caller (truncate, utimens, fallocate, the append callers, the background REPORT).
Known gap of the sketch, by design (the note lists it): the owned landing's test and the table update are not one step
against a newer non-owned landing (needs a table sequence). Its first version (r51b, commit b0a7bd2e9) gave the owned pass
to every caller of efs_dcache_flush_ino.

Usage: rule_b_sketch.py TREE
"""
import sys
from pathlib import Path

tree = Path(sys.argv[1])


def edit(rel, pairs):
    p = tree / rel
    s = p.read_text()
    for old, new in pairs:
        n = s.count(old)
        if n != 1:
            sys.exit('%s: %d matches for %r' % (rel, n, old[:80]))
        s = s.replace(old, new)
    p.write_text(s)


edit('src/client/put_window.h', [(
    'int put_win_open(efs_ino_t ino, uint32_t ci, uint64_t seq);\n',
    'int put_win_open(efs_ino_t ino, uint32_t ci, uint64_t seq);\n'
    '/* K171 rule B sketch: the window of snapshot seq is the flush\'s own copy. */\n'
    'void put_win_set_owned(efs_ino_t ino, uint32_t ci, uint64_t seq);\n'
    'int put_win_is_owned(efs_ino_t ino, uint32_t ci, uint64_t seq);\n'
    'int put_win_flush_keys(struct put_win_flush *r, uint32_t **out);\n')])

edit('src/client/put_window.c', [
    ('    int marked;             /* K249: its PUT returned OK, so a record it made is marked for the REPORT */\n',
     '    int marked;             /* K249: its PUT returned OK, so a record it made is marked for the REPORT */\n'
     '    int owned;              /* K171 rule B sketch: a copy a flush of fsync()/close() took for itself */\n'),
    ('void put_win_marked(efs_ino_t ino, uint32_t ci, uint64_t seq)\n{',
     '''void put_win_set_owned(efs_ino_t ino, uint32_t ci, uint64_t seq)
{
    pthread_mutex_lock(&put_win_mu);
    for (struct put_win *w = put_wins; w; w = w->next)
        if (w->ino == ino && w->ci == ci && w->seq == seq)
            w->owned = 1;
    pthread_mutex_unlock(&put_win_mu);
}

int put_win_is_owned(efs_ino_t ino, uint32_t ci, uint64_t seq)
{
    int owned = 0;
    pthread_mutex_lock(&put_win_mu);
    for (struct put_win *w = put_wins; w; w = w->next)
        if (w->ino == ino && w->ci == ci && w->seq == seq && w->owned)
            owned = 1;
    pthread_mutex_unlock(&put_win_mu);
    return owned;
}

void put_win_marked(efs_ino_t ino, uint32_t ci, uint64_t seq)
{'''),
    ('int put_win_flush_next(struct put_win_flush *r, uint32_t *ci)\n{',
     '''int put_win_flush_keys(struct put_win_flush *r, uint32_t **out)
{
    int n = 0;
    pthread_mutex_lock(&put_win_mu);
    uint32_t *a = malloc((size_t)(r->used ? r->used : 1) * sizeof(*a));
    if (a)
        for (uint32_t i = 0; i < r->cap; i++)
            if (r->flag[i] & PWF_USED)
                a[n++] = r->key[i];
    pthread_mutex_unlock(&put_win_mu);
    *out = a;
    return a ? n : EFS_ERR_NOMEM;
}

int put_win_flush_next(struct put_win_flush *r, uint32_t *ci)
{'''),
])

edit('src/client/write.c', [
    # a newer snapshot already recorded: the owned copy's bytes are in it
    ('''/* A completed newer publication covers this older copy's accepted bytes.''',
     '''/* K171 rule B sketch: a snapshot newer than seq is recorded as the chunk's object. */
static int dcache_landed_after(efs_ino_t ino, uint32_t ci, uint64_t seq)
{
    uint32_t s = dcache_slot(ino, ci);
    pthread_mutex_lock(dcache_mu(s));
    struct dcache_ent *e = dcache_find_meta(s, ino, ci);
    int newer = seq && e && e->object_seq > seq;
    pthread_mutex_unlock(dcache_mu(s));
    return newer;
}

/* A completed newer publication covers this older copy's accepted bytes.'''),
    ('''        efs_client_lock_dir(ino);
        pthread_mutex_lock(&g_client.idx_mu);
        if (dcache_snapshot_superseded(ino, ci, snap_seq)) {''',
     '''        int owned = put_win_is_owned(ino, ci, snap_seq);
        if (owned)
            fprintf(stderr, "ruleb-owned-put ino=%llu ci=%u seq=%llu\\n", (unsigned long long)ino, ci,
                    (unsigned long long)snap_seq);
        efs_client_lock_dir(ino);
        pthread_mutex_lock(&g_client.idx_mu);
        if (owned ? dcache_landed_after(ino, ci, snap_seq) : dcache_snapshot_superseded(ino, ci, snap_seq)) {'''),
    # the further rounds' takes are owned too
    ('''    *took = st > 0;
    *seq_out = seq;''',
     '''    *took = st > 0;
    *seq_out = seq;
    if (st > 0)
        put_win_set_owned(ino, ci, seq);'''),
    ('''#ifndef EFS_FLUSH_ROUNDS_MS''',
     '''/* K171 rule B sketch: set by efs_append_flush_report for close(), fsync() and an O_SYNC write() on this thread, so
 * also for the REPORT's held-unit flush inside such a call (report_dirty_ino_complete); NULL: today's flush. */
__thread const char *efs_ruleb_caller;

/* K171 rule B sketch: a clean whole chunk with a body (in another flusher's window) is marked dirty again, so the
 * flush's take copies it; its bytes are those of the call's start or later (writes patch the body in place). */
static int dcache_force_dirty(efs_ino_t ino, uint32_t ci)
{
    uint32_t s = dcache_slot(ino, ci);
    int forced = 0;
    pthread_mutex_lock(dcache_io_mu(s));
    pthread_mutex_lock(dcache_mu(s));
    struct dcache_ent *e = dcache_find(s, ino, ci);
    if (e && !e->dirty && e->have_base && !e->nrange) {
        dcache_set_dirty(e, s);
        dcache_note_dirty_bytes((int64_t)e->len);
        forced = 1;
    }
    pthread_mutex_unlock(dcache_mu(s));
    pthread_mutex_unlock(dcache_io_mu(s));
    return forced;
}

/* K171 rule B sketch: the owned pass over the entry set, then each stored chunk's mark. */
static int dcache_flush_owned_pass(efs_ino_t ino, struct put_win_flush *r, uint64_t seq0, unsigned *nset,
                                   unsigned *nowned, unsigned *nforced, unsigned *nfallback)
{
    uint32_t *cis = NULL;
    int n = put_win_flush_keys(r, &cis);
    if (n < 0)
        return n;
    *nset = (unsigned)n;
    struct flush_pipe pipe;
    flush_pipe_init(&pipe);
    for (int i = 0; i < n && pipe.rc == EFS_OK; i++) {
        uint32_t ci = cis[i];
        if (dcache_landed_seq(ino, ci) > seq0)
            continue; /* stored since the call began */
        if (dcache_force_dirty(ino, ci)) {
            ++*nforced;
            fprintf(stderr, "ruleb-force ino=%llu ci=%u\\n", (unsigned long long)ino, ci);
        }
        uint8_t *copy = NULL;
        uint32_t len = 0, end = 0, doff = 0, dlen = 0;
        uint64_t bg = 0, seq = 0;
        struct efs_chunk_entry obs;
        int have_obs = 0;
        int st = dcache_steal_dirty(ino, ci, &copy, &len, &bg, &seq, &end, &doff, &dlen, &obs, &have_obs);
        if (st < 0 && dcache_retire_gone(ino, ci, st))
            continue;
        if (st < 0) {
            pipe.rc = st;
            break;
        }
        if (st == 0) { /* nothing to copy: a clean partial chunk without a base, or a body-less entry */
            ++*nfallback;
            int w = put_win_wait_ci_open(ino, ci, 8000u);
            if (w < 0)
                pipe.rc = w;
            continue;
        }
        put_win_set_owned(ino, ci, seq);
        ++*nowned;
        if (flush_pipe_add(&pipe, ino, ci, copy, len, bg, seq, end, doff, dlen, have_obs ? &obs : NULL) != EFS_OK)
            break;
    }
    (void)flush_pipe_drain(&pipe);
    for (int i = 0; i < n && pipe.rc == EFS_OK; i++) {
        uint64_t landed = dcache_landed_seq(ino, cis[i]);
        if (landed > seq0) {
            int w = put_win_wait_marked(ino, cis[i], landed);
            if (w < 0)
                pipe.rc = w;
        }
    }
    free(cis);
    return pipe.rc;
}

#ifndef EFS_FLUSH_ROUNDS_MS'''),
    ('''    int rc = dcache_flush_capture(ino, &r);
    if (rc == EFS_OK)
        rc = dcache_flush_ino_devel(ino);''',
     '''    int rc = dcache_flush_capture(ino, &r);
    unsigned b_set = 0, b_owned = 0, b_forced = 0, b_fallback = 0;
    const uint64_t b_t0 = efs_wait_now_ms();
    const char *b_caller = efs_ruleb_caller;
    if (rc == EFS_OK)
        rc = b_caller ? dcache_flush_owned_pass(ino, &r, seq0, &b_set, &b_owned, &b_forced, &b_fallback)
                      : dcache_flush_ino_devel(ino);'''),
    ('''    efs_wait_end(&loop, NULL);
    put_win_flush_end(&r);
    return rc;''',
     '''    efs_wait_end(&loop, NULL);
    put_win_flush_end(&r);
    fprintf(stderr, "ruleb-flush caller=%s ino=%llu set=%u owned=%u forced=%u fallback=%u rc=%d ms=%llu\\n",
            b_caller ? b_caller : "-", (unsigned long long)ino, b_set, b_owned, b_forced, b_fallback, rc,
            (unsigned long long)(efs_wait_now_ms() - b_t0));
    return rc;'''),
])
edit('src/client/efs_fuse/append.c', [(
    '''    rc = append_flush_room_run(caller, ino, previous, &waiter);''',
    '''    extern __thread const char *efs_ruleb_caller; /* K171 rule B sketch: close(), fsync(), O_SYNC only */
    const char *ruleb_prev = efs_ruleb_caller;
    if (!strcmp(caller, "close") || !strcmp(caller, "fsync") || !strcmp(caller, "o_sync"))
        efs_ruleb_caller = caller;
    rc = append_flush_room_run(caller, ino, previous, &waiter);
    efs_ruleb_caller = ruleb_prev;''')])
print('rule B sketch applied to', tree)
