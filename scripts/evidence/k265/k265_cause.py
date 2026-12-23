#!/usr/bin/env python3
"""K265 cause probe for a SCRATCH copy of the tree (never commit the result): k265_cause.py TREE

Counters, printed once at exit as one line "K265C ..." on stderr:
  fetch_obs, fetch_map       member fetch entries (efs_client_fetch_published_chunk_obs, fetch_mapping)
  fetch_ra, fetch_dem        of the fetches run by a read-ahead job vs a demand job (thread flag)
  refetch                    a fetch of a chunk this process fetched before
  refetch_after_part         a refetch whose earlier body was dropped before all its bytes were delivered
  put                        bodies stored in the cache (rdcache_put_inner)
  drop_steal, drop_put, drop_acq, drop_trim   bodies that left a way, by the code path that removed them
  drop_unused                dropped with 0 bytes delivered from the body (demand bodies count as delivered)
  drop_partial               dropped with some but not all of its bytes delivered
  drop_wasted_bytes          sum of (len - delivered) over drops
  qwait_dem_n / qwait_dem_us / qwait_dem_max_us    demand job: enqueue to start on a worker
  qwait_ra_n / qwait_ra_us                          read-ahead job: enqueue to start on a worker
"Delivered" counts the bytes copied out of a body by efs_rdcache_get, efs_rdcache_copy and the
rdcache_acquire hit, plus the whole body for a demand fill (the reader takes it straight away).
A range copied twice counts twice, so delivered can exceed len: drop_partial then undercounts."""
import sys
from pathlib import Path

root = Path(sys.argv[1])


def sub(name, old, new):
    p = root / name
    s = p.read_text()
    n = s.count(old)
    assert n == 1, (name, n, old[:80])
    p.write_text(s.replace(old, new))


R = 'src/client/read.c'

# 1. entry field
sub(R, '    uint64_t pending_key; /* read key that fetch is for; 0 = unknown */\n',
    '    uint64_t pending_key; /* read key that fetch is for; 0 = unknown */\n'
    '    uint32_t k_used; /* K265: bytes delivered from this body */\n')

# 2. job field for queue wait
sub(R, '    uint64_t deadline;\n};\n\n/* A pool batch owns',
    '    uint64_t deadline;\n    uint64_t k_t_enq; /* K265: enqueue time */\n};\n\n/* A pool batch owns')

