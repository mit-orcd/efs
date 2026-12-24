# Prints only, for "what sends or stops an idle file's REPORT" (run in the tree's root, devel). While the file named by
# $EFS_IDLE_DUMP holds an inode number, a thread prints that file's state every second, and every report_idle_ask() and
# REPORT of the client is counted.
def sub(s, a, b):
    assert s.count(a) == 1, a
    return s.replace(a, b)


p = 'src/client/put_window.c'
s = open(p).read()
s = sub(s, '    int owned;              /* K171 rule B: opened by a flush of close()/fsync() */\n',
        '    int owned;              /* K171 rule B: opened by a flush of close()/fsync() */\n    uint64_t at_ms;\n    long tid;\n')
s = sub(s, '    w->owned = put_win_own;\n',
        '    w->owned = put_win_own;\n    w->at_ms = idle_ms();\n    w->tid = (long)syscall(SYS_gettid);\n')
s = sub(s, '#include <string.h>\n', '''#include <string.h>
#include <stdio.h>
#include <time.h>
#include <unistd.h>
#include <sys/syscall.h>
static uint64_t idle_ms(void)
{
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return (uint64_t)t.tv_sec * 1000 + t.tv_nsec / 1000000;
}
''')
s += r'''
void idle_dump_windows(efs_ino_t ino)
{
    unsigned n = 0, other = 0;
    pthread_mutex_lock(&put_win_mu);
    for (const struct put_win *w = put_wins; w; w = w->next) {
        if (w->ino != ino) { other++; continue; }
        if (n++ < 16)
            fprintf(stderr, "idle-win ci=%u seq=%llu age_ms=%llu tid=%ld owned=%d marked=%d\n", w->ci,
                    (unsigned long long)w->seq, (unsigned long long)(idle_ms() - w->at_ms), w->tid, w->owned, w->marked);
    }
    pthread_mutex_unlock(&put_win_mu);
    fprintf(stderr, "idle-windows of_file=%u of_others=%u\n", n, other);
}
'''
open(p, 'w').write(s)

p = 'src/client/put_ticket_owner.c'
s = open(p).read() + r'''
unsigned idle_dump_tickets(void)
{
    unsigned live = 0;
    pthread_mutex_lock(&g_ledger.mu);
    for (uint32_t i = g_ledger.head; i < g_ledger.end; i++)
        live += !g_ledger.e[i].gone;
    pthread_mutex_unlock(&g_ledger.mu);
    return live;
}
'''
open(p, 'w').write(s)

p = 'src/client/write.c'
s = open(p).read()
s = sub(s, '#include <sys/stat.h>\n', '''#include <sys/stat.h>
void idle_dump_windows(efs_ino_t ino);
unsigned idle_dump_tickets(void);
/* asks: entered, returned for an open window, found nothing arrived, enqueued, enqueued by the close under cache locks */
static uint64_t idle_n[5];
static efs_ino_t idle_ino;
static void idle_start(void);
''')
# report_idle_ask
s = sub(s, '''static void report_idle_ask(efs_ino_t ino)
{
    if (put_win_busy(ino))
        return;''', '''static void report_idle_ask(efs_ino_t ino)
{
    idle_start();
    int watched = ino == __atomic_load_n(&idle_ino, __ATOMIC_RELAXED);
    __atomic_add_fetch(&idle_n[0], watched, __ATOMIC_RELAXED);
    if (put_win_busy(ino))
        return (void)__atomic_add_fetch(&idle_n[1], watched, __ATOMIC_RELAXED);''')
s = sub(s, '''    int ask = r && r->arrived;
    pthread_mutex_unlock(&g_client.dirty_mu);''', '''    int ask = r && r->arrived;
    pthread_mutex_unlock(&g_client.dirty_mu);
    __atomic_add_fetch(&idle_n[ask ? 3 : 2], watched, __ATOMIC_RELAXED);''')
# the other ask, after a window closes under the cache locks
s = sub(s, '''        if (g_client.meta_flush_started && !put_win_busy(ino))
            meta_flush_queue(ino, 10);''', '''        if (g_client.meta_flush_started && !put_win_busy(ino)) {
            __atomic_add_fetch(&idle_n[4], ino == __atomic_load_n(&idle_ino, __ATOMIC_RELAXED), __ATOMIC_RELAXED);
            meta_flush_queue(ino, 10);
        }''')
