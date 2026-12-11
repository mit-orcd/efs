/* K261 step 1: LD_PRELOAD wait timer, measurement only. Time each thread spends blocked in a contended
 * pthread mutex or rwlock, in a condition wait, or in usleep/nanosleep, summed by call stack.
 * An uncontended lock costs one trylock; only a wait takes a backtrace.
 * Writes $LOCKPROF_DIR/lp.<pid> every 500 ms: "kind count ns module+0xoffset ..." (cumulative).
 * build: cc -O2 -fPIC -shared lockprof.c -o lockprof.so -ldl -pthread */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <errno.h>
#include <execinfo.h>
#include <link.h>
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <time.h>
#include <unistd.h>

#define SLOTS 16384
#define DEPTH 6
struct site { uint64_t key, n, ns; int ready, depth; char kind; void *pc[DEPTH]; };
static struct site tab[SLOTS];
static __thread int inside;

static int (*r_lock)(pthread_mutex_t *);
static int (*r_rd)(pthread_rwlock_t *);
static int (*r_wr)(pthread_rwlock_t *);
static int (*r_wait)(pthread_cond_t *, pthread_mutex_t *);
static int (*r_timed)(pthread_cond_t *, pthread_mutex_t *, const struct timespec *);
static int (*r_clock)(pthread_cond_t *, pthread_mutex_t *, clockid_t, const struct timespec *);
static int (*r_usleep)(useconds_t);
static int (*r_nanosleep)(const struct timespec *, struct timespec *);

static void resolve(void)
{
    r_lock = dlsym(RTLD_NEXT, "pthread_mutex_lock");
    r_rd = dlsym(RTLD_NEXT, "pthread_rwlock_rdlock");
    r_wr = dlsym(RTLD_NEXT, "pthread_rwlock_wrlock");
    /* the unversioned lookup returns the pre-2.3.2 condvar, which crashes */
    r_wait = dlvsym(RTLD_NEXT, "pthread_cond_wait", "GLIBC_2.3.2");
    r_timed = dlvsym(RTLD_NEXT, "pthread_cond_timedwait", "GLIBC_2.3.2");
    r_clock = dlsym(RTLD_NEXT, "pthread_cond_clockwait");
    r_usleep = dlsym(RTLD_NEXT, "usleep");
    r_nanosleep = dlsym(RTLD_NEXT, "nanosleep");
}

static uint64_t now_ns(void)
{
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return (uint64_t)t.tv_sec * 1000000000ull + (uint64_t)t.tv_nsec;
}

static __attribute__((noinline)) void record(char kind, uint64_t t0)
{
    uint64_t ns = now_ns() - t0;
    void *bt[DEPTH + 2];
    if (inside)
        return;
    inside = 1;
    int n = backtrace(bt, DEPTH + 2) - 2; /* drop record() and the wrapper */
    if (n < 0)
        n = 0;
    uint64_t key = 1469598103934665603ull ^ (uint64_t)kind;
    for (int i = 0; i < n; i++)
        key = (key ^ (uintptr_t)bt[i + 2]) * 1099511628211ull;
    key |= 1;
    for (unsigned p = 0; p < SLOTS; p++) {
        struct site *s = &tab[(key + p) % SLOTS];
        uint64_t have = __atomic_load_n(&s->key, __ATOMIC_ACQUIRE);
        if (!have && __atomic_compare_exchange_n(&s->key, &have, key, 0, __ATOMIC_ACQ_REL, __ATOMIC_ACQUIRE)) {
            s->kind = kind;
            s->depth = n;
            for (int i = 0; i < n; i++)
                s->pc[i] = bt[i + 2];
            __atomic_store_n(&s->ready, 1, __ATOMIC_RELEASE);
            have = key;
        }
        if (have == key) {
            __atomic_add_fetch(&s->n, 1, __ATOMIC_RELAXED);
            __atomic_add_fetch(&s->ns, ns, __ATOMIC_RELAXED);
            break;
        }
    }
    inside = 0;
}

