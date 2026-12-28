/* K265: N readers over a span of one file; reader i owns lane [i*span/N, (i+1)*span/N).
 * Each reader reads its lane in 1 MiB records, wrapping inside the lane, until a shared
 * deadline; the figure is bytes read by all readers over the measured wall time.
 * Usage: lanes READERS SPAN_BYTES SECONDS FILE
 * Every byte read is compared with the pattern `lanes fill BYTES FILE` wrote (each 8-byte word
 * is its own file offset, mixed), so both builds pay the same check.
 * Prints one JSON line. Exit 0 on success, 1 on any read error or wrong byte (error 84). */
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

#define RECORD_MAX ((size_t)1 << 20)
static size_t RECORD = (size_t)1 << 20; /* K265_RECORD env sets the read() size */
static const char *other = NULL; /* abandon mode: the file the abandoning readers open */
static uint64_t other_bytes = 0;
#define CHUNK ((size_t)128 << 10)
static const char *mode = "lanes"; /* lanes | hot | rand (K265 what-if arms) */
static uint64_t hot_bytes_cap = (uint64_t)64 << 20;

static pthread_barrier_t ready, start;
static int readers;
static uint64_t lane;
static double seconds;
static const char *path;
static volatile int stop_flag;

struct worker {
    uint64_t offset, bytes, calls;
    int error;
    int idx;
    uint64_t span;
};

#define WORD(off) (((uint64_t)(off) + 1) * UINT64_C(0x9E3779B97F4A7C15))

/* reads are at 8-byte offsets and lengths; 0 = every word is the pattern's */
static int wrong(const void *buf, size_t n, uint64_t off)
{
    const uint64_t *w = buf;
    uint64_t bad = 0;
    for (size_t i = 0; i < n / 8; i++) bad |= w[i] ^ WORD(off + 8 * i);
    return bad != 0;
}

