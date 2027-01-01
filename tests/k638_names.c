/* K638. Count calls to the real LSM in parent routing and name resolution.
 * ReadIndex is successful and no client traffic or Raft apply is timed. */
#define main meta_suite_main
#include "test_meta_apply.c"
#undef main
#include "efs/protocol.h"
#include <assert.h>
#include <time.h>

struct host_view { int has; uint64_t applied; };
struct efs_raft_host { struct efs_kv *kv; struct { int id; } *s; int raft_id, gv; };
struct host_txn_read_context { struct efs_raft_host *host; int unhosted_coordinator, covered, coord_leader; };
static struct efs_raft_host server, *g_host = &server;
static int t_lookup_replaced, t_lookup_group, t_lookup_applied, replay, asked, via_parent, via_row;
static struct { uint64_t lk_fwd, lk_total, lk_ri_parent, lk_kv, lk_lanes, lk_getattr; } g_read_prof;
static struct efs_opid_req req;
static int host_txn_read_coord(void *user, const struct efs_txid *t, uint32_t sh, int *dec)
{
    ++asked;
    return efs_txn_decision_get(server.kv, sh, t, dec);
}
static uint64_t rev_of(struct efs_kv *kv, efs_ino_t ino)
{
    return kv->ops == &k269.wrapped ? k269_rev(kv, ino) : efs_kv_lsm_ino_revision(kv, ino);
}

enum change { STABLE, SPLIT, REMOVE, REPLACE, DECIDE };
static enum change race;
static const char *dir;
static efs_ino_t child;
static struct efs_txid tx = {{0x63}};

static void interleave(efs_ino_t parent)
{
    struct efs_kv *kv = server.kv;
    if (race == SPLIT) {
        assert(!efs_meta_dir_begin_split(kv, parent));
    } else if (race == REMOVE) {
        assert(!efs_meta_apply_rmdir(kv, EFS_ROOT_INO, dir, T0+3));
    } else if (race == REPLACE) {
        assert(!efs_meta_apply_unlink(kv, parent, "f", T0+2));
        assert(!efs_meta_apply_create_file(kv, &g_at, parent, S_IFREG|0644, "f", &child));
    } else if (race == DECIDE) {
        struct efs_txn_parts p = one_part(efs_kv_inode_shard(parent));
        assert(!efs_txn_decide(kv, efs_txn_coordinator(&tx, &p), &tx, EFS_TXN_COMMIT));
    }
    race = STABLE;
}

static int normal(struct efs_kv *kv, efs_ino_t parent, const char *name, efs_txn_coord_fn coord,
                  void *ctx, struct efs_meta_dentry *d)
{
    ++via_parent;
    interleave(parent);
    return efs_meta_apply_lookup_tx(kv, parent, name, coord, ctx, d);
}

static int saved(struct efs_kv *kv, const struct efs_meta_row *row, const char *name, efs_txn_coord_fn coord,
                 void *ctx, struct efs_meta_dentry *d)
{
    ++via_row;
    interleave(row->ino);
    return efs_meta_apply_lookup_row_tx(kv, row, name, coord, ctx, d);
}

#define HOST_CMD_MAX 512
#define read_prof_on() 0
#define read_prof_add(a,b) ((void)0)
#define read_prof_tick() ((void)0)
#define now_us_() 0
#define now_ns() T0
#define host_accepting(h) 1
#define host_hosts(h,g) 1
#define host_namespace_leader_hint(h,g) (-1)
#define host_lookup_plan_group(h,p,n,g) (g)
#define host_read_index_pair(...) EFS_OK
#define host_read_index(...) EFS_OK
#define host_read_inode_lanes_covered(...) EFS_OK
#define host_view_get(h,g,v) ((v)->has = 0)
#define host_need_both(n) ((void)0)
#define host_uncached(h,i,g) 0
#define host_uncached_same(h,i,g,w) 0
#define host_fwd_create(...) abort()
#define host_fwd_lookup(...) abort()
#define host_fwd_getattr(...) abort()
#define server_raft_host_mkdir(...) abort()
#define host_expiry_births(h) 0
#define host_expiry_on(h) 0
#define pack_create_cmd(...) EFS_OK
#define host_k652_receipt_gone(...) 0
#define host_namespace_session_admit_covered(...) EFS_OK
#define host_opid_replay(...) replay
#define host_opid_reply_ino(...) (out->status = EFS_INODE_RPC_OK)
#define host_create_refuse(...) EFS_ERR_EXIST
#define stat_to_inode(st,i) ((i)->ino = (st)->ino)
#define set_inode_rc(r,rc,h) ((r)->status = (rc)==EFS_OK ? EFS_INODE_RPC_OK : \
    (rc)==EFS_ERR_BUSY ? EFS_INODE_RPC_BUSY : (rc)==EFS_ERR_NOT_FOUND ? EFS_INODE_RPC_NOT_FOUND : EFS_INODE_RPC_ERROR)
#define efs_kv_lsm_ino_revision rev_of
#define efs_meta_apply_lookup_tx normal
#define efs_meta_apply_lookup_row_tx saved
#include "names.h"

