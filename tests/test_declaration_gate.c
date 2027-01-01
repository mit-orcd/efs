/* W133 (K4): the client protocol declaration gate is fail-closed.
 *
 * The server-side gate (efs_decl_gate_frame) and the client-side helpers
 * (efs_fd_declare / efs_conn_declare / efs_connect_declared) are run against
 * each other over real frames:
 *   - TCP frame path over a socketpair, always;
 *   - RDMA frame path over a QP loopback, when a usable IB device exists
 *     (otherwise that part is reported NOTRUN and the test still passes).
 * Checked: an undeclared request is refused with no reply; HEARTBEAT is the
 * only request served before a declaration; a declaration naming any other
 * version is answered EFS_ERR_PROTO and refused, even on a declared
 * connection; the exact version is accepted and the next request served; a
 * client refuses a server that answers with another version. The gate records
 * whether the accepted declaration came from a daemon (EFS_HELLO_F_SERVER). */
#include "efs/network.h"
#include "efs/protocol.h"
#include "efs/rdma.h"
#include "efs/rdma_message.h"
#include <arpa/inet.h>
#include <errno.h>
#include <netinet/in.h>
#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/wait.h>
#include <unistd.h>

#define CHECK(cond, msg)                                                     \
    do {                                                                     \
        if (!(cond)) {                                                       \
            fprintf(stderr, "FAIL %s:%d: %s\n", __FILE__, __LINE__, msg);    \
            exit(1);                                                         \
        }                                                                    \
    } while (0)

/* One server turn: wait for a frame on either channel and run the gate on
 * it, as server_handle_conn does before dispatch. */
static int serve_one(struct efs_conn *srv, struct efs_decl_gate *g, uint8_t *type_out)
{
    int chan = efs_conn_wait_request(srv);
    CHECK(chan >= 0, "wait_request");
    srv->recv_chan = chan;
    uint8_t type = 0;
    void *payload = NULL;
    uint32_t len = 0;
    CHECK(efs_conn_recv_msg(srv, &type, &payload, &len) == 0, "server recv");
    int v = efs_decl_gate_frame(g, srv, type, payload, len);
    free(payload);
    if (type_out)
        *type_out = type;
    return v;
}

static int fd_has_nothing(int fd)
{
    uint8_t b;
    ssize_t n = recv(fd, &b, 1, MSG_PEEK | MSG_DONTWAIT);
    return n < 0 && (errno == EAGAIN || errno == EWOULDBLOCK);
}

struct declare_job { int fd; struct efs_conn *conn; int rc; };
static void *fd_declare_thread(void *arg)
{
    struct declare_job *j = arg;
    j->rc = efs_fd_declare(j->fd);
    return NULL;
}
static void *conn_declare_thread(void *arg)
{
    struct declare_job *j = arg;
    j->rc = efs_conn_declare(j->conn);
    return NULL;
}

static void test_policy(void)
{
    int exempt = 0;
    for (int t = 0; t < 256; t++) {
        int req = efs_declaration_required((uint8_t)t);
        if (t == EFS_MSG_CLIENT_HELLO || t == EFS_MSG_HEARTBEAT) {
            CHECK(!req, "declaration and heartbeat are the only exempt messages");
            exempt++;
        } else {
            CHECK(req, "every other message needs a declaration");
        }
    }
    CHECK(exempt == 2, "exactly two exempt messages");

    struct efs_msg_client_hello h = {{'E', 'F', 'S', 'P'}, EFS_PROTOCOL_VERSION, 0};
    CHECK(efs_client_hello_check(&h, sizeof(h)) == EFS_OK, "exact version accepted");
    h.features = ~0ull;
    CHECK(efs_client_hello_check(&h, sizeof(h)) == EFS_OK, "features do not gate");
    h.version = EFS_PROTOCOL_VERSION + 1;
    CHECK(efs_client_hello_check(&h, sizeof(h)) == EFS_ERR_PROTO, "newer version refused");
    h.version = 28; /* 1.0.3: a member or mount without K625's lease-edge bit */
    CHECK(efs_client_hello_check(&h, sizeof(h)) == EFS_ERR_PROTO, "1.0.3's protocol refused");
    h.version = EFS_PROTOCOL_VERSION - 1;
    CHECK(efs_client_hello_check(&h, sizeof(h)) == EFS_ERR_PROTO, "older version refused");
    h.version = 27; /* D173: HELLO, LIST_NODES and message 251 changed; release and standalone peers cannot mix */
    CHECK(efs_client_hello_check(&h, sizeof(h)) == EFS_ERR_PROTO, "protocol 27 refused");
    h.version = 31;
    CHECK(efs_client_hello_check(&h, sizeof(h)) == EFS_ERR_PROTO, "16-slot peer refused");
    h.version = 32; /* 1.0.4: the lease-edge bit with a 16-entry reply window */
    CHECK(efs_client_hello_check(&h, sizeof(h)) == EFS_ERR_PROTO, "protocol 32 refused");
    h.version = 0;
    CHECK(efs_client_hello_check(&h, sizeof(h)) == EFS_ERR_PROTO, "version 0 refused");
    h.version = EFS_PROTOCOL_VERSION;
    CHECK(efs_client_hello_check(&h, sizeof(h) - 1) == EFS_ERR_PROTO, "short declaration refused");
    CHECK(efs_client_hello_check(&h, sizeof(h) + 1) == EFS_ERR_PROTO, "long declaration refused");
    CHECK(efs_client_hello_check(&h, 0) == EFS_ERR_PROTO, "empty declaration refused");
    CHECK(efs_client_hello_check(NULL, sizeof(h)) == EFS_ERR_PROTO, "missing payload refused");
    memcpy(h.magic, "EFSQ", 4);
    CHECK(efs_client_hello_check(&h, sizeof(h)) == EFS_ERR_PROTO, "wrong magic refused");
}

