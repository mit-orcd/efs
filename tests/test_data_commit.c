/* K35 (D42): fsync proves each stripe the file's writes touched.
 * Deterministic, against stubbed storage nodes 1..7: COMMIT only on the
 * nodes holding the file's unproven fragments; success with two durable
 * fragments only after the third is covered by a durable degraded mark;
 * EIO (stripe named in the log) with fewer than two, with an uncertain or
 * re-incarnated member holding a needed fragment, or without the mark.
 * Built with a small table so the full-table sweep is reached. */
#include <stdint.h>
#include <time.h>
static uint64_t test_clock_jump_ms;
static int test_clock_gettime(clockid_t clock, struct timespec *ts)
{
    int rc = clock_gettime(clock, ts);
    uint64_t jump = __atomic_load_n(&test_clock_jump_ms, __ATOMIC_ACQUIRE);
    if (!rc && clock == CLOCK_MONOTONIC) {
        ts->tv_sec += jump / 1000;
        ts->tv_nsec += (long)(jump % 1000) * 1000000L;
        if (ts->tv_nsec >= 1000000000L) { ts->tv_sec++; ts->tv_nsec -= 1000000000L; }
    }
    return rc;
}
#define clock_gettime test_clock_gettime
#ifndef STRIPE_CAP
#define STRIPE_CAP 16u
#endif
#include "../src/client/data_commit.c"
#undef clock_gettime
#include <assert.h>
#include <stdio.h>
#include <unistd.h>

#define NN 8
static struct efs_conn conns[NN];
static int commits[NN], fail_io[NN], fail_net[NN], die_in_commit[NN];
static int hold[NN];          /* reply withheld while set */
static int down[NN];          /* in cooldown and not listening */
static uint64_t epochs[NN];
static uint32_t finds[NN];    /* K490: copies the node says it has found lost (the reply's reserved word) */
static uint64_t reply_at[NN], commit_deadlines[NN], mark_at;
static int expire_commit[NN];
static struct efs_data_commit_history hist[NN][EFS_DATA_COMMIT_RING + 1]; /* a restarted node's barrier history (K110) */
static uint32_t hist_n[NN];
/* K344 DATA_PROVE stub: what a restarted member answers per fragment. Default ABSENT = a member
 * that proves nothing (the behaviour before K344: the fragment counts lost). */
static uint32_t prove_verdict[NN], prove_n[NN], last_type[NN], prove_bad[NN]; /* prove_bad: 1 short reply, 2 rc!=OK, 3 verdict 0 */
static int prove_calls[NN], prove_items[NN], prove_max_batch;
/* A retried PUT acknowledged by the new incarnation while the DATA_PROVE request is out (fired once, in the reply). */
static struct { struct efs_put_ticket t; uint64_t seq[3], ep[3], ack[3]; int armed; } renote;
/* The stubs run on data_commit.c's per-node and prove threads, several at once: what they write, and what they
 * read that another stub call writes, is atomic. The test reads it plain only after the call has joined them. */
int efs_put_ticket_encode(const struct efs_put_ticket *t, uint8_t wire[EFS_PUT_TICKET_WIRE_LEN])
{
    memset(wire, 0, EFS_PUT_TICKET_WIRE_LEN);
    memcpy(wire, &t->ino, sizeof(t->ino)); /* the stub member needs no more */
    return EFS_OK;
}
static int bad_len[NN];       /* reply length not header plus entries (truncated or padded) */
static int end_late[NN];      /* the COMMIT ends unanswered 60 s later, at its own end */
static uint64_t mono_ms(void)
{
    struct timespec ts; clock_gettime(CLOCK_MONOTONIC, &ts);
    return (uint64_t)ts.tv_sec * 1000 + ts.tv_nsec / 1000000;
}
static __thread uint64_t deadline;
uint64_t efs_client_rpc_deadline_ms(void) { return deadline; }
uint64_t efs_net_deadline_ms(void) { return deadline; } /* progress.c */
void efs_client_rpc_set_deadline_ms(uint64_t d) { deadline = d; }
struct efs_conn *efs_client_conn_get(efs_node_id_t id) { assert(id && id < NN); return __atomic_load_n(&down[id], __ATOMIC_ACQUIRE) ? NULL : &conns[id]; }
int efs_client_node_reprobe(efs_node_id_t id) { return !__atomic_load_n(&down[id], __ATOMIC_ACQUIRE); }
void efs_client_conn_release(efs_node_id_t id, struct efs_conn *c) { (void)id; (void)c; }
void efs_client_node_note_reply(efs_node_id_t id) { (void)id; }
void efs_client_conn_drop(efs_node_id_t id, struct efs_conn *c) { (void)id; (void)c; }
void efs_client_conn_await_reply(efs_node_id_t id, struct efs_conn *c) { (void)id; (void)c; } /* K106: the stub member answers at once */
int efs_conn_send_msg(struct efs_conn *c, uint8_t type, const void *p, uint32_t n)
{
    int id = (int)(c - conns);
    if (type == EFS_MSG_DATA_PROVE) {
        const struct efs_msg_data_prove *q = p;
        assert(q && n == sizeof(*q) + q->count * sizeof(struct efs_data_prove_item) && q->count && q->count <= EFS_DATA_PROVE_MAX);
        __atomic_store_n(&last_type[id], type, __ATOMIC_RELEASE);
        __atomic_store_n(&prove_n[id], q->count, __ATOMIC_RELEASE);
        __atomic_fetch_add(&prove_calls[id], 1, __ATOMIC_ACQ_REL);
        __atomic_fetch_add(&prove_items[id], (int)q->count, __ATOMIC_ACQ_REL);
        int most = __atomic_load_n(&prove_max_batch, __ATOMIC_RELAXED);
        while ((int)q->count > most && !__atomic_compare_exchange_n(&prove_max_batch, &most, (int)q->count, 1,
                                                                     __ATOMIC_ACQ_REL, __ATOMIC_RELAXED))
            ;
        return __atomic_load_n(&fail_net[id], __ATOMIC_ACQUIRE) ? -1 : 0;
    }
    assert(type == EFS_MSG_DATA_COMMIT && !p && !n);
    __atomic_store_n(&last_type[id], type, __ATOMIC_RELEASE);
    __atomic_store_n(&commit_deadlines[id], efs_client_rpc_deadline_ms(), __ATOMIC_RELEASE);
    __atomic_fetch_add(&commits[id], 1, __ATOMIC_ACQ_REL);
    return __atomic_load_n(&fail_net[id], __ATOMIC_ACQUIRE) ? -1 : 0;
}
int efs_conn_recv_msg(struct efs_conn *c, uint8_t *type, void **p, uint32_t *n)
{
    int id = (int)(c - conns);
#ifdef EFS_COMMIT_TEST_RECV
    if (EFS_COMMIT_TEST_RECV(id)) return -1;
#endif
    while (__atomic_load_n(&hold[id], __ATOMIC_ACQUIRE))
        usleep(1000);
    while (mono_ms() < reply_at[id]) usleep(1000);
    if (end_late[id]) {
        __atomic_store_n(&test_clock_jump_ms, 60001, __ATOMIC_RELEASE);
        return -1;
    }
    if (expire_commit[id]) return -1;
    if (__atomic_load_n(&last_type[id], __ATOMIC_ACQUIRE) == EFS_MSG_DATA_PROVE) {
        uint32_t cnt = __atomic_load_n(&prove_n[id], __ATOMIC_ACQUIRE);
        if (__atomic_exchange_n(&renote.armed, 0, __ATOMIC_ACQ_REL)) {
            assert(efs_client_stripe_note(&renote.t, renote.seq, renote.ep, renote.ack) == EFS_OK);
        }
        struct efs_msg_data_prove_reply *pr = calloc(1, sizeof(*pr) + cnt * sizeof(uint32_t));
        uint32_t *v = (uint32_t *)(pr + 1);
        pr->rc = prove_bad[id] == 2 ? EFS_ERR_IO : EFS_OK; pr->count = cnt;
        for (uint32_t k = 0; k < cnt; k++)
            v[k] = prove_bad[id] == 3 ? 0 : prove_verdict[id] ? prove_verdict[id] : EFS_PROVE_ABSENT;
        *type = EFS_MSG_DATA_PROVE_REPLY; *p = pr;
        *n = (uint32_t)(sizeof(*pr) + cnt * sizeof(uint32_t)) - (prove_bad[id] == 1 ? 4u : 0u);
        return 0;
    }
    if (die_in_commit[id]) { /* the member died after the request arrived */
        __atomic_store_n(&down[id], 1, __ATOMIC_RELEASE);
        return -1;
    }
    uint32_t nh = hist_n[id];
    struct efs_msg_data_commit_reply *r = calloc(1, sizeof(*r) + nh * sizeof(hist[id][0]));
    r->rc = __atomic_load_n(&fail_io[id], __ATOMIC_ACQUIRE) ? EFS_ERR_IO : EFS_OK;
    r->roots = 1;
    r->reserved = finds[id];
    r->boot_epoch = epochs[id];
    r->history = nh;
    memcpy(r + 1, hist[id], nh * sizeof(hist[id][0]));
    *type = EFS_MSG_DATA_COMMIT_REPLY; *p = r;
    *n = (uint32_t)(sizeof(*r) + nh * sizeof(hist[id][0])) - (bad_len[id] == 1 ? 8u : 0u) + (bad_len[id] == 2 ? 8u : 0u);
    return 0;
}
static int terminal_rc = EFS_ERR_BUSY, terminal_calls;
static uint64_t metadata_deadline;
static int object_queries, object_rc = EFS_ERR_NET, object_live = 1, expire_during_object;
int efs_client_rpc_object_live(efs_ino_t ino, uint64_t gen, uint32_t ci,
                               uint64_t object, int *live_object)
{
    assert(ino && gen && object); (void)ci;
    __atomic_fetch_add(&object_queries, 1, __ATOMIC_ACQ_REL);
    if (expire_during_object) __atomic_store_n(&test_clock_jump_ms, 60001, __ATOMIC_RELEASE);
    __atomic_store_n(&metadata_deadline, efs_client_rpc_deadline_ms(), __ATOMIC_RELEASE);
    if (object_rc == EFS_OK) *live_object = object_live;
    return object_rc;
}
int efs_client_put_terminal(efs_ino_t ino, uint64_t gen, uint32_t ci, uint64_t object)
{
    assert(ino && gen && object); (void)ci;
    __atomic_store_n(&metadata_deadline, efs_client_rpc_deadline_ms(), __ATOMIC_RELEASE);
    __atomic_fetch_add(&terminal_calls, 1, __ATOMIC_ACQ_REL);
    return terminal_rc;
}
static int marks, mark_rc = EFS_OK, publish_during_mark, expire_during_mark;
static uint64_t mark_takes_ms; /* each mark call moves the sweep's clock on */
static efs_ino_t mark_ino; static uint32_t mark_ci, mark_fi; static efs_node_id_t mark_node;
int efs_client_rpc_degraded_mark(efs_ino_t ino, uint64_t inode_gen, uint64_t object,
                                 uint32_t ci, uint32_t fi, efs_node_id_t node)
{
    assert(inode_gen == 5 && object == ino * 1000 + ci);
    __atomic_store_n(&metadata_deadline, efs_client_rpc_deadline_ms(), __ATOMIC_RELEASE);
    if (expire_during_mark) __atomic_store_n(&test_clock_jump_ms, 60001, __ATOMIC_RELEASE);
    __atomic_fetch_add(&test_clock_jump_ms, mark_takes_ms, __ATOMIC_ACQ_REL);
    __atomic_store_n(&mark_at, mono_ms(), __ATOMIC_RELAXED);
    __atomic_store_n(&mark_ino, ino, __ATOMIC_RELAXED); __atomic_store_n(&mark_ci, ci, __ATOMIC_RELAXED);
    __atomic_store_n(&mark_fi, fi, __ATOMIC_RELAXED); __atomic_store_n(&mark_node, node, __ATOMIC_RELAXED);
    __atomic_fetch_add(&marks, 1, __ATOMIC_ACQ_REL);
    if (__atomic_exchange_n(&publish_during_mark, 0, __ATOMIC_ACQ_REL)) {
        struct efs_chunk_rec rec = {.ino=ino, .chunk_index=ci,
            .chunk_generation=object, .file_generation=inode_gen};
        efs_client_stripes_published(&rec, 1);
    }
    return mark_rc;
}

