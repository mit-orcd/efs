/* K401 gate reader. Every buffer is page aligned unless the cell says malloc. Prints one JSON line.
 * Usage: cells MODE FILE SPAN SECONDS [READERS [BLOCK|K]]
 * seq     READERS threads, each its own descriptor and lane of SPAN/READERS, pread() BLOCK in order, wrapping
 * abandon READERS threads: 8 preads of 128 KiB in order (1 MiB), then the next place 5 MiB on, in its lane
 * shuffle one reader, BLOCK preads in order, each window of 8 of them in a random order (a fixed seed)
 * stride  one reader, 128 KiB every K-th chunk; each pass starts one chunk later than the one before
 * stride2 one thread, one descriptor, two such strided readers in turn, each in its half of SPAN
 * stridekib one reader, 128 KiB every K KiB (a step that is not a whole number of chunks)
 * sparse  one thread, one descriptor: every K-th read continues one stream in order, the others are random
 * rand    READERS threads, 128 KiB at random chunk offsets, seed = reader number
 * rand1m  READERS threads, 1 MiB at random chunk offsets into a malloc() buffer (two READs each)
 * streams one thread, one descriptor, K streams (at most 16) of 128 KiB preads in turn, each in its K-th of SPAN
 * fill    FILE BYTES: `cells fill FILE BYTES` writes each 8-byte word as its own offset, mixed; every mode above
 *         compares every byte it reads with it and fails on the first difference */
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

#define CHUNK ((uint64_t)131072)
static const char *mode, *path;
static uint64_t span, block = CHUNK, stride = 2;
static int readers = 1;
static double deadline;
#define NB 512 /* per-read time, 8 buckets a power of two of microseconds */
struct worker { int n; uint64_t bytes, calls, stream_us, stream_reads, max_us, hist[NB]; int error; };

static unsigned bucket(uint64_t us)
{
    unsigned msb = 63 - __builtin_clzll(us | 8);
    return msb * 8 + ((us | 8) >> (msb - 3) & 7);
}
static double bucket_ms(unsigned b) { return (double)((uint64_t)(8 + b % 8) << (b / 8 - 3)) / 1000; }

static double now(void)
{
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return t.tv_sec + t.tv_nsec / 1e9;
}

#define WORD(off) (((uint64_t)(off) + 1) * UINT64_C(0x9E3779B97F4A7C15))

static int fill(const char *file, uint64_t bytes)
{
    static uint64_t w[(1 << 20) / 8];
    int fd = open(file, O_WRONLY | O_CREAT | O_TRUNC, 0644);
    if (fd < 0)
        return 1;
    for (uint64_t off = 0; off < bytes; off += sizeof w) {
        for (size_t i = 0; i < sizeof w / 8; i++)
            w[i] = WORD(off + 8 * i);
        if (pwrite(fd, w, sizeof w, off) != (ssize_t)sizeof w)
            return 1;
    }
    return fsync(fd) || close(fd);
}