# every REPORT built while a file is watched
a = '    shape_rc = report_units_shape(crecs, cseq, &cn, &usent, &nusent, &uheld, &nuheld);\n'
i = s.index(a)
s = s[:i] + '''    uint32_t idle_before = cn;
''' + s[i:i + len(a)] + '''    if (__atomic_load_n(&idle_ino, __ATOMIC_RELAXED))
        fprintf(stderr, "idle-report only=%llu sync=%d chunks_taken=%u carried=%u held=%u inodes=%u\\n",
                (unsigned long long)only_ino, sync, idle_before, cn, (unsigned)nuheld, in);
''' + s[i + len(a):]
s += r'''
static void *idle_dumper(void *arg)
{
    const char *path = getenv("EFS_IDLE_DUMP");
    (void)arg;
    for (;;) {
        unsigned long long ino = 0;
        FILE *f = path ? fopen(path, "r") : NULL;
        if (f) {
            if (fscanf(f, "%llu", &ino) != 1)
                ino = 0;
            fclose(f);
        }
        __atomic_store_n(&idle_ino, (efs_ino_t)ino, __ATOMIC_RELAXED);
        if (!ino) {
            usleep(100000);
            continue;
        }
        idle_dump_windows(ino);
        pthread_mutex_lock(&g_client.dirty_mu);
        struct ino_dirty *r = idirty_find(ino);
        fprintf(stderr, "idle-record present=%d arrived=%d landed=%u chunks=%llu row=%d\n", r != NULL, r ? r->arrived : 0,
                r ? r->landed : 0, r ? (unsigned long long)r->chunk_count : 0ull, r ? r->ino_marked : 0);
        pthread_mutex_unlock(&g_client.dirty_mu);
        for (uint32_t ci = 0; ci < 8; ci++) {
            uint32_t sl = dcache_slot(ino, ci);
            pthread_mutex_lock(dcache_mu(sl));
            struct dcache_ent *e = dcache_find_meta(sl, ino, ci);
            if (e)
                fprintf(stderr, "idle-chunk ci=%u dirty=%d stalled=%d taken=%llu stored=%llu committed=%llu\n", ci,
                        (int)e->dirty, (int)e->stalled, (unsigned long long)e->snap_seq,
                        (unsigned long long)e->object_seq, (unsigned long long)e->committed_seq);
            else
                fprintf(stderr, "idle-chunk ci=%u none\n", ci);
            pthread_mutex_unlock(dcache_mu(sl));
        }
        pthread_mutex_lock(&g_unit_mu);
        struct unit_ino *u = unit_find(ino, 0);
        for (uint32_t k = 0; u && k < u->n; k++)
            fprintf(stderr, "idle-unit lo=%u hi=%u writers=%u dead=%u\n", u->span[k].lo, u->span[k].hi,
                    u->span[k].writers, u->span[k].dead);
        pthread_mutex_unlock(&g_unit_mu);
        fprintf(stderr, "idle-state tickets=%u ask=%llu busy=%llu nothing=%llu queued=%llu close_queued=%llu\n",
                idle_dump_tickets(), (unsigned long long)__atomic_load_n(&idle_n[0], __ATOMIC_RELAXED),
                (unsigned long long)__atomic_load_n(&idle_n[1], __ATOMIC_RELAXED),
                (unsigned long long)__atomic_load_n(&idle_n[2], __ATOMIC_RELAXED),
                (unsigned long long)__atomic_load_n(&idle_n[3], __ATOMIC_RELAXED),
                (unsigned long long)__atomic_load_n(&idle_n[4], __ATOMIC_RELAXED));
        sleep(1);
    }
    return NULL;
}

static pthread_once_t idle_once = PTHREAD_ONCE_INIT;

static void idle_spawn(void)
{
    pthread_t t;
    if (!pthread_create(&t, NULL, idle_dumper, NULL))
        pthread_detach(t);
}

static void idle_start(void)
{
    pthread_once(&idle_once, idle_spawn);
}
'''
open(p, 'w').write(s)
