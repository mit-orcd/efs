#!/usr/bin/env python3
"""K171: the background flush keeps its count of waiting whole chunks. Real
dcache_reclaim_main and dcache_kick_complete of src/client/write.c, one flush
thread; each interleaving is placed by a hook on the walk's own lock and atomic
calls, no clock. A whole chunk whose take or PUT
failed keeps its count until a chunk that gets done gives it back, once per
chunk done, never after a full refusal; a take of a gone chunk owes nothing. Cases: a chunk filled behind a walk that finds nothing (also
with the kick stopped between its two counts); a walk that finds nothing and no
new chunk empties the count and parks; a second sweeper empties the count
between a claim and the next walk; a second sweeper takes the last count first."""
import os, shlex, subprocess, tempfile
from pathlib import Path
import csrc

s = csrc.module('write')
a = s.index('#define DCACHE_RECLAIM_THREADS')
b = s.index('static void dcache_reclaim_start(void)\n{')
c = s.index('static void dcache_kick_complete(void)\n{')
d = s.index('void efs_dcache_maybe_reclaim(void)\n{')
code = r'''
#include "efs/common.h"
#include "efs/metadata.h"
#include <assert.h>
#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#define DCACHE_SHARDS 64
#define DCACHE_SLOTS 64
struct dcache_ent { efs_ino_t ino; uint32_t ci, len; uint8_t *data; int dirty, have_base, sent_object, reclaim_claimed; uint64_t *own; uint64_t base_gen; struct dcache_ent *next, *dirty_next; };
static struct { uint64_t dirty_bytes; pthread_mutex_t shard[DCACHE_SHARDS]; struct dcache_ent *dirty_head[DCACHE_SHARDS], e[2]; } g_dcache;
static pthread_mutex_t slot_mu = PTHREAD_MUTEX_INITIALIZER, ev_mu = PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t ev = PTHREAD_COND_INITIALIZER;
static pthread_once_t unused_once = PTHREAD_ONCE_INIT;
/* under ev_mu */
static int parks, walks, taken[2], paused, released;
static uint64_t count_at_take[2];
/* one-shot hooks, armed while the flush thread is parked */
static pthread_mutex_t *at_unlock;
static void (*on_unlock)(void);
static void *rival_at;
static int pause_next_add;
static pthread_t kicker;
static void efs_setting_u64(const char *n, uint64_t v) { (void)n; (void)v; }
static uint32_t dcache_slot(efs_ino_t i, uint32_t x) { (void)i; (void)x; return 0; }
static pthread_mutex_t *dcache_mu(uint32_t x) { (void)x; return &slot_mu; }
static int dcache_full_overwrite(int h, uint64_t g, const uint64_t *own) { (void)h; (void)g; (void)own; return 1; }
static int dcache_retire_gone(efs_ino_t i, uint32_t x, int rc);
static uint64_t waiting(void);
/* Scripted failures: the next n takes or PUTs of a chunk fail; a failed PUT's drain answers put_rc. */
static int fail_take[2], fail_put[2], gone[2], vanished[2], put_rc = EFS_ERR_IO;
static void dirty_chunk(int i);
static int in_pool; /* a take outside a pool job held up the chunks claimed before it (k171_idle_kick) */
/* Chunk i (inode i + 2) lives in shard i. As the real steal: off the dirty list. */
static int dcache_steal_dirty(efs_ino_t ino, uint32_t ci, uint8_t **copy, uint32_t *len, uint64_t *bg, uint64_t *seq,
                              uint32_t *end, uint32_t *doff, uint32_t *dlen, struct efs_chunk_entry *obs, int *have) {
    (void)ci; (void)copy; (void)len; (void)bg; (void)seq; (void)end; (void)doff; (void)dlen; (void)obs; (void)have;
    int i = (int)ino - 2;
    if (!in_pool) { fprintf(stderr, "FAIL: chunk %d taken by the flush thread itself, not in a pool job\n", i); exit(1); }
    uint64_t n = waiting();
    pthread_mutex_lock(&ev_mu);
    taken[i]++; count_at_take[i] = n;
    pthread_cond_broadcast(&ev);
    pthread_mutex_unlock(&ev_mu);
    if (fail_take[i]) { fail_take[i]--; return EFS_ERR_NOMEM; } /* it stays dirty */
    if (vanished[i]) return EFS_ERR_NOT_FOUND; /* its file is gone: retired below */
    pthread_mutex_lock(&g_dcache.shard[i]);
    g_dcache.e[i].dirty = 0;
    g_dcache.dirty_head[i] = NULL;
    pthread_mutex_unlock(&g_dcache.shard[i]);
    return !gone[i]; /* 0: another thread took it first */
}
static int dcache_retire_gone(efs_ino_t ino, uint32_t x, int rc) {
    (void)x;
    int i = (int)ino - 2;
    if (rc != EFS_ERR_NOT_FOUND) return 0;
    pthread_mutex_lock(&g_dcache.shard[i]);
    g_dcache.e[i].dirty = 0;
    g_dcache.dirty_head[i] = NULL;
    pthread_mutex_unlock(&g_dcache.shard[i]);
    return 1;
}
#define EFS_ERR_DRAIN_BUDGET (-1000)
static int crowded; /* K531: every ticket stream stands at its mark: an upload is refused, and stays dirty */
int efs_client_put_stream_crowded(efs_ino_t i, uint32_t x) { (void)i; (void)x; return crowded; }
struct chunk_put_job { efs_ino_t ino; uint32_t ci; int reclaim_take, take_rc, rc; };
/* The pool runs each job's take then PUT, as chunk_put_worker's reclaim_take. */
static int put_pool_run(struct chunk_put_job *jobs, uint32_t n) {
    for (uint32_t k = 0; k < n; k++, in_pool = 0) {
        in_pool = 1;
        int i = (int)jobs[k].ino - 2;
        assert(jobs[k].reclaim_take);
        jobs[k].take_rc = dcache_steal_dirty(jobs[k].ino, jobs[k].ci, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL);
        if (jobs[k].take_rc <= 0) continue;
        if (fail_put[i]) { fail_put[i]--; jobs[k].rc = put_rc; dirty_chunk(i); } else jobs[k].rc = EFS_OK;
    }
    return 0;
}
static int parked_wait(pthread_cond_t *cv, pthread_mutex_t *m) {
    pthread_mutex_lock(&ev_mu); parks++; pthread_cond_broadcast(&ev); pthread_mutex_unlock(&ev_mu);
    return pthread_cond_wait(cv, m);
}
static int hooked_unlock(pthread_mutex_t *m) {
    int rc = pthread_mutex_unlock(m);
    if (m == &g_dcache.shard[DCACHE_SHARDS - 1]) {
        pthread_mutex_lock(&ev_mu);
        if (++walks > 100) { fprintf(stderr, "FAIL: 100 walks without a park\n"); exit(1); }
        pthread_mutex_unlock(&ev_mu);
    }
    if (m == __atomic_load_n(&at_unlock, __ATOMIC_ACQUIRE)) {
        void (*f)(void) = on_unlock;
        __atomic_store_n(&at_unlock, NULL, __ATOMIC_RELEASE);
        f();
    }
    return rc;
}
/* A second sweeper takes the count this one is about to lower. */
static void rival(void *p) {
    if (p != __atomic_load_n(&rival_at, __ATOMIC_ACQUIRE)) return;
    __atomic_store_n(&rival_at, NULL, __ATOMIC_RELEASE);
    __atomic_store_n((uint64_t *)p, 0, __ATOMIC_SEQ_CST);
}
static void after_add(void) {
    if (!__atomic_load_n(&pause_next_add, __ATOMIC_ACQUIRE) || !pthread_equal(pthread_self(), kicker)) return;
    __atomic_store_n(&pause_next_add, 0, __ATOMIC_RELEASE);
    pthread_mutex_lock(&ev_mu);
    paused = 1; pthread_cond_broadcast(&ev);
    while (!released) pthread_cond_wait(&ev, &ev_mu);
    pthread_mutex_unlock(&ev_mu);
}
#define pthread_cond_wait(cv, m) parked_wait(cv, m)
#define pthread_mutex_unlock(m) hooked_unlock(m)
#define __atomic_add_fetch(p, v, o) ({ __typeof__(*(p) + 0) r_ = __atomic_fetch_add((p), (v), (o)); after_add(); r_ + (v); })
#define __atomic_fetch_sub(p, v, o) (rival((void *)(p)), __atomic_fetch_sub((p), (v), (o)))
#define __atomic_compare_exchange_n(p, e, d, w, s, f) (rival((void *)(p)), __atomic_compare_exchange_n((p), (e), (d), (w), (s), (f)))
''' + s[a:b] + r'''
static void dcache_reclaim_start(void) { (void)reclaim_retired; }
''' + s[c:d] + r'''
#undef pthread_cond_wait
#undef pthread_mutex_unlock
#undef __atomic_add_fetch
#undef __atomic_fetch_sub
#undef __atomic_compare_exchange_n
static uint64_t waiting(void) { return __atomic_load_n(&g_reclaim.complete, __ATOMIC_SEQ_CST); }
static void dirty_chunk(int i) {
    pthread_mutex_lock(&g_dcache.shard[i]);
    g_dcache.e[i] = (struct dcache_ent){ .ino = (efs_ino_t)i + 2, .data = (uint8_t *)"", .dirty = 1, .have_base = 1 };
    g_dcache.dirty_head[i] = &g_dcache.e[i];
    pthread_mutex_unlock(&g_dcache.shard[i]);
}
static void until(const int *what, int n) {
    pthread_mutex_lock(&ev_mu);
    while (*what < n) pthread_cond_wait(&ev, &ev_mu);
    pthread_mutex_unlock(&ev_mu);
}
static int parks_now(void) {
    pthread_mutex_lock(&ev_mu);
    int n = parks;
    walks = 0;
    pthread_mutex_unlock(&ev_mu);
    return n;
}
static void arm_unlock(int shard, void (*f)(void)) {
    on_unlock = f;
    __atomic_store_n(&at_unlock, &g_dcache.shard[shard], __ATOMIC_RELEASE);
}
/* `n` counts stand for chunks other sweepers took; wake the flush thread. */
static void start_walk(uint64_t n) {
    __atomic_store_n(&g_reclaim.complete, n, __ATOMIC_SEQ_CST);
    reclaim_kick(0);
}
static void fill_behind(void) { dirty_chunk(0); dcache_kick_complete(); }
/* waits until the creator has armed the pause (it holds ev_mu until it waits) */
static void *kick_thread(void *x) { (void)x; pthread_mutex_lock(&ev_mu); pthread_mutex_unlock(&ev_mu); dcache_kick_complete(); return NULL; }
static pthread_t kick_id;
static void fill_behind_half_kicked(void) {
    dirty_chunk(0);
    pthread_mutex_lock(&ev_mu);
    assert(!pthread_create(&kick_id, NULL, kick_thread, NULL));
    kicker = kick_id;
    __atomic_store_n(&pause_next_add, 1, __ATOMIC_RELEASE);
    pthread_cond_broadcast(&ev);
    while (!paused) pthread_cond_wait(&ev, &ev_mu);
    pthread_mutex_unlock(&ev_mu);
}
static void rival_empties_then_fill(void) {
    __atomic_store_n(&g_reclaim.complete, 0, __ATOMIC_SEQ_CST); /* its walk skipped the claimed chunk */
    dirty_chunk(1);
    dcache_kick_complete();
}
static void expect(const char *name, int i, int n) {
    pthread_mutex_lock(&ev_mu);
    int got = taken[i];
    pthread_mutex_unlock(&ev_mu);
    if (got != n || waiting()) {
        fprintf(stderr, "FAIL %s: chunk %d taken %d times (want %d), count %llu at the park\n", name, i, got, n,
                (unsigned long long)waiting());
        exit(1);
    }
}
int main(int argc, char **argv) {
    (void)g_reclaim_once; (void)unused_once;
    assert(argc == 2);
    setenv("EFS_DCACHE_BYTES", "1048576", 1);
    g_reclaim.lim = dcache_reclaim_limit();
    for (int i = 0; i < DCACHE_SHARDS; i++) pthread_mutex_init(&g_dcache.shard[i], NULL);
    pthread_t t;
    assert(!pthread_create(&t, NULL, dcache_reclaim_main, NULL));
    until(&parks, 1);
    int p = parks_now();
    if (!strcmp(argv[1], "behind")) {
        arm_unlock(DCACHE_SHARDS - 1, fill_behind);
        start_walk(1);
        until(&parks, p + 1);
        expect("behind", 0, 1);
    } else if (!strcmp(argv[1], "half-kicked")) {
        arm_unlock(DCACHE_SHARDS - 1, fill_behind_half_kicked);
        start_walk(1);
        until(&parks, p + 1);
        p = parks_now();
        pthread_mutex_lock(&ev_mu);
        released = 1; pthread_cond_broadcast(&ev);
        pthread_mutex_unlock(&ev_mu);
        pthread_join(kick_id, NULL);
        until(&parks, p + 1);
        expect("half-kicked", 0, 1);
    } else if (!strcmp(argv[1], "stale")) {
        start_walk(5);
        until(&parks, p + 1);
        expect("stale", 0, 0);
        pthread_mutex_lock(&ev_mu);
        assert(walks == 1);
        pthread_mutex_unlock(&ev_mu);
    } else if (!strcmp(argv[1], "claim")) {
        dirty_chunk(0);
        arm_unlock(0, rival_empties_then_fill);
        start_walk(1);
        until(&parks, p + 1);
        expect("claim", 0, 1);
        expect("claim", 1, 1);
    } else if (!strcmp(argv[1], "put-failed") || !strcmp(argv[1], "take-failed") || !strcmp(argv[1], "refused")) {
        /* Chunk 0 fails once and nothing else is stored: it stays, no walk follows. Chunk 1 is then
         * filled: its one count goes to chunk 0, which comes first, and that stored PUT gives one back. */
        int refused = argv[1][0] == 'r';
        if (argv[1][0] == 't') fail_take[0] = 1; else fail_put[0] = 1;
        if (refused) put_rc = EFS_ERR_QUOTA;
        dirty_chunk(0);
        start_walk(1);
        until(&parks, p + 1);
        expect(argv[1], 0, 1);
        p = parks_now();
        dirty_chunk(1);
        dcache_kick_complete();
        until(&parks, p + 1);
        expect(argv[1], 0, 2);
        expect(argv[1], 1, !refused); /* refused as full: nothing is given back (K176) */
    } else if (!strcmp(argv[1], "stream-full")) {
        /* Over the dirty cap, and the only chunk's upload refused at its stream's mark: one upload, then the park.
         * A retired ticket (the kick) brings one more, and no writer is needed. */
        crowded = 1;
        put_rc = EFS_ERR_BUSY;
        fail_put[0] = 1000000;
        dirty_chunk(0);
        __atomic_store_n(&g_dcache.dirty_bytes, g_reclaim.lim * 2, __ATOMIC_SEQ_CST);
        start_walk(1);
        until(&parks, p + 1);
        expect("stream-full", 0, 1);
        p = parks_now();
        reclaim_kick(0);
        until(&parks, p + 1);
        expect("stream-full", 0, 2);
    } else if (!strcmp(argv[1], "taken-by-another")) {
        /* Nothing was lost: no count comes back, so no walk follows the two claims. */
        gone[0] = 1;
        dirty_chunk(0);
        dirty_chunk(1);
        start_walk(2);
        until(&parks, p + 1);
        expect("taken-by-another", 0, 1);
        expect("taken-by-another", 1, 1);
        pthread_mutex_lock(&ev_mu);
        if (walks) { fprintf(stderr, "FAIL taken-by-another: %d walks past the claims\n", walks); exit(1); }
        pthread_mutex_unlock(&ev_mu);
    } else if (!strcmp(argv[1], "gone")) {
        /* The take of a chunk whose file is gone leaves nothing owed. */
        vanished[0] = 1;
        dirty_chunk(0);
        start_walk(1);
        until(&parks, p + 1);
        expect("gone", 0, 1);
        pthread_mutex_lock(&g_reclaim.mu);
        uint64_t owed = g_reclaim.owed;
        pthread_mutex_unlock(&g_reclaim.mu);
        if (owed) { fprintf(stderr, "FAIL gone: %llu owed for a chunk that is gone\n", (unsigned long long)owed); exit(1); }
    } else if (!strcmp(argv[1], "once-per-stored")) {
        fail_put[0] = 100;
        dirty_chunk(0);
        dirty_chunk(1);
        start_walk(2);
        until(&parks, p + 1);
        expect("once-per-stored", 0, 2); /* once, and once more for the one PUT that worked */
        expect("once-per-stored", 1, 1);
    } else {
        assert(!strcmp(argv[1], "last-count"));
        dirty_chunk(0);
        __atomic_store_n(&rival_at, (void *)&g_reclaim.complete, __ATOMIC_RELEASE);
        start_walk(1);
        until(&parks, p + 1);
        expect("last-count", 0, 1);
        if (count_at_take[0]) {
            fprintf(stderr, "FAIL last-count: count %llu after two sweepers took one\n",
                    (unsigned long long)count_at_take[0]);
            exit(1);
        }
    }
    pthread_mutex_lock(&g_reclaim.mu);
    g_reclaim.shutdown = 1;
    pthread_cond_broadcast(&g_reclaim.cv);
    pthread_mutex_unlock(&g_reclaim.mu);
    pthread_join(t, NULL);
    printf("K171 reclaim count %s PASS\n", argv[1]);
    return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-k171-count-') as td:
    p = Path(td) / 't.c'
    p.write_text(code)
    subprocess.run([*shlex.split(os.environ.get('CC', 'cc')), '-std=gnu11', '-D_GNU_SOURCE', '-pthread', '-Wall',
                    '-Wextra', '-Werror', '-I' + str(csrc.root / 'include'), str(p), '-o', str(p.with_suffix(''))],
                   check=True)
    bad = [n for n in ('behind', 'half-kicked', 'stale', 'claim', 'last-count', 'put-failed', 'take-failed',
                                  'refused', 'once-per-stored', 'taken-by-another', 'gone', 'stream-full')
           if subprocess.run([str(p.with_suffix('')), n], timeout=20).returncode]
    if bad:
        raise SystemExit('K171 reclaim count FAIL: ' + ' '.join(bad))
