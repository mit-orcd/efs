#!/usr/bin/env python3
"""K265 timers for a SCRATCH copy of the tree (never commit the result): probe.py TREE

efs-fuse then writes one binary record per read-pool job, demand batch and FUSE
read() reply to $K265_OUT when it unmounts. reduce.py reads them."""
import sys
from pathlib import Path

root = Path(sys.argv[1])


def sub(name, old, new, count=1):
    p = root / name
    s = p.read_text()
    assert s.count(old) == count, (name, old, s.count(old))
    p.write_text(s.replace(old, new))


R = 'src/client/read.c'
sub(R, '#include <errno.h>\n', r'''#include <errno.h>
/* K265 probe */
struct k265_rec {
    uint8_t kind, acq;          /* 0 demand job, 1 read-ahead job, 2 demand batch, 3 read() reply */
    uint16_t busy, qd, n;       /* workers busy and jobs ahead on the chosen worker at enqueue; batch size or reply: zero-copy */
    uint32_t ci;
    uint64_t t_enq, t_run, t_done; /* batch: entry, last job done, caller awake; reply: start, last batch wake, sent (fetch: first batch entry) */
    uint64_t pend, acquire, fetch, conn, send, poll, recv, verify, cpu; /* ns */
};
#define K265_MAX (1u << 21)
static struct k265_rec *k265_log;
static unsigned k265_n;
static int k265_busy, k265_worker[64]; /* GET_POOL_N */
static __thread struct k265_rec *k265_cur;
static __thread uint64_t k265_entry, k265_wake; /* this callback's first batch entry and last batch wake */
static pthread_once_t k265_once = PTHREAD_ONCE_INIT;
static void k265_init(void) { k265_log = calloc(K265_MAX, sizeof(*k265_log)); }
static uint64_t k265_clock(clockid_t c)
{
    struct timespec t;
    clock_gettime(c, &t);
    return (uint64_t)t.tv_sec * 1000000000ull + (uint64_t)t.tv_nsec;
}
#define K265_NOW() k265_clock(CLOCK_MONOTONIC)
#define K265_ADD(field, since) do { if (k265_cur) k265_cur->field += K265_NOW() - (since); } while (0)
static void k265_put(const struct k265_rec *r)
{
    pthread_once(&k265_once, k265_init);
    unsigned i = __atomic_fetch_add(&k265_n, 1, __ATOMIC_RELAXED);
    if (k265_log && i < K265_MAX)
        k265_log[i] = *r;
}
void efs_k265_reply(uint64_t t0, int zero_copy);
uint64_t efs_k265_now(void);
uint64_t efs_k265_now(void) { return K265_NOW(); }
void efs_k265_reply(uint64_t t0, int zero_copy)
{
    struct k265_rec r = {.kind = 3, .n = (uint16_t)zero_copy, .t_enq = t0, .t_done = K265_NOW(),
                         .t_run = k265_wake, .fetch = k265_entry};
    k265_entry = k265_wake = 0;
    k265_put(&r);
}
static void k265_dump(void)
{
    const char *path = getenv("K265_OUT");
    FILE *f = path && k265_log ? fopen(path, "w") : NULL;
    if (!f)
        return;
    unsigned n = k265_n < K265_MAX ? k265_n : K265_MAX;
    fwrite(k265_log, sizeof(*k265_log), n, f);
    fclose(f);
    fprintf(stderr, "k265: %u records (%u made)\n", n, k265_n);
}
''')

# job: the record travels with the job
sub(R, '    uint64_t deadline;\n};\n\n/* A pool batch owns', '    uint64_t deadline;\n    struct k265_rec k;\n};\n\n/* A pool batch owns')

# worker
sub(R, '        get_job_run(job);\n\n        if (job->owned) {', '''        job->k.t_run = K265_NOW();
        uint64_t k265_cpu = k265_clock(CLOCK_THREAD_CPUTIME_ID);
        k265_cur = &job->k;
        __atomic_add_fetch(&k265_busy, 1, __ATOMIC_RELAXED);
        __atomic_store_n(&k265_worker[si], 1, __ATOMIC_RELAXED);
        get_job_run(job);
        __atomic_store_n(&k265_worker[si], 0, __ATOMIC_RELAXED);
        __atomic_sub_fetch(&k265_busy, 1, __ATOMIC_RELAXED);
        k265_cur = NULL;
        job->k.cpu = k265_clock(CLOCK_THREAD_CPUTIME_ID) - k265_cpu;
        job->k.t_done = K265_NOW();
        job->k.kind = job->owned ? 1 : 0;
        job->k.ci = job->ci;
        k265_put(&job->k);

        if (job->owned) {''')
sub(R, '        jobs[i].bp = &bp;\n', '''        jobs[i].bp = &bp;
        memset(&jobs[i].k, 0, sizeof(jobs[i].k));
        jobs[i].k.t_enq = K265_NOW();
        jobs[i].k.busy = (uint16_t)__atomic_load_n(&k265_busy, __ATOMIC_RELAXED);
        jobs[i].k.qd = (uint16_t)(g_get_sh[si].count + __atomic_load_n(&k265_worker[si], __ATOMIC_RELAXED));
''')
sub(R, '    job->deadline = get_budget_deadline();\n', '''    job->deadline = get_budget_deadline();
    job->k.t_enq = K265_NOW();
    job->k.busy = (uint16_t)__atomic_load_n(&k265_busy, __ATOMIC_RELAXED);
    job->k.qd = (uint16_t)(g_get_sh[si].count + __atomic_load_n(&k265_worker[si], __ATOMIC_RELAXED));
''')

