/* efs-bench --meta: the fixed-rate schedule and latency percentiles. */
#ifndef EFS_BENCH_LAT_H
#define EFS_BENCH_LAT_H
#include <stddef.h>
#include <stdint.h>
#include <stdlib.h>

/* When call k of a phase is due at `rate` calls per second. A call's latency is counted from this time, not from when
 * a busy worker got to it, so a stall shows in the figures of the calls it delayed. */
static inline uint64_t bench_slot_ns(uint64_t t0_ns, uint64_t k, double rate)
{
    return t0_ns + (uint64_t)((double)k * 1e9 / rate);
}

static int bench_lat_cmp(const void *a, const void *b)
{
    uint64_t x = *(const uint64_t *)a, y = *(const uint64_t *)b;
    return x < y ? -1 : x > y;
}

static inline void bench_lat_sort(uint64_t *v, size_t n) { qsort(v, n, sizeof(*v), bench_lat_cmp); }

/* Nearest-rank percentile of a sorted array, q in thousandths; 0 when there is no sample. */
static inline uint64_t bench_pct(const uint64_t *v, size_t n, unsigned q)
{
    if (!n)
        return 0;
    size_t r = (n * q + 999) / 1000;
    return v[r ? r - 1 : 0];
}
#endif