# 3. probe block before the steal cursor
PROBE = r'''
/* ---- K265 cause probe (scratch only) ---- */
#include <stdatomic.h>
static uint64_t k265_now(void)
{
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return (uint64_t)t.tv_sec * 1000000000ull + (uint64_t)t.tv_nsec;
}
static _Atomic unsigned long long k265c[32];
enum { K_FOBS, K_FMAP, K_FRA, K_FDEM, K_FIRST, K_REF, K_REFP, K_PUT, K_DSTEAL, K_DPUT, K_DACQ, K_DTRIM,
       K_DUNUSED, K_DPART, K_DWASTE, K_QDN, K_QDUS, K_QDMAX, K_QRN, K_QRUS };
#define K265_BITS (1u << 26)
static uint64_t k265_fetched[K265_BITS / 64], k265_dpart[K265_BITS / 64];
static __thread int k265_ra;
static uint32_t k265_bit(efs_ino_t ino, uint32_t ci)
{
    return (uint32_t)((((uint64_t)ino * 0x9E3779B97F4A7C15ull) ^ ((uint64_t)ci * 0xC2B2AE3D27D4EB4Full)) >> 38) & (K265_BITS - 1);
}
static void k265_bitset(uint64_t *map, uint32_t b, int on)
{
    if (on) __atomic_fetch_or(&map[b / 64], 1ull << (b % 64), __ATOMIC_RELAXED);
    else __atomic_fetch_and(&map[b / 64], ~(1ull << (b % 64)), __ATOMIC_RELAXED);
}
static int k265_bittest(const uint64_t *map, uint32_t b)
{
    return (__atomic_load_n(&map[b / 64], __ATOMIC_RELAXED) >> (b % 64)) & 1;
}
static void k265_fetch(efs_ino_t ino, uint32_t ci, int map)
{
    atomic_fetch_add(&k265c[map ? K_FMAP : K_FOBS], 1);
    atomic_fetch_add(&k265c[k265_ra ? K_FRA : K_FDEM], 1);
    uint32_t b = k265_bit(ino, ci);
    if (!k265_bittest(k265_fetched, b))
        atomic_fetch_add(&k265c[K_FIRST], 1);
    if (k265_bittest(k265_fetched, b)) {
        atomic_fetch_add(&k265c[K_REF], 1);
        if (k265_bittest(k265_dpart, b)) {
            atomic_fetch_add(&k265c[K_REFP], 1);
            k265_bitset(k265_dpart, b, 0);
        }
    }
    k265_bitset(k265_fetched, b, 1);
}
/* the body leaves its way; e->k_used bytes were delivered from it */
static void k265_dropv(int has, efs_ino_t ino, uint32_t ci, uint32_t elen, uint32_t *k_used, int kind)
{
    if (!has || !ino)
        return;
    uint64_t len = elen, used = *k_used > len ? len : *k_used;
    atomic_fetch_add(&k265c[kind], 1);
    if (used < len) {
        atomic_fetch_add(&k265c[used == 0 ? K_DUNUSED : K_DPART], 1);
        k265_bitset(k265_dpart, k265_bit(ino, ci), 1);
    }
    atomic_fetch_add(&k265c[K_DWASTE], len - used);
    *k_used = 0;
}
static void k265_queuev(uint64_t enq, int owned)
{
    uint64_t w = k265_now() - enq;
    if (owned) {
        atomic_fetch_add(&k265c[K_QRN], 1);
        atomic_fetch_add(&k265c[K_QRUS], w / 1000);
    } else {
        atomic_fetch_add(&k265c[K_QDN], 1);
        atomic_fetch_add(&k265c[K_QDUS], w / 1000);
        unsigned long long m = w / 1000, cur = atomic_load(&k265c[K_QDMAX]);
        while (m > cur && !atomic_compare_exchange_weak(&k265c[K_QDMAX], &cur, m))
            ;
    }
}
__attribute__((destructor)) static void k265_dump(void)
{
    fprintf(stderr, "K265C fetch_obs=%llu fetch_map=%llu fetch_ra=%llu fetch_dem=%llu first=%llu refetch=%llu "
            "refetch_after_part=%llu put=%llu drop_steal=%llu drop_put=%llu drop_acq=%llu drop_trim=%llu "
            "drop_unused=%llu drop_partial=%llu drop_wasted_bytes=%llu "
            "qwait_dem_n=%llu qwait_dem_us=%llu qwait_dem_max_us=%llu qwait_ra_n=%llu qwait_ra_us=%llu\n",
            k265c[K_FOBS], k265c[K_FMAP], k265c[K_FRA], k265c[K_FDEM], k265c[K_FIRST], k265c[K_REF], k265c[K_REFP],
            k265c[K_PUT], k265c[K_DSTEAL], k265c[K_DPUT], k265c[K_DACQ], k265c[K_DTRIM],
            k265c[K_DUNUSED], k265c[K_DPART], k265c[K_DWASTE],
            k265c[K_QDN], k265c[K_QDUS], k265c[K_QDMAX], k265c[K_QRN], k265c[K_QRUS]);
}
'''
sub(R, '#include <errno.h>\n', '#include <errno.h>\n' + PROBE)

# 4. drops: steal, trim, acquire, put
sub(R, '        body = e->data;\n        memset(e, 0, sizeof(*e));',
    '        body = e->data;\n        k265_dropv(e->data != NULL, e->ino, e->ci, e->len, &e->k_used, K_DSTEAL);\n        memset(e, 0, sizeof(*e));')
