/* LD_PRELOAD for one efs-fuse (TCP): appends "ino chunk" to $K401_GETLOG for every fragment GET it sends.
 * tests/test_k401_remote.py counts a mount's read-ahead with it.
 * While the file $K401_HOLD exists and names a chunk, the reply to a GET for it that is sent then is not read
 * until the file is gone: the fetch stays in flight. $K401_GETLOG.hold gets "held CHUNK SECONDS" at the send and
 * "back CHUNK SECONDS BYTES" at the first receive. */
#define _GNU_SOURCE
#include <arpa/inet.h>
#include <dlfcn.h>
#include <errno.h>
#include <fcntl.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <sys/socket.h>
#include <sys/uio.h>
#include <unistd.h>
#include "efs/protocol.h"

static int held_chunk[65536]; /* by fd: chunk + 1 */

static void hold_log(const char *what, int chunk, long bytes)
{
    char path[4096], line[96];
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    snprintf(path, sizeof(path), "%s.hold", getenv("K401_GETLOG"));
    int len = snprintf(line, sizeof(line), "%s %d %lld.%09ld %ld\n", what, chunk, (long long)ts.tv_sec, ts.tv_nsec,
                       bytes);
    int fd = open(path, O_WRONLY | O_CREAT | O_APPEND | O_CLOEXEC, 0600);
    if (fd < 0 || write(fd, line, (size_t)len) != len)
        abort();
    close(fd);
}

static void maybe_hold(int sock, uint32_t chunk)
{
    const char *path = getenv("K401_HOLD");
    char list[4096] = " ", want[16];
    int fd = path ? open(path, O_RDONLY | O_CLOEXEC) : -1;
    if (fd < 0)
        return;
    ssize_t n = read(fd, list + 1, sizeof(list) - 2);
    close(fd);
    snprintf(want, sizeof(want), " %u ", chunk);
    if (n > 0 && strstr(list, want) && sock < 65536) {
        held_chunk[sock] = (int)chunk + 1;
        hold_log("held", (int)chunk, 0);
    }
}

/* A frame is [be32 length][type] then the message (src/common/protocol.c efs_send_msg_parts). */
static void note(int sock, const struct iovec *iov, size_t n)
{
    static int fd = -1;
    struct efs_msg_get_chunk m;
    const char *path = getenv("K401_GETLOG");
    if (!path || n < 2 || iov[0].iov_len != 5 || ((const uint8_t *)iov[0].iov_base)[4] != EFS_MSG_GET_CHUNK ||
        iov[1].iov_len != sizeof(m))
        return;
    memcpy(&m, iov[1].iov_base, sizeof(m));
    if (fd < 0)
        fd = open(path, O_WRONLY | O_CREAT | O_APPEND | O_CLOEXEC, 0600);
    char line[64];
    int len = snprintf(line, sizeof(line), "%llu %u\n", (unsigned long long)m.ino, m.chunk_index);
    if (write(fd, line, (size_t)len) != len)
        abort();
    maybe_hold(sock, m.chunk_index);
}

ssize_t recv(int sock, void *buf, size_t len, int flags)
{
    static ssize_t (*real)(int, void *, size_t, int);
    if (!real)
        real = (ssize_t (*)(int, void *, size_t, int))dlsym(RTLD_NEXT, "recv");
    int chunk = sock >= 0 && sock < 65536 ? held_chunk[sock] - 1 : -1;
    if (chunk < 0)
        return real(sock, buf, len, flags);
    while (access(getenv("K401_HOLD"), F_OK) == 0)
        usleep(2000);
    ssize_t got = real(sock, buf, len, flags);
    if (got > 0 || (got < 0 && errno != EAGAIN && errno != EINTR)) {
        held_chunk[sock] = 0;
        hold_log("back", chunk, (long)got);
    }
    return got;
}

ssize_t writev(int fd, const struct iovec *iov, int n)
{
    static ssize_t (*real)(int, const struct iovec *, int);
    if (!real)
        real = (ssize_t (*)(int, const struct iovec *, int))dlsym(RTLD_NEXT, "writev");
    note(fd, iov, (size_t)n);
    return real(fd, iov, n);
}

ssize_t sendmsg(int fd, const struct msghdr *msg, int flags)
{
    static ssize_t (*real)(int, const struct msghdr *, int);
    if (!real)
        real = (ssize_t (*)(int, const struct msghdr *, int))dlsym(RTLD_NEXT, "sendmsg");
    note(fd, msg->msg_iov, msg->msg_iovlen);
    return real(fd, msg, flags);
}
