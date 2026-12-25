/* Preload for load.py: each fdatasync of raft.log waits a random 0..$K567_JITTER_US first. An artificial slow and
 * uneven log drive, so that a leader is sometimes behind its followers. */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

int fdatasync(int fd)
{
    static int (*real)(int);
    static __thread unsigned seed;
    char link[64], path[512];
    if (!real) real = (int (*)(int))dlsym(RTLD_NEXT, "fdatasync");
    const char *max = getenv("K567_JITTER_US");
    snprintf(link, sizeof(link), "/proc/self/fd/%d", fd);
    ssize_t n = max ? readlink(link, path, sizeof(path) - 1) : -1;
    if (n > 8 && !memcmp(path + n - 8, "raft.log", 8)) {
        if (!seed) seed = (unsigned)getpid() ^ (unsigned)(size_t)&seed;
        usleep(rand_r(&seed) % (unsigned)atoi(max));
    }
    return real(fd);
}