static void reset(void) { memset(commits, 0, sizeof(commits)); marks = 0; }
static void heal(void)
{
    memset(fail_io, 0, sizeof(fail_io)); memset(fail_net, 0, sizeof(fail_net));
    memset(die_in_commit, 0, sizeof(die_in_commit)); memset(down, 0, sizeof(down));
    memset(reply_at, 0, sizeof(reply_at)); memset(expire_commit, 0, sizeof(expire_commit));
    memset(hist_n, 0, sizeof(hist_n)); memset(bad_len, 0, sizeof(bad_len));
    memset(prove_verdict, 0, sizeof(prove_verdict)); memset(prove_bad, 0, sizeof(prove_bad));
    memset(prove_calls, 0, sizeof(prove_calls)); memset(prove_items, 0, sizeof(prove_items)); prove_max_batch = 0;
    memset(end_late, 0, sizeof(end_late));
    memset(finds, 0, sizeof(finds));
}
/* One acknowledged PUT object: ack bit i set = fragment i acknowledged. */
static int put_unpublished(efs_ino_t ino, uint32_t ci, efs_node_id_t a, efs_node_id_t b, efs_node_id_t c,
               unsigned ack)
{
    struct efs_put_ticket t;
    uint64_t seq[3] = {0}, ep[3] = {0}, pos[3] = {0};
    memset(&t, 0, sizeof(t));
    t.ino = ino; t.ci = ci; t.inode_gen = 5; t.object = ino * 1000 + ci;
    t.nodes[0] = a; t.nodes[1] = b; t.nodes[2] = c;
    for (int i = 0; i < 3; i++)
        if (ack & (1u << i)) { seq[i] = efs_client_commit_note(t.nodes[i]); ep[i] = epochs[t.nodes[i]]; }
    return efs_client_stripe_note(&t, seq, ep, pos);
}
/* An object acknowledged by nodes 1, 2, 3 at the given ack positions. */
static int put_acked(efs_ino_t ino, const uint64_t ack[3])
{
    struct efs_put_ticket t;
    uint64_t seq[3], ep[3];
    memset(&t, 0, sizeof(t));
    t.ino = ino; t.inode_gen = 5; t.object = ino * 1000;
    for (int i = 0; i < 3; i++) {
        t.nodes[i] = (efs_node_id_t)(i + 1);
        seq[i] = efs_client_commit_note(t.nodes[i]); ep[i] = epochs[t.nodes[i]];
    }
    return efs_client_stripe_note(&t, seq, ep, ack);
}
/* Existing cases model an acknowledged REPORT before their fsync. */
static int put(efs_ino_t ino, uint32_t ci, efs_node_id_t a, efs_node_id_t b, efs_node_id_t c,
               unsigned ack)
{
    int rc = put_unpublished(ino, ci, a, b, c, ack);
    if (rc == EFS_OK) {
        struct efs_chunk_rec rec = {.ino=ino, .chunk_index=ci,
            .chunk_generation=ino*1000+ci, .file_generation=5};
        efs_client_stripes_published(&rec, 1);
    }
    return rc;
}
static int live(void) { pthread_mutex_lock(&commit_mu); int n = (int)g_st_live; pthread_mutex_unlock(&commit_mu); return n; }

