/* probe threads            : cost of one fan-out of 3 pthread_create + 3 join, microseconds
 * probe read DIR N SECONDS : N threads, each preads 4 KiB of its own cached file DIR/k310-<i>; calls/s and median us */
#define _GNU_SOURCE
#include <fcntl.h>
#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

static double now(void) { struct timespec t; clock_gettime(CLOCK_MONOTONIC, &t); return t.tv_sec * 1e6 + t.tv_nsec / 1e3; }
static void *nop(void *a) { return a; }
static int cmp(const void *a, const void *b) { double d = *(const double *)a - *(const double *)b; return (d > 0) - (d < 0); }

#define SAMPLES 200000
struct r { char path[4096]; double until, *us; long calls, n; };

static void *reader(void *arg)
{
    struct r *r = arg;
    char buf[4096];
    int fd = open(r->path, O_RDONLY);
    if (fd < 0 || pread(fd, buf, sizeof(buf), 0) != sizeof(buf)) { perror(r->path); exit(1); }
    for (double t = now(); t < r->until; r->calls++) {
        if (pread(fd, buf, sizeof(buf), 0) != sizeof(buf)) { perror("pread"); exit(1); }
        double e = now();
        if (r->n < SAMPLES) r->us[r->n++] = e - t;
        t = e;
    }
    close(fd);
    return NULL;
}

int main(int argc, char **argv)
{
    if (argc > 1 && !strcmp(argv[1], "threads")) {
        /* a resident heap like a client's buffers, so clone() copies a real map */
        char *heap = malloc(512u << 20); memset(heap, 1, 512u << 20);
        static double us[20000];
        for (int i = 0; i < 20000; i++) {
            pthread_t th[3]; double t = now();
            for (int k = 0; k < 3; k++) if (pthread_create(&th[k], NULL, nop, NULL)) return 1;
            for (int k = 0; k < 3; k++) pthread_join(th[k], NULL);
            us[i] = now() - t;
        }
        qsort(us, 20000, sizeof(double), cmp);
        printf("fanout3 median_us=%.1f heap=%d\n", us[10000], heap[1]);
        return 0;
    }
    if (argc != 5) return 2;
    int n = atoi(argv[3]); double secs = atof(argv[4]), until = now() + secs * 1e6;
    struct r *r = calloc(n, sizeof(*r)); pthread_t *th = calloc(n, sizeof(*th));
    for (int i = 0; i < n; i++) {
        snprintf(r[i].path, sizeof(r[i].path), "%s/k310-%d", argv[2], i);
        r[i].until = until; r[i].us = malloc(SAMPLES * sizeof(double));
        pthread_create(&th[i], NULL, reader, &r[i]);
    }
    long calls = 0, m = 0;
    double *all = malloc((size_t)n * SAMPLES * sizeof(double));
    for (int i = 0; i < n; i++) {
        pthread_join(th[i], NULL); calls += r[i].calls;
        memcpy(all + m, r[i].us, r[i].n * sizeof(double)); m += r[i].n;
    }
    qsort(all, m, sizeof(double), cmp);
    printf("threads=%d calls_per_s=%.0f median_us=%.2f\n", n, calls / secs, all[m / 2]);
    return 0;
}
