/* LD_PRELOAD: one line per fsync/fdatasync, "CLOCK_MONOTONIC_s duration_ms program call".
 * Build: cc -O2 -shared -fPIC -o fsynclog.so scripts/evidence/t8/fsynclog.c -ldl
 * FSYNC_LOG=FILE appends the lines (O_APPEND, one write each). FSYNC_SKIP=1 returns 0
 * without syncing: only to measure what a fixture would cost without its syncs. */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <errno.h>
#include <fcntl.h>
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

static int logged(const char *call, int fd)
{
    int (*real)(int) = (int (*)(int))dlsym(RTLD_NEXT, call);
    double a = now();
    int rc = getenv("FSYNC_SKIP") ? 0 : real(fd), saved = errno;
    double b = now();
    const char *path = getenv("FSYNC_LOG");
    int out = path ? open(path, O_WRONLY | O_APPEND | O_CREAT | O_CLOEXEC, 0644) : -1;
    if (out >= 0) {
        char line[160];
        int n = snprintf(line, sizeof(line), "%.6f %.3f %s %s\n", a, (b - a) * 1e3,
                         program_invocation_short_name, call);
        if (write(out, line, (size_t)n) != n) { /* measurement only */ }
        close(out);
    }
    errno = saved;
    return rc;
}

int fsync(int fd) { return logged("fsync", fd); }
int fdatasync(int fd) { return logged("fdatasync", fd); }
