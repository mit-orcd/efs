/* No sockets. The real join skips self, misses the first peer, then
 * receives an in-memory HELLO_ACK. Only the peer and Raft inputs are fixed.
 * Run only in the fresh private directory made by d173_boundary.py. */
#include "storage_port.h"
#include "efs/telemetry.h"
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

#ifdef NDEBUG
#error The D173 test requires assertions
#endif

static struct efsd_server s;
static struct efs_conn peer;
static unsigned attempts, replies, releases;

void efs_telemetry_log(int critical, const char *fmt, ...)
{
    (void)critical;
    (void)fmt;
}

uint64_t server_member_identity(uint64_t *cluster, int *formed)
{
    *cluster = 19;
    *formed = 1;
    return 42;
}

uint32_t server_member_filter(struct efs_node *nodes, uint32_t count)
{
    assert(nodes == s.nodes && count == 3);
    return count;
}

struct efs_conn *server_peer_conn_get(const char *host, uint16_t port)
{
    /* The join must release s.lock before contacting either peer. */
    assert(!pthread_mutex_trylock(&s.lock));
    assert(!pthread_mutex_unlock(&s.lock));
    assert(!strcmp(host, "127.0.0.1"));
    assert(attempts < 2 && port == 24202 + attempts);
    return ++attempts == 1 ? NULL : &peer;
}

void server_peer_conn_drop(const char *host, uint16_t port, struct efs_conn *conn)
{
    (void)host;
    (void)port;
    (void)conn;
    abort();
}

void server_peer_conn_release(const char *host, uint16_t port, struct efs_conn *conn)
{
    assert(!strcmp(host, "127.0.0.1") && port == 24203 && conn == &peer);
    releases++;
}

int efs_conn_send_msg(struct efs_conn *conn, uint8_t type, const void *payload, uint32_t len)
{
    const struct efs_msg_hello *hello = payload;
    assert(conn == &peer && type == EFS_MSG_HELLO && len == sizeof(*hello));
    assert(hello->mode == EFS_MEMBER_MODE_METADATA && hello->node_id == 1);
    assert(hello->token == 42 && hello->cluster == 19 && hello->port == 24201);
    return 0;
}

int efs_conn_recv_msg(struct efs_conn *conn, uint8_t *type, void **payload, uint32_t *len)
{
    struct efs_msg_hello_ack *ack = calloc(1, sizeof(*ack));
    assert(conn == &peer && ack && !replies);
    ack->mode = EFS_MEMBER_MODE_METADATA;
    ack->assigned_id = 1;
    ack->node_count = 3;
    ack->epoch = 11;
    memcpy(ack->nodes, s.nodes, sizeof(s.nodes));
    /* A peer's stale idea of us must lose, its fresh peer record must win. */
    ack->nodes[0].token = 13;
    ack->nodes[0].port = 24209;
    ack->nodes[0].used = 77;
    ack->nodes[1].token = 55;
    *type = EFS_MSG_HELLO_ACK;
    *payload = ack;
    *len = sizeof(*ack);
    replies++;
    return 0;
}

int64_t server_raft_host_ledger_count(unsigned gi, int kind)
{
    assert(gi < 2 && !kind);
    return gi ? -1 : 17;
}

void server_raft_host_expiry_status(struct efs_expiry_status *out)
{
    memset(out, 0, sizeof(*out));
    out->available = 1;
    out->namespace_bytes = 999;
}

static void load_table(void)
{
    memset(s.nodes, 0, sizeof(s.nodes));
    s.node_count = 0;
    server_load_nodes(&s);
    assert(s.node_count == 3 && s.nodes[0].id == 1 && s.nodes[1].id == 2 && s.nodes[2].id == 3);
    assert(s.nodes[0].port == 24201 && s.nodes[0].token == 42 && s.nodes[0].used == 31);
    assert(!s.nodes[1].hb_fail_streak && !s.nodes[1].down_until_ms);
}

