#!/usr/bin/env python3
"""K387 peer arm, both arms (scratch, never for merge): a line at every place a member loses or fails to open a
connection to a member, and on the mount one for the member that answered BUSY to a chunk PUT. Each site prints its
first 100 and then every 100th, with its running count. Run in a clean tree after probe_only.py."""
from pathlib import Path


def edit(path, old, new, count=1):
    p = Path(path)
    s = p.read_text()
    assert s.count(old) == count, (path, old, s.count(old))
    p.write_text(s.replace(old, new))


H = 'src/server/server_internal.h'
edit(H, '#include <time.h>\n', '''#include <time.h>
#include <errno.h>
#include "efs/telemetry.h"
/* K387 scratch */
#define K387(fmt, ...) do { static unsigned n_; unsigned k_ = __atomic_add_fetch(&n_, 1, __ATOMIC_RELAXED); \\
    if (k_ <= 100 || !(k_ % 100)) efs_telemetry_log(0, "k387-peer " fmt " n=%u\\n", __VA_ARGS__, k_); } while (0)
''')
edit(H, 'void server_peer_conn_drop(const char *host, uint16_t port, struct efs_conn *c);\n',
     '''void server_peer_conn_drop(const char *host, uint16_t port, struct efs_conn *c);
#define server_peer_conn_drop(h, p, c) do { if (c) K387("drop %s:%d port=%u errno=%d", __FILE__, __LINE__, \\
    (unsigned)(p), errno); (server_peer_conn_drop)(h, p, c); } while (0)
static inline struct efs_conn *k387_new(const char *f, int l, const char *h, uint16_t p)
{
    struct efs_conn *c = (server_peer_conn_new)(h, p);
    if (!c)
        K387("newfail %s:%d port=%u errno=%d", f, l, (unsigned)p, errno);
    else
        K387("new %s:%d port=%u", f, l, (unsigned)p);
    return c;
}
#define server_peer_conn_new(h, p) k387_new(__FILE__, __LINE__, h, p)
''')

P = 'src/server/peer_pool.c'
edit(P, 'struct efs_conn *server_peer_conn_new(const char *host, uint16_t port)\n{',
     'struct efs_conn *(server_peer_conn_new)(const char *host, uint16_t port)\n{')
edit(P, 'void server_peer_conn_drop(const char *host, uint16_t port, struct efs_conn *c)\n{',
     'void (server_peer_conn_drop)(const char *host, uint16_t port, struct efs_conn *c)\n{')
edit(P, '''        efs_conn_destroy(c);
        p->conn[s] = NULL;
    }''', '''        K387("reap port=%u slot=%d", (unsigned)p->port, s);
        efs_conn_destroy(c);
        p->conn[s] = NULL;
    }''')
edit(P, '''            if (!nc) {
                pthread_mutex_lock(&p->lock);''', '''            if (!nc) {
                K387("pooldialfail port=%u class=%d", (unsigned)pt, cls);
                pthread_mutex_lock(&p->lock);''')
edit(P, '''            p->fail_streak = 0;
            p->down_until_ms = 0;
            pthread_mutex_unlock(&p->lock);
            return nc;''', '''            p->fail_streak = 0;
            p->down_until_ms = 0;
            K387("pooldialed port=%u class=%d", (unsigned)p->port, cls);
            pthread_mutex_unlock(&p->lock);
            return nc;''')
edit(P, '''            efs_conn_peer_closed(c)) {
            p->conn[free_s] = NULL;''', '''            efs_conn_peer_closed(c)) {
            K387("closed port=%u slot=%d", (unsigned)p->port, free_s);
            p->conn[free_s] = NULL;''')

edit('src/server/cluster.c', '''    if (slot < EFS_MAX_NODES && hb_conn[slot]) {
        efs_conn_destroy(hb_conn[slot]);''', '''    if (slot < EFS_MAX_NODES && hb_conn[slot]) {
        K387("hbdrop node=%u errno=%d", slot + 1, errno);
        efs_conn_destroy(hb_conn[slot]);''')
edit('src/server/raft_host.c', '''            efs_conn_destroy(pc);
            tx->conn = NULL;''', '''            K387("raftdrop node=%d errno=%d", (int)tx->peer, errno);
            efs_conn_destroy(pc);
            tx->conn = NULL;''')

edit('src/client/write.c', '''        efs_diag_upload(ino, "busy-answer");''', '''        efs_diag_upload(ino, "busy-answer");
        static unsigned k387_busy;
        unsigned k = __atomic_add_fetch(&k387_busy, 1, __ATOMIC_RELAXED);
        if (k <= 200 || !(k % 100))
            fprintf(stderr, "k387-busy what=put node=%u ino=%llu n=%u\\n", (unsigned)nid, (unsigned long long)ino, k);''')
print('k387 peer lines applied')