sub(R, '                if (e->data && !e->pending && !e->pins) {\n                    efs_buf_free(e->data, e->len);',
    '                if (e->data && !e->pending && !e->pins) {\n                    k265_dropv(1, e->ino, e->ci, e->len, &e->k_used, K_DTRIM);\n                    efs_buf_free(e->data, e->len);')
sub(R, '        if (e) {\n            e->ino = ino;\n            e->ci = ci;\n            e->pending = 1;',
    '        if (e) {\n            if (e->ino != ino || e->ci != ci)\n                k265_dropv(e->data != NULL, e->ino, e->ci, e->len, &e->k_used, K_DACQ);\n            e->ino = ino;\n            e->ci = ci;\n            e->pending = 1;')
sub(R, '    int took = 0;\n    if (owned) {',
    '    if (e->data && e->ino && (e->ino != ino || e->ci != ci))\n        k265_dropv(1, e->ino, e->ci, e->len, &e->k_used, K_DPUT);\n    int took = 0;\n    if (owned) {')
sub(R, '    e->published = published;\n    e->pending = 0;\n',
    '    e->published = published;\n    e->k_used = owned ? 0 : len;\n    atomic_fetch_add(&k265c[K_PUT], 1);\n    e->pending = 0;\n')

# 5. deliveries
sub(R, '    if (e && e->gen == tg && e->len >= len) {\n        memcpy(dst, e->data, len);',
    '    if (e && e->gen == tg && e->len >= len) {\n        e->k_used += len;\n        memcpy(dst, e->data, len);')
sub(R, '                memcpy(dst, c->data, len);\n                c->tick = __atomic_add_fetch(&g_rdcache.tick, 1, __ATOMIC_RELAXED);',
    '                c->k_used += len;\n                memcpy(dst, c->data, len);\n                c->tick = __atomic_add_fetch(&g_rdcache.tick, 1, __ATOMIC_RELAXED);')
# (copy path)
sub(R, '    if (e && e->gen == tg && (uint64_t)off + len <= e->len) {\n        memcpy(dst, e->data + off, len);',
    '    if (e && e->gen == tg && (uint64_t)off + len <= e->len) {\n        e->k_used += len;\n        memcpy(dst, e->data + off, len);')
sub(R, '            memcpy(dst, e->data, len);\n            *published = e->published ? tg : 0;',
    '            e->k_used += len;\n            memcpy(dst, e->data, len);\n            *published = e->published ? tg : 0;')

# 5b. zero-copy replies pin the body and hand it out (efs_rdcache_pin)
sub(R, '        e->pins++;\n        e->tick = __atomic_add_fetch(&g_rdcache.tick, 1, __ATOMIC_RELAXED);',
    '        e->pins++;\n        e->k_used += len;\n        e->tick = __atomic_add_fetch(&g_rdcache.tick, 1, __ATOMIC_RELAXED);')
# 6. fetch entries
sub(R, '    int stub = 0;\n    /* Hole, not a GET.',
    '    int stub = 0;\n    k265_fetch(ino, ci, 1);\n    /* Hole, not a GET.')

# 7. queue wait
sub(R, '        jobs[i].bp = &bp;\n        g_get_sh[si].q[g_get_sh[si].tail] = &jobs[i];',
    '        jobs[i].bp = &bp;\n        jobs[i].k_t_enq = k265_now();\n        g_get_sh[si].q[g_get_sh[si].tail] = &jobs[i];')
sub(R, '    job->deadline = get_budget_deadline();\n    g_get_sh[si].q[g_get_sh[si].tail] = job;',
    '    job->deadline = get_budget_deadline();\n    job->k_t_enq = k265_now();\n    g_get_sh[si].q[g_get_sh[si].tail] = job;')
sub(R, '        get_job_run(job);\n\n        if (job->owned) {',
    '        k265_queuev(job->k_t_enq, job->owned);\n        k265_ra = job->owned;\n        get_job_run(job);\n        k265_ra = 0;\n\n        if (job->owned) {')
print('probe applied')