struct fsync_thread { pthread_t t; efs_ino_t ino; int rc, done; };
static void *do_fsync(void *arg)
{
    struct fsync_thread *f = arg;
    f->rc = efs_client_data_commit(f->ino);
    __atomic_store_n(&f->done, 1, __ATOMIC_RELEASE);
    return NULL;
}

static void test_slow_commit_proof(void)
{
    /* A slow third COMMIT retains its full caller deadline. Two matching
     * durable fragments must obtain a mark before that deadline, not after
     * joining the slow worker. Scale only the caller budget, not product
     * timeouts: this is the real production proof path. */
    heal(); assert(!live());
    assert(put(970,0,1,2,3,7)==EFS_OK);
    uint64_t parent=mono_ms()+1000;
    deadline=parent; reply_at[3]=parent+2; expire_commit[3]=1;reset();
    assert(efs_client_data_commit(970)==EFS_OK);
    assert(marks==1 && mark_fi==2 && !live());
    assert(mark_at<parent && metadata_deadline==parent && deadline==parent);
    for(int i=1;i<=3;i++)assert(commit_deadlines[i]==parent);
    deadline=0;heal();

    /* A failed mark is not retried on the worker notification and cannot
     * be replaced with two-fragment success. Obligations survive. */
    assert(put(971,0,1,2,3,7)==EFS_OK);
    parent=mono_ms()+1000;deadline=parent;reply_at[3]=parent+2;expire_commit[3]=1;
    mark_rc=EFS_ERR_IO;reset();
    assert(efs_client_data_commit(971)==EFS_ERR_IO && marks==1 && live()==1);
    assert(deadline==parent && mark_at<parent);
    deadline=0;mark_rc=EFS_OK;heal();reset();
    assert(efs_client_data_commit(971)==EFS_OK && !live());

    /* One durable fragment is never enough, even while another is late. */
    assert(put(972,0,1,2,3,7)==EFS_OK);
    parent=mono_ms()+1000;deadline=parent;reply_at[3]=parent+2;expire_commit[3]=1;fail_io[2]=1;reset();
    assert(efs_client_data_commit(972)==EFS_ERR_IO && !marks && live()==1);
    deadline=0;heal();reset();assert(efs_client_data_commit(972)==EFS_OK && !live());

    /* Do not shorten storage RPC deadlines to reserve metadata time: all
     * three COMMITs may validly finish after the early-proof point. */
    assert(put(973,0,1,2,3,7)==EFS_OK);
    parent=mono_ms()+1000;deadline=parent;
    for(int i=1;i<=3;i++)reply_at[i]=parent-200;
    reset();assert(efs_client_data_commit(973)==EFS_OK && !marks && !live());
    for(int i=1;i<=3;i++)assert(commit_deadlines[i]==parent);
    deadline=0;heal();

    /* A late third success is independent durability proof, so a failed
     * early mark need not be retried or weaken fsync to two fragments. */
    assert(put(974,0,1,2,3,7)==EFS_OK);
    parent=mono_ms()+1000;deadline=parent;reply_at[3]=parent-200;mark_rc=EFS_ERR_IO;reset();
    assert(efs_client_data_commit(974)==EFS_OK && marks==1 && !live());
    deadline=0;mark_rc=EFS_OK;heal();
    puts("slow COMMIT: proof precedes unchanged deadline; missing/failed proof retains obligations PASS");
}

static void test_sweep_deadline(void)
{
    /* One sweep deadline covers the initial metadata call, every stripe,
     * and restoration of the caller's TLS deadline, including errors. */
    assert(put(960,0,1,2,3,7)==EFS_OK);
    down[3]=1; reset(); metadata_deadline=0;
    assert(efs_client_data_commit(960)==EFS_OK && marks==1);
    assert(metadata_deadline && deadline==0);
    assert(put(961,0,1,2,3,7)==EFS_OK);
    struct timespec ts; clock_gettime(CLOCK_MONOTONIC,&ts);
    uint64_t parent=(uint64_t)ts.tv_sec*1000+ts.tv_nsec/1000000+30000;
    deadline=parent; reset();
    assert(efs_client_data_commit(961)==EFS_OK && metadata_deadline==parent && deadline==parent);
    deadline=0;
    assert(put(965,0,1,2,3,7)==EFS_OK);
    clock_gettime(CLOCK_MONOTONIC,&ts);
    parent=(uint64_t)ts.tv_sec*1000+ts.tv_nsec/1000000+300000;
    deadline=parent; reset();
    assert(efs_client_data_commit(965)==EFS_OK && metadata_deadline<parent && deadline==parent);
    deadline=0;
    assert(put(962,0,1,2,3,7)==EFS_OK);
    assert(put(962,1,1,2,3,7)==EFS_OK);
    reset(); expire_during_mark=1;
    assert(efs_client_data_commit(962)==EFS_ERR_IO && marks==1 && live()==2 && deadline==0);
    expire_during_mark=0; test_clock_jump_ms=0;
    reset(); assert(efs_client_data_commit(962)==EFS_OK && marks==2 && !live());
    heal();
}

/* K171: a plain fsync runs in a scope with no end. Its proof has no total: B
 * after its start or the last call that settled a stripe. */
static void test_sweep_progress(void)
{
    /* Without a scope the sweep keeps its 60 s: the third mark is too late. */
    for (uint32_t ci = 0; ci < 3; ci++) assert(put(967, ci, 1, 2, 3, 7) == EFS_OK);
    down[3] = 1; mark_takes_ms = 25000; reset();
    assert(efs_client_data_commit(967) == EFS_ERR_IO && marks == 3 && live() == 1 && !deadline);
    mark_takes_ms = 0; test_clock_jump_ms = 0;
    reset(); assert(efs_client_data_commit(967) == EFS_OK && marks == 1 && !live());
    heal();
    struct efs_wait_scope scope;
    efs_wait_scope_enter(&scope, 0);
    /* Three marks 25 s apart, 75 s together. */
    for (uint32_t ci = 0; ci < 3; ci++) assert(put(967, ci, 1, 2, 3, 7) == EFS_OK);
    down[3] = 1; mark_takes_ms = 25000; reset();
    assert(efs_client_data_commit(967) == EFS_OK && marks == 3 && !live() && !deadline);
    test_clock_jump_ms = 0;
    /* A call that fails after B ends the sweep: the second stripe gets none. */
    for (uint32_t ci = 0; ci < 2; ci++) assert(put(968, ci, 1, 2, 3, 7) == EFS_OK);
    mark_takes_ms = 31000; mark_rc = EFS_ERR_NET; reset();
    assert(efs_client_data_commit(968) == EFS_ERR_IO && marks == 1 && live() == 2 && !deadline);
    mark_takes_ms = 0; mark_rc = EFS_OK; test_clock_jump_ms = 0;
    reset(); assert(efs_client_data_commit(968) == EFS_OK && marks == 2 && !live());
    /* One member hung: its COMMIT ends at its own end, then the mark. */
    heal();
    assert(put(969, 0, 1, 2, 3, 7) == EFS_OK);
    end_late[3] = 1; reset();
    assert(efs_client_data_commit(969) == EFS_OK && marks == 1 && mark_fi == 2 && !live() && !deadline);
    test_clock_jump_ms = 0; heal();
    efs_wait_scope_leave(&scope);
    puts("K171 proof of a plain fsync: bounded by progress, a hung member's COMMIT leaves time to mark PASS");
}

