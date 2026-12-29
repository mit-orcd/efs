/* D173: efs-mgmt cannot send a lock (no order or operation identity), so this sends them: grant, conflict, a
 * second owner waiting, release, then unlink and close the handle while the waiter's lock is still held.
 * usage: d173_meta_lock PORT SEED   (members on 127.0.0.1:PORT..PORT+3) */
#include "efs/protocol.h"
#include "efs/network.h"
#include "efs/opid.h"
#include "efs/lock.h"
#include "live_session.h"
#include <assert.h>
#include <poll.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>
#include <sys/stat.h>

static unsigned port;
static uint8_t uuid[16];
static unsigned first; /* the member a request tries first */

/* A waiting lock is answered only when granted: with fd_out, send and hand back the connection. */
static struct efs_msg_inode_reply call(unsigned type, const void *body, unsigned size, int retry_busy, int *fd_out)
{
    for (unsigned attempt = 0; attempt < 400; attempt++) {
        int fd = efs_connect_declared("127.0.0.1", port + (first + attempt) % 4);
        if (fd < 0) { usleep(10000); continue; }
        efs_set_recv_timeout(fd, 5000); efs_set_send_timeout(fd, 5000);
        int rc = efs_send_msg(fd, type, body, size);
        if (fd_out && !rc) { *fd_out = fd; return (struct efs_msg_inode_reply){0}; }
        void *got = NULL; unsigned len = 0; uint8_t reply_type = 0;
        if (!rc) rc = efs_recv_msg(fd, &reply_type, &got, &len);
        close(fd);
        if (rc) { free(got); usleep(10000); continue; }
        assert(reply_type == type + 1 && len == sizeof(struct efs_msg_inode_reply));
        struct efs_msg_inode_reply r; memcpy(&r, got, sizeof(r)); free(got);
        if (r.status == EFS_INODE_RPC_NOT_PRIMARY || (retry_busy && r.status == EFS_INODE_RPC_BUSY)) { usleep(10000); continue; }
        return r;
    }
    abort();
}

static void identify(uint8_t *out, uint64_t seq)
{
    struct efs_opid_req q = {0};
    memcpy(q.id.client_uuid, uuid, 16); q.id.session_epoch = 1; q.id.seq = seq;
    efs_opid_req_pack(&q, out);
}

/* flock(2)-domain request: whole file, lock number `seq`; `control` < 0 is the plain (non-retained) form. */
static struct efs_msg_inode_reply lock(efs_ino_t ino, uint64_t generation, uint32_t op, uint64_t owner,
                                       uint64_t seq, int control, int *fd_out)
{
    uint8_t body[sizeof(struct efs_msg_inode_flock) + EFS_FLOCK_RANGE_LEN + EFS_FLOCK_ORDER_LEN +
                 EFS_OPID_WIRE_LEN + EFS_FLOCK_WAIT_EXTRA_LEN] = {0};
    struct efs_msg_inode_flock f = {0};
    f.export_id = 1; f.ino = ino; f.owner = owner; f.op = op | (control < 0 ? 0 : EFS_FLOCK_RETAINED);
    memcpy(body, &f, sizeof(f));
    uint8_t *p = body + sizeof(f);
    uint64_t start = 0, end = UINT64_MAX;
    memcpy(p, &start, 8); memcpy(p + 8, &end, 8); p += EFS_FLOCK_RANGE_LEN;
    struct efs_lock_order order = {0};
    order.seq = seq;
    memcpy(p, &order, EFS_FLOCK_ORDER_LEN); p += EFS_FLOCK_ORDER_LEN;
    identify(p, seq); p += EFS_OPID_WIRE_LEN;
    if (control >= 0) { memcpy(p, &generation, 8); p[8] = (uint8_t)control; p += EFS_FLOCK_WAIT_EXTRA_LEN; }
    return call(EFS_MSG_INODE_FLOCK, body, (unsigned)(p - body), control < 0 && (op & EFS_FLOCK_UN), fd_out);
}

static double ms_since(const struct timespec *a)
{
    struct timespec b; clock_gettime(CLOCK_MONOTONIC, &b);
    return (b.tv_sec - a->tv_sec) * 1e3 + (b.tv_nsec - a->tv_nsec) / 1e6;
}

