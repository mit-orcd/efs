/* K591: a PREPARE's recovery mark is set after its entry is committed. The recovery pass runs on its own thread
 * without h->mu and cannot see an uncommitted row: a mark set inside the apply could be cleared by a pass that
 * read it, scanned before the commit and found nothing, and the intent that then committed had no mark left.
 * The two calls are renamed below so that the real host_apply and the real pass can be stopped between them. */
#include <pthread.h>
#include <sched.h>
#define efs_kv_lsm_apply_end test_apply_end
#define efs_txn_scan_pending test_scan_pending
#define efs_raft_role test_role
#include "../src/server/raft_host.c"
#undef efs_kv_lsm_apply_end
#undef efs_txn_scan_pending
#undef efs_raft_role
#include "efs/kv_lsm.h"
#include "test_tmpdir.h"
#include <assert.h>
int efs_kv_lsm_apply_end(struct efs_kv *kv, const struct efs_kv_item *cursor);
int efs_txn_scan_pending(struct efs_kv *kv, uint32_t shard, struct efs_txn_pending_rec *out, uint32_t cap,
                         uint32_t *n);
int test_role(const struct efs_raft *r) { (void)r; return EFS_RAFT_LEADER; }

/* As in the server: the applier holds h->mu, so the pass has to be past host_leads (which takes it) when the apply
 * starts. It is stopped in the scan of an older due shard (the decoy), and runs on without the lock. */
enum { PLAIN, PASS_BEFORE_COMMIT, PASS_AFTER_COMMIT, PASS_STRADDLES, COMMIT_FAILS };
static int order, fails;
static struct efs_raft_host *H;
static int at[2], go[2]; /* 0: the decoy's scan, 1: the target's */
static uint32_t pass_found, shard, decoy;
static pthread_t passer;

static void gate(int i)
{
    __atomic_store_n(&at[i], 1, __ATOMIC_RELEASE);
    while (!__atomic_load_n(&go[i], __ATOMIC_ACQUIRE)) sched_yield();
}
static void reached(int i) { while (!__atomic_load_n(&at[i], __ATOMIC_ACQUIRE)) sched_yield(); }
static void open_gate(int i) { __atomic_store_n(&go[i], 1, __ATOMIC_RELEASE); }
static void *pass_thread(void *arg) { host_txn_recover_pass(arg); return NULL; }

int test_scan_pending(struct efs_kv *kv, uint32_t s, struct efs_txn_pending_rec *out, uint32_t cap, uint32_t *n)
{
    int rc = efs_txn_scan_pending(kv, s, out, cap, n);
    if (s == decoy) gate(0);
    if (s == shard) { pass_found = *n; gate(1); }
    return rc;
}

int test_apply_end(struct efs_kv *kv, const struct efs_kv_item *cursor)
{
    if (order == COMMIT_FAILS) { (void)efs_kv_lsm_apply_end(kv, NULL); return EFS_ERR_IO; }
    if (order == PASS_BEFORE_COMMIT) { open_gate(1); open_gate(0); assert(!pthread_join(passer, NULL)); }
    if (order == PASS_STRADDLES) { open_gate(0); reached(1); }
    int rc = efs_kv_lsm_apply_end(kv, cursor);
    if (order == PASS_AFTER_COMMIT) { open_gate(1); open_gate(0); assert(!pthread_join(passer, NULL)); }
    return rc;
}

