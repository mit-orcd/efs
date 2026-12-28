# private, never committed: once a second, per member: conns this mount holds and those with a call on them
p = 'src/client/node_cache.c'
s = open(p).read()
a = 'static void cv_init_monotonic(pthread_cond_t *cv)\n'
assert s.count(a) == 1
s = s.replace(a, '''static void *k502_run(void *arg)
{
    (void)arg;
    for (;;) {
        sleep(1);
        for (int i = 0; i < EFS_MAX_NODES; i++) {
            int held = 0, busy = 0;
            for (int j = 0; j < EFS_CLIENT_CONNS_PER_NODE; j++) {
                held += g_client.conn[i][j] != NULL;
                busy += g_client.conn[i][j] != NULL && g_client.conn_busy[i][j];
            }
            if (held)
                fprintf(stderr, "K502H idx=%d held=%d busy=%d\\n", i, held, busy);
        }
    }
    return NULL;
}
static void k502_start(void) /* after the mount's fork: from the first checkout of this process */
{
    static pid_t mine;
    pthread_t t;
    if (__atomic_exchange_n(&mine, getpid(), __ATOMIC_SEQ_CST) != getpid() && !pthread_create(&t, NULL, k502_run, NULL))
        pthread_detach(t);
}
''' + a)
b = 'g_client.conn_busy[idx][free_slot] = 1;\n'
assert s.count(b) == 2
s = s.replace(b, b.rstrip('\n') + ' k502_start();\n')
open(p, 'w').write(s)
