#!/usr/bin/env python3
"""Handler dispatch aligns TCP and RDMA requests and preserves buffer ownership."""
import os
from pathlib import Path
import shlex
import subprocess
import tempfile

root = Path(__file__).resolve().parents[1]
handler = (root / 'src/server/handler.c').read_text()
start = handler.index('            type = frame[4];')
block = handler[start:handler.index('        } else {', start)]
# Run the TCP branch in the same socket and TLS arena across requests.
tcp = handler.index('            uint32_t len = 0;', start)
tcp_block = handler[tcp:handler.index('\n        }\n\n        /* W133:', tcp)]
arena = handler[handler.index('#define EFS_HANDLER_TLS_MAX'):handler.index('__thread const struct efs_conn')]
cleanup = handler.index('void server_handler_tls_cleanup(')
arena += handler[cleanup:handler.index('\n}', cleanup)+2]
code = r'''
#include <assert.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include "efs/protocol.h"
struct request { uint64_t export_id, ino, flags; };
static void check(unsigned length) {
    unsigned char *frame = malloc(length+5); assert(frame);
    struct request expected = {1, 0x123456789abcULL, 7};
    void *base=malloc(length); assert(base);
    memcpy(base, &expected, sizeof(expected)); frame[4]=47;
    void *payload=base; uint32_t payload_len=0,nlen=length+1;
    uint8_t type=0;int rdma_frame=0;
''' + block + r'''
    assert(type==47 && rdma_frame && payload_len==length);
    struct request *request=payload;
    assert(request->export_id==1 && request->ino==expected.ino && request->flags==7);
    assert(payload==base); free(base);
    free(frame);
}
static void put(void) { /* K598: a PUT is not moved */
    unsigned char *frame = malloc(5+65536); assert(frame); frame[4]=EFS_MSG_PUT_CHUNK; frame[5]=91;
    void *payload=frame+5; uint32_t payload_len=0,nlen=65536+1; uint8_t type=0; int rdma_frame=0;
''' + block + r'''
    assert(type==EFS_MSG_PUT_CHUNK && rdma_frame && payload_len==65536);
    assert(payload==frame+5 && frame[5]==91);
    free(frame);
}

#include <arpa/inet.h>
#include <errno.h>
#include <pthread.h>
#include <sys/socket.h>
#include <sys/time.h>
#include <unistd.h>
''' + arena + r'''
static unsigned calls, fragment, wake;
static int efs_recv_all(int fd, void *p, size_t size)
{
    calls++;
    if (wake && calls == 2) assert(!shutdown(fd, SHUT_RD));
    while (size) {
        ssize_t n = recv(fd, p, fragment ? 1 : size, 0);
        if (n <= 0) return -1;
        p = (uint8_t *)p + n;
        size -= (size_t)n;
    }
    return 0;
}
static int receive(int fd, uint8_t want, uint32_t bytes)
{
    int efs_tls_conn_member = 1, member_first = 0;
    calls = 0;
    for (;;) {
        uint8_t type = 0;
        uint32_t payload_len = 0;
        void *payload = NULL, *to_free = NULL;
''' + tcp_block + r'''
        assert(type == want && payload_len == bytes);
        assert((payload != NULL) == !!bytes);
        if (bytes) {
            assert((uintptr_t)payload % _Alignof(max_align_t) == 0);
            assert((bytes > EFS_HANDLER_TLS_MAX) == (to_free != NULL));
            for (size_t i = 0; i < bytes; i++)
                assert(((uint8_t *)payload)[i] == (uint8_t)(i + want));
        }
        free(to_free);
        return 0;
    }
    return -1;
}
struct sender { int fd; uint8_t type; uint32_t bytes; };
static void *send_frame(void *arg)
{
    struct sender *s = arg;
    uint32_t len = htonl(s->bytes + 1);
    uint8_t *buf = malloc(5 + s->bytes);
    assert(buf);
    memcpy(buf, &len, 4);
    buf[4] = s->type;
    for (size_t i = 0; i < s->bytes; i++) buf[i+5] = (uint8_t)(i + s->type);
    for (size_t i = 0; i < 5 + s->bytes;) {
        ssize_t n = write(s->fd, buf + i, 5 + s->bytes - i);
        assert(n > 0);
        i += (size_t)n;
    }
    free(buf);
    return NULL;
}
static void tcp(void)
{
    int sv[2];
    assert(!socketpair(AF_UNIX, SOCK_STREAM, 0, sv));
    struct sender cold = {sv[1], EFS_MSG_RAFT, 80};
    struct sender hot = {sv[1], EFS_MSG_CLIENT_HELLO, 32};
    struct sender empty = {sv[1], EFS_MSG_HEARTBEAT, 0};
    send_frame(&cold); send_frame(&hot); send_frame(&empty);
    assert(!receive(sv[0], cold.type, cold.bytes) && calls == 3);
    uint8_t *base = tls_payload;
    fragment = 1;
    assert(!receive(sv[0], hot.type, hot.bytes) && calls == 2 && tls_payload == base);
    assert(!receive(sv[0], empty.type, 0) && calls == 2);
    fragment = 0;
    for (unsigned i = 0; i < 3; i++) {
        struct sender large = {sv[1], EFS_MSG_PUT_CHUNK, EFS_HANDLER_TLS_MAX + (i == 2)};
        pthread_t thread;
        assert(!pthread_create(&thread, NULL, send_frame, &large));
        assert(!receive(sv[0], large.type, large.bytes) && calls == (i == 1 ? 2u : 3u));
        assert(!pthread_join(thread, NULL));
        assert(tls_payload_cap == EFS_HANDLER_TLS_MAX);
    }
    send_frame(&hot);
    assert(!receive(sv[0], hot.type, hot.bytes) && calls == 2);
    struct timeval tv = {.tv_usec = 50000};
    assert(!setsockopt(sv[0], SOL_SOCKET, SO_RCVTIMEO, &tv, sizeof(tv)));
    uint32_t lens[] = {0, htonl(EFS_MSG_MAX_LEN+1), htonl(33)};
    assert(write(sv[1], lens, sizeof(lens)) == sizeof(lens));
    assert(receive(sv[0], 0, 0) < 0 && calls == 1);
    assert(receive(sv[0], 0, 0) < 0 && calls == 1);
    assert(receive(sv[0], 0, 0) < 0 && calls == 2);
    assert(errno == EAGAIN || errno == EWOULDBLOCK);
    assert(write(sv[1], &lens[2], 4) == 4 && write(sv[1], "x", 1) == 1);
    assert(!shutdown(sv[1], SHUT_WR));
    assert(receive(sv[0], 0, 0) < 0 && calls == 2);
    close(sv[0]); close(sv[1]);
    server_handler_tls_cleanup();
    assert(!tls_payload && !tls_payload_cap);

    /* Growth waits for the type. Shutdown interrupts a warm body read. */
    assert(!socketpair(AF_UNIX, SOCK_STREAM, 0, sv));
    assert(!setsockopt(sv[0], SOL_SOCKET, SO_RCVTIMEO, &tv, sizeof(tv)));
    assert(write(sv[1], &lens[2], 4) == 4);
    assert(receive(sv[0], 0, 0) < 0 && calls == 2 && !tls_payload);
    cold.fd = sv[1];
    send_frame(&cold);
    assert(!receive(sv[0], cold.type, cold.bytes));
    assert(write(sv[1], &lens[2], 4) == 4);
    wake = 1;
    errno = 0;
    assert(receive(sv[0], 0, 0) < 0 && calls == 2);
    assert(errno != EAGAIN && errno != EWOULDBLOCK);
    close(sv[0]); close(sv[1]);
    server_handler_tls_cleanup();
}
int main(void) {check(sizeof(struct request));check(65536);put();tcp();return 0;}
'''
with tempfile.TemporaryDirectory(prefix='efs-rdma-alignment-') as directory:
    source = Path(directory) / 'dispatch.c'
    binary = source.with_suffix('')
    source.write_text(code)
    subprocess.run(shlex.split(os.environ.get('CC', 'cc')) + [
        '-std=c11', '-pthread', '-Wall', '-Wextra', '-Werror', '-fsanitize=undefined', f'-I{root / "include"}',
        '-fno-sanitize-recover=all', str(source), '-o', str(binary)], check=True)
    subprocess.run([str(binary)], check=True, timeout=10)
print('RDMA handler: naturally aligned typed payload, same charged allocation PASS')
print('TCP handler: aligned reuse, short reads, framing, size limits, timeout, EOF, shutdown and cleanup PASS')