# batch: entry, last job done, caller awake
sub(R, '    bp.remaining = (int)batch;\n', '    bp.remaining = (int)batch;\n    uint64_t k265_t0 = K265_NOW();\n')
sub(R, '''    pthread_mutex_unlock(&bp.mu);
    pthread_mutex_destroy(&bp.mu);
    pthread_cond_destroy(&bp.cv);
    return 0;''', '''    pthread_mutex_unlock(&bp.mu);
    struct k265_rec b = {.kind = 2, .n = (uint16_t)batch, .t_enq = k265_t0, .t_done = K265_NOW()};
    for (uint32_t i = 0; i < batch; i++)
        if (jobs[i].k.t_done > b.t_run)
            b.t_run = jobs[i].k.t_done;
    k265_put(&b);
    if (!k265_entry)
        k265_entry = k265_t0;
    k265_wake = b.t_done;
    pthread_mutex_destroy(&bp.mu);
    pthread_cond_destroy(&bp.cv);
    return 0;''')

# cache: the whole acquire, and inside it the wait on another fetch of the chunk
sub(R, '''        if (pend) {
            int rc = get_wait_budget(&g_rdcache.cv[stripe], mu);
''', '''        if (pend) {
            uint64_t k265_w = K265_NOW();
            int rc = get_wait_budget(&g_rdcache.cv[stripe], mu);
            K265_ADD(pend, k265_w);
''')
sub(R, '''    acq = rdcache_acquire(job->ino, job->ci, job->chunk, chunk_size, &published);
''', '''    uint64_t k265_a = K265_NOW();
    acq = rdcache_acquire(job->ino, job->ci, job->chunk, chunk_size, &published);
    K265_ADD(acquire, k265_a);
    if (k265_cur)
        k265_cur->acq = (uint8_t)(acq == 0);
''')
sub(R, '''    job->rc = efs_client_fetch_published_chunk_obs(
        job->ino, job->ci, job->chunk, chunk_size, &observed, &have_observed);
''', '''    uint64_t k265_f = K265_NOW();
    job->rc = efs_client_fetch_published_chunk_obs(
        job->ino, job->ci, job->chunk, chunk_size, &observed, &have_observed);
    K265_ADD(fetch, k265_f);
''')

# the fragment pair: checkout, send, poll, receive (verify inside receive)
sub(R, '    *conn = efs_client_conn_get(job->node);\n    if (*conn && efs_conn_send_msg(', '''    uint64_t k265_c = K265_NOW();
    *conn = efs_client_conn_get(job->node);
    K265_ADD(conn, k265_c);
    uint64_t k265_s = K265_NOW();
    if (*conn && efs_conn_send_msg(''')
sub(R, '''        *conn = NULL;
    }
    efs_client_rpc_set_deadline_ms(previous);
    return *conn != NULL;''', '''        *conn = NULL;
    }
    K265_ADD(send, k265_s);
    efs_client_rpc_set_deadline_ms(previous);
    return *conn != NULL;''')
sub(R, '                    if (get_one_reply(conns[i], &jobs[i]) != 0) {\n', '''                    uint64_t k265_r = K265_NOW();
                    int k265_rc = get_one_reply(conns[i], &jobs[i]);
                    K265_ADD(recv, k265_r);
                    if (k265_rc != 0) {
''')
sub(R, '            pr = poll(pfds, (nfds_t)np, left > 2000 ? 2000 : (int)left);\n', '''            uint64_t k265_p = K265_NOW();
            pr = poll(pfds, (nfds_t)np, left > 2000 ? 2000 : (int)left);
            K265_ADD(poll, k265_p);
''')
p = root / R
s = p.read_text()
a = s.index('static int get_one_reply(')
head, tail = s[:a], s[a:]
old = '        !fragment_reply_verified(j->out, j->frag_len, sum)) {'
assert tail.count(old) >= 1
tail = tail.replace(old, '        !k265_verified(j->out, j->frag_len, sum)) {', 1)
v = '''static int k265_verified(const uint8_t *d, uint32_t n, const uint8_t *sum)
{
    uint64_t t = K265_NOW();
    int ok = fragment_reply_verified(d, n, sum);
    K265_ADD(verify, t);
    return ok;
}

'''
p.write_text(head + v + tail)
sub(R, 'void efs_client_read_pools_stop(void)\n{\n', 'void efs_client_read_pools_stop(void)\n{\n    k265_dump();\n')

# FUSE read(): callback start to reply
L = 'src/client/efs_fuse/ll_run.c'
sub(L, '    int n, owned = 0;\n    t_req = req;\n    /* Zero-copy reply', '''    int n, owned = 0;
    extern uint64_t efs_k265_now(void);
    extern void efs_k265_reply(uint64_t, int);
    uint64_t k265_t0 = efs_k265_now();
    t_req = req;
    /* Zero-copy reply''')
sub(L, '            fuse_reply_iov(req, iov, nr);\n', '            fuse_reply_iov(req, iov, nr);\n            efs_k265_reply(k265_t0, 1);\n')
s = (root / L).read_text()
a = s.index('    n = efs_fuse_read_ino(ino, buf, size, off, fi);\n    t_req = NULL;\n')
b = s.index('\n}\n', a)
(root / L).write_text(s[:b] + '\n    efs_k265_reply(k265_t0, 0);' + s[b:])
print('probed', root)
