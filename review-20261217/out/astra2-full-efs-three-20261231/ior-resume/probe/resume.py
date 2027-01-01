"""Instrument an unpacked EFS tree before make EFS_PUT_PHASE_DIAGNOSTICS=1.

Run python3 -B resume.py from that tree's root. No product configuration
changes. The RPC answer and RETURN_NS endpoint are shared with ADMIT_SPLIT.
On the async path take four extra monotonic timestamps. Record one row per
completed batch participant without allocation, extra locking or logging
on the hot path. Sort at PUT pool shutdown and print T1_RESUME on stderr.
"""
from pathlib import Path

# Inside the diagnostic section in put_ticket_owner.c. The shutdown caller
# follows the pool drain. Publish each sample independently to avoid reading
# a partial row even on a concurrent synchronous return during teardown.
PROBE = r"""
#define RP_CAP 262144u
struct rp_row {
    uint64_t total, callback, lock, enqueue, ready, pickup;
    unsigned group, async, depth, busy, redirect, valid;
};
static struct rp_row rp_rows[RP_CAP];
static unsigned rp_next;

static void rp_return(unsigned group, uint64_t answer, const struct efs_put_async *a)
{
    uint64_t end = admit_now();
    admit_count(group, RETURN_NS, end - answer);
    unsigned i = __atomic_fetch_add(&rp_next, 1, __ATOMIC_RELAXED);
    if (i >= RP_CAP) return;
    struct rp_row *r = &rp_rows[i];
    if (!answer || end < answer) return;
    r->total = end - answer;
    r->group = group;
    if (a) {
        if (a->rp_enter < answer || a->rp_locked < a->rp_enter ||
            a->rp_ready < a->rp_locked || a->rp_taken < a->rp_ready ||
            end < a->rp_taken) return;
        r->async = 1;
        r->callback = a->rp_enter - answer;
        r->lock = a->rp_locked - a->rp_enter;
        r->enqueue = a->rp_ready - a->rp_locked;
        r->ready = a->rp_taken - a->rp_ready;
        r->pickup = end - a->rp_taken;
        r->depth = a->rp_depth;
        r->busy = a->rp_busy;
        r->redirect = a->rp_redirect;
    }
    __atomic_store_n(&r->valid, 1, __ATOMIC_RELEASE);
}

static int rp_cmp(const void *a, const void *b)
{
    uint64_t x = *(const uint64_t *)a, y = *(const uint64_t *)b;
    return (x > y) - (x < y);
}

static void rp_stats(const char *name, uint64_t *v, unsigned n)
{
    if (!n) return;
    uint64_t sum = 0;
    for (unsigned i = 0; i < n; ++i) sum += v[i];
    qsort(v, n, sizeof(*v), rp_cmp);
    fprintf(stderr, "T1_RESUME stage=%s n=%u sum=%llu mean=%.3f p50=%llu p95=%llu p99=%llu max=%llu\n",
            name, n, (unsigned long long)sum, (double)sum/n,
            (unsigned long long)v[(n*50-1)/100], (unsigned long long)v[(n*95-1)/100],
            (unsigned long long)v[(n*99-1)/100], (unsigned long long)v[n-1]);
}

static void rp_report(void)
{
    unsigned all = __atomic_load_n(&rp_next, __ATOMIC_RELAXED);
    unsigned n = all < RP_CAP ? all : RP_CAP;
    unsigned bad = 0, count[ADMIT_GROUPS] = {0}, async[ADMIT_GROUPS] = {0};
    uint64_t sum[ADMIT_GROUPS] = {0};
    for (unsigned i = 0; i < n; ++i) {
        struct rp_row *r = &rp_rows[i];
        if (!__atomic_load_n(&r->valid, __ATOMIC_ACQUIRE)) { ++bad; continue; }
        count[r->group]++;
        async[r->group] += r->async;
        sum[r->group] += r->total;
    }
    fprintf(stderr, "T1_RESUME samples=%u dropped=%u invalid=%u\n", all, all-n, bad);
    if (bad || n < all) return;
    for (unsigned g = 0; g < ADMIT_GROUPS; ++g)
        if (count[g])
            fprintf(stderr, "T1_RESUME group=%u n=%u async=%u sum=%llu\n",
                    g, count[g], async[g], (unsigned long long)sum[g]);
    static uint64_t v[RP_CAP];
#define RP_STATS(name, field, condition) do {                                   \
        unsigned k = 0;                                                         \
        for (unsigned i = 0; i < n; ++i) {                                      \
            const struct rp_row *r = &rp_rows[i];                               \
            if (condition) v[k++] = r->field;                                   \
        }                                                                       \
        rp_stats(name, v, k);                                                   \
    } while (0)
    RP_STATS("sync", total, !r->async);
    RP_STATS("async", total, r->async);
    RP_STATS("callback", callback, r->async);
    RP_STATS("lock", lock, r->async);
    RP_STATS("enqueue", enqueue, r->async);
    RP_STATS("ready", ready, r->async);
    RP_STATS("pickup", pickup, r->async);
    RP_STATS("depth", depth, r->async);
    RP_STATS("ready_idle", ready, r->async && !r->depth && !r->busy);
    RP_STATS("ready_busy", ready, r->async && !r->depth && r->busy);
    RP_STATS("ready_one", ready, r->async && r->depth == 1);
    RP_STATS("ready_many", ready, r->async && r->depth > 1);
    RP_STATS("ready_home", ready, r->async && !r->redirect);
    RP_STATS("ready_redirect", ready, r->async && r->redirect);
#undef RP_STATS
}
"""


