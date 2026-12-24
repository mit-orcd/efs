/* K473 hunt: one writer overwrites the same 128 KiB part in a loop; readers read that part on the
 * mounts named in argv. Prints one JSON line: errno histogram per reader, and the writes done before
 * each reader's first error, and each reader's longest read(). Linux only (pthreads).
 * Usage: k473_load SECS WRITE_PATH READ_PATH...   (K473_BYTES: size of each pwrite/pread, default 128 KiB)
 *        k473_load SECS eof MODE PATH PATH_B   (see eof_main)
 */
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <pthread.h>
#include <signal.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

#define PART (128u * 1024u)
#define MAX_PART (1024u * 1024u)
static unsigned g_bytes = PART;
#define NERR 256

static volatile int g_stop;
/* K473_CHECK (killed_member.py): SIGUSR1 = a member is gone, SIGUSR2 = all serve again; every read is checked. */
static volatile sig_atomic_t g_gone, g_gone_gen;
static void on_gone(int sig) { g_gone = sig == SIGUSR1; if (g_gone) g_gone_gen++; }
static uint64_t g_writes;          /* completed writer overwrites */
static volatile uint64_t g_last;   /* the counter of the last pwrite() that returned in full */
static uint64_t g_writer_err[NERR];
static double g_secs;

struct reader {
    const char *path;
    uint64_t reads, short_reads, errs;
    uint64_t errno_hist[NERR];
    long long first_err_after_writes; /* -1 if none */
    long long first_err_at_ms;
    double first_err_at_s;
    double max_read_s, max_gone_s;
    uint64_t gone_reads, gone_errs, mixed, old, bad;
    struct timespec max_read_end; /* wall clock, to set beside the mount log */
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
    static unsigned char buf[MAX_PART];
    for (uint64_t r = 1; !g_stop; r++) {
        for (unsigned i = 0; i < g_bytes; i += 8) memcpy(buf + i, &r, 8);
        ssize_t n = pwrite(fd, buf, g_bytes, 0);
        if (n == (ssize_t)g_bytes) { __atomic_fetch_add(&g_writes, 1, __ATOMIC_RELAXED); g_last = r; }
        else __atomic_fetch_add(&g_writer_err[n < 0 ? (errno & 255) : 0], 1, __ATOMIC_RELAXED);
        if (getenv("K473_PAUSE_US")) usleep((useconds_t)atoi(getenv("K473_PAUSE_US")));
    }
    if (close(fd)) fprintf(stderr, "writer close errno=%d after counter=%llu\n", errno, (unsigned long long)g_last);
    else fprintf(stderr, "writer close rc=0 after counter=%llu\n", (unsigned long long)g_last);
    return NULL;
}

/* K473_SYNC_S: one thread fsync()s the written file every so many seconds; counter = last pwrite() returned before it. */
static void *sync_main(void *arg) {
    unsigned every = (unsigned)atoi(getenv("K473_SYNC_S"));
    int fd = open(arg, O_WRONLY);
    if (fd < 0) { perror("sync open"); return NULL; }
    unsigned left = getenv("K473_SYNC_MAX") ? (unsigned)atoi(getenv("K473_SYNC_MAX")) : ~0u; /* then no more */
    for (unsigned t = 1; !g_stop && left; t++) {
        struct timespec ts = { 1, 0 };
        nanosleep(&ts, NULL);
        if (g_stop || t % every) continue;
        left--;
        uint64_t c = g_last;
        double began = now_s();
        int rc = fsync(fd), e = rc ? errno : 0;
        fprintf(stderr, "fsync at_s=%.1f counter=%llu rc=%d errno=%d ms=%.0f\n", began - g_t0,
                (unsigned long long)c, rc, e, (now_s() - began) * 1e3);
    }
    close(fd);
    return NULL;
}

