/* LD_PRELOAD for tests/test_k102_join_bad_block.py full: no new bytes can be written to a file under $K548_NOROOM
 * (ENOSPC), everything else works. */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <errno.h>
#include <fcntl.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/uio.h>
#include <unistd.h>

static int under(const char *p)
{
    const char *d = getenv("K548_NOROOM");
    return d && p && !strncmp(p, d, strlen(d));
}

static int full(int fd)
{
    char link[64], p[4096];
    snprintf(link, sizeof(link), "/proc/self/fd/%d", fd);
    ssize_t n = readlink(link, p, sizeof(p) - 1);
    if (n < 0)
        return 0;
    p[n] = 0;
    if (!under(p))
        return 0;
    fprintf(stderr, "noroom: refused on %s\n", p);
    errno = ENOSPC;
    return 1;
}

#define REAL(ret, name, ...) static ret (*real)(__VA_ARGS__); if (!real) real = dlsym(RTLD_NEXT, #name)

ssize_t write(int fd, const void *b, size_t n) { REAL(ssize_t, write, int, const void *, size_t); return full(fd) ? -1 : real(fd, b, n); }
ssize_t pwrite(int fd, const void *b, size_t n, off_t o) { REAL(ssize_t, pwrite, int, const void *, size_t, off_t); return full(fd) ? -1 : real(fd, b, n, o); }
ssize_t writev(int fd, const struct iovec *v, int c) { REAL(ssize_t, writev, int, const struct iovec *, int); return full(fd) ? -1 : real(fd, v, c); }
ssize_t pwritev(int fd, const struct iovec *v, int c, off_t o) { REAL(ssize_t, pwritev, int, const struct iovec *, int, off_t); return full(fd) ? -1 : real(fd, v, c, o); }
int fallocate(int fd, int m, off_t o, off_t l) { REAL(int, fallocate, int, int, off_t, off_t); return full(fd) ? -1 : real(fd, m, o, l); }
int posix_fallocate(int fd, off_t o, off_t l) { REAL(int, posix_fallocate, int, off_t, off_t); return full(fd) ? ENOSPC : real(fd, o, l); }

int open(const char *p, int flags, ...)
{
    mode_t mode = 0;
    struct stat st;
    REAL(int, open, const char *, int, ...);
    if (flags & O_CREAT) {
        va_list ap;
        va_start(ap, flags);
        mode = va_arg(ap, mode_t);
        va_end(ap);
    }
    if ((flags & O_CREAT) && under(p) && stat(p, &st) != 0) {
        fprintf(stderr, "noroom: create refused %s\n", p);
        errno = ENOSPC;
        return -1;
    }
    return real(p, flags, mode);
}

FILE *fopen(const char *p, const char *mode)
{
    REAL(FILE *, fopen, const char *, const char *);
    if (under(p) && mode[0] != 'r') {      /* stdio writes go past write() above */
        fprintf(stderr, "noroom: fopen refused %s\n", p);
        errno = ENOSPC;
        return NULL;
    }
    return real(p, mode);
}