int pthread_mutex_lock(pthread_mutex_t *m)
{
    int rc = pthread_mutex_trylock(m);
    if (rc != EBUSY)
        return rc;
    if (!r_lock)
        resolve();
    uint64_t t = now_ns();
    rc = r_lock(m);
    record('M', t);
    return rc;
}

int pthread_rwlock_rdlock(pthread_rwlock_t *l)
{
    int rc = pthread_rwlock_tryrdlock(l);
    if (rc != EBUSY)
        return rc;
    if (!r_rd)
        resolve();
    uint64_t t = now_ns();
    rc = r_rd(l);
    record('R', t);
    return rc;
}

int pthread_rwlock_wrlock(pthread_rwlock_t *l)
{
    int rc = pthread_rwlock_trywrlock(l);
    if (rc != EBUSY)
        return rc;
    if (!r_wr)
        resolve();
    uint64_t t = now_ns();
    rc = r_wr(l);
    record('W', t);
    return rc;
}

int pthread_cond_wait(pthread_cond_t *c, pthread_mutex_t *m)
{
    if (!r_wait)
        resolve();
    uint64_t t = now_ns();
    int rc = r_wait(c, m);
    record('C', t);
    return rc;
}

int pthread_cond_timedwait(pthread_cond_t *c, pthread_mutex_t *m, const struct timespec *at)
{
    if (!r_timed)
        resolve();
    uint64_t t = now_ns();
    int rc = r_timed(c, m, at);
    record('T', t);
    return rc;
}

int pthread_cond_clockwait(pthread_cond_t *c, pthread_mutex_t *m, clockid_t id, const struct timespec *at)
{
    if (!r_clock)
        resolve();
    uint64_t t = now_ns();
    int rc = r_clock(c, m, id, at);
    record('K', t);
    return rc;
}

int usleep(useconds_t us)
{
    if (!r_usleep)
        resolve();
    uint64_t t = now_ns();
    int rc = r_usleep(us);
    record('S', t);
    return rc;
}

int nanosleep(const struct timespec *req, struct timespec *rem)
{
    if (!r_nanosleep)
        resolve();
    uint64_t t = now_ns();
    int rc = r_nanosleep(req, rem);
    record('S', t);
    return rc;
}

static void *dump(void *arg)
{
    const char *dir = arg;
    char path[512], tmp[520];
    snprintf(path, sizeof(path), "%s/lp.%d", dir, (int)getpid());
    snprintf(tmp, sizeof(tmp), "%s.tmp", path);
    inside = 1; /* its own sleep is not a wait of the program */
    for (;;) {
        r_usleep(500000);
        FILE *f = fopen(tmp, "w");
        if (!f)
            continue;
        for (unsigned i = 0; i < SLOTS; i++) {
            struct site *s = &tab[i];
            if (!__atomic_load_n(&s->ready, __ATOMIC_ACQUIRE))
                continue;
            fprintf(f, "%c %llu %llu", s->kind, (unsigned long long)__atomic_load_n(&s->n, __ATOMIC_RELAXED),
                    (unsigned long long)__atomic_load_n(&s->ns, __ATOMIC_RELAXED));
            for (int d = 0; d < s->depth; d++) {
                Dl_info in;
                struct link_map *lm = NULL;
                /* the load bias, not dli_fbase: it is 0 for a non-PIE executable, and addr2line wants that */
                if (dladdr1(s->pc[d], &in, (void **)&lm, RTLD_DL_LINKMAP) && in.dli_fname && lm)
                    fprintf(f, " %s+0x%lx", in.dli_fname,
                            (unsigned long)((uintptr_t)s->pc[d] - (uintptr_t)lm->l_addr - 1));
            }
            fputc('\n', f);
        }
        fclose(f);
        rename(tmp, path);
    }
    return NULL;
}

__attribute__((constructor)) static void start(void)
{
    void *prime[2];
    const char *dir = getenv("LOCKPROF_DIR");
    resolve();
    inside = 1;
    backtrace(prime, 2); /* loads libgcc now, not inside a lock wrapper */
    inside = 0;
    pthread_t t;
    if (dir && !pthread_create(&t, NULL, dump, (void *)dir))
        pthread_detach(t);
}
