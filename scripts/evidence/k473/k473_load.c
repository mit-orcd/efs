/* K473 hunt: one writer overwrites the same 128 KiB part in a loop; readers read that part on the
 * mounts named in argv. Prints one JSON line: errno histogram per reader, and the writes done before
 * each reader's first error, and each reader's longest read(). Linux only (pthreads). Usage: k473_load SECS WRITE_PATH READ_PATH...
 */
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

#define PART (128u * 1024u)
#define NERR 256

static volatile int g_stop;
static uint64_t g_writes;          /* completed writer overwrites */
static uint64_t g_writer_err[NERR];
static double g_secs;

struct reader {
    const char *path;
    uint64_t reads, short_reads, errs;
    uint64_t errno_hist[NERR];
    long long first_err_after_writes; /* -1 if none */
    long long first_err_at_ms;
    double first_err_at_s;
    double max_read_s;
};

static double now_s(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return ts.tv_sec + ts.tv_nsec / 1e9;
}

static double g_t0;

static void *writer_main(void *arg) {
    const char *path = arg;
    int fd = open(path, O_WRONLY);
    if (fd < 0) { fprintf(stderr, "writer open %s: %s\n", path, strerror(errno)); return NULL; }
    static unsigned char buf[PART];
    for (uint64_t r = 1; !g_stop; r++) {
        for (unsigned i = 0; i < PART; i += 8) memcpy(buf + i, &r, 8);
        ssize_t n = pwrite(fd, buf, PART, 0);
        if (n == (ssize_t)PART) __atomic_fetch_add(&g_writes, 1, __ATOMIC_RELAXED);
        else __atomic_fetch_add(&g_writer_err[n < 0 ? (errno & 255) : 0], 1, __ATOMIC_RELAXED);
    }
    close(fd);
    return NULL;
}

static void *reader_main(void *arg) {
    struct reader *rd = arg;
    int fd = open(rd->path, O_RDONLY);
    if (fd < 0) { fprintf(stderr, "reader open %s: %s\n", rd->path, strerror(errno)); return NULL; }
    static __thread unsigned char buf[PART];
    rd->first_err_after_writes = -1;
    while (!g_stop) {
        double began = now_s();
        ssize_t n = pread(fd, buf, PART, 0);
        int err = errno;
        double took = now_s() - began;
        if (took > rd->max_read_s) rd->max_read_s = took;
        errno = err;
        rd->reads++;
        if (n < 0) {
            int e = errno & 255;
            rd->errs++;
            rd->errno_hist[e]++;
            if (rd->first_err_after_writes < 0) {
                rd->first_err_after_writes = (long long)__atomic_load_n(&g_writes, __ATOMIC_RELAXED);
                rd->first_err_at_s = now_s() - g_t0;
            }
        } else if (n != (ssize_t)PART) {
            rd->short_reads++;
        }
    }
    close(fd);
    return NULL;
}

static void *timer_main(void *arg) {
    double secs = *(double *)arg;
    struct timespec ts = { (time_t)secs, (long)((secs - (time_t)secs) * 1e9) };
    nanosleep(&ts, NULL);
    g_stop = 1;
    return NULL;
}

int main(int argc, char **argv) {
    if (argc < 4) { fprintf(stderr, "usage: %s SECS WRITE_PATH READ_PATH...\n", argv[0]); return 2; }
    g_secs = atof(argv[1]);
    int nr = argc - 3;
    struct reader *rd = calloc(nr, sizeof *rd);
    pthread_t *th = calloc(nr + 2, sizeof *th);
    for (int i = 0; i < nr; i++) rd[i].path = argv[3 + i];
    g_t0 = now_s();
    pthread_create(&th[0], NULL, writer_main, argv[2]);
    for (int i = 0; i < nr; i++) pthread_create(&th[1 + i], NULL, reader_main, &rd[i]);
    pthread_create(&th[nr + 1], NULL, timer_main, &g_secs);
    for (int i = 0; i < nr + 2; i++) pthread_join(th[i], NULL);
    double el = now_s() - g_t0;
    printf("{\"seconds\":%.2f,\"writes\":%llu,\"writer_errno\":{", el, (unsigned long long)g_writes);
    int first = 1;
    for (int e = 0; e < NERR; e++) if (g_writer_err[e]) {
        printf("%s\"%d\":%llu", first ? "" : ",", e, (unsigned long long)g_writer_err[e]);
        first = 0;
    }
    printf("},\"readers\":[");
    for (int i = 0; i < nr; i++) {
        struct reader *r = &rd[i];
        printf("%s{\"path\":\"%s\",\"reads\":%llu,\"short\":%llu,\"errors\":%llu,\"errno\":{",
               i ? "," : "", r->path, (unsigned long long)r->reads,
               (unsigned long long)r->short_reads, (unsigned long long)r->errs);
        int f = 1;
        for (int e = 0; e < NERR; e++) if (r->errno_hist[e]) {
            printf("%s\"%d\":%llu", f ? "" : ",", e, (unsigned long long)r->errno_hist[e]);
            f = 0;
        }
        printf("},\"first_error_after_writes\":%lld,\"first_error_at_s\":%.3f,\"max_read_ms\":%.1f}",
               r->first_err_after_writes, r->first_err_at_s, r->max_read_s * 1e3);
    }
    printf("]}\n");
    return 0;
}
