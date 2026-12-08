/* LD_PRELOAD for efsd: one line per fsync()/fdatasync()/syncfs():
 *   <CLOCK_REALTIME s> <call> <us> <caller offset in the binary> <path of fd>
 * appended to $SYNCSHIM_LOG. Resolve offsets with addr2line -f -e efsd.
 * gcc -O2 -shared -fPIC -o syncshim.so syncshim.c -ldl
 * Not seen: sync_file_range(), O_SYNC writes, direct syscall(). */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <time.h>
#include <unistd.h>

static int out = -1;
__attribute__((constructor)) static void init(void)
{
    const char *p = getenv("SYNCSHIM_LOG");
    if (p)
        out = open(p, O_WRONLY | O_APPEND | O_CREAT | O_CLOEXEC, 0644);
}

static int run(const char *name, int (*fn)(int), int fd, void *ra)
{
    struct timespec w, a, b;
    clock_gettime(CLOCK_REALTIME, &w);
    clock_gettime(CLOCK_MONOTONIC, &a);
    int rc = fn(fd);
    clock_gettime(CLOCK_MONOTONIC, &b);
    if (out >= 0) {
        Dl_info d = {0};
        dladdr(ra, &d);
        char link[64], path[256], line[512];
        snprintf(link, sizeof(link), "/proc/self/fd/%d", fd);
        ssize_t n = readlink(link, path, sizeof(path) - 1);
        path[n > 0 ? n : 0] = 0;
        int len = snprintf(line, sizeof(line), "%lld.%06ld %s %lld %lx %s\n",
                           (long long)w.tv_sec, w.tv_nsec / 1000, name,
                           (long long)(b.tv_sec - a.tv_sec) * 1000000 +
                               (b.tv_nsec - a.tv_nsec) / 1000,
                           (unsigned long)((char *)ra - (char *)d.dli_fbase), path);
        if (write(out, line, (size_t)len) != len) { /* evidence only */ }
    }
    return rc;
}

#define WRAP(name)                                                          \
    int name(int fd)                                                        \
    {                                                                       \
        static int (*real)(int);                                            \
        if (!real) real = (int (*)(int))dlsym(RTLD_NEXT, #name);            \
        return run(#name, real, fd, __builtin_return_address(0));           \
    }
WRAP(fsync)
WRAP(fdatasync)
WRAP(syncfs)
