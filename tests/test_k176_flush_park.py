#!/usr/bin/env python3
"""K176: the background flush parks after a sweep refused as full. Real code of
src/client/write.c (one flush thread and its kick) against a cache whose one
chunk stays dirty; every park and sweep is an event, no clock."""
import os, shlex, subprocess, tempfile
from pathlib import Path
import csrc

s = csrc.module('write')
a = s.index('#define DCACHE_RECLAIM_THREADS')
b = s.index('static void dcache_reclaim_start(void)\n{')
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
struct dcache_ent { efs_ino_t ino; uint32_t ci; uint8_t *data; int dirty, have_base, reclaim_claimed, nrange; uint64_t base_gen; struct dcache_ent *next, *dirty_next; };
static struct { uint64_t dirty_bytes; pthread_mutex_t shard[DCACHE_SHARDS]; struct dcache_ent *dirty_head[DCACHE_SHARDS], e[1]; } g_dcache;
static pthread_mutex_t slot_mu = PTHREAD_MUTEX_INITIALIZER, ev_mu = PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t ev = PTHREAD_COND_INITIALIZER;
static int parks, sweeps, answer, room_after, full_chunk;
static void efs_setting_u64(const char *n, uint64_t v) { (void)n; (void)v; }
static int parked_wait(pthread_cond_t *c, pthread_mutex_t *m) {
    pthread_mutex_lock(&ev_mu); parks++; pthread_cond_broadcast(&ev); pthread_mutex_unlock(&ev_mu);
    return pthread_cond_wait(c, m);
}
static uint32_t dcache_slot(efs_ino_t i, uint32_t c) { (void)i; (void)c; return 0; }
static pthread_mutex_t *dcache_mu(uint32_t x) { (void)x; return &slot_mu; }
static int dcache_full_overwrite(int h, uint64_t g, int n) { (void)h; (void)g; (void)n; return full_chunk; }
static int dcache_retire_gone(efs_ino_t i, uint32_t c, int rc) { (void)i; (void)c; (void)rc; return 0; }
static int dcache_steal_dirty(efs_ino_t i, uint32_t c, uint8_t **copy, uint32_t *len, uint64_t *bg, uint64_t *seq,
                              uint32_t *end, uint32_t *doff, uint32_t *dlen, struct efs_chunk_entry *obs, int *have) {
    (void)end; (void)i; (void)c; (void)copy; (void)len; (void)bg; (void)seq; (void)doff; (void)dlen; (void)obs; (void)have;
    g_dcache.e[0].reclaim_claimed = 0;   /* a refused chunk is dirty and eligible again */
    return 1;
}
struct flush_pipe { int rc, n, ok; };
static void flush_pipe_init(struct flush_pipe *p) { p->rc = EFS_OK; p->n = p->ok = 0; }
static int flush_pipe_add(struct flush_pipe *p, efs_ino_t i, uint32_t c, uint8_t *copy, uint32_t len, uint64_t bg,
                          uint64_t seq, uint32_t end, uint32_t doff, uint32_t dlen, const struct efs_chunk_entry *obs) {
    (void)end; (void)i; (void)c; (void)copy; (void)len; (void)bg; (void)seq; (void)doff; (void)dlen; (void)obs;
    p->n++;
    return EFS_OK;
}
static int flush_pipe_drain(struct flush_pipe *p) {
    if (!p->n) return EFS_OK;
    pthread_mutex_lock(&ev_mu);
    sweeps++;
    p->ok = answer == EFS_OK ? p->n : 0;
    if (answer == EFS_OK && !--room_after) { g_dcache.e[0].dirty = 0; g_dcache.dirty_bytes = 0; }
    if (sweeps >= 1000) { fprintf(stderr, "1000 sweeps: refused chunks are sent again without a kick\n"); exit(1); }
    pthread_mutex_unlock(&ev_mu);
    return answer;
}
#define pthread_cond_wait(c, m) parked_wait(c, m)
''' + s[a:b] + r'''
#undef pthread_cond_wait
static void until_parked(int n) {
    pthread_mutex_lock(&ev_mu);
    while (parks < n) pthread_cond_wait(&ev, &ev_mu);
    pthread_mutex_unlock(&ev_mu);
}
int main(void) {
    (void)g_reclaim_once;
    setenv("EFS_DCACHE_BYTES", "1048576", 1);
    g_reclaim.lim = dcache_reclaim_limit();
    for (int i = 0; i < DCACHE_SHARDS; i++) pthread_mutex_init(&g_dcache.shard[i], NULL);
    pthread_t t;
    assert(!pthread_create(&t, NULL, dcache_reclaim_main, NULL));
    until_parked(1);
    for (full_chunk = 0; full_chunk < 2; full_chunk++) {
        /* over the cap, with whole-chunk kicks left over: refused once, then parked */
        int p = parks, n = sweeps;
        g_dcache.e[0] = (struct dcache_ent){ .ino = 2, .data = (uint8_t *)"", .dirty = 1, .have_base = 1 };
        g_dcache.dirty_head[0] = &g_dcache.e[0];
        g_dcache.dirty_bytes = g_reclaim.lim * 2;
        answer = EFS_ERR_QUOTA;
        __atomic_store_n(&g_reclaim.complete, 100, __ATOMIC_SEQ_CST);
        reclaim_kick();
        until_parked(p + 1);
        assert(sweeps == n + 1);
        /* one kick, one more sweep */
        p = parks;
        reclaim_kick();
        until_parked(p + 1);
        assert(sweeps == n + 2);
        /* room again: the next kick drains to the end without further kicks */
        p = parks;
        answer = EFS_OK; room_after = 3;
        reclaim_kick();
        until_parked(p + 1);
        assert(sweeps == n + 5 && !g_dcache.dirty_bytes);
    }
    pthread_mutex_lock(&g_reclaim.mu);
    g_reclaim.shutdown = 1;
    pthread_cond_broadcast(&g_reclaim.cv);
    pthread_mutex_unlock(&g_reclaim.mu);
    pthread_join(t, NULL);
    puts("K176 flush park: a sweep refused as full parks until the next kick, with chunks over the cap "
         "and kicks left over; accepted sweeps go on PASS");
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
