/* K566: preloaded into efs-fuse by test_k566_exit_log_mounted.py. Every unmount ends libfuse's loop through an
 * aborted read, so its workers call perror() while the loop is cancelling them, and that line takes 30 ms to go out. */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <errno.h>
#include <fcntl.h>
#include <unistd.h>
#include <sys/types.h>
#include <sys/uio.h>
#include <string.h>
#include <time.h>
ssize_t read(int fd, void *b, size_t n)
{
    static ssize_t (*r)(int, void *, size_t);
    if (!r) r = dlsym(RTLD_NEXT, "read");
    ssize_t x = r(fd, b, n);
    if (x < 0 && errno == ENODEV) errno = ECONNABORTED;
    return x;
}
ssize_t splice(int a, off64_t *ao, int b, off64_t *bo, size_t n, unsigned f)
{
    static ssize_t (*r)(int, off64_t *, int, off64_t *, size_t, unsigned);
    if (!r) r = dlsym(RTLD_NEXT, "splice");
    ssize_t x = r(a, ao, b, bo, n, f);
    if (x < 0 && errno == ENODEV) errno = ECONNABORTED;
    return x;
}
/* the worker's "reading device" line takes 30 ms to go out: the cancel falls inside the print */
ssize_t writev(int fd, const struct iovec *v, int n)
{
    static ssize_t (*r)(int, const struct iovec *, int);
    if (!r) r = dlsym(RTLD_NEXT, "writev");
    if (fd == 2 && n > 0 && memmem(v[n - 1].iov_base, v[n - 1].iov_len, "reading device", 14)) {
        struct timespec t = {0, 30000000};
        nanosleep(&t, NULL);
    }
    return r(fd, v, n);
}
