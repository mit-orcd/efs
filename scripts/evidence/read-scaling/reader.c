#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>

static pthread_barrier_t ready, start, done;
static size_t transfer;
static const uint64_t length = UINT64_C(8) << 30;
static int workers;
struct lane {
    const char *path;
    uint64_t offset, initial, bytes, calls;
    int error;
};

static double monotonic(void)
{
    struct timespec t;
    if (clock_gettime(CLOCK_MONOTONIC, &t)) abort();
    return t.tv_sec + t.tv_nsec / 1e9;
}

static void *read_lane(void *arg)
{
    struct lane *l = arg;
    struct stat st;
    void *buf = NULL;
    int fd = open(l->path, O_RDONLY);
    const uint64_t limit = length / workers;
    if (fd < 0 || fstat(fd, &st)) l->error = errno;
    else if ((uint64_t)st.st_size < l->offset + limit) l->error = EFBIG;
    else l->error = posix_memalign(&buf, 4096, transfer);
    pthread_barrier_wait(&ready);
    pthread_barrier_wait(&start);
    while (!l->error && l->bytes < limit) {
        size_t n = transfer;
        const uint64_t position = (l->initial + l->bytes) % limit;
        if (n > limit - l->bytes) n = limit - l->bytes;
        if (n > limit - position) n = limit - position;
        ssize_t got = pread(fd, buf, n, l->offset + position);
        if (got < 0 && errno == EINTR) continue;
        if (got != (ssize_t)n) {
            l->error = got < 0 ? errno : EIO;
            break;
        }
        l->bytes += (size_t)got;
        l->calls++;
    }
    pthread_barrier_wait(&done);
    if (fd >= 0) close(fd);
    free(buf);
    return NULL;
}

int main(int argc, char **argv)
{
    if (argc < 4) return 2;
    int rotated = getenv("EFS_SCALE_ROTATE") != NULL;
    workers = atoi(argv[1]);
    transfer = strtoull(argv[2], NULL, 10);
    if (workers < 1 || workers > 32 || !transfer || transfer > 8u * 1024 * 1024 ||
        (argc != 4 && argc != workers + 3) || length % workers) return 2;
    if (pthread_barrier_init(&ready, NULL, workers + 1) ||
        pthread_barrier_init(&start, NULL, workers + 1) ||
        pthread_barrier_init(&done, NULL, workers + 1)) return 2;
    struct lane lanes[32] = {0};
    pthread_t threads[32];
    for (int i = 0; i < workers; ++i) {
        lanes[i].path = argv[argc == 4 ? 3 : i + 3];
        lanes[i].offset = argc == 4 ? i * (length / workers) : 0;
        if (rotated)
            lanes[i].initial = (i * (UINT64_C(17) << 20)) % (length / workers);
        if (pthread_create(&threads[i], NULL, read_lane, &lanes[i])) abort();
    }
    pthread_barrier_wait(&ready);
    double began = monotonic();
    pthread_barrier_wait(&start);
    pthread_barrier_wait(&done);
    double took = monotonic() - began;
    uint64_t bytes = 0, calls = 0;
    for (int i = 0; i < workers; ++i) {
        pthread_join(threads[i], NULL);
        if (lanes[i].error) {
            fprintf(stderr, "lane %d: error %d after %llu bytes\n",
                    i, lanes[i].error, (unsigned long long)lanes[i].bytes);
            return 1;
        }
        bytes += lanes[i].bytes;
        calls += lanes[i].calls;
    }
    printf("{\"rotated\":%d,\"streams\":%d,\"transfer_bytes\":%zu,\"bytes\":%llu,\"pread_calls\":%llu,"
           "\"seconds\":%.9f,\"GiB_per_second\":%.6f}\n",
           rotated, workers, transfer, (unsigned long long)bytes, (unsigned long long)calls,
           took, bytes / (double)(UINT64_C(1) << 30) / took);
    return bytes == length ? 0 : 1;
}
