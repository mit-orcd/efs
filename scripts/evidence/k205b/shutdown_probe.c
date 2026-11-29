/* K205 path b premise: shutdown() of an upgraded connection's TCP control socket ends the owner's reply wait.
 * Production objects only (libefs.a). Usage: shutdown_probe <port> <efsd pid> none|during|before
 * One request is sent to the SIGSTOPped member; the receive bound is 8 s.
 *   none    nobody touches the socket (control)
 *   during  another thread calls shutdown(fd) 2 s into efs_conn_recv_msg
 *   before  shutdown(fd) first, then efs_conn_recv_msg (a cut that landed while the owner was elsewhere) */
#include "efs/network.h"
#include "efs/protocol.h"
#include "efs/rdma.h"
#include <poll.h>
#include <pthread.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <time.h>
#include <unistd.h>

static struct efs_conn *c;

static long now_ms(void)
{
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return t.tv_sec * 1000 + t.tv_nsec / 1000000;
}

static void *cutter(void *arg)
{
    (void)arg;
    poll(NULL, 0, 2000);
    shutdown(c->fd, SHUT_RDWR);
    return NULL;
}

#define MUST(x) do { if (!(x)) { fprintf(stderr, "probe: setup failed: %s\n", #x); return 2; } } while (0)

int main(int argc, char **argv)
{
    MUST(argc == 4);
    pid_t member = atoi(argv[2]);
    const char *mode = argv[3];
    int fd = efs_connect_tcp("127.0.0.1", (uint16_t)atoi(argv[1]));
    MUST(fd >= 0);
    efs_set_recv_timeout(fd, 8000);
    efs_set_send_timeout(fd, 8000);
    c = efs_conn_wrap_tcp(fd, 0);
    MUST(c && efs_conn_declare(c) == EFS_OK);
    MUST(efs_rdma_available() && efs_rdma_client_upgrade(c) == 0 && c->rc);
    c->recv_timeout_ms = 8000;
    MUST(kill(member, SIGSTOP) == 0);
    struct efs_msg_client_hello h = {{'E', 'F', 'S', 'P'}, EFS_PROTOCOL_VERSION, 0};
    int srv = efs_conn_send_msg(c, EFS_MSG_CLIENT_HELLO, &h, sizeof(h));
    pthread_t t;
    if (!strcmp(mode, "during"))
        pthread_create(&t, NULL, cutter, NULL);
    else if (!strcmp(mode, "before"))
        shutdown(c->fd, SHUT_RDWR);
    uint8_t type = 0;
    void *reply = NULL;
    uint32_t len = 0;
    long start = now_ms();
    int rc = efs_conn_recv_msg(c, &type, &reply, &len);
    long ms = now_ms() - start;
    kill(member, SIGCONT);
    if (!strcmp(mode, "during"))
        pthread_join(t, NULL);
    printf("probe mode=%s transport=rdma send=%d recv_rc=%d (EFS_ERR_NET=%d) after_ms=%ld\n",
           mode, srv, rc, EFS_ERR_NET, ms);
    free(reply);
    efs_conn_destroy(c);
    return 0;
}