/* The frame-level sequence, shared by the TCP and RDMA paths. cli_fd is the
 * raw client fd for the TCP path (crafted frames); cli is the client conn
 * (NULL on the TCP path, so the raw fd is used for everything). */
static void run_gate_sequence(struct efs_conn *srv, int cli_fd, struct efs_conn *cli,
                              const char *path)
{
    efs_declare_member(5); /* a formed member and its mount; without an identity a server serves six kinds (K398) */
    efs_declare_mounted(5);
    struct efs_decl_gate g = {0};
    uint8_t type = 0;
    struct efs_msg_inode_lookup lk;
    memset(&lk, 0, sizeof(lk));
    lk.parent = 1;
    memcpy(lk.name, "x", 1);
#define SEND(t, p, n)                                                            \
    CHECK((cli ? efs_conn_send_msg(cli, (t), (p), (n))                           \
               : efs_send_msg(cli_fd, (t), (p), (n))) == 0, "client send")
#define RECV(t, p, n)                                                            \
    CHECK((cli ? efs_conn_recv_msg(cli, (t), (p), (n))                           \
               : efs_recv_msg(cli_fd, (t), (p), (n))) == 0, "client recv")

    /* 1. Undeclared request: refused, no reply, still undeclared. */
    SEND(EFS_MSG_INODE_LOOKUP, &lk, sizeof(lk));
    CHECK(serve_one(srv, &g, &type) == EFS_GATE_REFUSE, "undeclared LOOKUP refused");
    CHECK(type == EFS_MSG_INODE_LOOKUP && !g.declared, "state after refusal");
    if (!cli) {
        usleep(20000);
        CHECK(fd_has_nothing(cli_fd), "a refused frame gets no reply");
    }
    /* Formerly fail-open requests are gated too. */
    SEND(EFS_MSG_PUT_CHUNK, &lk, sizeof(lk));
    CHECK(serve_one(srv, &g, NULL) == EFS_GATE_REFUSE, "undeclared PUT_CHUNK refused");
    SEND(EFS_MSG_STATUS, NULL, 0);
    CHECK(serve_one(srv, &g, NULL) == EFS_GATE_REFUSE, "undeclared STATUS refused");
    SEND(EFS_MSG_RDMA_SETUP, &lk, sizeof(lk));
    CHECK(serve_one(srv, &g, NULL) == EFS_GATE_REFUSE, "undeclared RDMA_SETUP refused");

    /* 2. HEARTBEAT is served without a declaration and does not declare. */
    SEND(EFS_MSG_HEARTBEAT, NULL, 0);
    CHECK(serve_one(srv, &g, &type) == EFS_GATE_DISPATCH, "undeclared HEARTBEAT dispatched");
    CHECK(type == EFS_MSG_HEARTBEAT && !g.declared, "heartbeat does not declare");

    /* 3. Wrong version: answered with EFS_ERR_PROTO + served version, refused. */
    struct efs_msg_client_hello bad = {{'E', 'F', 'S', 'P'}, EFS_PROTOCOL_VERSION + 1, 0};
    SEND(EFS_MSG_CLIENT_HELLO, &bad, sizeof(bad));
    CHECK(serve_one(srv, &g, NULL) == EFS_GATE_REFUSE, "newer declaration refused");
    CHECK(!g.declared, "refused declaration leaves the connection undeclared");
    {
        void *rep = NULL;
        uint32_t rlen = 0;
        RECV(&type, &rep, &rlen);
        CHECK(type == EFS_MSG_CLIENT_HELLO_REPLY &&
              rlen == sizeof(struct efs_msg_client_hello_reply), "refusal reply frame");
        const struct efs_msg_client_hello_reply *r = rep;
        CHECK(r->rc == EFS_ERR_PROTO && r->version == EFS_PROTOCOL_VERSION,
              "refusal names EFS_ERR_PROTO and the served version");
        free(rep);
    }
    bad.version = EFS_PROTOCOL_VERSION - 1;
    SEND(EFS_MSG_CLIENT_HELLO, &bad, sizeof(bad));
    CHECK(serve_one(srv, &g, NULL) == EFS_GATE_REFUSE, "older declaration refused");
    { void *rep = NULL; uint32_t rlen = 0; RECV(&type, &rep, &rlen); free(rep); }
    bad.version = EFS_PROTOCOL_VERSION;
    memcpy(bad.magic, "EFSX", 4);
    SEND(EFS_MSG_CLIENT_HELLO, &bad, sizeof(bad));
    CHECK(serve_one(srv, &g, NULL) == EFS_GATE_REFUSE, "wrong magic refused");
    { void *rep = NULL; uint32_t rlen = 0; RECV(&type, &rep, &rlen); free(rep); }
    SEND(EFS_MSG_CLIENT_HELLO, &bad, 4);
    CHECK(serve_one(srv, &g, NULL) == EFS_GATE_REFUSE, "short declaration refused");
    { void *rep = NULL; uint32_t rlen = 0; RECV(&type, &rep, &rlen); free(rep); }
    SEND(EFS_MSG_INODE_LOOKUP, &lk, sizeof(lk));
    CHECK(serve_one(srv, &g, NULL) == EFS_GATE_REFUSE, "still undeclared after bad declarations");

    /* 4. The real client declaration is accepted; the next request is served. */
    {
        struct declare_job j = { cli_fd, cli, -1 };
        pthread_t th;
        CHECK(pthread_create(&th, NULL, cli ? conn_declare_thread : fd_declare_thread, &j) == 0,
              "declare thread");
        CHECK(serve_one(srv, &g, &type) == EFS_GATE_ANSWERED, "declaration answered");
        CHECK(type == EFS_MSG_CLIENT_HELLO && g.declared, "connection declared");
        pthread_join(th, NULL);
        CHECK(j.rc == EFS_OK, "client saw the declaration accepted");
    }
    SEND(EFS_MSG_INODE_LOOKUP, &lk, sizeof(lk));
    CHECK(serve_one(srv, &g, &type) == EFS_GATE_DISPATCH, "declared LOOKUP dispatched");
    CHECK(type == EFS_MSG_INODE_LOOKUP, "dispatched type");
    SEND(EFS_MSG_PUT_CHUNK, &lk, sizeof(lk));
    CHECK(serve_one(srv, &g, NULL) == EFS_GATE_DISPATCH, "declared PUT_CHUNK dispatched");
    SEND(EFS_MSG_HEARTBEAT, NULL, 0);
    CHECK(serve_one(srv, &g, NULL) == EFS_GATE_DISPATCH, "declared HEARTBEAT dispatched");

    /* 5. A later mismatched declaration still refuses (fail-closed, never a
     *    downgrade); a repeated exact one is simply answered again. */
    bad.version = EFS_PROTOCOL_VERSION + 7;
    memcpy(bad.magic, "EFSP", 4);
    SEND(EFS_MSG_CLIENT_HELLO, &bad, sizeof(bad));
    CHECK(serve_one(srv, &g, NULL) == EFS_GATE_REFUSE, "mismatched redeclaration refused");
    { void *rep = NULL; uint32_t rlen = 0; RECV(&type, &rep, &rlen); free(rep); }
    {
        struct declare_job j = { cli_fd, cli, -1 };
        pthread_t th;
        CHECK(pthread_create(&th, NULL, cli ? conn_declare_thread : fd_declare_thread, &j) == 0,
              "redeclare thread");
        CHECK(serve_one(srv, &g, NULL) == EFS_GATE_ANSWERED, "exact redeclaration answered");
        pthread_join(th, NULL);
        CHECK(j.rc == EFS_OK, "redeclaration accepted");
    }
#undef SEND
#undef RECV
    printf("test_declaration_gate: %s frame path OK\n", path);
}

