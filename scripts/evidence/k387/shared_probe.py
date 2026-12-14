#!/usr/bin/env python3
"""K387 one-connection arm (scratch, never for merge): the probe is asked on the kept request connection.

Run after probe_only.py and kept_request.py. There is no separate probe connection: HEARTBEAT goes on pool slot 0
when no request holds it. A slot that owes an ACK stays checked out until the ACK is read, so a late reply never
meets a request. Lines: `k387-share-busy node=N n=K` (slot 0 was in use at an ask; first 100, then every 100th),
`k387-lost node=N why=recv|send` (the kept connection was destroyed by the probe)."""
from pathlib import Path

p = Path('src/client/node_cache.c')
s = p.read_text()
i, j = s.index('static void kp_drop(int idx)'), s.index('static void kp_said(')
assert s.count('static void kp_drop(int idx)') == 1 and s.count('static void kp_said(') == 1

SHARED = r'''static struct efs_conn *sh[EFS_MAX_NODES]; /* slot 0 while the probe owes its ACK; kp_mu */

static uint64_t kp_bound(void)
{
    uint64_t previous = efs_client_rpc_deadline_ms();
    efs_client_rpc_set_deadline_ms((uint64_t)monotonic_ms() + 1000);
    return previous;
}

static void sh_lost(int idx, const char *why)
{
    fprintf(stderr, "k387-lost node=%u why=%s\n", (unsigned)g_client.nodes[idx].id, why);
    efs_client_conn_drop(g_client.nodes[idx].id, sh[idx]);
    sh[idx] = NULL;
}

/* kp_mu held: read the owed ACK if it is there, waiting up to wait_ms; then hand slot 0 back. */
static void kp_drain(int idx, int wait_ms)
{
    if (!sh[idx])
        return;
    struct pollfd p = {.fd = sh[idx]->fd, .events = POLLIN};
    if (poll(&p, 1, wait_ms) <= 0)
        return;
    uint8_t type = 0;
    void *reply = NULL;
    uint32_t len = 0;
    uint64_t previous = kp_bound();
    int ok = efs_conn_recv_msg(sh[idx], &type, &reply, &len) == 0 && type == EFS_MSG_HEARTBEAT_ACK;
    efs_client_rpc_set_deadline_ms(previous);
    free(reply);
    if (!ok) {
        sh_lost(idx, "recv");
        return;
    }
    kp_acked[idx] = kp_sent[idx][0];
    efs_client_conn_release(g_client.nodes[idx].id, sh[idx]);
    sh[idx] = NULL;
}

/* Reached after every successful dial: a heartbeat sent at its start must not keep slot 0. */
static void kp_open(int idx)
{
    pthread_mutex_lock(&kp_mu[idx]);
    kp_drain(idx, 100);
    pthread_mutex_unlock(&kp_mu[idx]);
}

static void kp_ask(int idx)
{
    pthread_mutex_lock(&kp_mu[idx]);
    kp_drain(idx, 0);
    kp_since = monotonic_ms();
    if (!sh[idx]) {
        int busy = 0;
        pthread_mutex_lock(&g_client.conn_lock[idx]);
        struct efs_conn *c = g_client.conn[idx][0];
        if (c && !(busy = g_client.conn_busy[idx][0]))
            g_client.conn_busy[idx][0] = 1;
        pthread_mutex_unlock(&g_client.conn_lock[idx]);
        if (busy) {
            static unsigned n;
            unsigned k = __atomic_add_fetch(&n, 1, __ATOMIC_RELAXED);
            if (k <= 100 || !(k % 100))
                fprintf(stderr, "k387-share-busy node=%u n=%u\n", (unsigned)g_client.nodes[idx].id, k);
        } else if (c) {
            sh[idx] = c;
            uint64_t previous = kp_bound();
            int rc = efs_conn_send_msg(c, EFS_MSG_HEARTBEAT, NULL, 0);
            efs_client_rpc_set_deadline_ms(previous);
            if (rc != 0)
                sh_lost(idx, "send");
            else
                kp_sent[idx][0] = kp_since;
        }
    }
    pthread_mutex_unlock(&kp_mu[idx]);
}

/* 1 answered, 0 not, -1 no kept connection. */
static int kp_collect(int idx, int wait_ms)
{
    int64_t end = monotonic_ms() + (wait_ms < 0 ? 0 : wait_ms);
    pthread_mutex_lock(&kp_mu[idx]);
    kp_drain(idx, 0);
    while (sh[idx] && kp_acked[idx] < kp_since) {
        int64_t left = end - monotonic_ms();
        if (left <= 0)
            break;
        kp_drain(idx, (int)left);
    }
    int r = kp_acked[idx] >= kp_since ? 1 : __atomic_load_n(&g_client.conn[idx][0], __ATOMIC_RELAXED) ? 0 : -1;
    if (r == 1)
        __atomic_store_n(&g_client.node_reply_ms[idx], monotonic_ms(), __ATOMIC_RELAXED);
    pthread_mutex_unlock(&kp_mu[idx]);
    return r;
}

'''
p.write_text(s[:i] + SHARED + s[j:])
print('k387 shared-probe patch applied')