static int fill(uint64_t bytes, const char *file)
{
    static uint64_t w[(1 << 20) / 8];
    int fd = open(file, O_WRONLY | O_CREAT | O_TRUNC, 0644);
    if (fd < 0) return 1;
    for (uint64_t off = 0; off < bytes; off += sizeof w) {
        for (size_t i = 0; i < sizeof w / 8; i++) w[i] = WORD(off + 8 * i);
        if (pwrite(fd, w, sizeof w, (off_t)off) != (ssize_t)sizeof w) return 1;
    }
    return fsync(fd) || close(fd) ? 1 : 0;
}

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
    unsigned seed = 0x9e3779b9u ^ (unsigned)w->idx;
    if (!strcmp(mode, "rand")) {
        while (!w->error && !stop_flag) {
            uint64_t blocks = w->span / CHUNK;
            uint64_t off = ((uint64_t)rand_r(&seed) << 31 ^ rand_r(&seed)) % blocks * CHUNK;
            ssize_t got = pread(fd, buf, CHUNK, (off_t)off);
            if (got < 0 && errno == EINTR) continue;
            if (got != (ssize_t)CHUNK) { w->error = got < 0 ? errno : EIO; break; }
            if (wrong(buf, CHUNK, off)) { w->error = EILSEQ; break; }
            w->bytes += (uint64_t)got;
            w->calls++;
        }
        if (fd >= 0) close(fd);
        free(buf);
        return NULL;
    }
    int hot = !strcmp(mode, "hot") && w->idx == readers; /* the extra reader */
    int abandon = !strcmp(mode, "abandon") && (w->idx % 2 == 0);
    int switched = 0;
    while (!w->error && !stop_flag) {
        size_t n = RECORD;
        if (hot) {
            /* re-read the first 64 MiB again and again: the whole span is re-read */
            n = RECORD;
            if (position + n > hot_bytes_cap) position = 0;
            ssize_t g2 = pread(fd, buf, n, (off_t)position);
            if (g2 < 0 && errno == EINTR) continue;
            if (g2 != (ssize_t)n) { w->error = g2 < 0 ? errno : EIO; break; }
            if (wrong(buf, n, position)) { w->error = EILSEQ; break; }
            w->bytes += (uint64_t)g2;
            w->calls++;
            position += (uint64_t)g2;
            continue;
        }
        if (abandon && !switched && position >= ((uint64_t)1 << 20)) {
            /* stop this lane after 1 MiB; open the other file and read that from its start */
            close(fd);
            fd = open(other, O_RDONLY);
            if (fd < 0) { w->error = errno; break; }
            switched = 1;
            position = 0;
        }
        if (switched) {
            if (n > other_bytes - position) position = 0;
            ssize_t g3 = pread(fd, buf, n, (off_t)position);
            if (g3 < 0 && errno == EINTR) continue;
            if (g3 != (ssize_t)n) { w->error = g3 < 0 ? errno : EIO; break; }
            if (wrong(buf, n, position)) { w->error = EILSEQ; break; }
            w->bytes += (uint64_t)g3;
            w->calls++;
            position += (uint64_t)g3;
            continue;
        }
        if (n > lane - position) n = (size_t)(lane - position);
        ssize_t got = pread(fd, buf, n, (off_t)(w->offset + position));
        if (got < 0 && errno == EINTR) continue;
        if (got != (ssize_t)n) {
            w->error = got < 0 ? errno : EIO;
            break;
        }
        if (wrong(buf, n, w->offset + position)) { w->error = EILSEQ; break; }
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
    if (argc == 4 && !strcmp(argv[1], "fill")) return fill(strtoull(argv[2], NULL, 10), argv[3]);
    if (argc != 5) return 2;
    if (getenv("K265_MODE")) mode = getenv("K265_MODE");
    if (getenv("K265_RECORD")) RECORD = strtoull(getenv("K265_RECORD"), NULL, 10);
    if (getenv("K265_OTHER")) other = getenv("K265_OTHER");
    readers = atoi(argv[1]);
    uint64_t span = strtoull(argv[2], NULL, 10);
    seconds = atof(argv[3]);
    path = argv[4];
    if (readers < 1 || readers > 32 || !span || seconds <= 0) return 2;
    if (span % readers || (span / readers) % RECORD || RECORD % 8) return 2;
    lane = span / readers;

    struct stat st;
    if (stat(path, &st)) return 1;
    if (other) { struct stat so; if (stat(other, &so)) return 1; other_bytes = (uint64_t)so.st_size; }
    if ((uint64_t)st.st_size < span) {
        fprintf(stderr, "file %llu bytes is smaller than span %llu\n",
                (unsigned long long)st.st_size, (unsigned long long)span);
        return 1;
    }

    pthread_barrier_init(&ready, NULL, readers + 1);
    pthread_barrier_init(&start, NULL, readers + 1);
    struct worker w[33];
    pthread_t t[33];
    int threads = !strcmp(mode, "hot") ? readers + 1 : readers;
    pthread_barrier_destroy(&ready);
    pthread_barrier_destroy(&start);
    pthread_barrier_init(&ready, NULL, threads + 1);
    pthread_barrier_init(&start, NULL, threads + 1);
    for (int i = 0; i < threads; ++i) {
        memset(&w[i], 0, sizeof w[i]);
        w[i].offset = (uint64_t)(i < readers ? i : 0) * lane;
        w[i].idx = i;
        w[i].span = span;
        if (pthread_create(&t[i], NULL, run, &w[i])) abort();
    }
    pthread_barrier_wait(&ready);
    double began = monotonic();
    pthread_barrier_wait(&start);
    pthread_t tm;
    pthread_create(&tm, NULL, timer, NULL);
    for (int i = 0; i < threads; ++i) pthread_join(t[i], NULL);
    double took = monotonic() - began;
    pthread_join(tm, NULL);

    uint64_t bytes = 0, calls = 0;
    int bad = 0;
    uint64_t hot = 0;
    for (int i = 0; i < threads; ++i) {
        if (i == readers && !strcmp(mode, "hot")) hot = w[i].bytes;
        if (w[i].error) {
            fprintf(stderr, "reader %d: error %d after %llu bytes\n", i, w[i].error,
                    (unsigned long long)w[i].bytes);
            bad = 1;
        }
        bytes += w[i].bytes;
        calls += w[i].calls;
    }
    printf("{\"record\":%llu,\"mode\":\"%s\",\"readers\":%d,\"span_bytes\":%llu,\"lane_bytes\":%llu,\"seconds\":%.6f,"
           "\"bytes\":%llu,\"pread_calls\":%llu,\"GiB_per_second\":%.6f,\"hot_bytes\":%llu,\"hot_GiB_per_second\":%.6f,"
           "\"stream_GiB_per_second\":%.6f}\n",
           (unsigned long long)RECORD, mode, readers, (unsigned long long)span, (unsigned long long)lane, took,
           (unsigned long long)bytes, (unsigned long long)calls,
           bytes / (double)(UINT64_C(1) << 30) / took,
           (unsigned long long)hot, hot / (double)(UINT64_C(1) << 30) / took,
           (bytes - hot) / (double)(UINT64_C(1) << 30) / took);
    return bad;
}
