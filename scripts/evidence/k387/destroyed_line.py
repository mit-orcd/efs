#!/usr/bin/env python3
"""K387 scratch (never for merge): a line for every connection the mount destroys, with the site and errno.

Run at a tree root, after probe_only.py and kept_request.py where those are used, so their sites are covered too.
`k387-destroy line=L node=I slot=S fd=F errno=E n=C`: L is the source line in the patched node_cache.c, I and S the pool
index and slot that held it (-1 -1: not in the pool; slot 0 is kept_request.py's). The first 2000 per mount, then every
100th. At each pool checkout deadline: `k387-pool node=N held=H busy=B slot0=gone|idle|busy`, counts under the lock."""
import re
from pathlib import Path

p = Path('src/client/node_cache.c')
s = p.read_text()
s, n = re.subn(r'efs_conn_destroy\(([^;]*)\);', r'k387_destroyed(__LINE__, \1);', s)
assert n >= 10, n
helper = '''
static void k387_destroyed(int line, struct efs_conn *c)
{
    static unsigned count;
    int e = errno;
    if (c) {
        unsigned k = __atomic_add_fetch(&count, 1, __ATOMIC_RELAXED);
        int node = -1, slot = -1; /* racy read of the table: a scratch diagnostic */
        for (int i = 0; i < EFS_MAX_NODES && node < 0; i++)
            for (int j = 0; j < EFS_CLIENT_CONNS_PER_NODE; j++)
                if (g_client.conn[i][j] == c) {
                    node = i;
                    slot = j;
                    break;
                }
        if (k <= 2000 || !(k % 100))
            efs_telemetry_log(0, "k387-destroy line=%d node=%d slot=%d fd=%d errno=%d n=%u\\n", line, node, slot, c->fd, e, k);
    }
    efs_conn_destroy(c);
}
'''
i = s.index('static void conn_reap_idle_locked(')
s = s[:i] + '#include <errno.h>\n#include "efs/telemetry.h"\n#include "efs/network.h"\n' + helper + s[i:]
a = """                pthread_mutex_unlock(&g_client.conn_lock[idx]);
                if (k < 10 || (k % 100) == 0)"""
assert s.count(a) == 1
s = s.replace(a, """                {
                    int held = 0, busy = 0;
                    for (int j = 0; j < n; j++) {
                        held += g_client.conn[idx][j] != NULL;
                        busy += g_client.conn_busy[idx][j] != 0;
                    }
                    efs_telemetry_log(0, "k387-pool node=%u held=%d busy=%d slot0=%s\\n", (unsigned)node_id, held, busy,
                                      g_client.conn_busy[idx][0] ? "busy" : g_client.conn[idx][0] ? "idle" : "gone");
                }
""" + a)
h = s.rindex('#include ', 0, s.index('k387_destroyed('))
h = s.index('\n', h) + 1
s = s[:h] + 'static void k387_destroyed(int line, struct efs_conn *c);\n' + s[h:]
p.write_text(s)
print(f'destroy line at {n} sites')
