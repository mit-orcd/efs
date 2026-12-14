#!/usr/bin/env python3
"""K387 proof 1 arm c (scratch, never for merge): the probe plus one kept request connection per member.

Run after probe_only.py. Pool slot 0 is dialled for every member at the mount's first checkout and is
exempt from the idle reap, efs_client_conn_invalidate_node and the idle flush of efs_client_conn_drop.
A dead one is still destroyed; the next dial refills slot 0. Lines: `k387-req node=N ok=0|1`."""
from pathlib import Path

p = Path('src/client/node_cache.c')
s = p.read_text()


def rep(old, new, count=1):
    global s
    assert s.count(old) == count, (s.count(old), old)
    s = s.replace(old, new)


rep('''        if (!c || g_client.conn_busy[idx][s] || !c->last_ok_ms ||''',
    '''        if (!s || !c || g_client.conn_busy[idx][s] || !c->last_ok_ms ||''')

start = s.index('void efs_client_conn_invalidate_node(efs_node_id_t node_id)')
end = s.index('/* Destroys this conn only;', start)
body = s[start:end]
assert body.count('for (int s = 0; s < n; s++) {') == 1
s = s[:start] + body.replace('for (int s = 0; s < n; s++) {', 'for (int s = 1; s < n; s++) {') + s[end:]

rep('''    for (int i = 0; i < n; i++) {
        if (g_client.conn_busy[idx][i])''', '''    for (int i = 1; i < n; i++) {
        if (g_client.conn_busy[idx][i])''')

rep('''struct efs_conn *efs_client_conn_get(efs_node_id_t node_id)
{''', '''/* K387 scratch: the kept request connection, pool slot 0. */
static void kr_open(int idx)
{
    uint64_t previous = efs_client_rpc_deadline_ms();
    efs_client_rpc_set_deadline_ms((uint64_t)monotonic_ms() + 5000);
    int fd = efs_connect_tcp(g_client.nodes[idx].addr, g_client.nodes[idx].port);
    struct efs_conn *c = fd >= 0 ? efs_conn_wrap_tcp(fd, 0) : NULL;
    if (fd >= 0 && !c)
        close(fd);
    if (c) {
        efs_set_recv_timeout(fd, EFS_IO_TIMEOUT_MS);
        efs_set_send_timeout(fd, EFS_IO_TIMEOUT_MS);
        if (efs_conn_declare(c) != EFS_OK) {
            efs_conn_destroy(c);
            c = NULL;
        }
    }
    efs_client_rpc_set_deadline_ms(previous);
    int ok = 0;
    pthread_mutex_lock(&g_client.conn_lock[idx]);
    if (c && !g_client.conn[idx][0] && !g_client.conn_busy[idx][0]) {
        g_client.conn[idx][0] = c;
        efs_conn_bind_gen(c, &g_client.conn_gen[idx][0]);
        efs_conn_note_ok(c);
        ok = 1;
    } else if (c) {
        efs_conn_destroy(c);
    }
    pthread_mutex_unlock(&g_client.conn_lock[idx]);
    fprintf(stderr, "k387-req node=%u ok=%d\\n", (unsigned)g_client.nodes[idx].id, ok);
}

struct efs_conn *efs_client_conn_get(efs_node_id_t node_id)
{''')

rep('''        if (!__sync_fetch_and_or(&kp_tried[i], 1))
            kp_open((int)i);''', '''        if (!__sync_fetch_and_or(&kp_tried[i], 1)) {
            kp_open((int)i);
            kr_open((int)i);
        }''')
p.write_text(s)
print('k387 kept-request patch applied')
