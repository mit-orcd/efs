#!/usr/bin/env python3
"""Read cache keeps admitting chunks once its bodies fill the speculative budget.

Cached bodies are speculative buffer allocations (half the buffer budget).
When the cache itself held that much, a refused allocation dropped the store
and no new chunk was ever cached (Oct 15 Intel, 32 KiB reads: two fragment
GETs per read). The production rdcache functions are compiled here against a
fixed-budget pool: stores past the budget must reuse LRU bodies, never exceed
the budget, never take pinned or pending ways, and drop cleanly when nothing
can be reused.

K264: readers 4,096 chunks (512 MiB) apart in one file must keep their images
at once, one stream and two inodes must still spread over the ways, and
concurrent lanes run clean under TSan.

K265: a body a reader has used is stolen before a read-ahead body still
waiting for its reader, also from a later window; with only waiting bodies the
oldest is taken; one that waited 1,024 steals counts as used.
"""
from pathlib import Path
import os
import shlex
import subprocess
import tempfile

from sanitize_env import cflags, wrap

root = Path(__file__).resolve().parents[1]
s = Path(os.environ.get('EFS_RDCACHE_SOURCE', root / 'src/client/read.c')).read_text()


def between(start, end):
    a = s.index(start)
    return s[a:s.index(end, a)]


def function(signature):
    a = s.index(signature)
    return s[a:s.index('\n}\n', a) + 3]


cache = between('#define RDCACHE_SLOTS', '/* Pressure can discard only')
code = (cache + function('static struct rdcache_ent *rdcache_find(') +
        between('#define RDCACHE_STEAL_WINDOW', 'static uint8_t *rdcache_steal_body(') +
        function('static uint8_t *rdcache_steal_body(') +
        function('static int rdcache_put_inner(') +
        function('int efs_rdcache_copy('))

