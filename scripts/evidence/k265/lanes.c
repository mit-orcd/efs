/* K265: N readers over a span of one file; reader i owns lane [i*span/N, (i+1)*span/N).
 * Each reader reads its lane in 1 MiB records, wrapping inside the lane, until a shared
 * deadline; the figure is bytes read by all readers over the measured wall time.
 * Usage: lanes READERS SPAN_BYTES SECONDS FILE
 * Prints one JSON line. Exit 0 on success, 1 on any read error. */
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>

#define RECORD ((size_t)1 << 20)

static pthread_barrier_t ready, start;
static int readers;
static uint64_t lane;
static double seconds;
static const char *path;
static volatile int stop_flag;

struct worker {
    uint64_t offset, bytes, calls;
    int error;
};

static double monotonic(void)
{
    struct timespec t;
    if (clock_gettime(CLOCK_MONOTONIC, &t)) abort();
    return t.tv_sec + t.tv_nsec / 1e9;
}

static void *run(void *arg)
{
    struct worker *w = arg;
    void *buf = NULL;
    int fd = open(path, O_RDONLY);
    if (fd < 0) w->error = errno;
    else if (posix_memalign(&buf, 4096, RECORD)) w->error = ENOMEM;
    pthread_barrier_wait(&ready);
    pthread_barrier_wait(&start);
    uint64_t position = 0;
    while (!w->error && !stop_flag) {
        size_t n = RECORD;
        if (n > lane - position) n = (size_t)(lane - position);
        ssize_t got = pread(fd, buf, n, (off_t)(w->offset + position));
        if (got < 0 && errno == EINTR) continue;
        if (got != (ssize_t)n) {
            w->error = got < 0 ? errno : EIO;
            break;
        }
        w->bytes += (uint64_t)got;
        w->calls++;
        position += (uint64_t)got;
        if (position == lane) position = 0;
    }
    if (fd >= 0) close(fd);
    free(buf);
    return NULL;
}

static void *timer(void *arg)
{
    (void)arg;
    struct timespec t = { (time_t)seconds, (long)((seconds - (time_t)seconds) * 1e9) };
    nanosleep(&t, NULL);
    stop_flag = 1;
    return NULL;
}

int main(int argc, char **argv)
{
    if (argc != 5) return 2;
    readers = atoi(argv[1]);
    uint64_t span = strtoull(argv[2], NULL, 10);
    seconds = atof(argv[3]);
    path = argv[4];
    if (readers < 1 || readers > 32 || !span || seconds <= 0) return 2;
    if (span % readers || (span / readers) % RECORD) return 2;
    lane = span / readers;

    struct stat st;
    if (stat(path, &st)) return 1;
    if ((uint64_t)st.st_size < span) {
        fprintf(stderr, "file %llu bytes is smaller than span %llu\n",
                (unsigned long long)st.st_size, (unsigned long long)span);
        return 1;
    }

    pthread_barrier_init(&ready, NULL, readers + 1);
    pthread_barrier_init(&start, NULL, readers + 1);
    struct worker w[32];
    pthread_t t[32];
    for (int i = 0; i < readers; ++i) {
        memset(&w[i], 0, sizeof w[i]);
        w[i].offset = (uint64_t)i * lane;
        if (pthread_create(&t[i], NULL, run, &w[i])) abort();
    }
    pthread_barrier_wait(&ready);
    double began = monotonic();
    pthread_barrier_wait(&start);
    pthread_t tm;
    pthread_create(&tm, NULL, timer, NULL);
    for (int i = 0; i < readers; ++i) pthread_join(t[i], NULL);
    double took = monotonic() - began;
    pthread_join(tm, NULL);

    uint64_t bytes = 0, calls = 0;
    int bad = 0;
    for (int i = 0; i < readers; ++i) {
        if (w[i].error) {
            fprintf(stderr, "reader %d: error %d after %llu bytes\n", i, w[i].error,
                    (unsigned long long)w[i].bytes);
            bad = 1;
        }
        bytes += w[i].bytes;
        calls += w[i].calls;
    }
    printf("{\"readers\":%d,\"span_bytes\":%llu,\"lane_bytes\":%llu,\"seconds\":%.6f,"
           "\"bytes\":%llu,\"pread_calls\":%llu,\"GiB_per_second\":%.6f}\n",
           readers, (unsigned long long)span, (unsigned long long)lane, took,
           (unsigned long long)bytes, (unsigned long long)calls,
           bytes / (double)(UINT64_C(1) << 30) / took);
    return bad;
}
