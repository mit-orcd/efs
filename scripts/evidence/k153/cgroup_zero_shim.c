/* LD_PRELOAD shim for the K153 zero-budget run. efs-fuse reads its memory bound from /proc/self/cgroup
 * and /proc/self/mountinfo at startup (buf_memory_limit.h). A kernel limit small enough to fit the
 * budget to 0 (< 768 KiB at 128 KiB chunks) would OOM-kill the process, so this shim answers those two
 * opens with ordinary files that describe a cgroup-v2 tree whose memory.max is $EFS_Z5_MEMORY_MAX.
 * The real fit code runs unchanged; only its input is simulated.
 * usage: EFS_Z5_FAKE=DIR EFS_Z5_MEMORY_MAX=500000 LD_PRELOAD=./cgroup_zero_shim.so efs-fuse ... */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
FILE *fopen(const char *path, const char *mode)
{
    static FILE *(*real)(const char *, const char *);
    if (!real) real = dlsym(RTLD_NEXT, "fopen");
    const char *d = getenv("EFS_Z5_FAKE");
    if (d && !strcmp(path, "/proc/self/cgroup")) {
        char p[4096]; snprintf(p, sizeof p, "%s/membership", d); return real(p, mode);
    }
    if (d && !strcmp(path, "/proc/self/mountinfo")) {
        char p[4096]; snprintf(p, sizeof p, "%s/mountinfo", d); return real(p, mode);
    }
    return real(path, mode);
}
