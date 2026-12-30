#!/usr/bin/env python3
"""Time opid_begin and its condition waits in an archived --meta-fill client.

Run before building efs-bench, only for separate diagnostic captures.
Aggregates are thread-time sums, not additive with the leader's quorum time.
No changes to the log, request identities, client retry or admission rules.
"""
from pathlib import Path

root = Path.cwd()
if (root / ".git").exists() or not (root / "src/client/inode_rpc.c").is_file():
    raise SystemExit("run only in a fresh source archive")
rpc = root / "src/client/inode_rpc.c"
bench = root / "src/client/efs_bench.c"
sources = {p: p.read_text() for p in (rpc, bench)}


def edit(path, old, new):
    if sources[path].count(old) != 1:
        raise SystemExit(f"{path}: expected one {old[:60]!r}")
    sources[path] = sources[path].replace(old, new)


# The caller marks only regular file creates. Exclude setup, directory
# creation and later verification. Keep one private counter set per thread.
fields = r"""
struct admission_sample {
    unsigned long long calls, begins, waits, create_ns, begin_ns, wait_ns;
};
extern _Thread_local struct admission_sample d173_local;
static inline unsigned long long d173_ns(void)
{
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return (unsigned long long)t.tv_sec * 1000000000ULL + t.tv_nsec;
}
"""
sig = "static int opid_begin(struct efs_opid_req *q)"
edit(rpc, sig, fields + """
_Thread_local struct admission_sample d173_local;
static int d173_begin_inner(struct efs_opid_req *q)""")
edit(rpc, "static void collect_idle_edge(void);\nstatic void opid_end(int slot)", r"""
static int opid_begin(struct efs_opid_req *q)
{
    unsigned long long t = d173_ns();
    int slot = d173_begin_inner(q);
    d173_local.begin_ns += d173_ns() - t;
    d173_local.begins++;
    return slot;
}

static void collect_idle_edge(void);
static void opid_end(int slot)""")
wait = """        pthread_cond_timedwait(scoped || in_request ? &opid_cv : &opid_turn_cv,
                               &opid_mu, &until);"""
edit(rpc, wait, "        unsigned long long t_wait = d173_ns();\n" + wait + """
        d173_local.wait_ns += d173_ns() - t_wait;
        d173_local.waits++;""")
edit(bench, "struct fill_batch {", fields + """
static struct admission_sample totals;
struct fill_batch {""")
edit(bench, "    struct fill_batch *b = arg;", """    struct fill_batch *b = arg;
    d173_local = (struct admission_sample){0};""")
call = "        int rc = bench_create_empty(parent, name, &ino);"
edit(bench, call, "        unsigned long long t_create = d173_ns();\n" + call + """
        d173_local.create_ns += d173_ns() - t_create;
        d173_local.calls++;""")
end = "        __atomic_fetch_add(&b->count, 1, __ATOMIC_RELAXED);\n    }\n"
names = "calls begins waits create_ns begin_ns wait_ns".split()
edit(bench, end, end + "".join(
    f"    __atomic_fetch_add(&totals.{n}, d173_local.{n}, __ATOMIC_RELAXED);\n"
    for n in names))
done = "    double elapsed = now_sec() - start_time;\n    printf(\"created %u"
edit(bench, done, r'''    double elapsed = now_sec() - start_time;
    printf("admission calls=%llu begins=%llu waits=%llu create_ns=%llu begin_ns=%llu wait_ns=%llu\n",
           totals.calls, totals.begins, totals.waits, totals.create_ns,
           totals.begin_ns, totals.wait_ns);
    printf("created %u''')
for path, source in sources.items():
    path.write_text(source)
