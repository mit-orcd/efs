# private count, never committed: peak busy pool slots per member, who held them, and held connections
p='src/client/node_cache.c';s=open(p).read()
a='g_client.conn_busy[idx][free_slot] = 1;'
assert s.count(a)==2
s=s.replace(a,a+' diag_busy(idx, free_slot, __builtin_return_address(0));')
h='''static void *diag_owner[EFS_MAX_NODES][EFS_CLIENT_CONNS_PER_NODE], *diag_at[EFS_MAX_NODES][EFS_CLIENT_CONNS_PER_NODE];
static int diag_peak[EFS_MAX_NODES], diag_held[EFS_MAX_NODES], diag_nat[EFS_MAX_NODES];
static void diag_busy(int idx, int slot, void *who)
{
    diag_owner[idx][slot] = who;
    int busy = 0, held = 0;
    for (int s = 0; s < EFS_CLIENT_CONNS_PER_NODE; s++) {
        busy += !!g_client.conn_busy[idx][s];
        held += g_client.conn[idx][s] != NULL;
    }
    if (held > diag_held[idx]) diag_held[idx] = held;
    if (busy > diag_peak[idx]) {
        diag_peak[idx] = busy;
        diag_nat[idx] = 0;
        for (int s = 0; s < EFS_CLIENT_CONNS_PER_NODE; s++)
            if (g_client.conn_busy[idx][s]) diag_at[idx][diag_nat[idx]++] = diag_owner[idx][s];
    }
}
__attribute__((destructor)) static void diag_dump(void)
{
    for (int i = 0; i < EFS_MAX_NODES; i++) {
        if (!diag_peak[i]) continue;
        fprintf(stderr, "POOL member_idx=%d peak_busy=%d peak_held=%d at_peak:", i, diag_peak[i], diag_held[i]);
        for (int k = 0; k < diag_nat[i]; k++) fprintf(stderr, " %p", diag_at[i][k]);
        fprintf(stderr, "\\n");
    }
}

'''
anchor='static int64_t monotonic_ms(void)'
s=s.replace(anchor,h+anchor,1)
open(p,'w').write(s)
