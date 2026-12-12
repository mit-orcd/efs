/* K341: LD_PRELOAD shim for a slow member disk. Every fdatasync() and fsync() of a process named efsd first
 * sleeps K341_SYNC_MS milliseconds (default 100), then runs the real call. Other programs are untouched.
 * Build: gcc -O2 -shared -fPIC -o syncdelay.so syncdelay.c -ldl */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <errno.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

static void delay(void)
{
    static int ms = -1;
    if (ms < 0) {
        const char *s = getenv("K341_SYNC_MS");
        ms = s ? atoi(s) : 100;
    }
    if (ms > 0 && !strcmp(program_invocation_short_name, "efsd")) {
        struct timespec t = {ms / 1000, (long)(ms % 1000) * 1000000L};
        nanosleep(&t, NULL);
    }
}

int fdatasync(int fd)
{
    int (*real)(int) = (int (*)(int))dlsym(RTLD_NEXT, "fdatasync");
    delay();
    return real(fd);
}

int fsync(int fd)
{
    int (*real)(int) = (int (*)(int))dlsym(RTLD_NEXT, "fsync");
    delay();
    return real(fd);
}
