#!/usr/bin/env python3
"""K176: the background flush parks after a sweep refused as full. Real code of
src/client/write.c (one or two flush threads and their kicks) against a cache whose one
chunk stays dirty; every park and sweep is an event, no clock.

K429=1: progress without a writer kick. A permanent PUT I/O failure above the cap must
eventually park, keep the bytes dirty, then drain after a peer stores a chunk.
The two-worker case also completes a previously stored batch between the failure and the kick.

K527: the hook the client's own dcache_reclaim_start() hangs on efs_client_put_retired is what a retired put ticket
calls. A refused PUT's own ticket must not wake a sweep parked for a full store; it must wake one parked because every
upload was refused at its stream's mark, also when it comes between that sweep's walk and its park."""
import os, re, shlex, subprocess, tempfile
from pathlib import Path
import csrc

s = csrc.module('write')
a = s.index('#define DCACHE_RECLAIM_THREADS')
b = s.index('static void dcache_reclaim_start(void)\n{')
b = s.index('\n}\n', b) + 3
body, n = re.subn(r'#define DCACHE_RECLAIM_THREADS\s+\w+', '#define DCACHE_RECLAIM_THREADS 1', s[a:b])
assert n == 1
code = r'''
#include "efs/common.h"
#include "efs/metadata.h"
#include <assert.h>
#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
#include <time.h>
#define DCACHE_SHARDS 64
#define DCACHE_SLOTS 64
struct dcache_ent { efs_ino_t ino; uint32_t ci, len; uint8_t *data; int dirty, have_base, reclaim_claimed; uint64_t *own; uint64_t base_gen; struct dcache_ent *next, *dirty_next; };
static struct { uint64_t dirty_bytes; pthread_mutex_t shard[DCACHE_SHARDS]; struct dcache_ent *dirty_head[DCACHE_SHARDS], e[1]; } g_dcache;
static pthread_mutex_t slot_mu = PTHREAD_MUTEX_INITIALIZER, ev_mu = PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t ev = PTHREAD_COND_INITIALIZER;
static void reclaim_kick(int stored);
static int timed_waits, store_in_walk;
static int two, peer_ready, release_peer;
static __thread int peer;
static pthread_cond_t peer_cv = PTHREAD_COND_INITIALIZER;
static int parks, sweeps, answer, room_after, full_chunk, crowd, retire_in_walk, steal_zero;
void (*efs_client_put_retired)(void);
static void retire(void) { if (efs_client_put_retired) efs_client_put_retired(); }
static void efs_setting_u64(const char *n, uint64_t v) { (void)n; (void)v; }
static int parked_wait(pthread_cond_t *c, pthread_mutex_t *m) {
    pthread_mutex_lock(&ev_mu); parks++; pthread_cond_broadcast(&ev); pthread_mutex_unlock(&ev_mu);
    /* Hold B out of the foreground wake so the test does not depend on
     * which waiter pthread_cond_signal happens to choose. */
    return pthread_cond_wait(peer ? &peer_cv : c, m);
}
static uint32_t dcache_slot(efs_ino_t i, uint32_t c) { (void)i; (void)c; return 0; }
static pthread_mutex_t *dcache_mu(uint32_t x) { (void)x; return &slot_mu; }
static int dcache_full_overwrite(int h, uint64_t g, const uint64_t *own) { (void)h; (void)g; (void)own; return full_chunk; }
static int dcache_retire_gone(efs_ino_t i, uint32_t c, int rc) { (void)i; (void)c; (void)rc; return 0; }
static int dcache_steal_dirty(efs_ino_t i, uint32_t c, uint8_t **copy, uint32_t *len, uint64_t *bg, uint64_t *seq,
                              uint32_t *end, uint32_t *doff, uint32_t *dlen, struct efs_chunk_entry *obs, int *have) {
    (void)end; (void)i; (void)c; (void)copy; (void)len; (void)bg; (void)seq; (void)doff; (void)dlen; (void)obs; (void)have;
    struct dcache_ent *x = &g_dcache.e[0];
    while (x && x->ci != c) x = x->next;
    assert(x);
    x->reclaim_claimed = 0;   /* a refused chunk is dirty and eligible again */
    if (steal_zero) return 0; /* the walk pops nothing */
    return 1;
}
#define EFS_ERR_DRAIN_BUDGET (-1000)
struct chunk_put_job { efs_ino_t ino; uint32_t ci; int reclaim_take, take_rc, rc; };
static __attribute__((unused)) int efs_client_put_stream_crowded(efs_ino_t i, uint32_t x) { (void)i; (void)x; return crowd; }
/* One sweep: the pool takes each claimed chunk and PUTs it, as chunk_put_worker's reclaim_take. */
static int put_pool_run(struct chunk_put_job *jobs, uint32_t n) {
    if (!n) return 0;
    if (two && peer) {
        assert(n == 1 && jobs[0].ci == 1);
        jobs[0].take_rc = 1;
        jobs[0].rc = EFS_OK;
        reclaim_kick(1); /* stored before A failed, batch completion still pending */
        pthread_mutex_lock(&ev_mu);
        peer_ready = 1;
        pthread_cond_broadcast(&ev);
        while (!release_peer) pthread_cond_wait(&ev, &ev_mu);
        pthread_mutex_unlock(&ev_mu);
        return 0;
    }
    for (uint32_t k = 0; k < n; k++) {
        jobs[k].take_rc = dcache_steal_dirty(jobs[k].ino, jobs[k].ci, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL);
        jobs[k].rc = answer;
    }
    /* the ticket of a refused PUT retires: here before the sweep parks */
    if (answer == EFS_ERR_QUOTA || retire_in_walk) { retire_in_walk = 0; retire(); }
    pthread_mutex_lock(&ev_mu);
    sweeps++;
    if (store_in_walk) { store_in_walk = 0; reclaim_kick(1); }
    if (answer == EFS_OK && !--room_after) { g_dcache.e[0].dirty = 0; g_dcache.dirty_bytes = 0; }
    if (sweeps >= 1000) {
        fprintf(stderr, "1000 sweeps: refused chunks are sent again without a kick, rc=%d timed_waits=%d dirty=%d\n",
                answer, timed_waits, g_dcache.e[0].dirty);
        exit(1);
    }
    pthread_mutex_unlock(&ev_mu);
    return 0;
}
#define pthread_cond_wait(c, m) parked_wait(c, m)
#define pthread_cond_timedwait(c, m, ts) (++timed_waits, pthread_cond_timedwait(c, m, ts))
''' + body + r'''
#undef pthread_cond_wait
#undef pthread_cond_timedwait
static void until_parked(int n) {
    pthread_mutex_lock(&ev_mu);
    while (parks < n) pthread_cond_wait(&ev, &ev_mu);
    pthread_mutex_unlock(&ev_mu);
}
static void *peer_main(void *arg) {
    peer = 1;
    return dcache_reclaim_main(arg);
}
static void two_workers(void) {
    pthread_t a, b;
    two = 1;
    g_reclaim.lim = dcache_reclaim_limit();
    g_reclaim.kicks = 1;
    g_dcache.dirty_bytes = g_reclaim.lim * 2;
    g_dcache.e[0] = (struct dcache_ent){ .ino = 429, .ci = 1, .data = (uint8_t *)"", .dirty = 1, .have_base = 1 };
    g_dcache.dirty_head[0] = &g_dcache.e[0];
    assert(!pthread_create(&b, NULL, peer_main, NULL));
    pthread_mutex_lock(&ev_mu);
    while (!peer_ready) pthread_cond_wait(&ev, &ev_mu);
    pthread_mutex_unlock(&ev_mu);

    /* B took chunk 1. A now takes chunk 0 and parks on its failure. */
    g_dcache.e[0].ci = 0;
    g_dcache.e[0].reclaim_claimed = 0;
    answer = EFS_ERR_IO;
    assert(!pthread_create(&a, NULL, dcache_reclaim_main, NULL));
    until_parked(1);
    pthread_mutex_lock(&ev_mu);
    assert(sweeps == 1);
    __atomic_store_n(&g_dcache.dirty_bytes, g_reclaim.lim, __ATOMIC_SEQ_CST);
    release_peer = 1;
    pthread_cond_broadcast(&ev);
    pthread_mutex_unlock(&ev_mu);
    until_parked(2);

    pthread_mutex_lock(&g_reclaim.mu);
    assert(__atomic_load_n(&g_reclaim.wake_on_store, __ATOMIC_SEQ_CST));
    g_dcache.dirty_bytes = g_reclaim.lim * 2;
    answer = EFS_OK;
    room_after = 1;
    pthread_mutex_unlock(&g_reclaim.mu);
    reclaim_kick(1);
    until_parked(3);
    pthread_mutex_lock(&g_reclaim.mu);
    assert(sweeps == 2 && !g_dcache.dirty_bytes && !g_reclaim.wake_on_store);
    g_reclaim.shutdown = 1;
    pthread_cond_broadcast(&g_reclaim.cv);
    pthread_cond_broadcast(&peer_cv);
    pthread_mutex_unlock(&g_reclaim.mu);
    assert(!pthread_join(a, NULL) && !pthread_join(b, NULL));
    puts("K429: B completed a stored batch, one foreground PUT woke A for exactly one retry PASS");
}
int main(int argc, char **argv) {
    (void)argv;
    setenv("EFS_DCACHE_BYTES", "1048576", 1);
    for (int i = 0; i < DCACHE_SHARDS; i++) pthread_mutex_init(&g_dcache.shard[i], NULL);
    if (argc == 2) { two_workers(); return 0; }
    pthread_once(&g_reclaim_once, dcache_reclaim_start);
    until_parked(1);
    if (getenv("K429")) {
        pthread_mutex_lock(&g_reclaim.mu);
        g_dcache.e[0] = (struct dcache_ent){ .ino = 429, .data = (uint8_t *)"", .dirty = 1, .have_base = 1 };
        g_dcache.dirty_head[0] = &g_dcache.e[0];
        g_dcache.dirty_bytes = g_reclaim.lim * 2;
        answer = EFS_ERR_IO;
        pthread_mutex_unlock(&g_reclaim.mu);
        reclaim_kick(0);
        until_parked(2);
        pthread_mutex_lock(&g_reclaim.mu);
        assert(sweeps > 0 && g_dcache.e[0].dirty && g_dcache.dirty_bytes);
        int before = sweeps;
        answer = EFS_OK;
        room_after = 1;
        pthread_mutex_unlock(&g_reclaim.mu);
        reclaim_kick(1); /* a pressure PUT, no new write */
        until_parked(3);
        assert(sweeps == before + 1 && !g_dcache.dirty_bytes);
        pthread_mutex_lock(&g_reclaim.mu);
        g_dcache.e[0].dirty = 1;
        g_dcache.dirty_bytes = g_reclaim.lim * 2;
        answer = EFS_ERR_IO;
        store_in_walk = 1;
        pthread_mutex_unlock(&g_reclaim.mu);
        reclaim_kick(0);
        until_parked(4);
        assert(sweeps == before + 3 && g_dcache.e[0].dirty);
        printf("K429: peer success during or after failure wakes exactly one retry\n");
        return 0;
    }
    for (full_chunk = 0; full_chunk < 2; full_chunk++) {
        /* over the cap, with whole-chunk kicks left over: refused once, then parked */
        int p = parks, n = sweeps;
        g_dcache.e[0] = (struct dcache_ent){ .ino = 2, .data = (uint8_t *)"", .dirty = 1, .have_base = 1 };
        g_dcache.dirty_head[0] = &g_dcache.e[0];
        g_dcache.dirty_bytes = g_reclaim.lim * 2;
        answer = EFS_ERR_QUOTA;
        __atomic_store_n(&g_reclaim.complete, 100, __ATOMIC_SEQ_CST);
        reclaim_kick(0);
        until_parked(p + 1);
        assert(sweeps == n + 1);
        /* and after it has parked */
        uint64_t kicks = __atomic_load_n(&g_reclaim.kicks, __ATOMIC_SEQ_CST);
        retire();
        assert(__atomic_load_n(&g_reclaim.kicks, __ATOMIC_SEQ_CST) == kicks);
        /* one kick, one more sweep */
        p = parks;
        reclaim_kick(0);
        until_parked(p + 1);
        assert(sweeps == n + 2);
        /* room again: the next kick drains to the end without further kicks */
        p = parks;
        answer = EFS_OK; room_after = 3;
        reclaim_kick(0);
        until_parked(p + 1);
        assert(sweeps == n + 5 && !g_dcache.dirty_bytes);
        /* every upload refused at its stream's mark: parked, and a retired ticket wakes it */
        g_dcache.e[0].dirty = 1;
        g_dcache.dirty_bytes = g_reclaim.lim * 2;
        __atomic_store_n(&g_reclaim.complete, 0, __ATOMIC_SEQ_CST);
        /* first one retiring between the walk and the park, with no park before it: not lost */
        p = parks; n = sweeps; answer = EFS_ERR_BUSY; crowd = 1; retire_in_walk = 1;
        reclaim_kick(0);
        until_parked(p + 1);
        assert(sweeps == n + 2);
        retire();
        until_parked(p + 2);
        assert(sweeps == n + 3);
        /* K531: parked at the mark, another walk that pops nothing, and the retirement during it: still not lost */
        p = parks; n = sweeps; steal_zero = 1; retire_in_walk = 1;
        reclaim_kick(0);
        until_parked(p + 1);
        assert(sweeps == n + 2);
        steal_zero = 0;
        /* parked at the mark, then the store is found full: that park is K176's again, no retirement ends it */
        p = parks; n = sweeps; answer = EFS_ERR_QUOTA; crowd = 0;
        reclaim_kick(0);
        until_parked(p + 1);
        assert(sweeps == n + 1);
        kicks = __atomic_load_n(&g_reclaim.kicks, __ATOMIC_SEQ_CST);
        retire();
        assert(__atomic_load_n(&g_reclaim.kicks, __ATOMIC_SEQ_CST) == kicks);
        p = parks;
        crowd = 0; answer = EFS_OK; room_after = 1;
        reclaim_kick(0);
        until_parked(p + 1);
        assert(!g_dcache.dirty_bytes);
    }
    pthread_mutex_lock(&g_reclaim.mu);
    g_reclaim.shutdown = 1;
    pthread_cond_broadcast(&g_reclaim.cv);
    pthread_mutex_unlock(&g_reclaim.mu);
    puts("K176 flush park: a sweep refused as full parks until the next kick, with chunks over the cap "
         "and kicks left over; accepted sweeps go on; a retired ticket wakes only a sweep parked at a stream's mark PASS");
    return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-k176-park-') as td:
    p = Path(td) / 't.c'
    p.write_text(code)
    subprocess.run([*shlex.split(os.environ.get('CC', 'cc')), '-std=gnu11', '-D_GNU_SOURCE', '-pthread', '-Wall',
                    '-Wextra', '-Werror', '-I' + str(csrc.root / 'include'), str(p), '-o', str(p.with_suffix(''))],
                   check=True)
    subprocess.run([str(p.with_suffix(''))], check=True, timeout=30)
    subprocess.run([str(p.with_suffix('')), 'two'], check=True, timeout=30)