static void *run(void *arg)
{
    struct worker *w = arg;
    uint64_t lane = span / readers, base = lane * w->n, pos = 0, pass = 0, at[17] = {0};
    unsigned seed = 401 + w->n;
    unsigned perm[8] = {0};
    uint64_t shuffled = 0;
    char *buf = NULL;
    int fd = open(path, O_RDONLY);
    if (!strcmp(mode, "rand1m"))
        buf = malloc(8 * CHUNK);
    else if (posix_memalign((void **)&buf, 4096, block > CHUNK ? block : CHUNK))
        buf = NULL;
    if (fd < 0 || !buf) {
        w->error = errno ? errno : ENOMEM;
        return NULL;
    }
    while (now() < deadline) {
        uint64_t off, len = CHUNK;
        if (!strcmp(mode, "seq")) {
            len = block;
            off = base + pos;
            pos = (pos + len) % (lane / len * len);
        } else if (!strcmp(mode, "shuffle")) {
            len = block;
            unsigned k = shuffled++ % 8;
            for (unsigned i = 0; !k && i < 8; i++) { /* inside-out Fisher-Yates */
                unsigned j = (unsigned)rand_r(&seed) % (i + 1);
                perm[i] = perm[j];
                perm[j] = i;
            }
            off = base + pos + perm[k] * len;
            if (k == 7)
                pos = (pos + 8 * len) % (lane / (8 * len) * (8 * len));
        } else if (!strcmp(mode, "abandon")) {
            off = base + pos;
            pos += CHUNK;
            if (pos % (40 * CHUNK) % (8 * CHUNK) == 0 && pos % (40 * CHUNK))
                pos += 32 * CHUNK;
            if (pos + CHUNK > lane)
                pos = 0;
        } else if (!strcmp(mode, "stride")) {
            off = pos;
            pos += stride * CHUNK;
            if (pos + CHUNK > span)
                pos = (++pass % stride) * CHUNK;
        } else if (!strcmp(mode, "stridekib")) {
            off = pos;
            pos += stride * 1024;
            if (pos + CHUNK > span)
                pos = (++pass % 12) * CHUNK;
        } else if (!strcmp(mode, "sparse")) {
            if (w->calls % stride == 0) {
                off = at[0];
                at[0] = (at[0] + CHUNK) % (span / 2);
            } else {
                off = span / 2 + (uint64_t)rand_r(&seed) % (span / 2 / CHUNK - 1) * CHUNK;
            }
        } else if (!strcmp(mode, "stride2")) {
            uint64_t half = span / 2 / CHUNK * CHUNK;
            unsigned s = w->calls % 2;
            off = s * half + at[s];
            at[s] = (at[s] + stride * CHUNK) % (half - CHUNK);
        } else if (!strcmp(mode, "streams")) {
            uint64_t part = span / stride / CHUNK * CHUNK;
            unsigned s = w->calls % stride;
            off = s * part + at[s];
            at[s] = (at[s] + CHUNK) % part;
        } else {
            len = !strcmp(mode, "rand1m") ? 8 * CHUNK : CHUNK;
            off = (uint64_t)rand_r(&seed) % ((span - len) / CHUNK) * CHUNK;
        }
        double t0 = now();
        ssize_t n = pread(fd, buf, len, off);
        uint64_t us = (uint64_t)((now() - t0) * 1e6);
        w->hist[bucket(us)]++;
        if (us > w->max_us)
            w->max_us = us;
        if (!strcmp(mode, "sparse") && w->calls % stride == 0) {
            w->stream_us += us;
            w->stream_reads++;
        }
        if (n != (ssize_t)len) {
            w->error = n < 0 ? errno : EIO;
            break;
        }
        uint64_t diff = 0; /* every mode reads at 8-byte offsets and lengths */
        for (size_t i = 0; i < len / 8; i++)
            diff |= ((const uint64_t *)buf)[i] ^ WORD(off + 8 * i);
        if (diff) {
            fprintf(stderr, "wrong bytes in %llu at %llu\n", (unsigned long long)len, (unsigned long long)off);
            w->error = EILSEQ;
            break;
        }
        w->bytes += n;
        w->calls++;
    }
    close(fd);
    free(buf);
    return NULL;
}

int main(int argc, char **argv)
{
    static struct worker w[64];
    pthread_t t[64];
    uint64_t bytes = 0, calls = 0, stream_us = 0, stream_reads = 0, max_us = 0, hist[NB] = {0};
    if (argc == 4 && !strcmp(argv[1], "fill"))
        return fill(argv[2], strtoull(argv[3], NULL, 0));
    if (argc < 5)
        return 2;
    mode = argv[1];
    path = argv[2];
    span = strtoull(argv[3], NULL, 0);
    if (argc > 5)
        readers = atoi(argv[5]);
    if (argc > 6)
        block = stride = strtoull(argv[6], NULL, 0);
    if (strcmp(mode, "seq") && strcmp(mode, "shuffle"))
        block = CHUNK;
    if (readers < 1 || readers > 64 || (!strcmp(mode, "streams") && (stride < 1 || stride > 17)))
        return 2;
    double start = now();
    deadline = start + atof(argv[4]);
    for (int i = 0; i < readers; i++) {
        w[i].n = i;
        if (pthread_create(&t[i], NULL, run, &w[i]))
            return 1;
    }
    for (int i = 0; i < readers; i++) {
        pthread_join(t[i], NULL);
        if (w[i].error) {
            fprintf(stderr, "reader %d: %s\n", i, strerror(w[i].error));
            return 1;
        }
        bytes += w[i].bytes;
        calls += w[i].calls;
        stream_us += w[i].stream_us;
        stream_reads += w[i].stream_reads;
        if (w[i].max_us > max_us)
            max_us = w[i].max_us;
        for (int b = 0; b < NB; b++)
            hist[b] += w[i].hist[b];
    }
    double s = now() - start;
    double p50 = 0, p99 = 0;
    for (uint64_t b = 0, seen = 0; b < NB; b++) {
        seen += hist[b];
        if (!p50 && seen * 2 >= calls)
            p50 = bucket_ms(b);
        if (!p99 && seen * 100 >= calls * 99)
            p99 = bucket_ms(b);
    }
    printf("{\"bytes\": %llu, \"reads\": %llu, \"seconds\": %.3f, \"gib_s\": %.4f, \"p50_ms\": %.3f, \"p99_ms\": %.3f, "
           "\"max_ms\": %.3f, \"stream_ms\": %.3f, \"stream_reads\": %llu}\n", (unsigned long long)bytes,
           (unsigned long long)calls, s, bytes / s / (1 << 30), p50, p99, max_us / 1e3,
           stream_reads ? stream_us / 1e3 / stream_reads : 0.0, (unsigned long long)stream_reads);
    return 0;
}