def once(text, anchor, replacement):
    if text.count(anchor) != 1:
        raise ValueError(f"expected one instance of {anchor!r}, got {text.count(anchor)}")
    return text.replace(anchor, replacement)


def diagnostic(code):
    return "\n#if EFS_PUT_PHASE_DIAGNOSTICS\n" + code + "\n#endif"


def scheduler(text):
    # Counts refer to the selected queue immediately before insertion.
    # Track active workers under their native mutexes, including jobs that
    # have no progress record. No new synchronization or queue traversal.
    entry = "    struct parked_put *ready, *last;"
    text = once(text, entry, entry + diagnostic("    unsigned rp_waiting, rp_active;"))
    clock = """static inline uint64_t rp_clock(void)
{
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return 1000000000ull * ts.tv_sec + ts.tv_nsec;
}"""
    pool = "static unsigned park_waiting;"
    text = once(text, pool, pool + diagnostic(clock))
    before = "    pthread_mutex_lock(&sh->mu);\n    p->batch = batch;"
    text = once(text, before, diagnostic("    a->rp_enter = rp_clock();") +
                "\n    pthread_mutex_lock(&sh->mu);" +
                diagnostic("    a->rp_locked = rp_clock();") + "\n    p->batch = batch;")
    publish = "    sh->last = p;"
    text = once(text, publish, publish + diagnostic("""    a->rp_depth = sh->rp_waiting++;
    a->rp_busy = sh->rp_active;
    a->rp_redirect = sh != &g_put_sh[p->shard];
    a->rp_ready = rp_clock();"""))
    if "static struct chunk_put_job *park_take(int si)" in text:
        take = "    struct chunk_put_job *job = sh->ready->job;"
        text = once(text, take, diagnostic("""    sh->ready->admission.rp_taken = rp_clock();
    --sh->rp_waiting;""") + "\n" + take)
        line = "            job = park_take(i);"
        text = once(text, line, "        {" + diagnostic("            peer->ready->admission.rp_redirect = 1;") + "\n" + line + "\n        }")
    else:
        take = "            job = sh->ready->job;"
        text = once(text, take, diagnostic("""            sh->ready->admission.rp_taken = rp_clock();
            --sh->rp_waiting;""") + "\n" + take)
    for line, state in [("efs_line_busy(&g_put_sh[si].room, 0, job->rec);", 1),
                        ("efs_line_idle(&g_put_sh[si].room, 0);", 0)]:
        text = once(text, line, line + diagnostic(f"        g_put_sh[si].rp_active = {state};"))
    return text


def owner(text):
    text = once(text, "\n#endif\n\nstruct admit_slot {", PROBE + "\n#endif\n\nstruct admit_slot {")
    text = once(text, "if (me.done) admit_count(g, RETURN_NS, admit_now() - me.answered_ns);",
                "if (me.done) rp_return(g, me.answered_ns, NULL);")
    text = once(text, "admit_count(g, RETURN_NS, admit_now() - a->answered_ns);",
                "rp_return(g, a->answered_ns, a);")
    report = '        fprintf(stderr, "\\n");\n    }\n#endif\n}\n\n/* 1 when a batch'
    return once(text, report, report.replace("#endif", "    rp_report();\n#endif"))


def apply(root):
    if (root / ".git").exists():
        raise ValueError("use a disposable unpacked tree, not a Git checkout")
    client = root / "src/client"
    h, w, o = (client / name for name in ("client_internal.h", "write.c", "put_ticket_owner.c"))
    fields = "    uint64_t answered_ns;"
    if "rp_enter" in h.read_text():
        raise ValueError("already instrumented")
    changes = {
        h: once(h.read_text(), fields, fields + """
    uint64_t rp_enter, rp_locked, rp_ready, rp_taken;
    unsigned rp_depth, rp_busy, rp_redirect;"""),
        w: scheduler(w.read_text()),
        o: owner(o.read_text()),
    }
    read = client / 'read.c'
    if read.exists() and 'static uint64_t asked_data[4096]' in read.read_text():
        r = read.read_text()
        anchor = 'static void prefetch_ahead(efs_ino_t ino, uint64_t from, uint64_t file_size, uint64_t stride, uint32_t len)\n{'
        r = once(r, anchor, r'''static unsigned long long rp_prefetch_tries, rp_prefetch_duplicates;
static void __attribute__((destructor)) asked_report(void)
{
    fprintf(stderr, "T1_PREFETCH tries=%llu duplicate=%llu\n", rp_prefetch_tries, rp_prefetch_duplicates);
}
'''+anchor)
        r = once(r, '        static uint64_t asked_data[4096];',
                    '        __atomic_fetch_add(&rp_prefetch_tries, 1, __ATOMIC_RELAXED);\n        static uint64_t asked_data[4096];')
        changes[read] = once(r, '            if (seen == key)\n                continue;',
                    '            if (seen == key) {\n                __atomic_fetch_add(&rp_prefetch_duplicates, 1, __ATOMIC_RELAXED);\n                continue;\n            }')
    for path, text in changes.items():
        path.write_text(text)


if __name__ == "__main__":
    apply(Path.cwd())
