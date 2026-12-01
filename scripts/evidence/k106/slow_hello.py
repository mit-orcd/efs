#!/usr/bin/env python3
"""K106: what a daemon dial gets from a member whose hello is answered late. Real sockets, the real pool (peer_pool.c
included as is) and the real declaration code of libefs.a; the peer answers the hello after D ms.

  python3 scripts/evidence/k106/slow_hello.py <built tree> [port]     (port: a free one in the allotted range)

For D = 1500, 2500 and never (60 s), each of: a pooled dial (server_peer_conn_get) and a private dial
(server_peer_conn_new) with no caller deadline, and a pooled dial under a 10 s caller deadline. Prints the seconds and
whether a connection came back. Needs the tree built with `make libefs.a`."""
import os, subprocess, sys, tempfile
from pathlib import Path
tree = Path(sys.argv[1]).resolve()
port = int(sys.argv[2]) if len(sys.argv) > 2 else 20090
code = r'''
#include "efs/network.h"
#include "efs/protocol.h"
#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
#include <time.h>
#include <unistd.h>
#include <arpa/inet.h>
#include <sys/socket.h>
#include "peer_pool.c"
static int delay_ms;
static void *handle(void *arg)
{
    int fd = (int)(intptr_t)arg;
    uint8_t type = 0; void *p = NULL; uint32_t n = 0;
    int d = delay_ms;
    if (efs_recv_msg(fd, &type, &p, &n) == 0) {
        free(p);
        struct timespec ts = {d / 1000, (long)(d % 1000) * 1000000L};
        nanosleep(&ts, NULL);
        struct efs_msg_client_hello_reply r = {EFS_OK, EFS_PROTOCOL_VERSION};
        efs_send_msg(fd, EFS_MSG_CLIENT_HELLO_REPLY, &r, sizeof(r));
        char b[1]; while (read(fd, b, 1) > 0) {}
    }
    close(fd);
    return NULL;
}
static void *serve(void *arg)
{
    int ls = *(int *)arg;
    for (;;) {
        int fd = accept(ls, NULL, NULL);
        if (fd < 0) return NULL;
        pthread_t t; pthread_create(&t, NULL, handle, (void *)(intptr_t)fd); pthread_detach(t);
    }
}
static double now_s(void){struct timespec t;clock_gettime(CLOCK_MONOTONIC,&t);return t.tv_sec+t.tv_nsec/1e9;}
int main(int argc, char **argv)
{
    uint16_t port = (uint16_t)atoi(argv[1]);
    int ls = efs_listen_tcp("127.0.0.1", port, 16);
    if (ls < 0) { perror("listen"); return 2; }
    pthread_t t; pthread_create(&t, NULL, serve, &ls);
    server_peer_pool_init();
    int ds[] = {1500, 2500, 60000};
    for (int i = 0; i < 3; i++) {
        delay_ms = ds[i];
        for (int k = 0; k < 3; k++) {
            server_peer_note_up("127.0.0.1", port);
            if (k == 2) efs_net_set_deadline_ms(peer_now_ms() + 10000);
            double t0 = now_s();
            struct efs_conn *c = k == 1 ? server_peer_conn_new("127.0.0.1", port)
                                        : server_peer_conn_get("127.0.0.1", port);
            printf("hello after %5d ms, %-34s -> %s after %.2f s\n", ds[i],
                   k == 0 ? "pooled, no caller deadline" : k == 1 ? "private, no caller deadline" :
                            "pooled, caller deadline 10 s", c ? "connection" : "no connection", now_s() - t0);
            efs_net_set_deadline_ms(0);
            if (c) { if (k == 1) efs_conn_destroy(c); else server_peer_conn_drop("127.0.0.1", port, c); }
            fflush(stdout);
        }
    }
    return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-slow-hello-') as d:
    (Path(d) / 't.c').write_text(code)
    subprocess.run(['cc', '-std=gnu11', '-O1', '-pthread', '-I' + str(tree / 'include'), '-I' + str(tree / 'src/server'),
                    str(Path(d) / 't.c'), str(tree / 'libefs.a'), '-pthread', '-lm', '-ldl', *os.environ.get('SLOW_HELLO_LIBS', '-libverbs -lrdmacm').split(), '-o', str(Path(d) / 't')], check=True)
    # TCP only: the stand-in peer does not answer an RDMA upgrade
    subprocess.run([str(Path(d) / 't'), str(port)], check=True, timeout=300, env={**os.environ, 'EFS_TRANSPORT': 'tcp'})
