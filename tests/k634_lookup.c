/* One local host with both groups. Reuse the K269 LSM fixture and counting KV
 * wrapper. The proof succeeds, the group marks and final reply check are real. */
#define main meta_suite_main
#include "test_meta_apply.c"
#undef main
#define server_raft_host_active() 1
#include "not_running_reply.h"
#define efs_conn_send_msg capture_reply
#include <assert.h>
#include <time.h>

#define HOST_NGROUPS 2
struct host_group { uint64_t import_seq; };
struct host_view { int has, leader; uint64_t applied; };
struct efs_raft_host {
    struct efs_kv *kv;
    struct { unsigned id; } *s;
    int raft_id, gv, rp;
    struct host_group g[HOST_NGROUPS];
};
static struct efs_raft_host fixture, *g_host = &fixture;
static unsigned host_request_read_groups;
static int g_coord_hint, t_lookup_replaced;
static uint8_t t_lookup_group;
static uint64_t t_lookup_applied;
static struct { uint64_t lk_fwd, lk_total, lk_ri_parent, lk_kv, lk_lanes, lk_getattr; } g_read_prof;
static struct host_group *group_slot(struct efs_raft_host *h, uint8_t group)
{
    return &h->g[group == EFS_RAFT_GROUP_SHARD2];
}
#define host_store_failed(h) 0
#define host_refuse_failed_store(h,g,i) EFS_ERR_IO
#define read_proof_read(r,g,h) EFS_OK
#define read_proof_read_pair(r,g,p,h) EFS_OK
#include "proof.h"

#define read_prof_on() 0
#define read_prof_add(a,b) ((void)0)
#define read_prof_tick() ((void)0)
#define now_us_() 0
#define host_accepting(h) 1
#define host_namespace_leader_hint(h,g) (-1)
#define host_hosts(h,g) 1
#define host_hint_peer(h,n,c) (-1)
#define host_lookup_plan_group(h,p,n,g) (g)
#define host_need_both(n) ((void)0)
#define host_fwd_lookup(...) abort()
#define host_fwd_getattr(...) abort()
#define host_uncached(h,i,g) 0
#define host_uncached_same(h,i,g,w) 0
#define host_txn_coord(h,t,s,d) efs_txn_decision_get((h)->kv,s,t,d)
static struct host_group *moving;
static void host_view_get(int *gv, uint8_t group, struct host_view *view)
{
    *view = (struct host_view){.has=1, .applied=3};
    if (moving) {
        ++moving->import_seq;  /* begin image import between proof and reply */
        moving = NULL;
    }
}
static void set_inode_rc(struct efs_msg_inode_reply *r, int rc, int hint)
{
    r->status = !rc ? EFS_INODE_RPC_OK : rc == EFS_ERR_BUSY ? EFS_INODE_RPC_BUSY : EFS_INODE_RPC_ERROR;
}
static struct efs_msg_inode_lookup_reply wire;
int efs_conn_send_msg(struct efs_conn *conn, uint8_t type, const void *data, uint32_t n)
{
    assert(type == EFS_MSG_INODE_LOOKUP_REPLY && n == sizeof(wire));
    memcpy(&wire, data, n);
    return 0;
}
static uint64_t revision(struct efs_kv *kv, efs_ino_t ino)
{
    return kv->ops == &k269.wrapped ? k269_rev(kv, ino) : efs_kv_lsm_ino_revision(kv, ino);
}
#define efs_kv_lsm_ino_revision revision
#include "lookup.h"
#undef efs_kv_lsm_ino_revision

static void lookup(const char *name)
{
    struct efs_msg_inode_lookup_reply r;
    host_request_read_groups = 0;
    uint64_t stamp = server_raft_host_read_stamp();
    host_lookup_once(EFS_ROOT_INO, name, &r);
    assert(r.rpc.status == EFS_INODE_RPC_OK);
    memset(&wire, 0xff, sizeof(wire));
    assert(!stamped_send(NULL, EFS_MSG_INODE_LOOKUP, NULL, 0, stamp,
                         EFS_MSG_INODE_LOOKUP_REPLY, &r, sizeof(r)));
}

static void fresh(struct efs_kv *kv, const char *name, efs_ino_t ino)
{
    struct coord_ctx cc = {.kv = kv};
    struct efs_meta_stat st;
    struct efs_inode want;
    uint64_t rev, epoch;
    lookup(name);
    assert(wire.rpc.status == EFS_INODE_RPC_OK);
    assert(!efs_meta_apply_getattr_rev(kv, ino, coord_fn, &cc, &st, &rev, &epoch));
    stat_to_inode(&st, &want);
    want.parent = EFS_ROOT_INO;
    strcpy(want.name, name);
    want.revision = rev;
    want.content_epoch = epoch;
    assert(!memcmp(&wire.rpc.inode, &want, sizeof(want)));
}

static uint64_t ns(void)
{
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return (uint64_t)t.tv_sec * 1000000000 + t.tv_nsec;
}

static int cmp(const void *a, const void *b)
{
    uint64_t x = *(const uint64_t *)a, y = *(const uint64_t *)b;
    return (x > y) - (x < y);
}

static void rate(const char *name, int lanes, int pass)
{
    enum { N = 4096 };
    uint64_t times[N], start = ns();
    for (int i = 0; i < N; ++i) {
        uint64_t begin = ns();
        lookup(name);
        times[i] = ns() - begin;
        assert(wire.rpc.status == EFS_INODE_RPC_OK);
    }
    uint64_t duration = ns() - start;
    qsort(times, N, sizeof(times[0]), cmp);
    printf("lanes=%d pass=%d ops/s=%.2f p95_ns=%llu\n", lanes, pass, N * 1e9 / duration,
           (unsigned long long)times[N*95/100]);
}