static void expect(int ok, const char *what);
/* DECIDE_GUARD of a victim that is gone: the ABORT decision row lands on the inode's shard, which this marks. */
static void decide_guard(uint64_t index, uint8_t tx)
{
    uint8_t c[256] = {EFS_MD_CMD_DECIDE_GUARD};
    struct efs_meta_pin_guard g;
    efs_ino_t ino = 1000;
    uint32_t n = 0;
    while (efs_kv_inode_shard(ino) != shard) ino++;
    memset(&g, 0, sizeof(g));
    g.has_txn = 1;
    memset(&g.txid, tx, sizeof(g.txid));
    g.parts.n = 1; g.parts.shard[0] = shard;
    wr64be(c + 1, ino);
    assert(!efs_meta_pin_guard_pack(&g, c + 9, sizeof(c) - 9, &n));
    struct host_group *hg = &H->g[efs_raft_shard_group(shard) == EFS_RAFT_GROUP_SHARD2];
    pthread_mutex_lock(&H->mu);
    (void)host_apply(hg, index, 1, c, 9 + n);
    pthread_mutex_unlock(&H->mu);
    int rc = hg->arc[index & HOST_APPLY_RC_MASK].idx == index ? hg->arc[index & HOST_APPLY_RC_MASK].rc : -1000;
    expect(rc == EFS_ERR_STALE, "the DECIDE_GUARD went in as STALE");
}

static void due(uint32_t s) { H->rec_mark[s] = 1; H->rec_observed[s] = 1; }
static void pass_start(void)
{
    memset(at, 0, sizeof(at)); memset(go, 0, sizeof(go));
    due(decoy); H->rec_hot_next = decoy;
    for (int i = 0; i < HOST_NGROUPS; i++) H->g[i].r = (void *)H, __atomic_store_n(&H->g[i].hosted, 1, __ATOMIC_RELEASE);
    assert(!pthread_create(&passer, NULL, pass_thread, H));
    reached(0);
}

/* PREPARE EXCL of a key in `shard` by transaction `tx`, applied as entry `index`; returns the verdict. */
static int prepare(uint64_t index, uint8_t tx, uint8_t name)
{
    static const uint8_t pay[14];
    uint8_t c[64] = {0};
    struct efs_txid t;
    uint64_t now = now_ns(); /* born now: the pass leaves it alone, it only counts it */
    memset(&t, tx, sizeof(t));
    memcpy(t.bytes, &now, 8);
    c[0] = EFS_MD_CMD_PREPARE; c[1] = EFS_TXN_EXCL; memcpy(c + 2, t.bytes, 16); c[18] = 1; wr32be(c + 19, shard);
    c[24] = 7;
    c[25] = (uint8_t)(shard >> 8); c[26] = (uint8_t)shard; c[27] = EFS_KV_KIND_DENTRY; wr32be(c + 28, name);
    memcpy(c + 32, pay, sizeof(pay));
    struct host_group *g = &H->g[efs_raft_shard_group(shard) == EFS_RAFT_GROUP_SHARD2];
    pthread_mutex_lock(&H->mu);
    (void)host_apply(g, index, 1, c, 32 + sizeof(pay));
    pthread_mutex_unlock(&H->mu);
    return g->arc[index & HOST_APPLY_RC_MASK].idx == index ? g->arc[index & HOST_APPLY_RC_MASK].rc : -1000;
}

static void expect(int ok, const char *what)
{
    printf("%s %s\n", ok ? "ok  " : "RED ", what);
    fails += !ok;
}