static void test_tcp_path(void)
{
    int sv[2];
    CHECK(socketpair(AF_UNIX, SOCK_STREAM, 0, sv) == 0, "socketpair");
    struct efs_conn *srv = efs_conn_wrap_tcp(sv[1], 1);
    CHECK(srv, "wrap server");
    run_gate_sequence(srv, sv[0], NULL, "TCP");
    efs_conn_destroy(srv);
    close(sv[0]);
}

/* The client refuses a server that accepts it but serves another version:
 * a fail-open old daemon answering {EFS_OK, 2} must not be used. */
static void test_client_refuses_other_version(void)
{
    int sv[2];
    CHECK(socketpair(AF_UNIX, SOCK_STREAM, 0, sv) == 0, "socketpair");
    struct declare_job j = { sv[0], NULL, -1 };
    pthread_t th;
    CHECK(pthread_create(&th, NULL, fd_declare_thread, &j) == 0, "thread");
    uint8_t type = 0;
    void *payload = NULL;
    uint32_t len = 0;
    CHECK(efs_recv_msg(sv[1], &type, &payload, &len) == 0 && type == EFS_MSG_CLIENT_HELLO,
          "server saw the declaration");
    const struct efs_msg_client_hello *h = payload;
    CHECK(len == sizeof(*h) && h->version == EFS_PROTOCOL_VERSION &&
          !memcmp(h->magic, "EFSP", 4), "client declares exactly EFS_PROTOCOL_VERSION");
    free(payload);
    struct efs_msg_client_hello_reply rep = { EFS_OK, EFS_PROTOCOL_VERSION - 1, 5 }; /* our cluster: only the version differs */
    CHECK(efs_send_msg(sv[1], EFS_MSG_CLIENT_HELLO_REPLY, &rep, sizeof(rep)) == 0, "reply");
    pthread_join(th, NULL);
    CHECK(j.rc == EFS_ERR_PROTO, "client refuses an accepting server of another version");

    /* And a refusing server's rc is surfaced as is. */
    j.rc = -1;
    CHECK(pthread_create(&th, NULL, fd_declare_thread, &j) == 0, "thread 2");
    CHECK(efs_recv_msg(sv[1], &type, &payload, &len) == 0, "server saw declaration 2");
    free(payload);
    rep.rc = EFS_ERR_PROTO;
    rep.version = EFS_PROTOCOL_VERSION + 1;
    CHECK(efs_send_msg(sv[1], EFS_MSG_CLIENT_HELLO_REPLY, &rep, sizeof(rep)) == 0, "reply 2");
    pthread_join(th, NULL);
    CHECK(j.rc == EFS_ERR_PROTO, "refused declaration reported");

    /* A closed connection (old daemon that refuses by closing) is EFS_ERR_NET. */
    j.rc = -1;
    CHECK(pthread_create(&th, NULL, fd_declare_thread, &j) == 0, "thread 3");
    CHECK(efs_recv_msg(sv[1], &type, &payload, &len) == 0, "server saw declaration 3");
    free(payload);
    close(sv[1]);
    pthread_join(th, NULL);
    CHECK(j.rc == EFS_ERR_NET, "closed connection is a network refusal");
    close(sv[0]);
}