static void test_retired_objects(void)
{
    /* Two lost fragments do not keep a retired, closed object forever.
     * Closure alone is insufficient: require a fresh authoritative absence
     * query; a present base/span or uncertain read must still fail. */
    assert(put_unpublished(963,0,1,2,3,7)==EFS_OK);
    struct efs_put_ticket closed={.ino=963,.inode_gen=5,.object=963000};
    efs_client_stripe_closed(&closed);
    epochs[2]++; epochs[3]++;
    object_rc=EFS_ERR_NET; object_queries=0; reset();
    assert(efs_client_data_commit(963)==EFS_ERR_IO && live()==1 && object_queries==1 && !marks);
    object_rc=EFS_OK; object_live=1;
    reset(); assert(efs_client_data_commit(963)==EFS_ERR_IO && live()==1 && !marks);
    object_live=0; expire_during_object=1;
    reset(); assert(efs_client_data_commit(963)==EFS_ERR_IO && live()==1 && !marks && !deadline);
    expire_during_object=0; test_clock_jump_ms=0;
    reset(); assert(efs_client_data_commit(963)==EFS_OK && !live() && !marks && metadata_deadline && !deadline);
    /* No closure or publication: even a configured absent reply is not a
     * certificate. Terminal failure retains; terminal success precedes read. */
    assert(put_unpublished(964,0,1,2,3,7)==EFS_OK);
    epochs[2]++; epochs[3]++;
    terminal_rc=EFS_ERR_BUSY; object_queries=0;
    reset(); assert(efs_client_data_commit(964)==EFS_ERR_IO && live()==1 && !object_queries && !marks);
    terminal_rc=EFS_OK;
    reset(); assert(efs_client_data_commit(964)==EFS_OK && !live() && object_queries==1 && !marks);
    /* Published then removed, with all three old incarnations gone. The
     * read, rather than a fragment count or closure alone, permits cleanup. */
    assert(put(966,0,1,2,3,7)==EFS_OK);
    epochs[1]++; epochs[2]++; epochs[3]++;
    reset(); assert(efs_client_data_commit(966)==EFS_OK && !live() && !marks);
    terminal_rc=EFS_ERR_BUSY; object_rc=EFS_ERR_NET; object_live=1; heal();
}

/* K110 table: every combination (54 of 64: a record needs two acknowledged
 * fragments) of a fragment's four possible fates over the three nodes. F: acknowledged by the incarnation that answers the COMMIT.
 * C: acknowledged by an incarnation that was replaced and whose barrier
 * covers it. N: replaced and acknowledged after its last barrier. U: never
 * acknowledged (published degraded, the publication carries the mark).
 * Durable = F or C. A stripe needs two durable; the third is marked now (N) or
 * already covered (U); fewer than two is EIO and nothing is marked. Before
 * K110 a C behaved as an N. Runs last: failed stripes stay in the table. */
static void test_history_table(void)
{
    const char fate[4] = {'F', 'C', 'N', 'U'};
    const uint64_t p100 = efs_put_ack_make(0, 100), p101 = efs_put_ack_make(0, 101);
    efs_ino_t ino = 2000;
    heal();
    /* hist_on = 0 is the behaviour before K110 (no history in the replies): a
     * covered fragment is lost like any other of a replaced incarnation. */
    for (int hist_on = 1; hist_on >= 0; hist_on--)
    for (unsigned code = 0; code < 64; code++) {
        char st[3] = {fate[code & 3], fate[(code >> 2) & 3], fate[(code >> 4) & 3]};
        if ((st[0] == 'U') + (st[1] == 'U') + (st[2] == 'U') > 1)
            continue; /* a record needs two acknowledged fragments */
        struct efs_put_ticket t; uint64_t seq[3] = {0}, ep[3] = {0}, ack[3] = {0};
        memset(&t, 0, sizeof(t)); ino++;
        t.ino = ino; t.inode_gen = 5; t.object = ino * 1000;
        int durable = 0, lost_n = 0, unacked = (st[0] == 'U') + (st[1] == 'U') + (st[2] == 'U');
        for (int i = 0; i < 3; i++) {
            t.nodes[i] = (efs_node_id_t)(i + 1);
            epochs[i + 1] = (st[i] == 'C' || st[i] == 'N') ? 300 : 500;
            if (st[i] != 'U') {
                seq[i] = efs_client_commit_note(t.nodes[i]); ep[i] = epochs[i + 1];
                ack[i] = st[i] == 'N' ? p101 : p100;
            }
            durable += st[i] == 'F' || (st[i] == 'C' && hist_on);
            lost_n += st[i] == 'N' || (st[i] == 'C' && !hist_on);
        }
        assert(efs_client_stripe_note(&t, seq, ep, ack) == EFS_OK);
        struct efs_chunk_rec rec = {.ino=ino, .chunk_index=0, .chunk_generation=ino*1000, .file_generation=5};
        efs_client_stripes_published(&rec, 1);
        const int before = live();
        for (int i = 0; i < 3; i++) {
            epochs[i + 1] = (st[i] == 'F' || st[i] == 'U') ? 500 : 501;
            if (hist_on && (st[i] == 'C' || st[i] == 'N')) {
                hist[i + 1][0] = (struct efs_data_commit_history){.verifier = 300, .position = 100};
                hist_n[i + 1] = 1;
            }
        }
        reset();
        /* K125: with fewer than two durable a never-acknowledged slot's mark still stands. */
        mark_rc = durable < 2 ? EFS_ERR_STALE : EFS_OK;
        int rc = efs_client_data_commit(ino);
        if (durable >= 3 || durable == 2) {
            assert(rc == EFS_OK && live() == before - 1);
            assert(marks == (lost_n == 1 ? 1 : 0));
        } else {
            /* One durable, one open and one never-acknowledged slot asks the
             * server whether that slot was rebuilt (K125); STALE keeps EIO. */
            assert(rc == EFS_ERR_IO && marks == (durable == 1 && unacked == 1) && live() == before);
            /* Retire it (the object is gone) so the table does not fill. */
            object_rc = EFS_OK; object_live = 0; reset();
            assert(efs_client_data_commit(ino) == EFS_OK && live() == before - 1 && marks == (durable == 1 && unacked == 1));
            object_rc = EFS_ERR_NET; object_live = 1;
        }
        heal();
    }
    mark_rc = EFS_OK;
    /* A reply whose length is not header plus its entries (truncated or
     * padded) is no proof: a covered fragment on that node stays unproven and
     * is marked, the other two being durable. */
    for (int mode = 1; mode <= 5; mode++) {   /* 1,2 length; 3 zero verifier; 4 position over 56 bits; 5 root out of range */
        ino++;
        struct efs_put_ticket t; uint64_t seq[3], ep[3], ack[3] = {p100, p100, p100};
        memset(&t, 0, sizeof(t)); t.ino = ino; t.inode_gen = 5; t.object = ino * 1000;
        epochs[1] = epochs[2] = 500; epochs[3] = 300;
        for (int i = 0; i < 3; i++) {
            t.nodes[i] = (efs_node_id_t)(i + 1);
            seq[i] = efs_client_commit_note(t.nodes[i]); ep[i] = epochs[i + 1];
        }
        assert(efs_client_stripe_note(&t, seq, ep, ack) == EFS_OK);
        struct efs_chunk_rec rec = {.ino=ino, .chunk_index=0, .chunk_generation=ino*1000, .file_generation=5};
        efs_client_stripes_published(&rec, 1);
        epochs[3] = 501;
        hist[3][0] = (struct efs_data_commit_history){.verifier = 300, .position = 100};
        hist_n[3] = 1;
        if (mode >= 3) {   /* a valid, covering entry plus one bad entry: the whole reply is refused */
            hist[3][1] = hist[3][0];
            if (mode == 3) hist[3][1].verifier = 0;
            if (mode == 4) hist[3][1].position |= 1ull << 56;
            if (mode == 5) hist[3][1].root = EFS_MAX_STORAGE_PATHS;
            hist_n[3] = 2;
        }
        bad_len[3] = mode <= 2 ? mode : 0;
        reset();
        assert(efs_client_data_commit(ino) == EFS_OK && marks == 1 && mark_fi == 2);
        heal();
    }
}