int main(void)
{
    static const struct efs_kv_lsm_cfg cfg = {EFS_KV_LSM_NOSYNC, 0, 1u << 20, 0};
    char dir[512];
    snprintf(dir, sizeof(dir), "%s/efs-k591-XXXXXX", efs_test_tmpdir());
    assert(efs_test_mkdtemp(dir));
    H = calloc(1, sizeof(*H)); assert(H);
    assert(!pthread_mutex_init(&H->mu, NULL) && !pthread_mutex_init(&H->wait_mu, NULL) &&
           !pthread_mutex_init(&H->rec_mu, NULL));
    H->kv = efs_kv_lsm_open(dir, &cfg); assert(H->kv);
    H->gc_running = H->running = 1;
    static struct efsd_server srv; /* apply reads the member mode */
    H->s = &srv;
    for (int i = 0; i < HOST_NGROUPS; i++) {
        H->g[i].host = H;
        H->g[i].group = i ? EFS_RAFT_GROUP_SHARD2 : EFS_RAFT_GROUP_SHARD;
    }
    static const struct { int order; const char *what; } arm[] = {
        { PASS_BEFORE_COMMIT, "a pass between the apply and its commit: the mark is there afterwards" },
        { PASS_STRADDLES, "a pass that scanned before the commit and stores after: the mark is there afterwards" },
        { PASS_AFTER_COMMIT, "a pass right after the commit: the mark is there afterwards" },
    };
    uint64_t index[HOST_NGROUPS] = {1, 1};
    for (unsigned a = 0; a < sizeof(arm) / sizeof(arm[0]); a++) {
        decoy = 100 * a + 20;
        shard = decoy + 3; /* same parity, so the same group; the pass reaches it after the decoy */
        int gi = efs_raft_shard_group(shard) == EFS_RAFT_GROUP_SHARD2;
        order = arm[a].order; pass_found = 99;
        due(shard); /* an older mark that is old enough to be looked at */
        pass_start();
        int rc = prepare(index[gi]++, (uint8_t)(a + 1), a + 1);
        if (order == PASS_STRADDLES) {
            open_gate(1);
            assert(!pthread_join(passer, NULL));
        }
        expect(rc == EFS_OK, "the PREPARE went in");
        expect(H->rec_mark[shard] != 0 && H->rec_observed[shard], arm[a].what);
        expect(pass_found == (order == PASS_AFTER_COMMIT), "the pass saw what was committed when it scanned");
        /* The coordinator is gone: nothing else is applied for this transaction. An age period later only the
         * mark brings a pass back to the shard. */
        if (H->rec_mark[shard]) H->rec_mark[shard] = 1;
        order = PLAIN; pass_found = 99;
        pass_start();
        open_gate(1); open_gate(0);
        assert(!pthread_join(passer, NULL));
        expect(pass_found == 1, "with the coordinator gone, a later pass still finds the intent");
    }
    decoy = ~0u;
    /* The same order for a mark on a decision row (unlink-guard, decide-guard, truncate): lost, the row stays. */
    {
        decoy = 500; shard = 503;
        int gd = efs_raft_shard_group(shard) == EFS_RAFT_GROUP_SHARD2;
        order = PASS_BEFORE_COMMIT;
        due(shard);
        pass_start();
        decide_guard(index[gd]++, 33);
        expect(H->rec_mark[shard] != 0, "a decision row's mark is there after a pass between its apply and commit");
        decoy = ~0u;
    }
    /* A BUSY verdict is applied too, and is the only hint for an intent restored from the store. */
    order = PLAIN; shard = 11;
    int gi = efs_raft_shard_group(shard) == EFS_RAFT_GROUP_SHARD2;
    expect(prepare(index[gi]++, 7, 7) == EFS_OK, "the first PREPARE of the key");
    H->rec_mark[shard] = 0; H->rec_observed[shard] = 0;
    expect(prepare(index[gi]++, 8, 7) == EFS_ERR_BUSY, "the second is BUSY");
    expect(H->rec_mark[shard] != 0, "a BUSY verdict marks its shard");
    /* An entry that did not go in marks nothing: it is applied again. */
    order = COMMIT_FAILS; shard = 13;
    gi = efs_raft_shard_group(shard) == EFS_RAFT_GROUP_SHARD2;
    (void)prepare(index[gi]++, 9, 9);
    expect(H->rec_mark[shard] == 0, "an entry whose commit fails marks nothing");
    /* An image installed while the pass is between its scan and the clearing: its intents have no other mark. */
    order = PLAIN; decoy = 700; shard = 703; pass_found = 99;
    due(shard);
    pass_start();
    open_gate(0); reached(1);
    host_rec_mark_all(H);
    open_gate(1);
    assert(!pthread_join(passer, NULL));
    expect(pass_found == 0 && H->rec_mark[shard] != 0, "mark-all during a pass: the empty scan does not clear the mark");
    efs_kv_lsm_close(H->kv);
    printf("%s K591 recovery mark order: %d red\n", fails ? "FAIL" : "PASS", fails);
    return !!fails;
}
