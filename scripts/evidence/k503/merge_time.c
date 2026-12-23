/* K503: seconds an image export and a compaction take, inputs out of the page cache.
 * and the most file descriptors the process had open meanwhile (sampled every millisecond).
 * usage: merge_time DIR FILES MIB_PER_FILE overlap(0|1). DIR is new, on a data volume. Built like a KV unit. */
#include "efs/common.h"
#include "efs/kv.h"
#include "efs/kv_key.h"
#include "efs/kv_lsm.h"
#include "efs/raft.h"
#include <assert.h>
#include <dirent.h>
#include <fcntl.h>
#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
#include <time.h>
#include <unistd.h>

static double now(void)
{
    struct timespec t;

    clock_gettime(CLOCK_MONOTONIC, &t);
    return t.tv_sec + t.tv_nsec / 1e9;
}

static void drop_cache(const char *dir)
{
    DIR *d = opendir(dir);
    struct dirent *e;
    char p[4096];

    assert(d);
    sync();
    while ((e = readdir(d))) {
        snprintf(p, sizeof(p), "%s/%s", dir, e->d_name);
        int fd = open(p, O_RDONLY);
        if (fd >= 0) {
            posix_fadvise(fd, 0, 0, POSIX_FADV_DONTNEED);
            close(fd);
        }
    }
    closedir(d);
}

static int sampling, fd_peak;

static void *count_fds(void *arg)
{
    while (__atomic_load_n(&sampling, __ATOMIC_ACQUIRE)) {
        DIR *d = opendir("/proc/self/fd");
        int n = -1; /* opendir's own */
        struct dirent *e;
        assert(d);
        while ((e = readdir(d)))
            if (e->d_name[0] != '.')
                n++;
        closedir(d);
        if (n > fd_peak)
            fd_peak = n;
        usleep(1000);
    }
    return arg;
}

static void sample(pthread_t *t, int on)
{
    __atomic_store_n(&sampling, on, __ATOMIC_RELEASE);
    if (on) {
        fd_peak = 0;
        assert(!pthread_create(t, NULL, count_fds, NULL));
    } else {
        assert(!pthread_join(*t, NULL));
    }
}

int main(int argc, char **argv)
{
    assert(argc == 5);
    uint32_t files = (uint32_t)atoi(argv[2]), rows = (uint32_t)atoi(argv[3]) * 1024u, overlap = (uint32_t)atoi(argv[4]);
    struct efs_kv_lsm_cfg cfg = {.sync_mode = EFS_KV_LSM_NOSYNC, .memtable_max = 256u << 20, .l0_max = 512,
                                 .l0_bytes = 1ULL << 40};
    char store[4096], image[4096];
    uint8_t val[1000] = {0};

    snprintf(store, sizeof(store), "%s/store", argv[1]);
    snprintf(image, sizeof(image), "%s/image", argv[1]);
    struct efs_kv *kv = efs_kv_lsm_open(store, &cfg);
    assert(kv);
    for (uint32_t f = 0; f < files; f++) {
        for (uint32_t r = 0; r < rows; r++) {
            uint8_t key[EFS_KV_KEY_MAX];
            uint32_t kl = 0;
            uint64_t ino = overlap ? (uint64_t)r * files + f + 1 : (uint64_t)f * rows + r + 1;
            assert(efs_kv_key_inode(0, ino, key, &kl) == EFS_OK);
            assert(efs_kv_put(kv, key, kl, val, sizeof(val)) == EFS_OK);
        }
        assert(efs_kv_lsm_flush(kv) == EFS_OK);
    }
    struct efs_kv_lsm_view *v = NULL;
    assert(efs_kv_lsm_view_pin(kv, &v) == EFS_OK);
    drop_cache(store);
    pthread_t fds;
    sample(&fds, 1);
    double t = now();
    assert(efs_kv_lsm_view_export(v, efs_raft_shard_group(0), image) == EFS_OK);
    double ex = now() - t;
    sample(&fds, 0);
    int ex_fds = fd_peak;
    efs_kv_lsm_view_unpin(v);
    drop_cache(store);
    sample(&fds, 1);
    t = now();
    assert(efs_kv_lsm_compact(kv) == EFS_OK);
    double cm = now() - t;
    sample(&fds, 0);
    printf("TIME files=%u mib=%s overlap=%u export=%.2f compact=%.2f export_fds=%d compact_fds=%d\n", files, argv[3],
           overlap, ex, cm, ex_fds, fd_peak);
    efs_kv_lsm_close(kv);
    return 0;
}
