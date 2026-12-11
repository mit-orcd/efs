/* K329: LD_PRELOAD shim. Appends one line per fdatasync() of a process named efsd, its duration in ms, to
 * $K329_SYNC_LOG. Build: gcc -O2 -shared -fPIC -o syncms.so syncms.c -ldl */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

int fdatasync(int fd)
{
    int (*real)(int) = (int (*)(int))dlsym(RTLD_NEXT, "fdatasync");
    const char *path = getenv("K329_SYNC_LOG");
    if (!path || strcmp(program_invocation_short_name, "efsd"))
        return real(fd);
    struct timespec a, b;
    clock_gettime(CLOCK_MONOTONIC, &a);
    int rc = real(fd), err = errno;
    clock_gettime(CLOCK_MONOTONIC, &b);
    int out = open(path, O_WRONLY | O_APPEND | O_CREAT | O_CLOEXEC, 0600);
    if (out >= 0) {
        dprintf(out, "%.1f\n", (b.tv_sec - a.tv_sec) * 1e3 + (b.tv_nsec - a.tv_nsec) / 1e6);
        close(out);
    }
    errno = err;
    return rc;
}
