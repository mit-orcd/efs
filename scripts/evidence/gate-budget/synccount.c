/* Measurement only: LD_PRELOAD counts and times a process's durability calls, by
 * the file synced. The counters live in a shared mapping of $SYNCCOUNT_DIR/<pid>,
 * so a killed process keeps them: five {calls, nanoseconds} pairs of uint64 in
 * the order fdatasync raft.log, fdatasync kv/wal, other fdatasync, fsync, syncfs.
 * gcc -O2 -shared -fPIC synccount.c -o synccount.so -ldl */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <fcntl.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <time.h>
#include <unistd.h>

static uint64_t *c;

__attribute__((constructor)) static void init(void)
{
    const char *d = getenv("SYNCCOUNT_DIR");
    char p[512];
    if (!d) return;
    snprintf(p, sizeof p, "%s/%d", d, (int)getpid());
    int fd = open(p, O_RDWR | O_CREAT | O_CLOEXEC, 0600);
    if (fd < 0 || ftruncate(fd, 80)) abort();
    void *m = mmap(NULL, 80, PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
    if (m == MAP_FAILED) abort();
    close(fd);
    c = m;
}

static int ends(const char *s, size_t n, const char *e)
{
    size_t m = strlen(e);
    return n >= m && !memcmp(s + n - m, e, m);
}

static int timed(const char *name, int fd, int kind)
{
    int (*f)(int) = (int (*)(int))dlsym(RTLD_NEXT, name);
    struct timespec a, b;
    if (kind == 2) {
        char l[64], p[512];
        snprintf(l, sizeof l, "/proc/self/fd/%d", fd);
        ssize_t n = readlink(l, p, sizeof p);
        if (n > 0 && ends(p, (size_t)n, "/log/raft.log")) kind = 0;
        else if (n > 0 && ends(p, (size_t)n, "/kv/wal")) kind = 1;
    }
    clock_gettime(CLOCK_MONOTONIC, &a);
    int r = f(fd);
    clock_gettime(CLOCK_MONOTONIC, &b);
    if (c) {
        __atomic_add_fetch(&c[2 * kind], 1, __ATOMIC_RELAXED);
        __atomic_add_fetch(&c[2 * kind + 1], (uint64_t)((b.tv_sec - a.tv_sec) * 1000000000LL + b.tv_nsec - a.tv_nsec),
                           __ATOMIC_RELAXED);
    }
    return r;
}

int fdatasync(int fd) { return timed("fdatasync", fd, 2); }
int fsync(int fd) { return timed("fsync", fd, 3); }
int syncfs(int fd) { return timed("syncfs", fd, 4); }