static unsigned call(efs_ino_t p, int create)
{
    if (create) {
        struct efs_msg_inode_reply out;
        uint8_t settled;
        host_create_ex(p, "new", 0644, 1, 1, EFS_CREATE_F_PENDING, 0, &req, efs_kv_inode_shard(p), 1,
                       1u << efs_raft_shard_group(efs_kv_inode_shard(p)), &out, &settled, 0, NULL, 0);
        assert(!settled);
        return out.status;
    }
    struct efs_msg_inode_lookup_reply r;
    host_lookup_once(p, "f", &r);
    if (r.rpc.status == EFS_INODE_RPC_OK)
        assert(r.rpc.inode.ino == child);
    return r.rpc.status;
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
static int measure(efs_ino_t p, int create, int samples)
{
    struct efs_kv *kv = server.kv;
    enum { N = 16384 };
    uint64_t times[N];
    assert(call(p, create) == EFS_INODE_RPC_OK);
    for (int r = 0; r < samples; ++r) {
        uint64_t start = ns();
        for (int i = 0; i < N; ++i) {
            uint64_t begin = ns();
            assert(call(p, create) == EFS_INODE_RPC_OK);
            times[i] = ns() - begin;
        }
        uint64_t elapsed = ns() - start;
        qsort(times, N, sizeof(times[0]), cmp);
        printf("%s rate %.2f/s p95 %llu ns\n", create ? "CREATE" : "LOOKUP",
               N*1e9/elapsed, (unsigned long long)times[N*95/100]);
    }
    k269_wrap(kv);
    kv->ops = &k269.wrapped;
    k269.gets = k269.scans = k269.nread = 0;
    assert(call(p, create) == EFS_INODE_RPC_OK);
    kv->ops = k269.real;
    uint8_t key[EFS_KV_KEY_MAX];
    uint32_t kl;
    assert(!efs_kv_key_inode(efs_kv_inode_shard(p), p, key, &kl));
    int parent_reads = 0;
    for (unsigned i = 0; i < k269.nread; ++i)
        parent_reads += k269.read[i].kl == kl && !memcmp(k269.read[i].key, key, kl);
    printf("%s parent rows %d, store calls %u\n", create ? "CREATE" : "LOOKUP",
           parent_reads, k269.gets + k269.scans);
    return parent_reads != 1;
}

int main(int argc, char **argv)
{
    char path[EFS_TEST_PATH];
    struct efs_kv_lsm_cfg cfg = {EFS_KV_LSM_SYNC, 0, 4, 0};
    efs_test_path(path, sizeof(path), "efs-k638-XXXXXX");
    assert(efs_test_mkdtemp(path));
    struct efs_kv *kv = server.kv = efs_kv_lsm_open(path, &cfg);
    assert(kv && !efs_meta_apply_init(kv, T0));
    mkop(&req.id, 7, 1);
    assert(efs_opid_req_valid(&req) && req.id.session_epoch);
    efs_ino_t p = EFS_ROOT_INO;
    assert(!efs_meta_apply_create_file(kv, &g_at, p, S_IFREG|0644, "f", &child));
    int samples = argc == 2 && !strcmp(argv[1], "--baseline") ? 2 : 1;
    int red = measure(p, 0, samples);
    red |= measure(p, 1, samples);
    via_row = via_parent = 0;
    replay = 1;
    assert(call(p, 1) == EFS_INODE_RPC_OK && !via_row && !via_parent);
    replay = 0;
    for (int c = 0; c <= 1; ++c) {
        for (int change = SPLIT; change <= REPLACE; ++change) {
            char name[32];
            snprintf(name, sizeof(name), "dir-%d-%d", c, change);
            dir = name;
            assert(!efs_meta_apply_mkdir(kv, &g_at, EFS_ROOT_INO, S_IFDIR|0755, name, &p));
            if (change != REMOVE)
                assert(!efs_meta_apply_create_file(kv, &g_at, p, S_IFREG|0644, "f", &child));
            race = change;
            via_parent = via_row = 0;
            unsigned rc = call(p, c);
            assert(race == STABLE);
            printf("%s change=%d status=%u\n", c ? "CREATE" : "LOOKUP", change, rc);
            /* A changed revision must go back through the transaction
             * read. Pending CREATE still goes to apply for authoritative
             * absence and opid replay. This fixture stops before proposal. */
            assert(via_row == 1 && via_parent == 1);
            red |= rc != (!c && change == REMOVE ? EFS_INODE_RPC_NOT_FOUND : EFS_INODE_RPC_OK);
            if (change == SPLIT) {
                via_parent = via_row = 0;
                assert(call(p, 0) == EFS_INODE_RPC_OK && via_parent && !via_row);
            }
        }
    }
    /* While an existing intent is outstanding, a decision can change the
     * visible parent without a put to its inode key. Use the transaction path. */
    p = EFS_ROOT_INO;
    uint8_t key[EFS_KV_KEY_MAX], val[EFS_META_INO_BYTES], old[EFS_META_INO_BYTES];
    uint32_t kl, n = sizeof(old), sh = efs_kv_inode_shard(p);
    struct efs_txn_parts parts = one_part(sh);
    struct efs_meta_row row;
    assert(!efs_meta_apply_get_inode(kv, p, &row));
    assert(!efs_kv_key_inode(sh, p, key, &kl) && !efs_kv_get(kv, key, kl, old, &n));
    row.mode = S_IFDIR | 0711;
    assert(efs_meta_pack_inode(&row, val, sizeof(val)) >= 0);
    assert(!efs_txn_prepare_excl_value(kv, &tx, &parts, key, kl, old, n, EFS_TXN_PUT, val, sizeof(val)));
    via_parent = via_row = asked = 0;
    race = DECIDE;
    assert(call(p, 1) == EFS_INODE_RPC_OK && race == STABLE && asked && via_parent && !via_row);
    puts("receipt replay, split layout and coordinator decision checked");
    efs_kv_lsm_close(kv);
    assert(!failures);
    puts(red ? "FAIL parent reuse or retry" : "PASS single parent fetch and race controls");
    return red;
}
