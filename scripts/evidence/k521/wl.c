/* K521 load: one process, 4 KiB O_DIRECT pwrite() of every block of BYTES, in order or in a random order, then
 * fsync(). Wall time and the mount's utime+stime for the two apart. usage: wl FILE BYTES seq|rand MOUNTPID */
#define _GNU_SOURCE
#include <fcntl.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

static double now(void) { struct timespec t; clock_gettime(CLOCK_MONOTONIC, &t); return t.tv_sec + t.tv_nsec / 1e9; }

static double cpu(const char *pid)
{
    char path[64], buf[1024];
    snprintf(path, sizeof(path), "/proc/%s/stat", pid);
    FILE *f = fopen(path, "r");
    if (!f || !fgets(buf, sizeof(buf), f)) { perror(path); exit(1); }
    fclose(f);
    unsigned long u, s;
    if (sscanf(strrchr(buf, ')') + 2, "%*c %*d %*d %*d %*d %*d %*u %*u %*u %*u %*u %lu %lu", &u, &s) != 2) exit(1);
    return (double)(u + s) / sysconf(_SC_CLK_TCK);
}

static uint64_t rnd(uint64_t *x) { *x ^= *x << 13; *x ^= *x >> 7; *x ^= *x << 17; return *x; }

int main(int argc, char **argv)
{
    if (argc != 5) return 2;
    uint64_t n = strtoull(argv[2], NULL, 0) / 4096, x = 521, i;
    uint64_t *order = malloc(n * sizeof(*order));
    char *buf;
    if (!order || posix_memalign((void **)&buf, 4096, 4096)) return 1;
    for (i = 0; i < n; i++) order[i] = i;
    if (!strcmp(argv[3], "rand"))
        for (i = n - 1; i > 0; i--) {
            uint64_t j = rnd(&x) % (i + 1), t = order[i];
            order[i] = order[j];
            order[j] = t;
        }
    for (i = 0; i < 512; i++) ((uint64_t *)buf)[i] = rnd(&x);
    int fd = open(argv[1], O_WRONLY | O_CREAT | O_DIRECT, 0644);
    if (fd < 0) { perror("open"); return 1; }
    double c0 = cpu(argv[4]), t0 = now();
    for (i = 0; i < n; i++) {
        ((uint64_t *)buf)[0] = rnd(&x); /* no two writes carry the same bytes */
        if (pwrite(fd, buf, 4096, order[i] * 4096) != 4096) { perror("pwrite"); return 1; }
    }
    double t1 = now(), c1 = cpu(argv[4]);
    if (fsync(fd)) { perror("fsync"); return 1; }
    double t2 = now(), c2 = cpu(argv[4]);
    if (close(fd)) { perror("close"); return 1; }
    printf("{\"writes\":%llu,\"write_s\":%.3f,\"write_cpu_s\":%.2f,\"fsync_s\":%.3f,\"fsync_cpu_s\":%.2f}\n",
           (unsigned long long)n, t1 - t0, c1 - c0, t2 - t1, c2 - c1);
    return 0;
}