/* efs_connect_declared over loopback TCP: fd on acceptance, -1 (and the fd
 * closed) when the server refuses. */
struct accept_job { int lfd; int accept_version; int saw; };
static void *accept_thread(void *arg)
{
    struct accept_job *a = arg;
    int fd = accept(a->lfd, NULL, NULL);
    CHECK(fd >= 0, "accept");
    struct efs_conn *srv = efs_conn_wrap_tcp(fd, 1);
    CHECK(srv, "wrap accepted");
    struct efs_decl_gate g = {0};
    uint8_t type = 0;
    if (a->accept_version) {
        int v = serve_one(srv, &g, &type);
        a->saw = (v == EFS_GATE_ANSWERED && g.declared && type == EFS_MSG_CLIENT_HELLO);
        /* The client's first real request must now be dispatchable. */
        if (a->saw && serve_one(srv, &g, &type) == EFS_GATE_DISPATCH && type == EFS_MSG_STATUS)
            a->saw = 2;
    } else {
        /* An old daemon: answer with its own version, accepting. */
        void *payload = NULL;
        uint32_t len = 0;
        CHECK(efs_conn_recv_msg(srv, &type, &payload, &len) == 0, "recv");
        free(payload);
        struct efs_msg_client_hello_reply rep = { EFS_OK, EFS_PROTOCOL_VERSION - 1, 5 }; /* our cluster: only the version differs */
        efs_conn_send_msg(srv, EFS_MSG_CLIENT_HELLO_REPLY, &rep, sizeof(rep));
        a->saw = 1;
    }
    efs_conn_destroy(srv);
    return NULL;
}

/* On shared hosts never bind a listener outside the assigned range. */
static uint16_t fixture_port(void)
{
    const char *range = getenv("EFS_EVIDENCE_PORTS");
    static unsigned next;
    unsigned lo, hi;
    if (!range) return 0;
    CHECK(sscanf(range, "%u-%u", &lo, &hi) == 2 && lo && lo <= hi && hi <= 65535, "port range");
    if (!next) next = lo;
    CHECK(next <= hi, "ran out of assigned ports");
    return (uint16_t)next++;
}

static void test_connect_declared(void)
{
    int lfd = efs_listen_tcp("127.0.0.1", fixture_port(), 4);
    CHECK(lfd >= 0, "listen");
    struct sockaddr_in sa;
    socklen_t sl = sizeof(sa);
    CHECK(getsockname(lfd, (struct sockaddr *)&sa, &sl) == 0, "getsockname");
    uint16_t port = ntohs(sa.sin_port);

    struct accept_job a = { lfd, 1, 0 };
    pthread_t th;
    CHECK(pthread_create(&th, NULL, accept_thread, &a) == 0, "accept thread");
    int fd = efs_connect_declared("127.0.0.1", port);
    CHECK(fd >= 0, "connect_declared accepted");
    CHECK(efs_send_msg(fd, EFS_MSG_STATUS, NULL, 0) == 0, "first request after declaration");
    pthread_join(th, NULL);
    CHECK(a.saw == 2, "server answered the declaration and dispatched the request");
    close(fd);

    a.accept_version = 0;
    a.saw = 0;
    CHECK(pthread_create(&th, NULL, accept_thread, &a) == 0, "accept thread 2");
    fd = efs_connect_declared("127.0.0.1", port);
    CHECK(fd < 0, "connect_declared refuses a server of another version");
    pthread_join(th, NULL);
    CHECK(a.saw == 1, "old server answered");
    close(lfd);
}

