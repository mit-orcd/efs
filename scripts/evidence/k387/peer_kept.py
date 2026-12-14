#!/usr/bin/env python3
"""K387 peer arm, treatment only (scratch, never for merge): members keep connections to each other.

Run after peer_lines.py. Two slots of each pool class are exempt from the idle reap and opened by the heartbeat
probe thread each cycle (a failed open of this kind does not count toward the pool's cooldown); every raft sender is
started as soon as the member is known and one with no connection dials without waiting for traffic. Its opens show as `k387-peer pooldialed`."""
from pathlib import Path


def edit(path, old, new, count=1):
    p = Path(path)
    s = p.read_text()
    assert s.count(old) == count, (path, old, s.count(old))
    p.write_text(s.replace(old, new))


P = 'src/server/peer_pool.c'
edit(P, '''        if (!c || p->busy[s] || c->last_ok_ms <= 0 ||''', '''        if (!c || p->busy[s] || c->last_ok_ms <= 0 ||
            s < 2 || (s >= EFS_PEER_DATA_CONNS && s < EFS_PEER_DATA_CONNS + 2) ||
            (s >= EFS_PEER_DATA_CONNS + EFS_PEER_READ_CONNS && s < EFS_PEER_DATA_CONNS + EFS_PEER_READ_CONNS + 2) ||''')
edit(P, '''struct efs_conn *server_peer_conn_get(const char *host, uint16_t port)
{''', '''static int k387_arm(int fd, void *ctx) { (void)fd; (void)ctx; return 0; }
static void k387_disarm(void *ctx) { (void)ctx; }
void k387_peer_keep(const char *host, uint16_t port)
{
    static const int cut = 1; /* K205: a cut dial says nothing about the peer */
    static const struct server_peer_arm quiet = {k387_arm, k387_disarm, NULL, &cut};
    for (int cls = 0; cls < PEER_CLASSES; cls++) {
        struct efs_conn *c[2];
        for (int k = 0; k < 2; k++)
            c[k] = peer_conn_get(host, port, cls, &quiet);
        for (int k = 0; k < 2; k++)
            if (c[k])
                server_peer_conn_release(host, port, c[k]);
    }
}

struct efs_conn *server_peer_conn_get(const char *host, uint16_t port)
{''')
edit('src/server/server_internal.h', '#define server_peer_conn_new(h, p) k387_new(__FILE__, __LINE__, h, p)\n',
     '#define server_peer_conn_new(h, p) k387_new(__FILE__, __LINE__, h, p)\nvoid k387_peer_keep(const char *host, uint16_t port);\n')
edit('src/server/cluster.c', '''    p->ok = send_heartbeat(p->id - 1u, p->addr, p->port) == 0;''', '''    p->ok = send_heartbeat(p->id - 1u, p->addr, p->port) == 0;
    k387_peer_keep(p->addr, p->port); /* within the probe's deadline */''')
# The tests starve a cluster a few seconds old: until every member has answered once, a cycle every 200 ms.
C = 'src/server/cluster.c'
edit(C, 'static struct hb_peer hb_peer[EFS_MAX_NODES + 1]; /* by node id, under s->lock */',
     'static struct hb_peer hb_peer[EFS_MAX_NODES + 1]; /* by node id, under s->lock */\nstatic int k387_unmet = 1;')
edit(C, 'return stop_wait(s, &s->heartbeat_lock, &s->heartbeat_wake, EFS_HEARTBEAT_MS, "heartbeat");',
     'return stop_wait(s, &s->heartbeat_lock, &s->heartbeat_wake, k387_unmet ? 200 : EFS_HEARTBEAT_MS, "heartbeat");')
edit(C, '''                hb_probe_run(&probe[k]);
        }''', '''                hb_probe_run(&probe[k]);
        }
        {
            static uint32_t met; /* one bit per node id */
            uint32_t want = 0;
            for (uint32_t k = 0; k < np; k++) {
                want |= 1u << (probe[k].id - 1u);
                if (probe[k].ok)
                    met |= 1u << (probe[k].id - 1u);
            }
            k387_unmet = !np || (want & ~met) != 0;
        }''')
edit('src/server/raft_host.c', '''            (void)pthread_cond_timedwait(&tx->cv, &h->outbox_mu, &end);
        }
        if (!h->tx_running) {''', '''            (void)pthread_cond_timedwait(&tx->cv, &h->outbox_mu, &end);
            if (!tx->conn)
                break; /* K387 scratch: open the link without traffic */
        }
        if (!h->tx_running) {''')
edit('src/server/raft_host.c', '''        pc = tx->conn;
        if (!pc) {''', '''        pc = tx->conn;
        if (pc && !n)
            continue;
        if (!pc) {''')
# A sender thread is otherwise created by the first message to that member: start them all once the address is known.
edit('src/server/raft_host.c', '''        host_beat_progress(h);
        pthread_mutex_lock(&h->mu);''', '''        host_beat_progress(h);
        static uint64_t k387_us;
        if (efs_batch_obs_now_us() - k387_us >= 100000) {
            k387_us = efs_batch_obs_now_us();
            for (int k = 0; k < EFS_RAFT_MAX_PEERS; k++) {
                struct host_outbox *tx = &h->tx[k];
                char a[64];
                uint16_t pt;
                if (tx->started || k == (int)h->s->id - 1 || peer_addr(h, k, a, sizeof(a), &pt) != 0)
                    continue;
                pthread_mutex_lock(&h->outbox_mu);
                if (!tx->started && efsd_pthread_create(&tx->tid, host_sender, tx) == 0)
                    tx->started = 1;
                pthread_mutex_unlock(&h->outbox_mu);
            }
        }
        pthread_mutex_lock(&h->mu);''')
print('k387 kept peers applied')
