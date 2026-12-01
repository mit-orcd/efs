/* K171 step 2: counts and times the mount's reads of a caller's pending signals
 * (efs_fuse/write.c, sigkill_pending: the mount's only fopen of /proc/<tid>/status).
 *   cc -O2 -Wall -shared -fPIC sigpnd_reads_shim.c -o sigpnd_reads_shim.so -ldl
 *   EFS_MOUNT_PRELOAD=<that .so> EFS_READS_LOG=<file> python3 interrupt_mounted.py ...
 * One line per read: the thread read, the monotonic time in s, fopen to fclose in us. */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <time.h>
#include <unistd.h>

static __thread FILE *open_read;
static __thread int open_tid;
static __thread double open_at;

static double now(void)
{
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return t.tv_sec + t.tv_nsec / 1e9;
}

static FILE *seen(const char *name, const char *path, const char *mode)
{
    FILE *(*real)(const char *, const char *) = (FILE * (*)(const char *, const char *))dlsym(RTLD_NEXT, name);
    int tid = 0, end = 0;
    double at = now();
    FILE *f = real(path, mode);
    if (f && sscanf(path, "/proc/%d/status%n", &tid, &end) == 1 && end && !path[end]) {
        open_read = f;
        open_tid = tid;
        open_at = at;
    }
    return f;
}

FILE *fopen(const char *path, const char *mode) { return seen("fopen", path, mode); }
FILE *fopen64(const char *path, const char *mode) { return seen("fopen64", path, mode); }

int fclose(FILE *f)
{
    static int (*real)(FILE *);
    if (!real)
        real = (int (*)(FILE *))dlsym(RTLD_NEXT, "fclose");
    int mine = open_read && f == open_read;
    int rc = real(f);
    if (mine) {
        double done = now();
        const char *log = getenv("EFS_READS_LOG");
        int out = log ? open(log, O_WRONLY | O_CREAT | O_APPEND, 0600) : -1;
        open_read = NULL;
        if (out >= 0) {
            dprintf(out, "read tid=%d at=%.6f us=%.1f\n", open_tid, open_at, (done - open_at) * 1e6);
            close(out);
        }
    }
    return rc;
}