static void *server_declare_thread(void *arg)
{
    struct declare_job *j = arg;
    j->rc = efs_conn_declare_server(j->conn);
    return NULL;
}

/* The gate keeps who declared: a daemon, then (redeclaring) a client. */
static void test_server_bit(void)
{
    int sv[2];
    CHECK(socketpair(AF_UNIX, SOCK_STREAM, 0, sv) == 0, "socketpair");
    struct efs_conn *cli = efs_conn_wrap_tcp(sv[0], 0);
    struct efs_conn *srv = efs_conn_wrap_tcp(sv[1], 1);
    CHECK(cli && srv, "wrap");
    struct efs_decl_gate g = {0};
    struct efs_msg_client_hello bad = {{'E', 'F', 'S', 'P'}, EFS_PROTOCOL_VERSION + 1, EFS_HELLO_F_SERVER};
    CHECK(efs_conn_send_msg(cli, EFS_MSG_CLIENT_HELLO, &bad, sizeof(bad)) == 0, "send");
    CHECK(serve_one(srv, &g, NULL) == EFS_GATE_REFUSE && !g.server, "a refused declaration names nobody");
    { uint8_t t = 0; void *rep = NULL; uint32_t n = 0;
      CHECK(efs_conn_recv_msg(cli, &t, &rep, &n) == 0, "refusal reply"); free(rep); }
    for (int server = 1; server >= 0; server--) {
        struct declare_job j = { sv[0], cli, -1 };
        pthread_t th;
        CHECK(pthread_create(&th, NULL, server ? server_declare_thread : conn_declare_thread, &j) == 0,
              "declare thread");
        CHECK(serve_one(srv, &g, NULL) == EFS_GATE_ANSWERED, "declaration answered");
        pthread_join(th, NULL);
        CHECK(j.rc == EFS_OK && g.declared && g.server == server, "the gate records the declaring end");
    }
    efs_conn_destroy(cli);
    efs_conn_destroy(srv);
}

struct upgrade_req { struct efs_conn *c; int rc; };
static void *upgrade_thread(void *arg)
{
    struct upgrade_req *u = arg;
    u->rc = efs_rdma_client_upgrade(u->c);
    return NULL;
}

static int test_rdma_path(void)
{
    if (!efs_rdma_available()) {
        printf("test_declaration_gate: RDMA frame path NOTRUN (no usable IB device)\n");
        return 0;
    }
    int sv[2];
    CHECK(socketpair(AF_UNIX, SOCK_STREAM, 0, sv) == 0, "socketpair");
    struct efs_conn *cli = efs_conn_wrap_tcp(sv[0], 0);
    struct efs_conn *srv = efs_conn_wrap_tcp(sv[1], 1);
    CHECK(cli && srv, "wrap");
    struct upgrade_req u = { cli, -1 };
    pthread_t cth;
    CHECK(pthread_create(&cth, NULL, upgrade_thread, &u) == 0, "cthread");
    {
        uint8_t type = 0;
        void *pl = NULL;
        uint32_t plen = 0;
        CHECK(efs_recv_msg(sv[1], &type, &pl, &plen) == 0 && type == EFS_MSG_RDMA_SETUP, "SETUP");
        uint8_t rep[EFS_RMSG_SETUP_BYTES];
        uint32_t rlen = sizeof(rep);
        CHECK(efs_rdma_server_accept(srv, pl, plen, &rep, &rlen) == 0, "server_accept");
        free(pl);
        CHECK(efs_send_msg(sv[1], EFS_MSG_RDMA_SETUP_REPLY, &rep, rlen) == 0, "SETUP_REPLY");
    }
    pthread_join(cth, NULL);
    CHECK(u.rc == 0 && cli->rc && srv->rc, "both ends RDMA");
    run_gate_sequence(srv, sv[0], cli, "RDMA");
    efs_conn_destroy(cli);
    efs_conn_destroy(srv);
    return 1;
}

