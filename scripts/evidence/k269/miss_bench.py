#!/usr/bin/env python3
"""K269: what a MISS adds to a reduction. usage: miss_bench.py TREE (a scratch copy: it is patched, built and run)

A 64-lane file on an LSM store is changed before every call. The uncached reduction and the cached call (a miss)
alternate on the same store, so both see the same memtable, segments and CPU caches. Per call: user-space
instructions (perf_event_open) and thread CPU. Also the revision read alone and a hit. Needs
kernel.perf_event_paranoid <= 2. TMPDIR places the store."""
import subprocess, sys
from pathlib import Path

C = r'''
#include <linux/perf_event.h>
#include <time.h>
#include <unistd.h>
#include <sys/syscall.h>
static int bench_fd;
static uint64_t bench_ins(void) { uint64_t v = 0; if (read(bench_fd, &v, 8) != 8) abort(); return v; }
static uint64_t bench_cpu(void)
{ struct timespec t; clock_gettime(CLOCK_THREAD_CPUTIME_ID, &t); return t.tv_sec * 1000000000ull + t.tv_nsec; }
static int bench_cmp(const void *a, const void *b)
{ uint64_t x = *(const uint64_t *)a, y = *(const uint64_t *)b; return x < y ? -1 : x > y; }
#define BENCH_N 4000
static void bench_k269_miss(void)
{
    static const char *name[] = {"uncached", "miss", "rev_of", "hit"};
    static uint64_t ins[4][BENCH_N], cpu[4][BENCH_N];
    struct perf_event_attr pa = {.type = PERF_TYPE_HARDWARE, .size = sizeof(pa),
                                 .config = PERF_COUNT_HW_INSTRUCTIONS, .exclude_kernel = 1, .exclude_hv = 1};
    bench_fd = syscall(SYS_perf_event_open, &pa, 0, -1, -1, 0);
    CHECK(bench_fd >= 0, "perf_event_open");
    char dir[EFS_TEST_PATH];
    struct efs_kv_lsm_cfg cfg = {EFS_KV_LSM_SYNC, 0, 4, 0};
    efs_test_path(dir, sizeof(dir), "efs-k269m-XXXXXX");
    CHECK(efs_test_mkdtemp(dir) != NULL, "dir");
    struct efs_kv *kv = efs_kv_lsm_open(dir, &cfg);
    efs_ino_t ino = 0;
    CHECK(kv && efs_meta_apply_init(kv, T0) == EFS_OK &&
          efs_meta_apply_create_file(kv, &g_at, EFS_ROOT_INO, S_IFREG | 0644, "m", &ino) == EFS_OK, "fixture");
    session_everywhere(kv, 7);
    for (uint32_t ci = 0; ci < EFS_META_LANES; ci++)
        pub(kv, ino, ci, (ci + 1) * (uint64_t)EFS_MIN_CHUNK_SIZE, 0x100 + ci, 0, T0 + 10, "fill");
    CHECK(efs_kv_lsm_flush(kv) == EFS_OK, "flush");
    struct coord_ctx cc = {.kv = kv};
    struct efs_meta_stat st;
    uint64_t rev, epoch, h0, m0, h1, m1;
    for (int i = 0; i < BENCH_N; i++) {
        for (int mode = 0; mode < 4; mode++) {
            int m = (i & 1) && mode < 2 ? 1 - mode : mode; /* alternate which goes first */
            if (m < 2) {
                struct efs_meta_setattr sa = {.mask = EFS_META_SET_MODE, .mode = (i & 2) ? 0640 : 0600};
                CHECK(efs_meta_apply_setattr(kv, ino, T0 + 100 + i, &sa) == EFS_OK, "change");
            }
            if (m == 3) /* prime: the last change may have come after the last stored result */
                CHECK(efs_meta_apply_getattr_cached(kv, ino, efs_kv_lsm_ino_revision, coord_fn, &cc, &st, &rev,
                                                    &epoch) == EFS_OK, "prime");
            efs_meta_stat_cache_counts(&h0, &m0);
            uint64_t c = bench_cpu(), n = bench_ins();
            int rc = EFS_OK;
            if (m == 0)
                rc = efs_meta_apply_getattr_rev(kv, ino, coord_fn, &cc, &st, &rev, &epoch);
            else if (m == 2)
                rc = efs_kv_lsm_ino_revision(kv, ino) ? EFS_OK : EFS_ERR_IO;
            else
                rc = efs_meta_apply_getattr_cached(kv, ino, efs_kv_lsm_ino_revision, coord_fn, &cc, &st, &rev, &epoch);
            ins[m][i] = bench_ins() - n;
            cpu[m][i] = bench_cpu() - c;
            CHECK(rc == EFS_OK, "call");
            efs_meta_stat_cache_counts(&h1, &m1);
            CHECK(h1 - h0 == (m == 3) && m1 - m0 == (m == 1), "the miss missed and the hit hit");
        }
    }
    printf("struct efs_meta_stat %zu bytes\n", sizeof(struct efs_meta_stat));
    for (int m = 0; m < 4; m++) {
        qsort(ins[m], BENCH_N, 8, bench_cmp);
        qsort(cpu[m], BENCH_N, 8, bench_cmp);
        printf("%-9s instructions p50 %llu  p10 %llu  p90 %llu   cpu_ns p50 %llu\n", name[m],
               (unsigned long long)ins[m][BENCH_N / 2], (unsigned long long)ins[m][BENCH_N / 10],
               (unsigned long long)ins[m][BENCH_N * 9 / 10], (unsigned long long)cpu[m][BENCH_N / 2]);
    }
    efs_kv_lsm_close(kv);
}
'''

tree = Path(sys.argv[1]).resolve()
p = tree / 'tests/test_meta_apply.c'
s = p.read_text()
if 'bench_k269_miss' not in s:
    macro = '#define RUN(fn) do'
    assert s.count(macro) == 1 and s.count('RUN(test_k269_stat_cache);') == 1
    s = s.replace(macro, C + macro).replace('RUN(test_k269_stat_cache);',
                                            'RUN(test_k269_stat_cache);\n    RUN(bench_k269_miss);')
    p.write_text(s)
subprocess.run(['make', '-j16', 'tests/test_meta_apply'], cwd=tree, check=True, capture_output=True)
for _ in range(3):
    r = subprocess.run([tree / 'tests/test_meta_apply', 'bench_k269_miss'], capture_output=True, text=True)
    print('\n'.join(x for x in r.stdout.splitlines() if not x.startswith('kv-')), flush=True)
    print(r.stderr[-300:] if r.returncode else '', end='')
