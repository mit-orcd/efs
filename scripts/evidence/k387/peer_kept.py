#!/usr/bin/env python3
"""K387 peer arm, treatment only (scratch, never for merge): members keep connections to each other.

Run after peer_lines.py. Two slots of each pool class are exempt from the idle reap and opened by the heartbeat
probe thread each cycle (a failed open of this kind does not count toward the pool's cooldown); a raft sender with
no connection dials one without waiting for traffic. Line: `k387-peer kept port=P class=C`."""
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
            if (c[k]) {
                if (c[k]->last_ok_ms <= 0)
                    K387("kept port=%u class=%d", (unsigned)port, cls);
                server_peer_conn_release(host, port, c[k]);
            }
    }
}

struct efs_conn *server_peer_conn_get(const char *host, uint16_t port)
{''')
edit('src/server/server_internal.h', '#define server_peer_conn_new(h, p) k387_new(__FILE__, __LINE__, h, p)\n',
     '#define server_peer_conn_new(h, p) k387_new(__FILE__, __LINE__, h, p)\nvoid k387_peer_keep(const char *host, uint16_t port);\n')
edit('src/server/cluster.c', '''    p->ok = send_heartbeat(p->id - 1u, p->addr, p->port) == 0;''', '''    p->ok = send_heartbeat(p->id - 1u, p->addr, p->port) == 0;
    k387_peer_keep(p->addr, p->port); /* within the probe's deadline */''')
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
print('k387 kept peers applied')