/* K398: each side refuses a nonzero cluster that differs from its own; 0 on either side is no verdict. */
static void member_answers(uint64_t member, uint64_t declared, uint64_t features, int refused)
{
    int sv[2];
    CHECK(socketpair(AF_UNIX, SOCK_STREAM, 0, sv) == 0, "socketpair");
    struct efs_conn *srv = efs_conn_wrap_tcp(sv[1], 1);
    struct efs_msg_client_hello h = {{'E', 'F', 'S', 'P'}, EFS_PROTOCOL_VERSION, features, declared};
    struct efs_decl_gate g = {0};
    uint8_t type = 0;
    void *rep = NULL;
    uint32_t len = 0;
    efs_declare_member(member);
    CHECK(srv && efs_send_msg(sv[0], EFS_MSG_CLIENT_HELLO, &h, sizeof(h)) == 0, "declare");
    CHECK(serve_one(srv, &g, NULL) == (refused ? EFS_GATE_REFUSE : EFS_GATE_ANSWERED), "member verdict");
    CHECK(efs_recv_msg(sv[0], &type, &rep, &len) == 0 && len == sizeof(struct efs_msg_client_hello_reply), "reply");
    const struct efs_msg_client_hello_reply *r = rep;
    CHECK(r->cluster == member && r->rc == (refused ? EFS_ERR_PROTO : EFS_OK) && g.declared == !refused,
          "the reply names the member's cluster");
    free(rep);
    efs_conn_destroy(srv);
    close(sv[0]);
}
static void client_reads(int rc, uint64_t theirs, int want)
{
    int sv[2];
    CHECK(socketpair(AF_UNIX, SOCK_STREAM, 0, sv) == 0, "socketpair");
    struct declare_job j = { sv[0], NULL, -1 };
    pthread_t th;
    uint8_t type = 0;
    void *payload = NULL;
    uint32_t len = 0;
    CHECK(pthread_create(&th, NULL, fd_declare_thread, &j) == 0, "thread");
    CHECK(efs_recv_msg(sv[1], &type, &payload, &len) == 0, "server saw the declaration");
    CHECK(((struct efs_msg_client_hello *)payload)->cluster == 7, "client declares the mounted cluster");
    free(payload);
    struct efs_msg_client_hello_reply rep = { rc, EFS_PROTOCOL_VERSION, theirs };
    CHECK(efs_send_msg(sv[1], EFS_MSG_CLIENT_HELLO_REPLY, &rep, sizeof(rep)) == 0, "reply");
    pthread_join(th, NULL);
    CHECK(j.rc == want, "client verdict");
    usleep(20000);
    CHECK(fd_has_nothing(sv[1]), "nothing is sent after a refused answer");
    close(sv[0]);
    close(sv[1]);
}
/* A declaration to member 7, then one message: is it served? */
static void limited(uint64_t features, uint64_t declared, uint8_t msg, int want)
{
    int sv[2];
    CHECK(socketpair(AF_UNIX, SOCK_STREAM, 0, sv) == 0, "socketpair");
    struct efs_conn *srv = efs_conn_wrap_tcp(sv[1], 1);
    struct efs_msg_client_hello h = {{'E', 'F', 'S', 'P'}, EFS_PROTOCOL_VERSION, features, declared};
    struct efs_decl_gate g = {0};
    efs_declare_member(7);
    CHECK(srv && efs_send_msg(sv[0], EFS_MSG_CLIENT_HELLO, &h, sizeof(h)) == 0, "declare");
    CHECK(serve_one(srv, &g, NULL) == EFS_GATE_ANSWERED, "accepted");
    struct efs_msg_inode_lookup lookup = {0};
    CHECK(efs_send_msg(sv[0], msg, &lookup, msg == EFS_MSG_INODE_LOOKUP ? sizeof(lookup) : 0)
          == 0, "request");
    CHECK(serve_one(srv, &g, NULL) == want, "served or refused by what the connection named");
    efs_conn_destroy(srv);
    close(sv[0]);
}
/* A connection declared before the member formed is still limited once it has: formation does not reach it. */
static void limited_after_formation(void)
{
    int sv[2];
    CHECK(socketpair(AF_UNIX, SOCK_STREAM, 0, sv) == 0, "socketpair");
    struct efs_conn *srv = efs_conn_wrap_tcp(sv[1], 1);
    struct efs_msg_client_hello h = {{'E', 'F', 'S', 'P'}, EFS_PROTOCOL_VERSION, 0, 0};
    struct efs_decl_gate g = {0};
    efs_declare_member(0);
    CHECK(srv && efs_send_msg(sv[0], EFS_MSG_CLIENT_HELLO, &h, sizeof(h)) == 0, "declare");
    CHECK(serve_one(srv, &g, NULL) == EFS_GATE_ANSWERED, "accepted before formation");
    efs_declare_member(7);
    struct efs_msg_inode_lookup lookup = {0};
    CHECK(efs_send_msg(sv[0], EFS_MSG_INODE_LOOKUP, &lookup, sizeof(lookup)) == 0, "request");
    CHECK(serve_one(srv, &g, NULL) == EFS_GATE_REFUSE, "a connection declared before formation is refused after it");
    efs_conn_destroy(srv);
    close(sv[0]);
}
/* A daemon of cluster 5 dialling a member of cluster 7 is refused as another cluster. Two processes: each has its own
 * member cluster, as two daemons do. */