static void check_nodes(void)
{
    s.id = 1;
    s.port = 24201;
    strcpy(s.addr, "127.0.0.1");
    s.mstore.token = 42;
    s.member_mode = EFS_MEMBER_MODE_METADATA;
    assert(!mkdir("seed", 0700));
    strcpy(s.meta_storage, "seed");
    char paths[32];
    s.storage_path_count = 2;
    strcpy(s.storage_paths[0], "seed/one");
    strcpy(s.storage_paths[1], "seed/two");
    server_format_storage_paths(&s, paths, sizeof(paths));
    assert(!strcmp(paths, "seed/one,seed/two"));
    s.storage_path_count = 0;

    pthread_mutex_lock(&s.lock);
    struct efs_node *self = server_local_node(&s);
    assert(self == &s.nodes[0] && self->port == 24201);
    self->used = 31;
    s.nodes[1] = (struct efs_node){.id=2, .addr="127.0.0.1", .port=24202, .token=44,
                                   .hb_fail_streak=7, .down_until_ms=99};
    s.nodes[2] = (struct efs_node){.id=3, .addr="127.0.0.1", .port=24203};
    s.nodes[3] = s.nodes[1];
    s.nodes[3].token = 45;
    s.node_count = 5; /* A duplicate and a null slot. */
    server_dedupe_nodes_locked(&s);
    assert(s.node_count == 3 && s.nodes[1].token == 44);
    pthread_mutex_unlock(&s.lock);
    server_sync_local_membership(&s);

    /* The shared node table still mirrors to both roots in full mode.
     * Simulate a missing first root without removing either copy. */
    s.member_mode = EFS_MEMBER_MODE_FULL;
    s.storage_path_count = 2;
    server_save_nodes(&s);
    assert(!access("seed/one/meta/cluster_nodes.bin", R_OK));
    assert(!access("seed/two/meta/cluster_nodes.bin", R_OK));
    assert(access("seed/mdraft/cluster_nodes.bin", F_OK) == -1);
    strcpy(s.storage_paths[0], "seed/absent");
    load_table();
    assert(s.nodes[1].token == 44);
    s.member_mode = EFS_MEMBER_MODE_METADATA;
    s.storage_path_count = 0;

    pthread_mutex_lock(&s.lock);
    server_nodes_mark_dirty(&s);
    assert(s.nodes_dirty);
    pthread_mutex_unlock(&s.lock);
    server_nodes_flush_dirty(&s);
    assert(!s.nodes_dirty && !access("seed/mdraft/cluster_nodes.bin", R_OK));
    load_table();
    assert(s.nodes[1].token == 44);
    assert(server_rejoin_cluster(&s) == -1 && !attempts);
    s.running = 1;
    assert(!server_rejoin_cluster(&s));
    assert(attempts == 2 && replies == 1 && releases == 1 && s.epoch == 11);
    load_table();
    assert(s.nodes[1].token == 55);
}

static void *refresh(void *unused)
{
    (void)unused;
    for (int i = 0; i < 100; ++i)
        server_sync_local_membership(&s);
    return NULL;
}

static void check_status(void)
{
    struct efs_reclaim_status reclaim, zero;
    memset(&reclaim, 0xa5, sizeof(reclaim));
    memset(&zero, 0, sizeof(zero));
    server_reclaim_status(&s, &reclaim);
    assert(!memcmp(&reclaim, &zero, sizeof(zero)));
    s.gc_pending[1] = 23;
    s.gc_passes = 12;
    pthread_t thread;
    assert(!pthread_create(&thread, NULL, refresh, NULL));
    for (int i = 0; i < 100; ++i) {
        struct efs_msg_gc_status_reply out;
        server_gc_status(&s, &out);
        assert(out.version == 6 && out.node_id == 1 && out.passes == 12);
        assert(out.data_usage_bytes == 31 && out.pending[0] == 17 && out.pending[1] == 23);
        assert(out.expiry.available && out.expiry.namespace_bytes == 999);
        assert(!memcmp(&out.reclaim, &zero, sizeof(zero)));
    }
    assert(!pthread_join(thread, NULL));
}

int main(void)
{
    assert(!pthread_mutex_init(&s.lock, NULL));
    check_nodes();
    check_status();
    const uint8_t uuid[16] = {1};
    assert(server_put_session_fence(&s, uuid, 1) == EFS_OK);
    assert(server_put_session_fence(&s, NULL, 1) == EFS_ERR_INVAL);
    assert(server_put_session_fence(&s, uuid, 0) == EFS_ERR_INVAL);
    assert(server_put_sync_stop(&s) == EFS_OK);
    assert(!pthread_mutex_destroy(&s.lock));
    puts("D173 offline boundary PASS");
    return 0;
}