source = r'''
#include <assert.h>
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "efs/common.h"
#define LEN 16384u
static unsigned budget, live, allocs, frees;
static void *efs_buf_alloc_prefetch(uint32_t n)
{
    assert(n == LEN);
    if (__atomic_add_fetch(&live, 1, __ATOMIC_RELAXED) > budget) {
        __atomic_sub_fetch(&live, 1, __ATOMIC_RELAXED);
        return NULL;
    }
    __atomic_add_fetch(&allocs, 1, __ATOMIC_RELAXED);
    return malloc(n);
}
static void efs_buf_pressure_progress(void) {}
static void efs_buf_free(void *p, uint32_t n)
{
    assert(p && n == LEN);
    __atomic_sub_fetch(&live, 1, __ATOMIC_RELAXED);
    __atomic_add_fetch(&frees, 1, __ATOMIC_RELAXED);
    free(p);
}
static uint64_t rdcache_map_gen(efs_ino_t ino, uint32_t ci) { (void)ino; (void)ci; return 7; }
static uint64_t rdcache_reply_key(efs_ino_t ino,uint32_t ci,int *spans){*spans=0;return rdcache_map_gen(ino,ci);}
''' + code + r'''
static unsigned cached_bodies(void)
{
    unsigned n = 0;
    for (unsigned s = 0; s < RDCACHE_SLOTS; s++)
        for (unsigned w = 0; w < RDCACHE_WAYS; w++)
            n += g_rdcache.e[s][w].data != NULL;
    return n;
}
static unsigned pending_ways(void)
{
    unsigned n = 0;
    for (unsigned s = 0; s < RDCACHE_SLOTS; s++)
        for (unsigned w = 0; w < RDCACHE_WAYS; w++)
            n += g_rdcache.e[s][w].pending != 0;
    return n;
}
static int cached(efs_ino_t ino, uint32_t ci)
{
    uint8_t got[4096];
    if (efs_rdcache_copy(ino, ci, 4096, got, sizeof(got)) != 0)
        return 0;
    for (unsigned i = 0; i < sizeof(got); i++)
        assert(got[i] == (uint8_t)ci);
    return 1;
}
static void put(efs_ino_t ino, uint32_t ci)
{
    uint8_t src[LEN];
    memset(src, (int)(uint8_t)ci, sizeof(src));
    (void)rdcache_put_inner(ino, ci, src, LEN, 0, 0, 0);
}
/* A body read-ahead stored: nobody has read it yet. put() is a demand fetch's store. */
static void ahead(efs_ino_t ino, uint32_t ci)
{
    uint8_t *b = efs_buf_alloc_prefetch(LEN);
    assert(b);
    memset(b, (int)(uint8_t)ci, LEN);
    if (!rdcache_put_inner(ino, ci, b, LEN, 1, 0, 0))
        efs_buf_free(b, LEN);
}
static void drop_all(void)
{
    for (unsigned s = 0; s < RDCACHE_SLOTS; s++)
        for (unsigned w = 0; w < RDCACHE_WAYS; w++) {
            struct rdcache_ent *e = &g_rdcache.e[s][w];
            if (e->data) efs_buf_free(e->data, LEN);
            memset(e, 0, sizeof(*e));
        }
}
/* Most images any bucket gets from n sequential chunks of each of `inos` files. */
static unsigned worst_bucket(unsigned inos, uint32_t first, uint32_t n)
{
    static unsigned load[RDCACHE_SLOTS];
    unsigned worst = 0;
    memset(load, 0, sizeof(load));
    for (unsigned i = 0; i < inos; i++)
        for (uint32_t ci = first; ci < first + n; ci++) {
            unsigned v = ++load[rdcache_slot(42 + i * 4096, ci)];
            if (v > worst) worst = v;
        }
    return worst;
}
static void *lane(void *arg)
{
    uint32_t base = (uint32_t)(uintptr_t)arg * 4096;
    for (uint32_t i = 0; i < 64; i++) {
        put(46, base + i);
        if (!(base / 4096 % 2))       /* odd lanes leave theirs waiting (TSan) */
            (void)cached(46, base + i);   /* another lane may have reused the body */
    }
    return NULL;
}
static void lanes(void)
{
    /* One chunk, 16 lanes: not one two-way bucket. */
    for (uint32_t i = 0; i < 64; i++) {
        unsigned same = 0;
        for (uint32_t k = 0; k < 16; k++)
            same += rdcache_slot(45, k * 4096 + i) == rdcache_slot(45, i);
        assert(same <= RDCACHE_WAYS);
    }
    /* What each lane holds at once, a 1 MiB read() (8) plus read-ahead (16),
     * stays cached for all lanes, at 16 and at 32 lanes of 8 GiB. */
    budget = 8192;
    for (uint32_t n = 16; n <= 32; n += 16)
        for (uint32_t at = 0; at + 24 <= 65536 / n; at += 37) {
            for (uint32_t i = 0; i < 24; i++)
                for (uint32_t k = 0; k < n; k++)
                    put(45, k * (65536 / n) + at + i);
            for (uint32_t i = 0; i < 24; i++)
                for (uint32_t k = 0; k < n; k++)
                    assert(cached(45, k * (65536 / n) + at + i));
            drop_all();
        }
    /* One stream: a whole cache of consecutive chunks fits from any start. */
    static const uint32_t starts[] = {0, 1, 4095, 5000, 123457, 999999};
    for (unsigned i = 0; i < sizeof(starts) / sizeof(starts[0]); i++)
        assert(worst_bucket(1, starts[i], RDCACHE_SLOTS) <= RDCACHE_WAYS);
    /* Two files: both fit. */
    assert(worst_bucket(2, 0, RDCACHE_SLOTS) <= RDCACHE_WAYS);
    /* Concurrent lanes under a budget that forces body reuse (TSan). */
    pthread_t th[16];
    budget = 256;
    for (unsigned k = 0; k < 16; k++)
        assert(!pthread_create(&th[k], NULL, lane, (void *)(uintptr_t)k));
    for (unsigned k = 0; k < 16; k++)
        assert(!pthread_join(th[k], NULL));
    assert(live <= budget && cached_bodies() == live && !pending_ways());
    drop_all();
    assert(!live);
    allocs = frees = 0;
}
/* A chunk of ino 47 whose bucket is in 64-slot window `win`; `skip` picks another. */
static uint32_t ci_in(unsigned win, unsigned skip)
{
    for (uint32_t ci = 0;; ci++)
        if (rdcache_slot(47, ci) / 64 == win && !skip--)
            return ci;
}
static int held(uint32_t ci) { return rdcache_find(rdcache_slot(47, ci), 47, ci) != NULL; }
static void steal_one(void)
{
    uint8_t *b = rdcache_steal_body(LEN);
    assert(b);
    efs_buf_free(b, LEN);
}
static void order(void)
{
    budget = 64;
    /* A used body in window 3 goes before a waiting one in window 0. */
    uint32_t wait0 = ci_in(0, 0), used3 = ci_in(3, 0);
    g_rdcache_steal_cursor = 0;
    ahead(47, wait0);
    put(47, used3);
    assert(cached(47, used3));
    steal_one();
    assert(held(wait0) && !held(used3));
    drop_all();
    /* Only waiting bodies: the oldest goes, not the first window's. */
    uint32_t old2 = ci_in(2, 0), new0 = ci_in(0, 0);
    g_rdcache_steal_cursor = 0;
    ahead(47, old2);
    ahead(47, new0);
    steal_one();
    assert(!held(old2) && held(new0));
    drop_all();
    /* The search ends after 8 windows: a used body further on is not reached. */
    uint32_t far = ci_in(9, 0);
    g_rdcache_steal_cursor = 0;
    ahead(47, wait0);
    put(47, far);
    assert(cached(47, far));
    steal_one();
    assert(!held(wait0) && held(far));
    drop_all();
    /* Waiting protects for 1,023 steals, not 1,024. */
    for (uint32_t before = 1022; before <= 1023; before++) {
        uint32_t waited = ci_in(0, 0), used = ci_in(0, 1);
        g_rdcache_steal_cursor = 0;
        ahead(47, waited);
        g_rdcache_steal_cursor = before * 64; /* that many steals since the store */
        put(47, used);
        assert(cached(47, used));
        steal_one();
        assert(held(waited) == (before == 1022));
        assert(held(used) == (before == 1023));
        drop_all();
    }
    /* A demand fetch's body has had its reader: it goes before read-ahead... */
    uint32_t demand3 = ci_in(3, 0);
    g_rdcache_steal_cursor = 0;
    ahead(47, wait0);
    put(47, demand3);
    steal_one();
    assert(held(wait0) && !held(demand3));
    drop_all();
    /* ...and a cache of them ends a steal at the first window, not the eighth (cold random reads). */
    uint32_t old3 = ci_in(3, 1), young0 = ci_in(0, 2);
    g_rdcache_steal_cursor = 0;
    put(47, old3);
    put(47, young0);
    steal_one();
    assert(held(old3) && !held(young0));
    drop_all();
    assert(!live);
    allocs = frees = 0;
}
int main(void)
{
    lanes();
    order();

    /* Real allocator stride: 64 files on one metadata shard, chunk 0.
     * Every accepted cache entry must remain readable with its own bytes;
     * the old low-bit hash retained only the last two files. */
    budget = 64;
    for (uint32_t i = 1; i <= 64; i++) {
        uint8_t bytes[LEN]; memset(bytes, (int)i, sizeof(bytes));
        assert(!rdcache_put_inner((uint64_t)i * 4096 + 1, 0, bytes, LEN, 0, 0, 0));
    }
    assert(live == 64 && cached_bodies() == 64);
    for (uint32_t i = 1; i <= 64; i++) {
        uint8_t got[4096];
        assert(!efs_rdcache_copy((uint64_t)i * 4096 + 1, 0, 0, got, sizeof(got)));
        for (unsigned j = 0; j < sizeof(got); j++) assert(got[j] == (uint8_t)i);
    }
    for (unsigned slot = 0; slot < RDCACHE_SLOTS; slot++)
        for (unsigned w = 0; w < RDCACHE_WAYS; w++) {
            struct rdcache_ent *e = &g_rdcache.e[slot][w];
            if (e->data) { efs_buf_free(e->data, LEN); memset(e, 0, sizeof(*e)); }
        }
    allocs = frees = 0; assert(!live);

    /* Budget of 8 bodies: the first 8 chunks allocate. */
    budget = 8;
    for (uint32_t ci = 0; ci < 8; ci++)
        put(42, ci);
    assert(live == 8 && cached_bodies() == 8);
    for (uint32_t ci = 0; ci < 8; ci++)
        assert(cached(42, ci));

    /* Pin chunk 0: a zero-copy reply is reading out of it. */
    uint32_t s0 = rdcache_slot(42, 0);
    struct rdcache_ent *pinned = rdcache_find(s0, 42, 0);
    assert(pinned);
    pinned->pins = 1;

    /* 200 more chunks: every one is cached right after its put, by reusing
     * an LRU body, and the pool never exceeds its budget. */
    for (uint32_t ci = 8; ci < 208; ci++) {
        put(42, ci);
        assert(cached(42, ci));
        assert(live <= budget && cached_bodies() == live);
    }
    assert(live == 8 && allocs == 8 && frees == 0);
    assert(cached(42, 0));          /* pinned: never stolen */
    pinned->pins = 0;

    /* A pending way (a fetch in flight for another key) is never stolen. */
    uint32_t sp = rdcache_slot(42, 207);
    struct rdcache_ent *pend = rdcache_find(sp, 42, 207);
    assert(pend);
    pend->pending = 1;
    for (uint32_t ci = 300; ci < 340; ci++)
        put(42, ci);
    assert(pend->data && pend->ino == 42 && pend->ci == 207);
    pend->pending = 0;

    /* Dense cache (the production failure: ~1280 bodies in 4096 slots):
     * sampled LRU must keep recent chunks while older ones are reused. */
    for (unsigned s = 0; s < RDCACHE_SLOTS; s++)
        for (unsigned w = 0; w < RDCACHE_WAYS; w++)
            if (g_rdcache.e[s][w].data) {
                efs_buf_free(g_rdcache.e[s][w].data, LEN);
                memset(&g_rdcache.e[s][w], 0, sizeof(g_rdcache.e[s][w]));
            }
    budget = 2048; allocs = frees = 0;
    for (uint32_t ci = 0; ci < 2048; ci++)
        put(44, ci);
    assert(live == 2048 && cached_bodies() == 2048);
    for (uint32_t ci = 2048; ci < 2560; ci++)
        put(44, ci);
    assert(live == 2048 && allocs == 2048 && frees == 0);
    for (uint32_t ci = 2560 - 256; ci < 2560; ci++)
        assert(cached(44, ci));     /* the newest 256 all survive */
    unsigned old = 0;
    for (uint32_t ci = 0; ci < 512; ci++)
        old += cached(44, ci);
    assert(old < 256);              /* reuse came mostly from the oldest */

    /* Nothing to reuse and no budget: the store is dropped, no pending
     * marks are left behind, no body leaks. */
    for (unsigned s = 0; s < RDCACHE_SLOTS; s++)
        for (unsigned w = 0; w < RDCACHE_WAYS; w++)
            if (g_rdcache.e[s][w].data) {
                efs_buf_free(g_rdcache.e[s][w].data, LEN);
                memset(&g_rdcache.e[s][w], 0, sizeof(g_rdcache.e[s][w]));
            }
    budget = 0;
    put(43, 1);
    assert(!cached(43, 1) && live == 0 && pending_ways() == 0);
    puts("read cache: allocated-file residency and admission past the speculative budget reuses LRU bodies, "
         "keeps pinned/pending ways, bounded pool and clean drop PASS");
    return 0;
}
'''

with tempfile.TemporaryDirectory(prefix='efs-rdcache-steal-') as d:
    p = Path(d) / 'test.c'
    p.write_text(source)
    exe = Path(d) / 'test'
    cc = shlex.split(os.environ.get('CC', 'cc'))
    subprocess.run(cc + cflags() + ['-std=gnu11', '-Wall', '-Wextra', '-Werror', '-Wno-unused-function',
                         '-pthread', '-I'+str(root/'include'), str(p), '-o', str(exe)], check=True)
    subprocess.run(wrap() + [str(exe)], check=True)

# Both speculative allocations fall back to reusing a cached body.
assert 'spare = rdcache_steal_body(len);' in s
assert 'job->chunk = rdcache_steal_body(cs);' in s