static void *reader_main(void *arg) {
    struct reader *rd = arg;
    int fd = open(rd->path, O_RDONLY);
    if (fd < 0) { fprintf(stderr, "reader open %s: %s\n", rd->path, strerror(errno)); return NULL; }
    static __thread unsigned char buf[MAX_PART];
    rd->first_err_after_writes = -1;
    int check = getenv("K473_CHECK") != NULL;
    while (!g_stop) {
        uint64_t done = g_last; /* a read() must not return less than the last pwrite() that had returned */
        int gone = g_gone, gen = g_gone_gen;
        double began = now_s();
        ssize_t n = pread(fd, buf, g_bytes, 0);
        int err = errno;
        double took = now_s() - began;
        gone |= g_gone || gen != g_gone_gen; /* under way or started while the member was gone */
        if (gone) { rd->gone_reads++; if (took > rd->max_gone_s) rd->max_gone_s = took; }
        if (check && n != (ssize_t)g_bytes) {
            if (gone) rd->gone_errs++;
            if (rd->errs + rd->short_reads < 20)
                fprintf(stderr, "failed read at_s=%.1f gone=%d rc=%zd errno=%d len=%u ms=%.0f\n",
                        began - g_t0, gone, n, n < 0 ? err : 0, g_bytes, took * 1e3);
        } else if (check) {
            uint64_t v, w, last = g_last + 1; /* + 1: the pwrite() still under way */
            memcpy(&v, buf, 8);
            /* every word, mixed or not, must be from the last returned pwrite() before the read, or a later one */
            for (unsigned o = 0; o < g_bytes; o += 8) {
                memcpy(&w, buf + o, 8);
                if (w >= done && w <= last) continue;
                if (rd->bad++ < 10) fprintf(stderr, "bad at_s=%.1f gone=%d off=%u got=%llu done=%llu last=%llu\n",
                                            began - g_t0, gone, o, (unsigned long long)w, (unsigned long long)done, (unsigned long long)last);
                break;
            }
            unsigned k = 8;
            for (; k < g_bytes; k += 8) { memcpy(&w, buf + k, 8); if (w != v) break; }
            if (k < g_bytes) {
                if (rd->mixed++ < 10) fprintf(stderr, "mixed at_s=%.1f gone=%d off=%u first=%llu there=%llu\n",
                                              began - g_t0, gone, k, (unsigned long long)v, (unsigned long long)w);
            } else if (v < done) {
                if (rd->old++ < 10) fprintf(stderr, "old at_s=%.1f gone=%d got=%llu done=%llu\n",
                                            began - g_t0, gone, (unsigned long long)v, (unsigned long long)done);
            }
        }
        if (took > rd->max_read_s) { rd->max_read_s = took; clock_gettime(CLOCK_REALTIME, &rd->max_read_end); }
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
        } else if (n != (ssize_t)g_bytes) {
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

/* The end of file: chunk j of pass p holds (p << 32 | j + 1) in every word, and every read is of bytes a returned
 * pwrite() wrote. MODE: trunc0 (ftruncate to 0 between passes), trunchalf (to half), newfile (a new file each pass),
 * lag0 (trunc0, always reading the chunk just written). PATH_B: the same file on a second mount. */
#define CHUNKS 4096u
#define LAGS 16u
enum { OK_, ZEROS, EARLIER, OTHER, MIXED, SHORT_, ERR_, CLASSES };
static const char *const CLASS[CLASSES] = { "ok", "zeros", "earlier_pass", "other_chunk", "mixed", "short", "error" };

static int classify(const unsigned char *b, ssize_t n, uint64_t pass, uint64_t j) {
    if (n < 0) return ERR_;
    if (n != (ssize_t)PART) return SHORT_;
    uint64_t v, w;
    memcpy(&v, b, 8);
    for (unsigned k = 8; k < PART; k += 8) { memcpy(&w, b + k, 8); if (w != v) return MIXED; }
    if (!v) return ZEROS;
    if ((v & 0xffffffffu) != j + 1) return OTHER;
    return v >> 32 == pass ? OK_ : EARLIER;
}

static void sleep_ms(unsigned ms) {
    struct timespec ts = { ms / 1000, (long)(ms % 1000) * 1000000L };
    nanosleep(&ts, NULL);
}

/* The whole file after fsync(): wrong chunks here are lost data, not only a wrong read(). */
static void whole(const char *path, uint64_t pass, uint64_t chunks, uint64_t cls[CLASSES]) {
    static unsigned char r[PART];
    int fd = open(path, O_RDONLY);
    if (fd < 0) { perror(path); cls[ERR_]++; return; }
    for (uint64_t j = 0; j < chunks; j++) {
        int c = classify(r, pread(fd, r, PART, (off_t)(j * PART)), pass, j);
        cls[c]++;
        if (c != OK_ && cls[c] <= 3)
            fprintf(stderr, "whole %s pass=%llu chunk=%llu %s\n", path, (unsigned long long)pass,
                    (unsigned long long)j, CLASS[c]);
    }
    close(fd);
}

static void print_classes(const char *name, const uint64_t cls[CLASSES]) {
    printf("\"%s\":{", name);
    for (int c = 0; c < CLASSES; c++) printf("%s\"%s\":%llu", c ? "," : "", CLASS[c], (unsigned long long)cls[c]);
    printf("}");
}

static int eof_main(double secs, const char *mode, const char *path, const char *path_b) {
    static unsigned char w[PART], r[PART];
    int newfile = !strcmp(mode, "newfile"), half = !strcmp(mode, "trunchalf"), lag0 = !strcmp(mode, "lag0");
    if (!newfile && !half && !lag0 && strcmp(mode, "trunc0")) return 2;
    uint64_t read_cls[CLASSES] = {0}, a_cls[CLASSES] = {0}, b_cls[CLASSES] = {0}, reads = 0, passes = 0, shown = 0;
    double max_s = 0, t0 = now_s(), trunc_at = 0;
    int fd = -1;
    char name[512], name_b[512];
    for (uint64_t pass = 1; pass == 1 || now_s() - t0 < secs; pass++) {
        snprintf(name, sizeof(name), newfile ? "%s.%llu" : "%s", path, (unsigned long long)pass);
        snprintf(name_b, sizeof(name_b), newfile ? "%s.%llu" : "%s", path_b, (unsigned long long)pass);
        if (fd < 0) fd = open(name, O_RDWR | O_CREAT | O_TRUNC, 0644);
        if (fd < 0) { perror(name); return 1; }
        for (uint64_t i = 0; i < CHUNKS; i++) {
            for (unsigned k = 0; k < PART; k += 8) { uint64_t v = pass << 32 | (i + 1); memcpy(w + k, &v, 8); }
            if (pwrite(fd, w, PART, (off_t)(i * PART)) != (ssize_t)PART) { perror("pwrite"); return 1; }
            uint64_t lag = lag0 ? 0 : (i * 7) % LAGS, j = i >= lag ? i - lag : i;
            double began = now_s();
            ssize_t n = pread(fd, r, PART, (off_t)(j * PART));
            double took = now_s() - began;
            if (took > max_s) max_s = took;
            reads++;
            int c = classify(r, n, pass, j);
            read_cls[c]++;
            if (c != OK_ && shown < 20) {
                shown++;
                int now = classify(r, pread(fd, r, PART, (off_t)(j * PART)), pass, j);
                sleep_ms(100);
                int later = classify(r, pread(fd, r, PART, (off_t)(j * PART)), pass, j);
                sleep_ms(900);
                int last = classify(r, pread(fd, r, PART, (off_t)(j * PART)), pass, j);
                fprintf(stderr, "wrong pass=%llu chunk=%llu lag=%llu since_trunc_ms=%.0f %s again=%s 100ms=%s 1s=%s\n",
                        (unsigned long long)pass, (unsigned long long)j, (unsigned long long)(i - j),
                        trunc_at > 0 ? (began - trunc_at) * 1e3 : -1.0, CLASS[c], CLASS[now], CLASS[later], CLASS[last]);
            }
        }
        if (fsync(fd)) perror("fsync");
        whole(name, pass, CHUNKS, a_cls);
        whole(name_b, pass, CHUNKS, b_cls);
        passes++;
        if (newfile) {
            close(fd);
            fd = -1;
            if (unlink(name)) perror("unlink");
        } else if (ftruncate(fd, half ? (off_t)(CHUNKS / 2 * PART) : 0)) {
            perror("ftruncate");
            return 1;
        }
        trunc_at = now_s();
    }
    if (fd >= 0) close(fd);
    printf("{\"passes\":%llu,\"reads\":%llu,", (unsigned long long)passes, (unsigned long long)reads);
    print_classes("read", read_cls); printf(",");
    print_classes("after_fsync_same", a_cls); printf(",");
    print_classes("after_fsync_second", b_cls);
    printf(",\"max_read_ms\":%.1f}\n", max_s * 1e3);
    return 0;
}

int main(int argc, char **argv) {
    if (getenv("K473_BYTES")) g_bytes = (unsigned)atoi(getenv("K473_BYTES"));
    if (!g_bytes || g_bytes > MAX_PART || g_bytes % 8) return 2;
    if (argc == 6 && !strcmp(argv[2], "eof")) return eof_main(atof(argv[1]), argv[3], argv[4], argv[5]);
    if (argc < 4) { fprintf(stderr, "usage: %s SECS WRITE_PATH READ_PATH...\n", argv[0]); return 2; }
    g_secs = atof(argv[1]);
    int nr = argc - 3;
    struct reader *rd = calloc(nr, sizeof *rd);
    pthread_t *th = calloc(nr + 3, sizeof *th);
    for (int i = 0; i < nr; i++) rd[i].path = argv[3 + i];
    struct sigaction sa = { .sa_handler = on_gone, .sa_flags = SA_RESTART };
    sigaction(SIGUSR1, &sa, NULL);
    sigaction(SIGUSR2, &sa, NULL);
    g_t0 = now_s();
    pthread_create(&th[0], NULL, writer_main, argv[2]);
    for (int i = 0; i < nr; i++) pthread_create(&th[1 + i], NULL, reader_main, &rd[i]);
    pthread_create(&th[nr + 1], NULL, timer_main, &g_secs);
    if (getenv("K473_SYNC_S") && atoi(getenv("K473_SYNC_S")) > 0) pthread_create(&th[nr + 2], NULL, sync_main, argv[2]);
    for (int i = 0; i < nr + 3; i++) if (th[i]) pthread_join(th[i], NULL);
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
        printf("},\"gone_reads\":%llu,\"gone_failed\":%llu,\"max_gone_ms\":%.1f,\"mixed\":%llu,\"old\":%llu,\"bad\":%llu",
               (unsigned long long)r->gone_reads, (unsigned long long)r->gone_errs, r->max_gone_s * 1e3,
               (unsigned long long)r->mixed, (unsigned long long)r->old, (unsigned long long)r->bad);
        printf(",\"slowest_ended_utc\":\"%02ld:%02ld:%02ld.%03ld\"", (long)(r->max_read_end.tv_sec / 3600 % 24),
               (long)(r->max_read_end.tv_sec / 60 % 60), (long)(r->max_read_end.tv_sec % 60), r->max_read_end.tv_nsec / 1000000);
        printf(",\"first_error_after_writes\":%lld,\"first_error_at_s\":%.3f,\"max_read_ms\":%.1f}",
               r->first_err_after_writes, r->first_err_at_s, r->max_read_s * 1e3);
    }
    printf("]}\n");
    return 0;
}
