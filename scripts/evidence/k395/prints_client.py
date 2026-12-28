# private, never committed. python3 ../k395cap-diag3.py [pause]
import sys
def sub(p, a, b):
    s = open(p).read(); assert s.count(a) == 1, (p, a, s.count(a)); open(p, 'w').write(s.replace(a, b))
p = 'src/client/node_cache.c'
sub(p, """    if (g_client.node_fail_streak[idx] >= EFS_NODE_DOWN_FAILS)
        g_client.node_down_until_ms[idx] = now + EFS_NODE_DOWN_MS;
    pthread_mutex_unlock(""", """    fprintf(stderr, "K395FAIL idx=%d streak=%d\\n", (int)idx, (int)g_client.node_fail_streak[idx]);
    if (g_client.node_fail_streak[idx] >= EFS_NODE_DOWN_FAILS) {
        g_client.node_down_until_ms[idx] = now + EFS_NODE_DOWN_MS;
        fprintf(stderr, "K395MARK idx=%d by=fail\\n", (int)idx);
    }
    pthread_mutex_unlock(""")
sub(p, """                    if (g_client.node_fail_streak[idx] >= EFS_NODE_DOWN_FAILS &&
                        g_client.node_down_until_ms[idx] <= now) {
""", """                    fprintf(stderr, "K395FAIL idx=%d streak=%d dial\\n", (int)idx, (int)g_client.node_fail_streak[idx]);
                    if (g_client.node_fail_streak[idx] >= EFS_NODE_DOWN_FAILS &&
                        g_client.node_down_until_ms[idx] <= now) {
                        fprintf(stderr, "K395MARK idx=%d by=dial\\n", (int)idx);
""")
if 'pause' in sys.argv:
    sub('src/server/efsd.c', """    close(fd);
    accept_starved_set(STARVED_CAP, "connection cap");
}""", """    close(fd);
    accept_starved_set(STARVED_CAP, "connection cap");
    usleep(10 * 1000); /* K395 proof arm only */
}""")