static void daemon_foreign_cluster(void)
{
    int sv[2];
    CHECK(socketpair(AF_UNIX, SOCK_STREAM, 0, sv) == 0, "socketpair");
    pid_t pid = fork();
    CHECK(pid >= 0, "fork");
    if (pid == 0) { /* the dialling daemon of cluster 5 */
        close(sv[1]);
        efs_declare_member(5);
        struct efs_conn *cli = efs_conn_wrap_tcp(sv[0], 0);
        int rc = cli ? efs_conn_declare_server(cli) : EFS_ERR_INVAL;
        _exit(rc == EFS_OK ? 0 : 3);
    }
    close(sv[0]);
    efs_declare_member(7);
    struct efs_conn *srv = efs_conn_wrap_tcp(sv[1], 1);
    struct efs_decl_gate g = {0};
    CHECK(srv != NULL, "wrap");
    CHECK(serve_one(srv, &g, NULL) == EFS_GATE_REFUSE, "a daemon of another cluster is refused by the member");
    efs_conn_destroy(srv);
    int st = 0;
    waitpid(pid, &st, 0);
}
/* A daemon of cluster 5 is answered by a member of cluster 7: the daemon refuses the reply as foreign. */
static void daemon_reply_foreign(void)
{
    int sv[2];
    CHECK(socketpair(AF_UNIX, SOCK_STREAM, 0, sv) == 0, "socketpair");
    pid_t pid = fork();
    CHECK(pid >= 0, "fork");
    if (pid == 0) { /* the dialling daemon of cluster 5 */
        close(sv[1]);
        efs_declare_member(5);
        struct efs_conn *cli = efs_conn_wrap_tcp(sv[0], 0);
        int rc = cli ? efs_conn_declare_server(cli) : EFS_ERR_INVAL;
        _exit(rc == EFS_ERR_FOREIGN ? 0 : 3);
    }
    close(sv[0]);
    struct efs_conn *srv = efs_conn_wrap_tcp(sv[1], 1);
    CHECK(srv != NULL, "wrap");
    uint8_t type = 0;
    void *payload = NULL;
    uint32_t len = 0;
    CHECK(efs_conn_recv_msg(srv, &type, &payload, &len) == 0, "recv hello");
    free(payload);
    struct efs_msg_client_hello_reply rep = {EFS_OK, EFS_PROTOCOL_VERSION, 7};
    CHECK(efs_conn_send_msg(srv, EFS_MSG_CLIENT_HELLO_REPLY, &rep, sizeof(rep)) == 0, "reply");
    efs_conn_destroy(srv);
    int st = 0;
    waitpid(pid, &st, 0);
    CHECK(WIFEXITED(st) && WEXITSTATUS(st) == 0, "a daemon of cluster 5 refuses a reply naming cluster 7 as foreign");
}
/* A connected loopback pair: a refusal's line names the peer's address. */
static void tcp_pair(int sv[2], char client[32], char server[32])
{
    struct sockaddr_in a = {.sin_family = AF_INET, .sin_addr.s_addr = htonl(INADDR_LOOPBACK), .sin_port = htons(fixture_port())}, b;
    socklen_t n = sizeof(a);
    int l = socket(AF_INET, SOCK_STREAM, 0);
    CHECK(l >= 0 && !bind(l, (struct sockaddr *)&a, n) && !listen(l, 1) && !getsockname(l, (struct sockaddr *)&a, &n), "listen");
    sv[0] = socket(AF_INET, SOCK_STREAM, 0);
    CHECK(sv[0] >= 0 && !connect(sv[0], (struct sockaddr *)&a, sizeof(a)) && (sv[1] = accept(l, NULL, NULL)) >= 0, "connect");
    n = sizeof(b);
    CHECK(!getsockname(sv[0], (struct sockaddr *)&b, &n), "name");
    snprintf(client, 32, "127.0.0.1:%u", ntohs(b.sin_port));
    snprintf(server, 32, "127.0.0.1:%u", ntohs(a.sin_port));
    close(l);
}

/* stderr into a file and back; said() is what was written meanwhile. */
static FILE *caught;
static int keep_err;
static void catch_err(void)
{
    fflush(stderr);
    caught = tmpfile();
    keep_err = dup(2);
    CHECK(caught && keep_err >= 0 && dup2(fileno(caught), 2) == 2, "catch stderr");
}
static const char *said(void)
{
    static char text[2048];
    fflush(stderr);
    dup2(keep_err, 2);
    close(keep_err);
    rewind(caught);
    text[fread(text, 1, sizeof(text) - 1, caught)] = 0;
    fclose(caught);
    return text;
}

/* A peer of another protocol, lower (25; 26 is 1.0) and higher, both ways: refused at the declaration, before
 * anything can be written, and each refusal says both numbers, the peer's address and which side to upgrade. */