/* K344: a member restarted more often than its barrier-history ring is deep (EFS_DATA_COMMIT_RING = 7)
 * has no entry for the incarnation that acknowledged an old fragment: LLD, one durable, EIO (K110 sigkill-8k
 * on intel2, 13 to 17 restarts). The member then proves the fragment from the client's record. */
static void test_ring_depth(void)
{
    efs_ino_t ino = 3000;
    const uint64_t p100 = efs_put_ack_make(0, 100);
    enum { BOTH_PROVEN, ONE_ABSENT, BOTH_ABSENT, ERRORS, SHORT_REPLY, RC_IO, ZERO_VERDICT, IN_RING, SAME_BOOT, UNPUBLISHED, RETRIED, MODES };
    for (int mode = 0; mode < MODES; mode++) {
        ino++;
        heal();
        struct efs_put_ticket t; uint64_t seq[3], ep[3], ack[3] = {p100, p100, p100};
        memset(&t, 0, sizeof(t)); t.ino = ino; t.inode_gen = 5; t.object = ino * 1000;
        /* nodes 1 and 3 acknowledged in incarnation 300, node 2 in 500 (restarted not at all) */
        epochs[1] = epochs[3] = 300; epochs[2] = 500;
        for (int i = 0; i < 3; i++) {
            t.nodes[i] = (efs_node_id_t)(i + 1);
            seq[i] = efs_client_commit_note(t.nodes[i]); ep[i] = epochs[i + 1];
        }
        assert(efs_client_stripe_note(&t, seq, ep, ack) == EFS_OK);
        struct efs_chunk_rec rec = {.ino=ino, .chunk_index=0, .chunk_generation=ino*1000, .file_generation=5};
        if (mode != UNPUBLISHED)
            efs_client_stripes_published(&rec, 1);
        const int before = live();
        if (mode != SAME_BOOT)
            epochs[1] = epochs[3] = 308; /* eight restarts later */
        for (int n = 1; n <= 3; n += 2) { /* the ring: the last 7 predecessors; 300 only when IN_RING */
            for (uint32_t k = 0; k < EFS_DATA_COMMIT_RING; k++)
                hist[n][k] = (struct efs_data_commit_history){.verifier = 301 + k, .position = 100};
            if (mode == IN_RING)
                hist[n][0].verifier = 300;
            hist_n[n] = EFS_DATA_COMMIT_RING;
        }
        prove_verdict[1] = prove_verdict[3] = EFS_PROVE_PROVEN;
        if (mode == ONE_ABSENT) prove_verdict[3] = EFS_PROVE_ABSENT;
        if (mode == BOTH_ABSENT) prove_verdict[1] = prove_verdict[3] = EFS_PROVE_ABSENT;
        if (mode == ERRORS) prove_verdict[1] = prove_verdict[3] = EFS_PROVE_ERROR;
        if (mode == SHORT_REPLY) prove_bad[1] = prove_bad[3] = 1;
        if (mode == RC_IO) prove_bad[1] = prove_bad[3] = 2;
        if (mode == ZERO_VERDICT) prove_bad[1] = prove_bad[3] = 3;
        if (mode == RETRIED) { /* node 1's fragment is written again and acknowledged by incarnation 308 meanwhile */
            memset(&renote, 0, sizeof(renote));
            renote.t = t; renote.seq[0] = efs_client_commit_note(1); renote.ep[0] = 308;
            renote.ack[0] = efs_put_ack_make(0, 900);
            renote.seq[1] = seq[1]; renote.ep[1] = 500; renote.ack[1] = p100; /* durable already: not replaced */
            renote.armed = 1;
        }
        reset();
        int rc = efs_client_data_commit(ino);
        const int asked = prove_items[1] + prove_items[3];
        switch (mode) {
        case BOTH_PROVEN: /* durable 3: no mark */
            assert(rc == EFS_OK && live() == before - 1 && marks == 0 && prove_items[1] == 1 && prove_items[3] == 1 && prove_items[2] == 0);
            break;
        case ONE_ABSENT: /* two durable, one lost: the existing degraded mark */
            assert(rc == EFS_OK && live() == before - 1 && marks == 1 && mark_fi == 2 && asked == 2);
            break;
        case BOTH_ABSENT: /* one durable: EIO, exactly as before K344 */
            assert(rc == EFS_ERR_IO && marks == 0 && live() == before && asked == 2);
            break;
        case ERRORS: case SHORT_REPLY: case RC_IO: case ZERO_VERDICT: /* not proven: EIO, the record stays */
            assert(rc == EFS_ERR_IO && marks == 0 && live() == before && asked >= 2);
            break;
        case IN_RING: /* the ring is the fast path: no DATA_PROVE */
            assert(rc == EFS_OK && live() == before - 1 && marks == 0 && asked == 0);
            break;
        case UNPUBLISHED: /* no REPORT yet: the member's ticket proves nothing about a mapping; lost as before */
            assert(rc == EFS_ERR_IO && marks == 0 && live() == before && asked == 0);
            break;
        case RETRIED: /* the verdict was about the older ack: node 1 is not marked durable; two durable, one degraded mark */
            assert(rc == EFS_OK && marks == 1 && mark_fi == 0 && prove_items[1] == 1 && !renote.armed);
            break;
        case SAME_BOOT: /* the incarnation did not change: COMMIT proves it, no DATA_PROVE */
            assert(rc == EFS_OK && live() == before - 1 && marks == 0 && asked == 0);
            break;
        }
        if (rc != EFS_OK) { /* retire the record (the object is gone) so the table does not fill */
            heal(); object_rc = EFS_OK; object_live = 0; terminal_rc = EFS_OK; reset();
            assert(efs_client_data_commit(ino) == EFS_OK && live() == before - 1);
            object_rc = EFS_ERR_NET; object_live = 1; terminal_rc = EFS_ERR_BUSY;
        }
        heal();
    }
}

#ifdef EFS_K171_SLOW_MEMBER
/* An fsync whose operation can be cancelled: rec is its record. */
struct killed_fsync { pthread_t t; struct efs_progress *rec; int rc, done; };
static void *do_killed_fsync(void *arg)
{
    struct killed_fsync *f = arg;
    struct efs_wait_scope scope;
    efs_wait_scope_enter(&scope, 0);
    __atomic_store_n(&f->rec, scope.rec, __ATOMIC_RELEASE);
    f->rc = efs_client_data_commit(983);
    efs_wait_scope_leave(&scope);
    __atomic_store_n(&f->done, 1, __ATOMIC_RELEASE);
    return NULL;
}
/* A cancel (K171: a killed process) with one COMMIT still running: the proof
 * does not start, so a healthy fragment is not marked and no ticket is closed.
 * The thread is still joined, and the obligation is the next fsync's. */
static void test_cancelled_proof(void)
{
    struct killed_fsync f = {0};
    heal(); assert(!live());
    assert(put(983, 0, 1, 2, 3, 7) == EFS_OK);
    int closed = __atomic_load_n(&terminal_calls, __ATOMIC_ACQUIRE);
    __atomic_store_n(&hold[3], 1, __ATOMIC_RELEASE); reset();
    assert(!pthread_create(&f.t, NULL, do_killed_fsync, &f));
    while (!__atomic_load_n(&commits[3], __ATOMIC_ACQUIRE)) usleep(1000);
    usleep(4 * EFS_WAIT_B_MS * 1000); /* the other two have answered */
    efs_wait_cancel(__atomic_load_n(&f.rec, __ATOMIC_ACQUIRE));
    usleep(4 * EFS_WAIT_B_MS * 1000);
    assert(!__atomic_load_n(&f.done, __ATOMIC_ACQUIRE)); /* the stack job is still running */
    assert(!__atomic_load_n(&marks, __ATOMIC_ACQUIRE));
    __atomic_store_n(&hold[3], 0, __ATOMIC_RELEASE);
    assert(!pthread_join(f.t, NULL));
    assert(f.rc == EFS_ERR_BUSY && !marks && live() == 1);
    assert(__atomic_load_n(&terminal_calls, __ATOMIC_ACQUIRE) == closed);
    heal(); reset();
    assert(efs_client_data_commit(983) == EFS_OK && !marks && !live());
    puts("K171 cancelled proof: no mark and no ticket close with a COMMIT still running; the next fsync proves it PASS");
}

