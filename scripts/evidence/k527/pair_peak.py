# private print on top of a tree: the largest ticket stream the client holds (sampled after each settle pass), and
# the time in efs_client_put_stream_crowded() where the tree has it.
p = 'src/client/put_ticket_owner.c'
s = open(p).read()
a = 'static void *settle_main(void *arg)\n{'
assert s.count(a) == 1
s = s.replace(a, '''static void k531_sample(void) {
    static uint16_t c[4096]; static uint32_t printed;
    uint32_t max = 0, shard = 0; static uint64_t over_ms; struct timespec o;
    clock_gettime(CLOCK_MONOTONIC, &o); uint64_t om = (uint64_t)o.tv_sec * 1000 + o.tv_nsec / 1000000;
    pthread_mutex_lock(&g_ledger.mu);
    memset(c, 0, sizeof(c));
    for (uint32_t i = g_ledger.head; i < g_ledger.end; i++)
        if (!g_ledger.e[i].gone) { uint32_t s = ticket_shard(&g_ledger.e[i].ticket) & 4095u;
            if (++c[s] > max) { max = c[s]; shard = s; } }
    pthread_mutex_unlock(&g_ledger.mu);
    if (max > 2048 && om - over_ms >= 100) { over_ms = om; for (uint32_t i = 0; i < 4096; i++) if (c[i] > 2048) fprintf(stderr, "k531-over shard=%u live=%u\\n", i, c[i]); }
    if (max >= printed + 64) { printed = max; fprintf(stderr, "k531-peak live=%u shard=%u\\n", max, shard); }
    static struct timespec last; struct timespec t; clock_gettime(CLOCK_MONOTONIC, &t);
    if (max && (t.tv_sec - last.tv_sec) * 1000 + (t.tv_nsec - last.tv_nsec) / 1000000 >= 100) { last = t; fprintf(stderr, "k531-s live=%u shard=%u\\n", max, shard); }
}
''' + a)
b = 'if (efs_client_put_outstanding()) (void)efs_client_put_settle();\n'
assert s.count(b) == 1
s = s.replace(b, b + '        k531_sample();\n')
if 'int efs_client_put_stream_crowded(' in s:
    h = 'int efs_client_put_stream_crowded(efs_ino_t ino, uint32_t ci)\n{'
    assert s.count(h) == 1
    s = s.replace(h, '''static int k531_crowded(efs_ino_t ino, uint32_t ci);
int efs_client_put_stream_crowded(efs_ino_t ino, uint32_t ci)
{
    static uint64_t calls, ns; struct timespec x, y;
    clock_gettime(CLOCK_MONOTONIC, &x); int r = k531_crowded(ino, ci); clock_gettime(CLOCK_MONOTONIC, &y);
    uint64_t d = (uint64_t)((y.tv_sec - x.tv_sec) * 1000000000ll + y.tv_nsec - x.tv_nsec);
    uint64_t t = __atomic_add_fetch(&ns, d, __ATOMIC_RELAXED), n = __atomic_add_fetch(&calls, 1, __ATOMIC_RELAXED);
    if (r) { static uint64_t seen[64]; uint64_t ms = (uint64_t)y.tv_sec * 1000 + y.tv_nsec / 1000000;
        if (ms - __atomic_load_n(&seen[ci % 64], __ATOMIC_RELAXED) >= 100) { __atomic_store_n(&seen[ci % 64], ms, __ATOMIC_RELAXED); fprintf(stderr, "k531-over shard=%u live=0\\n", efs_kv_lane_shard(ino, ci % EFS_META_LANES) & 4095u); } }
    static uint64_t yes; uint64_t yy = r ? __atomic_add_fetch(&yes, 1, __ATOMIC_RELAXED) : 0;
    if (yy % 100 == 1 || n % 1000 == 0) fprintf(stderr, "k531-crowded calls=%llu yes=%llu\\n", (unsigned long long)n, (unsigned long long)__atomic_load_n(&yes, __ATOMIC_RELAXED));
    return r;
}
static int k531_crowded(efs_ino_t ino, uint32_t ci)
{''')
open(p, 'w').write(s)
