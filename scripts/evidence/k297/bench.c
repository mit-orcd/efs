/* K297 numbers, built on the reclaim unit's fixture (real store, journal and
 * segment code). Copy to tests/k297_bench.c of the tree to measure, then
 * compile with that tree's tests/test_reclaim command (bench.sh does both).
 *   reclaim  one inode of CHUNKS fragments: accept -> journal worker deleted it
 *   guard    how long server_segment_delete runs (with the fix: how long the
 *            segment guard slot is held), beside server_segment_put, which
 *            already holds the same slot across its writes and syncs */
#define main reclaim_unit_main
#include "test_reclaim.c"
#undef main

#define CHUNKS 8000u
#define SEGS 300

static double ms(void)
{
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return t.tv_sec * 1e3 + t.tv_nsec / 1e6;
}
static int cmp(const void *a, const void *b)
{
    double x = *(const double *)a, y = *(const double *)b;
    return (x > y) - (x < y);
}
static void show(const char *what, double *v, int n)
{
    qsort(v, n, sizeof(*v), cmp);
    printf("%s n=%d p50=%.2f ms p99=%.2f ms max=%.2f ms\n", what, n, v[n / 2], v[n * 99 / 100], v[n - 1]);
}

static void bench(void)
{
    boot();
    S.quota = 0;
    for (int round = 0; round < 5; round++) {
        efs_ino_t ino = 300000 + round;
        for (uint32_t ci = 0; ci < CHUNKS; ci++) assert(put(ino, ci, 0) == EFS_OK);
        sync();
        pthread_mutex_lock(&rj.mu);
        uint64_t want = rj.deleted + 1;
        pthread_mutex_unlock(&rj.mu);
        double t = ms();
        accept_range(ino, 1, EFS_OK);
        for (;;) {
            pthread_mutex_lock(&rj.mu);
            int done = rj.deleted >= want;
            pthread_mutex_unlock(&rj.mu);
            if (done) break;
            usleep(200);
        }
        printf("reclaim chunks=%u round=%d %.1f ms\n", CHUNKS, round, ms() - t);
        assert(!inode_dir_exists(ino));
    }
    static double put_ms[SEGS], del_ms[SEGS];
    for (int i = 0; i < SEGS; i++) {
        uint64_t id = 0x9000 + i;
        seg_setup(id);
        double t = ms();
        assert(server_segment_put(&S, seg_body, sizeof(seg_body)) == EFS_OK);
        put_ms[i] = ms() - t;
        t = ms();
        assert(server_segment_delete(&S, 0, id, 1, NULL) == EFS_OK);
        del_ms[i] = ms() - t;
    }
    show("segment put", put_ms, SEGS);
    show("segment delete", del_ms, SEGS);
    fflush(stdout); /* run() leaves the child with _exit() */
}

int main(void)
{
    efs_test_path(roots[0], sizeof(roots[0]), "efs-rj-a-XXXXXX");
    efs_test_path(roots[1], sizeof(roots[1]), "efs-rj-b-XXXXXX");
    assert(efs_test_mkdtemp(roots[0]) && efs_test_mkdtemp(roots[1]));
    assert(!posix_memalign((void **)&body, 4096, EFS_FRAGMENT_SIZE));
    memset(body, 0x61, EFS_FRAGMENT_SIZE);
    memset(sum, 0x62, sizeof(sum));
    run("bench", bench, 0);
    return 0;
}
