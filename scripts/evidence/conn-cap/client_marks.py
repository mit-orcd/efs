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
        fprintf(stderr, "cap-down-mark node=%u by=rpc\\n", (unsigned)node_id);
    pthread_mutex_unlock(&g_client.conn_lock[idx]);
}''')
rep('''                        g_client.node_down_until_ms[idx] = now + EFS_NODE_DOWN_MS;
                        /* K106: marked by silence''', '''                        g_client.node_down_until_ms[idx] = now + EFS_NODE_DOWN_MS;
                        fprintf(stderr, "cap-down-mark node=%u by=dial\\n", (unsigned)node_id);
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