static int exercise(struct efs_kv *kv, const char *name, int lanes, int baseline, efs_ino_t *file)
{
    assert(!efs_meta_apply_create_file(kv, &g_at, EFS_ROOT_INO, S_IFREG | 0644, name, file));
    efs_ino_t ino = *file;
    for (unsigned i = 0; i < lanes; ++i)
        pub(kv, ino, i, (i+1) * (uint64_t)EFS_MIN_CHUNK_SIZE, 0x100 + i, 0, T0 + 10, "fill");
    fresh(kv, name, ino);
    struct efs_msg_inode_lookup_reply cold = wire;
    k269_prime(kv, ino, "GETATTR");
    rate(name, lanes, 1);
    if (baseline)
        rate(name, lanes, 2);
    uint64_t before, after, miss;
    efs_meta_stat_cache_counts(&before, &miss);
    k269_wrap(kv);
    kv->ops = &k269.wrapped;
    k269.gets = k269.scans = k269.nread = 0;
    for (int i = 0; i < 2; ++i) {
        lookup(name);
        assert(!memcmp(&cold, &wire, sizeof(wire)));
    }
    kv->ops = k269.real;
    efs_meta_stat_cache_counts(&after, &miss);
    int reads = k269.gets + k269.scans;
    unsigned lane_reads = 0;
    for (unsigned i = 0; i < k269.nread; ++i)
        lane_reads += k269.read[i].key[2] == EFS_KV_KIND_LANE;
    printf("lanes=%d hits=%llu/2 store_reads/lookup=%.1f lane_gets/lookup=%.1f\n",
           lanes, (unsigned long long)(after-before), reads/2., lane_reads/2.);

    struct host_group *child = group_slot(g_host, efs_raft_shard_group(efs_kv_inode_shard(ino)));
    moving = child;
    lookup(name);
    assert(!moving && wire.rpc.status == EFS_INODE_RPC_NOT_PRIMARY && !wire.rpc.inode.ino);
    lookup(name);
    assert(wire.rpc.status == EFS_INODE_RPC_NOT_PRIMARY && !wire.rpc.inode.ino);
    ++child->import_seq;
    fresh(kv, name, ino);
    printf("import stamp moved and held odd: NOT_PRIMARY twice, no inode, stable reply restored\n");
    return after - before != 2 || lane_reads;
}

int main(int argc, char **argv)
{
    char dir[EFS_TEST_PATH];
    struct efs_kv_lsm_cfg cfg = {EFS_KV_LSM_SYNC, 0, 4, 0};
    efs_test_path(dir, sizeof(dir), "efs-k634-XXXXXX");
    assert(efs_test_mkdtemp(dir));
    struct efs_kv *kv = fixture.kv = efs_kv_lsm_open(dir, &cfg);
    assert(kv && !efs_meta_apply_init(kv, T0));
    session_everywhere(kv, 7);
    efs_ino_t ap, ino;
    int baseline = argc == 2 && !strcmp(argv[1], "--baseline");
    int red = exercise(kv, "one", 1, baseline, &ap);
    red |= exercise(kv, "full", EFS_META_LANES, baseline, &ino);
    struct efs_meta_setattr m = {.mask = EFS_META_SET_MODE, .mode = 0611};
    assert(!efs_meta_apply_setattr(kv, ino, T0 + 12, &m));
    fresh(kv, "full", ino);
    pub(kv, ino, 64, 65 * (uint64_t)EFS_MIN_CHUNK_SIZE, 0x300, 0, T0 + 20, "extend");
    fresh(kv, "full", ino);
    struct efs_meta_row row;
    assert(!efs_meta_apply_get_inode(kv, ino, &row));
    struct efs_txn_reduce redn = {.max_mtime = T0 + 40, .max_ctime = T0 + 40};
    commit_reduce(kv, 0x61, ino, row.generation, 3, &redn, 0);
    uint64_t hits, end, miss;
    efs_meta_stat_cache_counts(&hits, &miss);
    fresh(kv, "full", ino);
    fresh(kv, "full", ino);
    struct efs_txid t = {{0x61}};
    struct efs_txn_parts parts = one_part(efs_kv_lane_shard(ino, 3));
    assert(!efs_txn_decide(kv, efs_txn_coordinator(&t, &parts), &t, EFS_TXN_COMMIT));
    fresh(kv, "full", ino);
    assert(wire.rpc.inode.mtime_nsec == 40);
    efs_meta_stat_cache_counts(&end, &miss);
    assert(end == hits);
    assert(!efs_meta_apply_create_file(kv, &g_at, EFS_ROOT_INO, S_IFREG | 0644, "ap", &ap));
    k269_prime(kv, ap, "append reserve");
    struct efs_opid op;
    struct coord_ctx cc = {.kv = kv};
    uint64_t off;
    mkop(&op, 7, 1);
    assert(!efs_meta_apply_append_reserve(kv, ap, 6, &op, coord_fn, &cc, &off));
    fresh(kv, "ap", ap);
    assert(!efs_meta_apply_append_resolve(kv, ap, off, EFS_META_APPEND_COMPLETED));
    fresh(kv, "ap", ap);
    assert(!efs_meta_apply_unlink(kv, EFS_ROOT_INO, "ap", T0 + 80));
    assert(!efs_meta_apply_create_file(kv, &g_at, EFS_ROOT_INO, S_IFREG | 0644, "ap", &ino));
    assert(ino != ap);
    fresh(kv, "ap", ino);
    efs_kv_lsm_close(kv);
    assert(!failures);
    puts("mode, size, unresolved and decided reduction, append and replacement OK");
    puts(red ? "FAIL expected two LOOKUP hits without lane reads" : "PASS warm LOOKUP");
    return red;
}
