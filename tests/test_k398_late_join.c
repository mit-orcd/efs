/* K398 rebase reds, gate level (no daemons).
 *
 * e  A connection accepted while the member had no identity (an old leader, cluster 7) sends a deletion after the
 *    member joined cluster 5: the gate must refuse it. A daemon of cluster 5 stays served.
 * f  A member with no identity (a joiner) serves no deletion, whatever the connection declared.
 * b  A process that mounted cluster 7 declares 7 on every declare path, never 0; and a formed member serves no
 *    data request to a connection that declared 0 with no flag.
 *
 * Build: the tests/test_declaration_gate line of `make -n -B`, with this file. */
#include "efs/network.h"
#include "efs/protocol.h"
#include <stdio.h>
#include <string.h>
#include <sys/socket.h>
#include <unistd.h>

static int red;
static void expect(const char *what, long got, long want)
{
    printf("%s %s: got %ld, want %ld\n", got == want ? "ok " : "RED", what, got, want);
    red += got != want;
}

/* One accepted connection: the gate and the socket its replies go to. */
struct peer { struct efs_decl_gate g; struct efs_conn *c; };

static void open_peer(struct peer *p, uint64_t cluster, uint64_t features)
{
    int sv[2];
    if (socketpair(AF_UNIX, SOCK_STREAM, 0, sv)) { perror("socketpair"); _exit(2); }
    memset(&p->g, 0, sizeof p->g);
    p->c = efs_conn_wrap_tcp(sv[1], 1);
    struct efs_msg_client_hello h = {{'E', 'F', 'S', 'P'}, EFS_PROTOCOL_VERSION, features, cluster};
    expect("declaration accepted", efs_decl_gate_frame(&p->g, p->c, EFS_MSG_CLIENT_HELLO, &h, sizeof h),
           EFS_GATE_ANSWERED);
}

static int frame(struct peer *p, uint8_t type) { return efs_decl_gate_frame(&p->g, p->c, type, "", 0); }

/* The cluster a declare call puts on the wire: the reply is queued first, so no thread is needed. */
static uint64_t declared_by(int conn_path)
{
    int sv[2];
    if (socketpair(AF_UNIX, SOCK_STREAM, 0, sv)) { perror("socketpair"); _exit(2); }
    struct efs_msg_client_hello_reply r = {EFS_OK, EFS_PROTOCOL_VERSION, 7};
    efs_send_msg(sv[1], EFS_MSG_CLIENT_HELLO_REPLY, &r, sizeof r);
    if (conn_path)
        (void)efs_conn_declare(efs_conn_wrap_tcp(sv[0], 0));
    else
        (void)efs_fd_declare(sv[0]);
    uint8_t type = 0;
    void *payload = NULL;
    uint32_t len = 0;
    if (efs_recv_msg(sv[1], &type, &payload, &len) || len != sizeof(struct efs_msg_client_hello)) _exit(2);
    return ((struct efs_msg_client_hello *)payload)->cluster;
}

int main(void)
{
    struct peer old, mate, zero;

    puts("-- e: the late join");
    efs_declare_member(0);
    open_peer(&old, 7, EFS_HELLO_F_SERVER);
    efs_declare_member(5);
    open_peer(&mate, 5, EFS_HELLO_F_SERVER);
    expect("GC_INODE_BATCH on the connection opened before the join", frame(&old, EFS_MSG_GC_INODE_BATCH),
           EFS_GATE_REFUSE);
    expect("GC_INODE_BATCH from a daemon of the new cluster", frame(&mate, EFS_MSG_GC_INODE_BATCH),
           EFS_GATE_DISPATCH);

    puts("-- f: a joiner without an identity");
    /* every storage message that writes or deletes; the client metadata ones are refused until the member forms */
#define M(t) {EFS_MSG_##t, #t}
    static const struct { uint8_t type; const char *name; } writes[] = {
        M(PUT_CHUNK), M(REBUILD_PUT), M(PUT_SEGMENT), M(DATA_COMMIT), M(DATA_PROVE), M(PUT_ORPHAN_DELETE),
        M(GC_INODE_BATCH), M(GC_SEGMENT_BATCH), M(GC_FRAG_BATCH), M(PACK_COMPACT), M(SHRINK_QUOTA),
        M(STORAGE_SESSION_FENCE), M(RAFT), M(RAFT_MKFS), M(RAFT_RESYNC), M(RAFT_STEP_DOWN)};
#undef M
    efs_declare_member(0);
    struct peer early;
    open_peer(&early, 7, EFS_HELLO_F_SERVER);
    for (unsigned i = 0; i < sizeof writes / sizeof writes[0]; i++) {
        char what[80];
        snprintf(what, sizeof what, "%s on a joiner with no identity", writes[i].name);
        expect(what, frame(&early, writes[i].type), EFS_GATE_REFUSE);
    }
    /* the look at a joiner stays served; its identity arrives in the reply to its own HELLO, not inbound.
     * Gate level only: the handlers behind it are not run. */
    expect("HEARTBEAT on a joiner", frame(&early, EFS_MSG_HEARTBEAT), EFS_GATE_DISPATCH);
    expect("HELLO on a joiner", frame(&early, EFS_MSG_HELLO), EFS_GATE_DISPATCH);
    expect("STATUS on a joiner", frame(&early, EFS_MSG_STATUS), EFS_GATE_DISPATCH);
    expect("VERSION on a joiner", frame(&early, EFS_MSG_VERSION), EFS_GATE_DISPATCH);
    expect("RAFT_STATUS on a joiner", frame(&early, EFS_MSG_RAFT_STATUS), EFS_GATE_DISPATCH);
    expect("MEMBERSHIP_READ on a joiner", frame(&early, EFS_MSG_MEMBERSHIP_READ), EFS_GATE_DISPATCH);

    puts("-- b: a mount that declares 0");
    efs_declare_member(5); /* b: a formed member */
    open_peer(&zero, 0, 0);
    expect("data request from a connection that declared 0", frame(&zero, EFS_MSG_INODE_GETATTR), EFS_GATE_REFUSE);
    efs_declare_member(0);
    efs_declare_mounted(7);
    expect("cluster declared by efs_fd_declare after the mount", (long)declared_by(0), 7);
    expect("cluster declared by efs_conn_declare after the mount", (long)declared_by(1), 7);

    printf("%d red\n", red);
    return red != 0;
}
