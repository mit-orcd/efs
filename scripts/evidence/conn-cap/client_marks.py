# Connection-cap trace: run from the root of a throwaway tree (never commit the result): the client logs every
# failed dial and every down mark (only the silent-member mark prints in the product).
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
