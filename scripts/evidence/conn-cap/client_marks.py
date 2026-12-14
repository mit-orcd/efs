# Connection-cap trace: run from the root of a throwaway tree (never commit the result): the client and the member
# log every failed dial and the client every down mark (only the silent-member mark prints in the product).
import pathlib
p = pathlib.Path('src/client/node_cache.c'); s = p.read_text()
def rep(a, b):
    global s
    assert s.count(a) == 1, a
    s = s.replace(a, b)
rep('''        g_client.node_down_until_ms[idx] = now + EFS_NODE_DOWN_MS;
    pthread_mutex_unlock(&g_client.conn_lock[idx]);
}''', '''        g_client.node_down_until_ms[idx] = now + EFS_NODE_DOWN_MS,
        cap_mark_log(idx, node_id, "rpc");
    pthread_mutex_unlock(&g_client.conn_lock[idx]);
}''')
rep('''                        g_client.node_down_until_ms[idx] = now + EFS_NODE_DOWN_MS;
                        /* K106: marked by silence''', '''                        g_client.node_down_until_ms[idx] = now + EFS_NODE_DOWN_MS;
                        cap_mark_log(idx, node_id, "dial");
                        /* K106: marked by silence''')
rep('''                pthread_cond_signal(&g_client.conn_cv[idx]);
                pthread_mutex_unlock(&g_client.conn_lock[idx]);
                if (newly || waits)''', '''                fprintf(stderr, "cap-dial-failed node=%u streak=%d silent=%d fd=%d\\n", (unsigned)node_id,
                        g_client.node_fail_streak[idx], silent, fd >= 0);
                pthread_cond_signal(&g_client.conn_cv[idx]);
                pthread_mutex_unlock(&g_client.conn_lock[idx]);
                if (newly || waits)''')
p.write_text(s)

p = pathlib.Path('src/server/peer_pool.c'); s = p.read_text()
rep('''    struct efs_conn *nc = peer_setup(host, port, ar);
    efs_net_set_deadline_ms(caller_dl);''', '''    struct efs_conn *nc = peer_setup(host, port, ar);
    efs_net_set_deadline_ms(caller_dl);
    if (!nc)
        efs_telemetry_log(0, "cap-peer-dial-failed %s:%u\\n", host, (unsigned)port);''')
p.write_text(s)

p = pathlib.Path('src/client/node_cache.c'); s = p.read_text()
rep('''void efs_client_node_note_fail(efs_node_id_t node_id)
{''', '''/* conn_lock[idx] held: what this mount still holds for the member it is marking down. */
static void cap_mark_log(int idx, efs_node_id_t node_id, const char *by)
{
    int held = 0, busy = 0;
    for (int s = 0; s < EFS_CLIENT_CONNS_PER_NODE; s++)
        if (g_client.conn[idx][s])
            held++, busy += !!g_client.conn_busy[idx][s];
    int64_t at = __atomic_load_n(&g_client.node_reply_ms[idx], __ATOMIC_RELAXED);
    fprintf(stderr, "cap-down-mark node=%u by=%s held=%d busy=%d reply_age_ms=%lld\\n", (unsigned)node_id, by, held,
            busy, at ? (long long)(monotonic_ms() - at) : -1LL);
}

void efs_client_node_note_fail(efs_node_id_t node_id)
{''')
rep('''            g_client.conn[idx][free_slot] = nc;
''', '''            g_client.conn[idx][free_slot] = nc;
            fprintf(stderr, "cap-dial-ok node=%u\\n", (unsigned)node_id);
''')
rep('''    for (int s = 0; s < n; s++) {
        if (g_client.conn_busy[idx][s])
            continue;
        if (g_client.conn[idx][s]) {
            efs_conn_destroy(g_client.conn[idx][s]);
            g_client.conn[idx][s] = NULL;
        }
    }
    pthread_cond_broadcast''', '''    int dropped = 0;
    for (int s = 0; s < n; s++) {
        if (g_client.conn_busy[idx][s])
            continue;
        if (g_client.conn[idx][s]) {
            efs_conn_destroy(g_client.conn[idx][s]);
            g_client.conn[idx][s] = NULL;
            dropped++;
        }
    }
    if (dropped)
        fprintf(stderr, "cap-invalidate node=%u dropped=%d\\n", (unsigned)node_id, dropped);
    pthread_cond_broadcast''')
p.write_text(s)

p = pathlib.Path('src/server/efsd.c'); s = p.read_text()
rep('''        if (live > EFS_SERVER_MAX_CONNS) {
''', '''        if (live > EFS_SERVER_MAX_CONNS) {
            static time_t cap_sec;
            static unsigned cap_n;
            if (time(NULL) != cap_sec) {
                if (cap_n)
                    efs_telemetry_log(0, "cap-refused second=%ld n=%u\\\\n", (long)cap_sec, cap_n);
                cap_sec = time(NULL);
                cap_n = 0;
            }
            cap_n++;
''')
p.write_text(s)

p = pathlib.Path('src/client/node_cache.c'); s = p.read_text()
rep('''    if (g_client.node_fail_streak[idx] < 1000)
        g_client.node_fail_streak[idx]++;
    if (g_client.node_fail_streak[idx] >= EFS_NODE_DOWN_FAILS)''', '''    if (g_client.node_fail_streak[idx] < 1000)
        g_client.node_fail_streak[idx]++;
    /* caller = offset from this function: addr2line -e efs-fuse <nm address of it + offset> */
    fprintf(stderr, "cap-note-fail node=%u streak=%d caller=%ld\\n", (unsigned)node_id, g_client.node_fail_streak[idx],
            (long)((char *)__builtin_return_address(0) - (char *)efs_client_node_note_fail));
    if (g_client.node_fail_streak[idx] >= EFS_NODE_DOWN_FAILS)''')
p.write_text(s)