/* K171: a member that is slow, not stuck. test_k171_commit_wait.py builds this
 * with a small EFS_WAIT_B_MS, so "B passed" comes long before the proof's
 * reserve. A third COMMIT that answers after B is waited for and nothing is
 * marked, inside an enclosing wait scope too; one that ends unanswered is
 * marked then; one still running at the reserve is marked there, in time. */
static void test_slow_member(void)
{
    for (int scoped = 0; scoped < 2; scoped++) {
        struct efs_wait_scope scope;
        heal(); assert(!live());
        if (scoped) efs_wait_scope_enter(&scope, 0);

        assert(put(980, 0, 1, 2, 3, 7) == EFS_OK);
        uint64_t answer = mono_ms() + 3 * EFS_WAIT_B_MS;
        reply_at[3] = answer; reset();
        assert(efs_client_data_commit(980) == EFS_OK);
        assert(!marks && !live() && mono_ms() >= answer);
        /* An enclosing operation heard the two answers that came. */
        if (scoped) assert(__atomic_load_n(&efs_wait_record()->event_ms, __ATOMIC_ACQUIRE));
        heal();

        assert(put(981, 0, 1, 2, 3, 7) == EFS_OK);
        uint64_t end = mono_ms() + 3 * EFS_WAIT_B_MS;
        reply_at[3] = end; expire_commit[3] = 1; reset();
        assert(efs_client_data_commit(981) == EFS_OK);
        assert(marks == 1 && mark_fi == 2 && !live() && mark_at >= end);
        heal();

        if (!scoped) continue; /* without a scope slow-proof has the reserve */
        assert(put(982, 0, 1, 2, 3, 7) == EFS_OK);
        uint64_t parent = mono_ms() + 1000;
        deadline = parent; reply_at[3] = parent + 2; expire_commit[3] = 1; reset();
        assert(efs_client_data_commit(982) == EFS_OK);
        assert(marks == 1 && !live() && mark_at >= parent - 250 && mark_at < parent);
        assert(metadata_deadline == parent); /* a deadline stays the proof's end */
        deadline = 0; heal();
        efs_wait_scope_leave(&scope);
    }
    puts("K171 slow member: a COMMIT answering after B is not marked; one that ended unanswered, or runs at the reserve, is PASS");
}
#endif

