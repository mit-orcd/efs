# Prints only, the same code points in every arm (run in the tree's root). The ticket stream over half full is seen by
# a 10 ms sample and by the bound's own comparison at the bound's two code points (devel: the print alone); counted per
# part: what the bound did there (rec: an image recorded because it was crowded; full: a span turned into a full image)
# and the stored answers that arrived.
def sub(s, a, b):
    assert s.count(a) == 1, a
    return s.replace(a, b)


p = 'src/client/put_ticket_owner.c'
s = open(p).read() + r'''
/* K531 prints only (not for landing). */
static uint32_t k531_cnt[3][8];
static uint64_t k531_tot[4]; /* uploads at the check, overtaken there, REPORTs sent: background, sync */

static uint64_t k531_ms(void)
{
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return (uint64_t)t.tv_sec * 1000 + t.tv_nsec / 1000000;
}

static void *k531_sampler(void *arg)
{
    static uint16_t c[4096];
    uint32_t printed = 0, last[3][8] = {{0}};
    (void)arg;
    for (;;) {
        uint32_t max = 0, shard = 0;
        pthread_mutex_lock(&g_ledger.mu);
        memset(c, 0, sizeof(c));
        for (uint32_t i = g_ledger.head; i < g_ledger.end; i++)
            if (!g_ledger.e[i].gone) {
                uint32_t sh = ticket_shard(&g_ledger.e[i].ticket) & 4095u;
                if (++c[sh] > max) { max = c[sh]; shard = sh; }
            }
        pthread_mutex_unlock(&g_ledger.mu);
        if (max >= printed + 64) { printed = max; fprintf(stderr, "k531-peak live=%u shard=%u\n", max, shard); }
        if (max > EFS_PUT_TICKET_MAX / 2)
            for (uint32_t i = 0; i < 4096; i++)
                if (c[i] > EFS_PUT_TICKET_MAX / 2) fprintf(stderr, "k531-over shard=%u live=%u by=sample\n", i, c[i]);
        for (uint32_t p = 0; p < 8; p++) {
            uint32_t v[3];
            for (int k = 0; k < 3; k++) v[k] = __atomic_load_n(&k531_cnt[k][p], __ATOMIC_RELAXED);
            if (v[0] != last[0][p] || v[1] != last[1][p] || v[2] != last[2][p]) {
                fprintf(stderr, "k531-cnt ci=%u rec=%u full=%u ans=%u\n", p, v[0], v[1], v[2]);
                for (int k = 0; k < 3; k++) last[k][p] = v[k];
            }
        }
        static uint64_t shown;
        static unsigned turn;
        uint64_t t[4], now = 0;
        for (int k = 0; k < 4; k++) now += t[k] = __atomic_load_n(&k531_tot[k], __ATOMIC_RELAXED);
        if (++turn % 100 == 0 && now != shown) {
            shown = now;
            fprintf(stderr, "k531-tot up=%llu over=%llu rep_bg=%llu rep_sync=%llu\n", (unsigned long long)t[0],
                    (unsigned long long)t[1], (unsigned long long)t[2], (unsigned long long)t[3]);
        }
        struct timespec ts = { 0, 10000000 };
        nanosleep(&ts, NULL);
    }
    return NULL;
}

static void k531_start(void)
{
    pthread_t t;
    if (!pthread_create(&t, NULL, k531_sampler, NULL)) pthread_detach(t);
}

static pthread_once_t k531_once = PTHREAD_ONCE_INIT;

void k531_count(uint32_t what, uint32_t ci)
{
    pthread_once(&k531_once, k531_start);
    if (ci < 8) __atomic_add_fetch(&k531_cnt[what][ci], 1, __ATOMIC_RELAXED);
}

void k531_sum(int what)
{
    pthread_once(&k531_once, k531_start);
    __atomic_add_fetch(&k531_tot[what], 1, __ATOMIC_RELAXED);
}

void k531_point(efs_ino_t ino, uint32_t ci)
{
    static uint64_t seen[64];
    uint32_t shard = efs_kv_lane_shard(ino, ci % EFS_META_LANES), live = 0;
    pthread_once(&k531_once, k531_start);
    pthread_mutex_lock(&g_ledger.mu);
    if (g_ledger.n > EFS_PUT_TICKET_MAX / 2)
        for (uint32_t i = g_ledger.head; i < g_ledger.end; i++)
            live += !g_ledger.e[i].gone && ticket_shard(&g_ledger.e[i].ticket) == shard;
    pthread_mutex_unlock(&g_ledger.mu);
    if (live > EFS_PUT_TICKET_MAX / 2) {
        uint64_t ms = k531_ms();
        if (ms - __atomic_load_n(&seen[ci % 64], __ATOMIC_RELAXED) >= 10) {
            __atomic_store_n(&seen[ci % 64], ms, __ATOMIC_RELAXED);
            fprintf(stderr, "k531-over shard=%u live=%u by=point\n", shard & 4095u, live);
        }
    }
}
'''
open(p, 'w').write(s)

p = 'src/client/write.c'
s = open(p).read()
bound = 'efs_client_put_stream_crowded(ino, ci)' in s
s = sub(s, '#include <sys/stat.h>\n', '#include <sys/stat.h>\nvoid k531_point(efs_ino_t ino, uint32_t ci); /* K531 prints */\nvoid k531_count(uint32_t what, uint32_t ci);\nvoid k531_sum(int what);\n')
# code point 1: whether to record the image of an upload
a = '        int owned = put_win_is_owned(ino, ci, snap_seq)'
s = sub(s, a, '        k531_sum(0);\n        if (!span) k531_point(ino, ci);\n' + a)
if bound:
    a = '            return EFS_OK; /* newer retained owner carries these bytes */\n        }\n'
    s = sub(s, a, a + '        if (owned && !span && !put_win_is_owned(ino, ci, snap_seq)) k531_count(0, ci);\n')
# overtaken there, and REPORTs sent
a = 'return EFS_OK; /* newer retained owner carries these bytes */'
s = sub(s, a, 'return (void)k531_sum(1), EFS_OK; /* newer retained owner carries these bytes */')
a = '            rc = report_send_records(crecs, cn, irecs, in, sync, &pubid);'
s = sub(s, a, '            k531_sum(sync ? 3 : 2);\n' + a)
# code point 2: span or full image
a = '    if (bg == EFS_CHUNK_BASE_UNCOND || !dcache_one_run(own, len, &a, &n) || n >= len)\n        return;\n'
s = sub(s, a, a + '    k531_point(ino, ci);\n')
if bound:
    s = sub(s, '        return; /* K531: a full image, which can be recorded; a span cannot */',
            '        return (void)k531_count(1, ci); /* K531: a full image, which can be recorded; a span cannot */')
# a stored answer for a part
a = '    if (!ino)\n        return 0;\n    /* K485: before the body can go.'
s = sub(s, a, '    if (!ino)\n        return 0;\n    k531_count(2, ci);\n    /* K485: before the body can go.')
open(p, 'w').write(s)
