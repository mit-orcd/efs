/* K342: delay a follower's AppendEntries acknowledgement by delaying its Raft log sync. Preloaded into owned test
 * daemons only: sleeps EFS_SHIM_DELAY_MS before fsync()/fdatasync() of a file named raft.log, then runs the real call.
 * Build: cc -shared -fPIC -O2 raft_sync_delay.c -o raft_sync_delay.so -ldl */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

static void delay(int fd)
{
    char link[64], path[4096];
    const char *ms = getenv("EFS_SHIM_DELAY_MS");
    ssize_t n;

    if (!ms)
        return;
    snprintf(link, sizeof(link), "/proc/self/fd/%d", fd);
    n = readlink(link, path, sizeof(path) - 1);
    if (n < 9 || memcmp(path + n - 9, "/raft.log", 9))
        return;
    long v = atol(ms);
    struct timespec t = {v / 1000, v % 1000 * 1000000};
    while (nanosleep(&t, &t))
        ;
}

int fsync(int fd)
{
    delay(fd);
    return ((int (*)(int))dlsym(RTLD_NEXT, "fsync"))(fd);
}

int fdatasync(int fd)
{
    delay(fd);
    return ((int (*)(int))dlsym(RTLD_NEXT, "fdatasync"))(fd);
}
