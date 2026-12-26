/* LD_PRELOAD for one efs-fuse (TCP): appends "ino chunk" to $K401_GETLOG for every fragment GET it sends.
 * tests/test_k401_remote.py counts a mount's read-ahead with it. */
#define _GNU_SOURCE
#include <arpa/inet.h>
#include <dlfcn.h>
#include <fcntl.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/uio.h>
#include <unistd.h>
#include "efs/protocol.h"

/* A frame is [be32 length][type] then the message (src/common/protocol.c efs_send_msg_parts). */
static void note(const struct iovec *iov, size_t n)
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
}

ssize_t writev(int fd, const struct iovec *iov, int n)
{
    static ssize_t (*real)(int, const struct iovec *, int);
    if (!real)
        real = (ssize_t (*)(int, const struct iovec *, int))dlsym(RTLD_NEXT, "writev");
    note(iov, (size_t)n);
    return real(fd, iov, n);
}

ssize_t sendmsg(int fd, const struct msghdr *msg, int flags)
{
    static ssize_t (*real)(int, const struct msghdr *, int);
    if (!real)
        real = (ssize_t (*)(int, const struct msghdr *, int))dlsym(RTLD_NEXT, "sendmsg");
    note(msg->msg_iov, msg->msg_iovlen);
    return real(fd, msg, flags);
}