int main(int argc, char **argv)
{
#ifdef EFS_K171_SLOW_MEMBER
    for (int i = 1; i < NN; i++) epochs[i] = 101;
    test_slow_member();
    test_cancelled_proof();
    return 0;
#endif
    assert(argc == 1 || (argc == 2 &&
           (!strcmp(argv[1], "deadline") || !strcmp(argv[1], "retirement") || !strcmp(argv[1], "slow-proof") ||
            !strcmp(argv[1], "progress"))));
    for (int i = 1; i < NN; i++) epochs[i] = 101;
    if (argc == 1 || !strcmp(argv[1], "slow-proof")) test_slow_commit_proof();
    if (argc == 1 || !strcmp(argv[1], "deadline")) test_sweep_deadline();
    if (argc == 1 || !strcmp(argv[1], "progress")) test_sweep_progress();
    if (argc == 1 || !strcmp(argv[1], "retirement")) test_retired_objects();
    if (argc > 1) return 0;
    /* Full-table pressure before REPORT: NOT_FOUND is not a retirement
     * certificate. All obligations survive, and the new PUT gets BUSY. */
    for (efs_ino_t ino=900; ino<916; ino++)
        assert(put_unpublished(ino,0,1,2,3,7)==EFS_OK);
    epochs[3]++;
    mark_rc=EFS_ERR_NOT_FOUND;
    reset(); assert(put_unpublished(916,0,1,2,3,7)==EFS_ERR_BUSY);
    assert(marks==16 && live()==16 && stripe_find(900,0,900000));
    mark_rc=EFS_OK;
    for (efs_ino_t ino=900; ino<916; ino++) {
        struct efs_chunk_rec rec={.ino=ino,.chunk_generation=ino*1000,.file_generation=5};
        efs_client_stripes_published(&rec,1);
        assert(efs_client_data_commit(ino)==EFS_OK);
    }
    assert(!live());
    /* A publication acknowledgement during the mark RPC is too late to
     * justify this RPC's earlier NOT_FOUND. Retry must actually mark. */
    assert(put_unpublished(950,0,1,2,3,7)==EFS_OK);
    struct efs_chunk_rec wrong={.ino=950,.chunk_generation=950000,.file_generation=6};
    efs_client_stripes_published(&wrong,1);
    assert(!stripe_find(950,0,950000)->published);
    epochs[3]++; mark_rc=EFS_ERR_NOT_FOUND; publish_during_mark=1;
    reset(); assert(efs_client_data_commit(950)==EFS_ERR_IO);
    assert(live()==1 && stripe_find(950,0,950000)->published);
    mark_rc=EFS_OK;
    reset(); assert(efs_client_data_commit(950)==EFS_OK && marks==1 && !live());
    /* A replay's abandoned object: local done/missing state does not
     * authorize retirement. A durable terminal ticket AND a new absence
     * check do; a present mapping still needs its degraded mark. */
    assert(put_unpublished(951,0,1,2,3,7)==EFS_OK);
    down[3]=1;mark_rc=EFS_ERR_NOT_FOUND;terminal_rc=EFS_ERR_BUSY;
    reset();assert(efs_client_data_commit(951)==EFS_ERR_IO && live()==1 && marks==1);
    terminal_rc=EFS_ERR_NET;
    reset();assert(efs_client_data_commit(951)==EFS_ERR_IO && live()==1 && marks==1);
    terminal_rc=EFS_OK;
    reset();assert(efs_client_data_commit(951)==EFS_OK && !live() && marks==2);
    assert(put_unpublished(952,0,1,2,3,7)==EFS_OK);
    struct efs_put_ticket wrong_ticket={.ino=952,.inode_gen=6,.object=952000};
    efs_client_stripe_closed(&wrong_ticket);
    assert(!stripe_find(952,0,952000)->closed);
    wrong_ticket.inode_gen=5;efs_client_stripe_closed(&wrong_ticket);
    reset();assert(efs_client_data_commit(952)==EFS_OK && !live() && marks==1);
    terminal_rc=EFS_ERR_BUSY;mark_rc=EFS_OK;heal();
    /* Nothing written: nothing to prove, no COMMIT. */
    reset(); assert(efs_client_data_commit(9) == EFS_OK && !commits[1]);
    assert(efs_client_data_commit(0) == EFS_ERR_INVAL);
    /* All up: COMMIT only the stripe's three nodes, never node 4. */
    assert(put(10, 0, 1, 2, 3, 7) == EFS_OK);
    reset(); assert(efs_client_data_commit(10) == EFS_OK);
    assert(commits[1] == 1 && commits[2] == 1 && commits[3] == 1 && !commits[4] && !marks);
    reset(); assert(efs_client_data_commit(10) == EFS_OK && !commits[1] && !live());
    /* An unrelated member down (node 4, four members): success, no mark. */
    down[4] = 1;
    assert(put(11, 0, 1, 2, 3, 7) == EFS_OK);
    reset(); assert(efs_client_data_commit(11) == EFS_OK && !commits[4] && !marks);
    heal();
    /* A member down before the write: acknowledged on 1 and 2, published
     * degraded (W154 mark in the publication's batch); node 3 is never
     * asked and no further mark is needed. */
    down[3] = 1;
    assert(put(12, 0, 1, 2, 3, 3) == EFS_OK);
    reset(); assert(efs_client_data_commit(12) == EFS_OK);
    assert(commits[1] == 1 && commits[2] == 1 && !commits[3] && !marks && !live());
    heal();
    /* A member down after the write, before fsync: two durable, the third
     * unproven, so the degraded mark is written before success. */
    assert(put(13, 2, 1, 2, 3, 7) == EFS_OK);
    down[3] = 1;
    reset(); assert(efs_client_data_commit(13) == EFS_OK);
    /* K524: also what fsync() does when the client refuses a member it has recorded full (conn_get() NULL): the
     * other two commit, the stripe is marked for rebuild, success. */
    assert(commits[1] == 1 && commits[2] == 1 && !commits[3]);
    assert(marks == 1 && mark_ino == 13 && mark_ci == 2 && mark_fi == 2 && mark_node == 3 && !live());
    heal();
    /* A member that dies during COMMIT (request sent, no reply). */
    assert(put(14, 0, 1, 2, 3, 7) == EFS_OK);
    die_in_commit[2] = 1;
    reset(); assert(efs_client_data_commit(14) == EFS_OK);
    assert(commits[2] == 1 && marks == 1 && mark_fi == 1 && mark_node == 2 && !live());
    heal();
    /* Two members down: EIO, no mark, and EIO again while they stay away;
     * the record is kept, so once both return with the same incarnation
     * their fragments are proven durable after all, without a mark. */
    assert(put(15, 0, 1, 2, 3, 7) == EFS_OK);
    down[2] = down[3] = 1;
    reset(); assert(efs_client_data_commit(15) == EFS_ERR_IO && !marks);
    reset(); assert(efs_client_data_commit(15) == EFS_ERR_IO && !marks && live() == 1);
    heal();
    reset(); assert(efs_client_data_commit(15) == EFS_OK && !marks && !live());
    /* One member down at the write and a second before fsync: one durable
     * fragment is proof only once the leader rebuilt the missing slot (K125);
     * until then (STALE) EIO, with the open slot's mark asked once. */
    assert(put(16, 0, 1, 2, 3, 3) == EFS_OK);
    fail_net[2] = 1; mark_rc = EFS_ERR_STALE; /* the leader has not rebuilt node 3's slot */
    reset(); assert(efs_client_data_commit(16) == EFS_ERR_IO && marks == 1 && mark_fi == 1 && !commits[3]);
    mark_rc = EFS_OK; heal();
    reset(); assert(efs_client_data_commit(16) == EFS_OK && !live());
    /* K125: the same stripe once the leader rebuilt node 3's slot: the server
     * accepts the mark of the open slot, so two fragments are durable and fsync
     * succeeds while node 2 is still away. STALE (not rebuilt) keeps EIO, the
     * record stays and a later fsync proves it. */
    assert(put(1601, 0, 1, 2, 3, 3) == EFS_OK);
    down[2] = 1; mark_rc = EFS_ERR_STALE;
    reset(); assert(efs_client_data_commit(1601) == EFS_ERR_IO && marks == 1 && live() == 1);
    mark_rc = EFS_OK;
    reset(); assert(efs_client_data_commit(1601) == EFS_OK && marks == 1 && mark_ino == 1601 &&
                    mark_fi == 1 && mark_node == 2 && !live());
    heal();
    /* K111: the other fragment was acknowledged by a member that restarted
     * (L, no barrier covers it). The rebuilt never-acknowledged slot proves it
     * the same way; without the rebuild it stays EIO. */
    assert(put(1602, 0, 1, 2, 3, 3) == EFS_OK);
    epochs[2] = 777; mark_rc = EFS_ERR_STALE;
    reset(); assert(efs_client_data_commit(1602) == EFS_ERR_IO && marks == 1 && live() == 1);
    mark_rc = EFS_OK;
    reset(); assert(efs_client_data_commit(1602) == EFS_OK && mark_fi == 1 && !live());
    epochs[2] = 101; heal();
    /* A mark that cannot be asked proves nothing and the absence check still
     * retires a superseded object. */
    assert(put(1603, 0, 1, 2, 3, 3) == EFS_OK);
    down[2] = 1; mark_rc = EFS_ERR_NOT_FOUND;
    reset(); assert(efs_client_data_commit(1603) == EFS_ERR_IO && live() == 1);
    object_rc = EFS_OK; object_live = 0;
    reset(); assert(efs_client_data_commit(1603) == EFS_OK && !live());
    object_rc = EFS_ERR_NET; object_live = 1; mark_rc = EFS_OK; heal();
    /* Incarnation mismatch: node 3 restarted with a new verifier before its
     * fragment was committed. Not needed: marked, success. Two such members
     * hold needed fragments: EIO for good (never resent, never forgotten). */
    assert(put(17, 0, 1, 2, 3, 7) == EFS_OK);
    epochs[3] = 102;
    reset(); assert(efs_client_data_commit(17) == EFS_OK && marks == 1 && mark_fi == 2);
    assert(put(18, 0, 1, 2, 3, 7) == EFS_OK);
    epochs[2] = 102; epochs[3] = 103;
    reset(); assert(efs_client_data_commit(18) == EFS_ERR_IO && !marks);
    reset(); assert(efs_client_data_commit(18) == EFS_ERR_IO && !marks && live() == 1);
    const int lost = live(); /* ino 18 stays: its proof can never come */
    /* K110: members killed and restarted before the COMMIT. The restarted
     * member's history says its old incarnation (300) completed a barrier
     * covering root 0 up to position 100: a fragment acknowledged at or
     * before that is durable, anything else stays lost. */
    {
        const uint64_t p100 = efs_put_ack_make(0, 100), p101 = efs_put_ack_make(0, 101);
        epochs[1] = epochs[2] = epochs[3] = 300;
        const uint64_t covered[3] = {p100, p100, p100};
        assert(put_acked(60, covered) == EFS_OK);
        epochs[2] = 301; epochs[3] = 302;
        hist[2][0] = hist[3][0] = (struct efs_data_commit_history){.verifier = 300, .position = 100};
        hist_n[2] = hist_n[3] = 1;
        reset(); assert(efs_client_data_commit(60) == EFS_OK && !marks && live() == lost);
        heal();
        /* Node 3 alone restarted and its fragment is not covered: a lost
         * fragment, the other two durable, so the mark covers it. */
        const struct { uint64_t ack, verifier, position; uint32_t root; } no[] = {
            {p101, 300, 100, 0},                   /* acknowledged past the barrier */
            {efs_put_ack_make(1, 100), 300, 100, 0}, /* another root */
            {0, 300, 100, 0},                      /* no position */
            {p100, 299, 100, 0},                   /* another incarnation */
            {p100, 300, 100, 1},                   /* history of another root */
        };
        for (unsigned k = 0; k < sizeof(no) / sizeof(no[0]); k++) {
            epochs[1] = epochs[2] = epochs[3] = 300;
            const uint64_t ack[3] = {p100, p100, no[k].ack};
            assert(put_acked(70 + k, ack) == EFS_OK);
            epochs[3] = 302;
            hist[3][0] = (struct efs_data_commit_history){.verifier = no[k].verifier,
                .position = no[k].position, .root = no[k].root};
            hist_n[3] = 1;
            reset();
            assert(efs_client_data_commit(70 + k) == EFS_OK && marks == 1 && mark_fi == 2 &&
                   live() == lost);
            heal();
        }
    }
    /* Acknowledgements from the new incarnations are proven as usual. */
    for (int i = 1; i < NN; i++) epochs[i] = 104;
    assert(put(19, 0, 1, 2, 3, 7) == EFS_OK);
    reset(); assert(efs_client_data_commit(19) == EFS_OK && !marks);
    /* Uncertain recovery (COMMIT refused, F23/K36): one member is covered by
     * a mark, two are EIO. */
    assert(put(20, 0, 1, 2, 3, 7) == EFS_OK);
    fail_io[1] = 1;
    reset(); assert(efs_client_data_commit(20) == EFS_OK && marks == 1 && mark_fi == 0 && mark_node == 1);
    assert(put(21, 0, 1, 2, 3, 7) == EFS_OK);
    fail_io[2] = 1;
    reset(); assert(efs_client_data_commit(21) == EFS_ERR_IO && !marks);
    heal();
    reset(); assert(efs_client_data_commit(21) == EFS_OK && !marks && live() == lost);
    /* A mark that cannot be written is no proof; a later fsync writes it. */
    assert(put(22, 0, 1, 2, 3, 7) == EFS_OK);
    down[3] = 1; mark_rc = EFS_ERR_NET;
    reset(); assert(efs_client_data_commit(22) == EFS_ERR_IO && marks == 1);
    mark_rc = EFS_OK;
    reset(); assert(efs_client_data_commit(22) == EFS_OK && marks == 1 && !commits[1]);
    /* The object was rewritten, truncated, packed or unlinked meanwhile:
     * no longer the published version, nothing to mark. */
    assert(put(23, 0, 1, 2, 3, 7) == EFS_OK);
    mark_rc = EFS_ERR_NOT_FOUND;
    reset(); assert(efs_client_data_commit(23) == EFS_OK && marks == 1 && live() == lost);
    mark_rc = EFS_OK;
    heal();
    /* Per file: fsync of one file never asks another file's nodes, and a
     * down node under another file does not fail it. */
    assert(put(24, 0, 1, 2, 3, 7) == EFS_OK);
    assert(put(25, 0, 4, 5, 6, 7) == EFS_OK);
    down[5] = down[6] = 1;
    reset(); assert(efs_client_data_commit(24) == EFS_OK && !commits[4] && !commits[5]);
    reset(); assert(efs_client_data_commit(25) == EFS_ERR_IO && commits[4] == 1);
    heal();
    reset(); assert(efs_client_data_commit(25) == EFS_OK && live() == lost);
    /* Packed small files: many one-chunk files, one member down after the
     * writes; each fsync marks its own stripe. */
    for (efs_ino_t f = 100; f < 108; f++)
        assert(put(f, 0, 1 + f % 3, 1 + (f + 1) % 3, 1 + (f + 2) % 3, 7) == EFS_OK);
    down[2] = 1;
    reset();
    for (efs_ino_t f = 100; f < 108; f++)
        assert(efs_client_data_commit(f) == EFS_OK);
    assert(marks == 8 && live() == lost && commits[3] == 8 && !commits[2]);
    heal();
    /* Concurrent fsyncs of one file both wait for the COMMIT that covers
     * their data; a failure is seen by both. */
    assert(put(30, 0, 1, 2, 3, 7) == EFS_OK);
    hold[1] = 1; reset();
    struct fsync_thread a = {.ino = 30}, b = {.ino = 30};
    pthread_create(&a.t, NULL, do_fsync, &a);
    while (!__atomic_load_n(&commits[1], __ATOMIC_ACQUIRE)) usleep(1000);
    pthread_create(&b.t, NULL, do_fsync, &b);
    while (__atomic_load_n(&commits[1], __ATOMIC_ACQUIRE) < 2) usleep(1000);
    assert(!__atomic_load_n(&a.done, __ATOMIC_ACQUIRE) && !__atomic_load_n(&b.done, __ATOMIC_ACQUIRE));
    __atomic_store_n(&hold[1], 0, __ATOMIC_RELEASE);
    pthread_join(a.t, NULL); pthread_join(b.t, NULL);
    assert(a.rc == EFS_OK && b.rc == EFS_OK && live() == lost);
    assert(put(31, 0, 1, 2, 3, 7) == EFS_OK);
    hold[1] = 1; fail_io[1] = fail_io[2] = 1; reset();
    a = (struct fsync_thread){.ino = 31}; b = (struct fsync_thread){.ino = 31};
    pthread_create(&a.t, NULL, do_fsync, &a); pthread_create(&b.t, NULL, do_fsync, &b);
    while (__atomic_load_n(&commits[1], __ATOMIC_ACQUIRE) < 2) usleep(1000);
    __atomic_store_n(&hold[1], 0, __ATOMIC_RELEASE);
    pthread_join(a.t, NULL); pthread_join(b.t, NULL);
    assert(a.rc == EFS_ERR_IO && b.rc == EFS_ERR_IO);
    heal();
    assert(efs_client_data_commit(31) == EFS_OK && live() == lost);
    /* An acknowledgement after the COMMIT was sent is not covered by it. */
    assert(put(32, 0, 1, 2, 3, 7) == EFS_OK);
    hold[3] = 1; reset();
    a = (struct fsync_thread){.ino = 32};
    pthread_create(&a.t, NULL, do_fsync, &a);
    while (!__atomic_load_n(&commits[3], __ATOMIC_ACQUIRE)) usleep(1000);
    assert(put(32, 1, 1, 2, 3, 7) == EFS_OK); /* acknowledged meanwhile */
    __atomic_store_n(&hold[3], 0, __ATOMIC_RELEASE);
    pthread_join(a.t, NULL);
    assert(a.rc == EFS_OK && live() == lost + 1);   /* chunk 1 waits for its own fsync */
    reset(); assert(efs_client_data_commit(32) == EFS_OK && commits[1] == 1 && live() == lost);
    /* Malformed records are refused, never stored. */
    {
        struct efs_put_ticket t = {.ino = 1, .inode_gen = 5, .object = 1, .nodes = {1, 2, 3}};
        uint64_t one[3] = {1, 0, 0}, two[3] = {1, 2, 0}, ep[3] = {101, 101, 0}, bad[3] = {101, 0, 0}, ack[3] = {0};
        assert(efs_client_stripe_note(&t, one, ep, ack) == EFS_ERR_INVAL);
        assert(efs_client_stripe_note(&t, two, bad, ack) == EFS_ERR_INVAL);
        t.nodes[2] = 0;
        assert(efs_client_stripe_note(&t, two, ep, ack) == EFS_ERR_INVAL && live() == lost);
    }
    /* A full table is swept (every record proven) before a new record; a
     * table full of unprovable records refuses the PUT. */
    for (uint32_t ci = 0; ci < STRIPE_CAP - lost; ci++)
        assert(put(40, ci, 1, 2, 3, 7) == EFS_OK);
    assert(live() == (int)STRIPE_CAP);
    reset(); assert(put(41, 0, 1, 2, 3, 7) == EFS_OK && live() == lost + 1 && commits[1] == 1);
    assert(efs_client_data_commit(41) == EFS_OK);
    for (uint32_t ci = 0; ci < STRIPE_CAP - lost; ci++)
        assert(put(42, ci, 1, 2, 3, 3) == EFS_OK);
    down[2] = 1; mark_rc = EFS_ERR_STALE; /* K125: the never-acknowledged slots were not rebuilt */
    assert(put(43, 0, 1, 2, 3, 7) == EFS_ERR_BUSY && live() == (int)STRIPE_CAP);
    mark_rc = EFS_OK; heal();
    assert(put(43, 0, 1, 2, 3, 7) == EFS_OK && live() == lost + 1);
    assert(efs_client_data_commit(43) == EFS_OK && live() == lost);
    test_history_table();
    test_ring_depth();
    puts("data commit (K35): per-stripe proof, COMMIT only on the file's nodes; member down "
         "before/after the write and dying in COMMIT marked degraded; unrelated member "
         "ignored; two down, uncertain or re-incarnated needed fragments and unwritten marks "
         "EIO; superseded objects, packed small files, concurrent fsyncs, late "
         "acknowledgements and the full-table sweep, and the K110 barrier-history table (fate combinations of three nodes, malformed replies) PASS");
    return 0;
}
