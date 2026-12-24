# private count, never committed: per caller, checkouts and the time each queued checkout waited for a pool slot
p='src/client/node_cache.c';s=open(p).read()
def one(a,b,n=1):
    global s
    assert s.count(a)==n,(a,s.count(a)); s=s.replace(a,b)
one('        waited = 1;\n','        waited = 1;\n            if (!pw_from) pw_from = pw_us();\n')
one('g_client.conn_busy[idx][free_slot] = 1;','g_client.conn_busy[idx][free_slot] = 1; if (pw_from && !pw_to) pw_to = pw_us();',2)
one('struct efs_conn *efs_client_conn_get(efs_node_id_t node_id)\n{','static struct efs_conn *pw_get(efs_node_id_t node_id)\n{')
i=s.index('static struct efs_conn *pw_get(');j=s.index('\n}\n',i)+3
s=s[:j]+'''
struct efs_conn *efs_client_conn_get(efs_node_id_t node_id)
{
    pw_from = pw_to = 0;
    struct efs_conn *c = pw_get(node_id);
    void *who = __builtin_return_address(0);
    for (int i = 0; i < PW_N; i++) {
        void *have = __atomic_load_n(&pw_who[i], __ATOMIC_ACQUIRE), *none = NULL;
        if (!have && __atomic_compare_exchange_n(&pw_who[i], &none, who, 0, __ATOMIC_ACQ_REL, __ATOMIC_ACQUIRE))
            have = who;
        else if (!have)
            have = none;
        if (have != who)
            continue;
        __atomic_fetch_add(&pw_all[i], 1, __ATOMIC_RELAXED);
        if (pw_from) {
            unsigned k = __atomic_fetch_add(&pw_n, 1, __ATOMIC_RELAXED);
            if (k < PW_MAX) { pw_s[k].i = i; pw_s[k].us = (int)((pw_to ? pw_to : pw_us()) - pw_from); }
        }
        break;
    }
    return c;
}
'''+s[j:]
h='''#define PW_N 128
#define PW_MAX (1 << 21)
static __thread int64_t pw_from, pw_to;
static void *pw_who[PW_N];
static unsigned long pw_all[PW_N];
static struct { int i, us; } pw_s[PW_MAX];
static unsigned pw_n;
static int64_t pw_us(void)
{
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return (int64_t)t.tv_sec * 1000000 + t.tv_nsec / 1000;
}
__attribute__((destructor)) static void pw_dump(void)
{
    unsigned n = pw_n < PW_MAX ? pw_n : PW_MAX;
    for (int i = 0; i < PW_N && pw_who[i]; i++) {
        fprintf(stderr, "PWC %p %lu kept=%u total=%u\\n", pw_who[i], pw_all[i], n, pw_n);
        int col = 0;
        for (unsigned k = 0; k < n; k++)
            if (pw_s[k].i == i) {
                if (!col) fprintf(stderr, "PWS %p", pw_who[i]);
                fprintf(stderr, " %d", pw_s[k].us);
                if (++col == 100) { fputc('\\n', stderr); col = 0; }
            }
        if (col) fputc('\\n', stderr);
    }
}

'''
s=s.replace('static int64_t monotonic_ms(void)',h+'static int64_t monotonic_ms(void)',1)
open(p,'w').write(s)