int main(int argc, char **argv)
{
    setvbuf(stdout, NULL, _IONBF, 0);
    assert(argc == 3); port = atoi(argv[1]);
    efs_declare_admin(); /* a raw client names no cluster (K398) */
    uint64_t seed = strtoull(argv[2], NULL, 10), handle = seed;
    memcpy(uuid, &seed, 8); uuid[15] = 71;
    live_session_create(port, uuid, 1);

    uint8_t packet[sizeof(struct efs_msg_inode_create) + EFS_OPID_WIRE_LEN] = {0};
    struct efs_msg_inode_create create = {0};
    create.export_id = 1; create.parent = 1; create.mode = S_IFREG | 0600; create.flags = EFS_CREATE_F_HOLD;
    create.owner = handle;
    snprintf(create.name, sizeof(create.name), "lock-%llu", (unsigned long long)seed);
    memcpy(packet, &create, sizeof(create)); identify(packet + sizeof(create), 1);
    struct efs_msg_inode_reply r = call(EFS_MSG_INODE_CREATE, packet, sizeof(packet), 1, NULL);
    assert(r.status == EFS_INODE_RPC_OK && r.inode.ino);
    efs_ino_t ino = r.inode.ino; uint64_t generation = r.inode.generation;
    live_session_admit(port, uuid, 1, efs_kv_inode_shard(ino));

    r = lock(ino, generation, EFS_FLOCK_EX | EFS_FLOCK_NB, 11, 2, -1, NULL);
    printf("owner 11 EX: %u\n", r.status); assert(r.status == EFS_INODE_RPC_OK);
    r = lock(ino, generation, EFS_FLOCK_EX | EFS_FLOCK_NB, 12, 3, -1, NULL);
    printf("owner 12 EX|NB while held: %u\n", r.status); assert(r.status == EFS_INODE_RPC_LOCKED);
    int waiter = -1;
    for (;; first++) { /* the second owner waits while the first holds; NOT_PRIMARY: ask the next member */
        lock(ino, generation, EFS_FLOCK_EX | EFS_FLOCK_WAIT, 12, 4, EFS_FLOCK_WAIT_SUBMIT, &waiter);
        struct pollfd answered = {.fd = waiter, .events = POLLIN};
        if (!poll(&answered, 1, 1000)) break;
        void *early = NULL; unsigned n = 0; uint8_t t = 0;
        assert(!efs_recv_msg(waiter, &t, &early, &n) && n == sizeof(r));
        memcpy(&r, early, sizeof(r)); free(early); close(waiter);
        printf("waiter answered while the lock is held: status=%u proof=%u\n", r.status, (unsigned)r.inode.nlink);
        assert(r.status == EFS_INODE_RPC_NOT_PRIMARY && first < 40);
        usleep(10000);
    }
    r = lock(ino, generation, EFS_FLOCK_UN, 11, 5, -1, NULL);
    printf("owner 11 UN: %u\n", r.status); assert(r.status == EFS_INODE_RPC_OK);
    struct timespec t0; clock_gettime(CLOCK_MONOTONIC, &t0);
    void *got = NULL; unsigned len = 0; uint8_t type = 0;
    efs_set_recv_timeout(waiter, 30000);
    assert(!efs_recv_msg(waiter, &type, &got, &len) && len == sizeof(r));
    memcpy(&r, got, sizeof(r)); free(got); close(waiter);
    printf("waiter answered %.1f ms after the release: %u proof=%u\n", ms_since(&t0), r.status, (unsigned)r.inode.nlink);
    assert(r.status == EFS_INODE_RPC_OK && r.inode.nlink == EFS_FLOCK_WAIT_KNOWN);
    r = lock(ino, generation, EFS_FLOCK_EX | EFS_FLOCK_NB, 11, 6, -1, NULL);
    assert(r.status == EFS_INODE_RPC_LOCKED); /* the waiter holds it now */

    struct efs_msg_inode_getattr get = {0}; get.export_id = 1; get.ino = ino;
    r = call(EFS_MSG_INODE_GETATTR, &get, sizeof(get), 1, NULL); assert(r.status == EFS_INODE_RPC_OK);
    struct efs_msg_inode_unlink un = {0}; un.export_id = 1; un.parent = 1; strcpy(un.name, create.name);
    un.victim = (struct efs_victim){.ino = ino, .generation = r.inode.generation, .revision = r.inode.revision,
                                    .size = r.inode.size, .nlink = r.inode.nlink};
    uint8_t unpacket[sizeof(un) + EFS_OPID_WIRE_LEN];
    memcpy(unpacket, &un, sizeof(un)); identify(unpacket + sizeof(un), 7);
    r = call(EFS_MSG_INODE_UNLINK, unpacket, sizeof(unpacket), 1, NULL); assert(r.status == EFS_INODE_RPC_OK);

    struct efs_msg_inode_hold close_ = {0}; close_.export_id = 1; close_.ino = ino; close_.owner = handle;
    uint8_t hold[sizeof(close_) + EFS_OPID_WIRE_LEN];
    memcpy(hold, &close_, sizeof(close_)); identify(hold + sizeof(close_), 8);
    clock_gettime(CLOCK_MONOTONIC, &t0);
    r = call(EFS_MSG_INODE_HOLD, hold, sizeof(hold), 1, NULL);
    printf("close with a lock held: %u in %.1f ms\n", r.status, ms_since(&t0));
    assert(r.status == EFS_INODE_RPC_OK);
    do { r = call(EFS_MSG_INODE_GETATTR, &get, sizeof(get), 1, NULL); usleep(10000); }
    while (r.status == EFS_INODE_RPC_OK && ms_since(&t0) < 30000);
    printf("file gone: %u after %.1f ms\n", r.status, ms_since(&t0));
    assert(r.status == EFS_INODE_RPC_NOT_FOUND);
    puts("lock, wait, release and close with a lock PASS");
    return 0;
}