static void test_other_protocol(uint32_t other)
{
    int sv[2];
    char from[32], to[32], want[160];
    tcp_pair(sv, from, to);
    struct efs_conn *srv = efs_conn_wrap_tcp(sv[1], 1);
    struct { char magic[4]; uint32_t version; uint64_t features; } old = {{'E', 'F', 'S', 'P'}, other, 0};
    struct efs_decl_gate g = {0};
    uint8_t type = 0;
    void *rep = NULL;
    uint32_t len = 0;
    CHECK(srv && efs_send_msg(sv[0], EFS_MSG_CLIENT_HELLO, &old, sizeof(old)) == 0, "the other peer declares");
    catch_err();
    int gate = serve_one(srv, &g, NULL);
    const char *line = said();
    CHECK(gate == EFS_GATE_REFUSE && !g.declared, "a member refuses another protocol's declaration");
    snprintf(want, sizeof(want), "declaration of protocol %u from %s; this daemon serves only after a protocol %u",
             other, from, EFS_PROTOCOL_VERSION);
    CHECK(strstr(line, want), "the server's line names both numbers and the peer");
    CHECK(efs_recv_msg(sv[0], &type, &rep, &len) == 0 && len > 8, "it gets a reply of a length it refuses");
    free(rep);
    efs_conn_destroy(srv);
    close(sv[0]);

    for (int as_server = 0; as_server < 2; as_server++) {
        tcp_pair(sv, from, to);
        struct efs_msg_client_hello_reply full = { EFS_ERR_PROTO, other };
        struct { int32_t rc; uint32_t version; } shorter = { EFS_ERR_PROTO, other }; /* 26's reply */
        /* queued before the client asks: it reads the reply after its send */
        CHECK(efs_send_msg(sv[1], EFS_MSG_CLIENT_HELLO_REPLY, other < EFS_PROTOCOL_VERSION ? (void *)&shorter : (void *)&full,
                           other < EFS_PROTOCOL_VERSION ? sizeof(shorter) : sizeof(full)) == 0, "the other member replies");
        struct efs_conn *cli = efs_conn_wrap_tcp(sv[0], 0);
        catch_err();
        int rc = as_server ? efs_conn_declare_server(cli) : efs_conn_declare(cli);
        line = said();
        CHECK(rc == EFS_ERR_PROTO && efs_declare_refused_version() == other, "the other member is refused");
        snprintf(want, sizeof(want), "the server at %s: it speaks protocol %u, this binary %u: %s", to, other,
                 EFS_PROTOCOL_VERSION, other < EFS_PROTOCOL_VERSION ? "upgrade the servers"
                 : as_server ? "upgrade this server" : "upgrade this client");
        CHECK(strstr(line, want), "the dialling side's line names both numbers, the member and the advice");
        efs_conn_destroy(cli);
        close(sv[1]);
    }
}
static void test_cluster_identity(void)
{
    member_answers(7, 7, 0, 0);
    member_answers(7, 0, 0, 0);
    member_answers(0, 7, 0, 0);
    member_answers(7, 9, 0, 1);
    member_answers(7, 9, EFS_HELLO_F_ADMIN, 1); /* the operator bit excuses 0, never another cluster */
    limited(0, 0, EFS_MSG_INODE_LOOKUP, EFS_GATE_REFUSE);
    limited(0, 0, EFS_MSG_MEMBERSHIP_READ, EFS_GATE_DISPATCH);
    limited(0, 0, EFS_MSG_LIST_NODES, EFS_GATE_DISPATCH);
    limited(EFS_HELLO_F_ADMIN, 0, EFS_MSG_INODE_LOOKUP, EFS_GATE_DISPATCH);
    limited(EFS_HELLO_F_SERVER, 0, EFS_MSG_INODE_LOOKUP, EFS_GATE_DISPATCH);
    limited(0, 7, EFS_MSG_INODE_LOOKUP, EFS_GATE_DISPATCH);
    limited_after_formation();
    daemon_foreign_cluster();
    daemon_reply_foreign();
    efs_declare_member(0);
    efs_declare_mounted(7);
    client_reads(EFS_OK, 7, EFS_OK);
    client_reads(EFS_OK, 0, EFS_ERR_UNFORMED);
    client_reads(EFS_OK, 9, EFS_ERR_FOREIGN);
    client_reads(EFS_ERR_PROTO, 9, EFS_ERR_FOREIGN);
    efs_declare_mounted(0);
}

int main(void)
{
    /* first: refusals are logged only for the first 10 of a process */
    test_other_protocol(25);
    test_other_protocol(26);
    test_other_protocol(EFS_PROTOCOL_VERSION + 1);
    test_policy();
    test_tcp_path();
    test_client_refuses_other_version();
    test_server_bit();
    test_connect_declared();
    test_cluster_identity();
    int rdma = test_rdma_path();
    printf("test_declaration_gate: OK (protocol %u, TCP PASS, RDMA %s)\n",
           EFS_PROTOCOL_VERSION, rdma ? "PASS" : "NOTRUN");
    return 0;
}
