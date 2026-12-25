/* K261: the real batch queue and the two server handlers of src/server/status_batch.h, behind the
 * real host_remote_cmd (remote_cmd.inc, cut from raft_host.c by tests/test_ticket_status_pair.py,
 * which builds and runs this). Stubbed: the exchange, the proofs and the stored rows. A fake ticket
 * is [0]=its mark (what the leader's rows say), [1]=session, [2]=lane shard. */
#include "efs/common.h"
#include "efs/meta_cmd.h"
#include "efs/protocol.h"
#include "efs/put_ticket.h"
#include "efs/session.h"
#include "efs/raft.h"
#include "efs/kv_key.h"
#include "efs/network.h"
#include <assert.h>
#include <errno.h>
#include <pthread.h>
#include <unistd.h>
#include <sched.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

#define HOST_READ_TRIES 80
#define HOST_TICK_US 5000
#define HOST_SESS_REG_LEN 26
struct host_view {int has, role, leader;};
struct efs_raft_host {int gv, raft_id; struct efs_kv *kv;};

enum {M_OK = 1, M_FENCED, M_REJECTED, M_GONE, M_LATER, M_PUBLISHED};

static void wr32be(uint8_t *p, uint32_t v){p[0]=v>>24;p[1]=v>>16;p[2]=v>>8;p[3]=v;}
static uint32_t rd32be(const uint8_t *p){return (uint32_t)p[0]<<24|(uint32_t)p[1]<<16|(uint32_t)p[2]<<8|p[3];}

/* This thread's read budget, as the network scope reports it. */
static __thread int budget_ms = 400;
static __thread uint64_t scope;
/* An asker the test holds: not clipped to the 400 ms cap, or one leaves while fill() is still counting it in
 * (K408's cells below keep the cap). */
#define HELD_MS 600000
int efs_net_remaining_ms(int cap){return budget_ms < cap || budget_ms == HELD_MS ? budget_ms : cap;}
uint64_t efs_net_deadline_ms(void){return scope;}
void efs_net_set_deadline_ms(uint64_t v){scope=v;}
static int host_remote_cmd(struct efs_raft_host *, uint8_t, const uint8_t *, uint32_t,
                           struct efs_msg_raft_mkfs_reply *, int);

/* ---- the leader's world ---- */
static int leader = 1, hosts_other = 1, leads_other = 1, pair_rc, read_rc, reads, pairs, admits_fail_session = -1, admit_error;
static void host_view_get(int *gv, uint8_t g, struct host_view *v)
{(void)gv;(void)g;*v=(struct host_view){1, leader ? EFS_RAFT_LEADER : 0, 2};}
static int host_hosts(struct efs_raft_host *h, uint8_t g){(void)h;return g == EFS_RAFT_GROUP_SHARD || hosts_other;}
static int host_leads_view(struct efs_raft_host *h, uint8_t g)
{(void)h;return g == EFS_RAFT_GROUP_SHARD ? leader : hosts_other && leads_other;}
static int host_group_retired(struct efs_raft_host *h, uint8_t g){(void)h;(void)g;return 0;}
static int host_hint_leader(struct efs_raft_host *h, uint8_t g){(void)h;(void)g;return 3;}
static int host_read_index(struct efs_raft_host *h, uint8_t g, int *hint){(void)h;(void)g;(void)hint;reads++;return read_rc;}
static int host_read_index_pair(struct efs_raft_host *h, uint8_t a, uint8_t b, int *hint)
{(void)h;(void)hint;assert(a == EFS_RAFT_GROUP_SHARD2 && b == EFS_RAFT_GROUP_SHARD);pairs++;return pair_rc;}
static int host_session_establish_admit_covered(struct efs_raft_host *h, const uint8_t *a, uint32_t n,
                                                uint8_t group, int *hint, uint8_t covered)
{
    (void)h;(void)hint;(void)group;
    /* every lookup happens under a proof taken for this request */
    assert(n == HOST_SESS_REG_LEN && covered && reads + pairs);
    return a[2] == admits_fail_session ? admit_error : EFS_OK;
}
int efs_put_ticket_decode(const uint8_t *w, uint32_t n, struct efs_put_ticket *t)
{
    assert(n == EFS_PUT_TICKET_WIRE_LEN);
    memset(t, 0, sizeof(*t));
    t->object = w[0];
    t->id.client_uuid[0] = w[1];
    t->id.session_epoch = 1;
    t->ino = w[2];
    return EFS_OK;
}
int efs_session_accept(struct efs_kv *kv, uint32_t shard, const uint8_t uuid[EFS_OPID_UUID_LEN], uint32_t epoch)
{(void)kv;(void)shard;(void)uuid;(void)epoch;return EFS_OK;}
int efs_put_ticket_get(struct efs_kv *kv, const struct efs_put_ticket *t, uint32_t *state)
{
    (void)kv;
    *state = EFS_PUT_TICKET_ADMITTED;
    switch (t->object) {
    case M_FENCED: return EFS_ERR_FENCED;
    case M_REJECTED: *state = EFS_PUT_TICKET_REJECTED; return EFS_OK;
    case M_PUBLISHED: *state = EFS_PUT_TICKET_PUBLISHED; return EFS_OK;
    case M_GONE: return EFS_ERR_NOT_FOUND;
    case M_LATER: return EFS_ERR_BUSY;
    }
    return EFS_OK;
}
#define efs_kv_lane_shard(ino, lane) ((uint32_t)(ino))
#define efs_kv_session_shard(uuid) ((uint32_t)(uuid)[0])
#define efs_raft_shard_group(shard) ((uint8_t)((shard) & 1u ? EFS_RAFT_GROUP_SHARD2 : EFS_RAFT_GROUP_SHARD))

#ifndef __APPLE__
#include "k408_fake_clock.h"
static int k408_on;static long long k408_step_ms, k408_waited_ms;
static int k408_timedwait(pthread_cond_t *cv, pthread_mutex_t *mu, const struct timespec *abs)
{
    if (!k408_on)
        return pthread_cond_timedwait(cv, mu, abs);
    k408_waited_ms = k408_remaining_ms(cv, abs, k408_step_ms);
    return ETIMEDOUT;
}
#define pthread_cond_init k408_cond_init
#define pthread_condattr_setclock k408_setclock
#define pthread_cond_timedwait k408_timedwait
#endif
#define host_ask_leader(h,g,c,n,r) host_remote_cmd(h,g,c,n,r,-1) /* its 400 ms scope is tests/test_k329_stat.py silent */
#include "../src/server/status_batch.h"
#undef pthread_cond_init
#undef pthread_condattr_setclock
#undef pthread_cond_timedwait
static int host_remote_cmd_impl(struct efs_raft_host *, uint8_t, const uint8_t *, uint32_t,
                                struct efs_msg_raft_mkfs_reply *, int);
static int host_cmd_resendable(const uint8_t *cmd, uint32_t clen){(void)cmd;(void)clen;return 0;}
static int host_remote_cmd_resend(struct efs_raft_host *h, uint8_t g, const uint8_t *c, uint32_t n,
                                  struct efs_msg_raft_mkfs_reply *r, int rid)
{(void)h;(void)g;(void)c;(void)n;(void)r;(void)rid;assert(0);return 0;}
#include "remote_cmd.inc"

/* ---- the exchange: held until `released` reaches its number ---- */
static pthread_mutex_t net_mu = PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t net_cv = PTHREAD_COND_INITIALIZER;
static int sent, released, sizes[64], fail_request, short_count, refuse_from = 1000, owner_asks, owner_entries, owner_rc, alone;
static uint64_t owner_salt;

static int host_remote_cmd_impl(struct efs_raft_host *h, uint8_t g, const uint8_t *cmd, uint32_t len,
                                struct efs_msg_raft_mkfs_reply *rep, int prefer)
{
    (void)h;(void)prefer;
    /* the single form: the leader answers with the ticket's state */
    if (cmd[0] == EFS_MD_REQ_PUT_TICKET_STATUS) {
        struct efs_put_ticket t;
        assert(len == 1 + EFS_PUT_TICKET_WIRE_LEN);
        __atomic_add_fetch(&alone, 1, __ATOMIC_RELAXED);
        efs_put_ticket_decode(cmd + 1, EFS_PUT_TICKET_WIRE_LEN, &t);
        uint32_t state = 0;
        rep->rc = efs_put_ticket_get(NULL, &t, &state);
        rep->salt = rep->rc == EFS_OK ? state : 0;
        return rep->rc;
    }
    if (cmd[0] == EFS_MD_REQ_SESSION_ADMIT_LIST) {
        assert(g == EFS_RAFT_GROUP_SHARD2 && len == 2u + cmd[1] * STATUS_OWNER_ENTRY);
        owner_asks++;
        owner_entries = cmd[1];
        rep->index = cmd[1];
        rep->salt = owner_salt;
        return owner_rc;
    }
    assert(cmd[0] == EFS_MD_REQ_PUT_TICKET_STATUS_BATCH && len == 2u + cmd[1] * EFS_PUT_TICKET_WIRE_LEN);
    assert(scope > 12345); /* a read budget of its own, not what is left of the sender's question */
    pthread_mutex_lock(&net_mu);
    int me = ++sent;
    sizes[me] = cmd[1];
    pthread_cond_broadcast(&net_cv);
    while (released < me)
        pthread_cond_wait(&net_cv, &net_mu);
    pthread_mutex_unlock(&net_mu);
    if (me == fail_request)
        return EFS_ERR_IO;
    uint64_t salt = 0;
    for (unsigned i = 0; i < cmd[1]; i++) {
        uint8_t mark = cmd[2 + i * EFS_PUT_TICKET_WIRE_LEN];
        unsigned v = me >= refuse_from ? STATUS_FENCED : mark == M_FENCED ? STATUS_FENCED :
                     mark == M_REJECTED || mark == M_PUBLISHED || mark == M_GONE ? STATUS_REFUSED :
                     mark == M_LATER ? STATUS_RETRY : STATUS_ADMITTED;
        salt |= (uint64_t)v << (2 * i);
    }
    rep->index = cmd[1] - (unsigned)short_count;
    rep->salt = salt;
    return EFS_OK;
}

struct asker {pthread_t tid; uint8_t mark; int ms, rc; uint64_t salt;};
static void *ask(void *arg)
{
    struct asker *a = arg;
    uint8_t cmd[1 + EFS_PUT_TICKET_WIRE_LEN] = {EFS_MD_REQ_PUT_TICKET_STATUS, a->mark};
    struct efs_raft_host h = {0};
    struct efs_msg_raft_mkfs_reply rep;
    budget_ms = a->ms;
    scope = 12345;
    a->rc = host_remote_cmd(&h, EFS_RAFT_GROUP_SHARD, cmd, sizeof(cmd), &rep, -1);
    assert(a->rc == rep.rc && scope == 12345);
    a->salt = rep.salt;
    return NULL;
}
static void start(struct asker *a, uint8_t mark, int ms)
{*a=(struct asker){.mark=mark,.ms=ms};assert(!pthread_create(&a->tid,NULL,ask,a));}
static void join(struct asker *a){assert(!pthread_join(a->tid,NULL));}
static void wait_sent(int n)
{pthread_mutex_lock(&net_mu);while(sent<n)pthread_cond_wait(&net_cv,&net_mu);pthread_mutex_unlock(&net_mu);}
static void release(int n)
{pthread_mutex_lock(&net_mu);released=n;pthread_cond_broadcast(&net_cv);pthread_mutex_unlock(&net_mu);}
static unsigned queued(void)
{
    struct status_queue *q = &status_queues[0];
    unsigned n = 0;
    pthread_mutex_lock(&q->mu);
    for (struct status_wait *w = q->head; w; w = w->next)
        n++;
    pthread_mutex_unlock(&q->mu);
    return n;
}
static void wait_queued(unsigned n)
{
    const time_t end = time(NULL) + 60;
    while (queued() != n) {
        if (time(NULL) > end) {
            fprintf(stderr, "wait_queued: %u queued, wanted %u: an asker left\n", queued(), n);
            abort();
        }
        sched_yield();
    }
}
static void net_reset(void)
{assert(!queued()&&!status_queues[0].out);sent=released=fail_request=short_count=alone=0;refuse_from=1000;}

/* Two batches held out, n more questions queued behind them. */
static void fill(struct asker *a, unsigned n, const uint8_t *marks)
{
    start(&a[0], M_OK, HELD_MS);
    wait_sent(1);
    start(&a[1], M_OK, HELD_MS);
    wait_sent(2);
    for (unsigned i = 0; i < n; i++) {
        start(&a[2 + i], marks ? marks[i] : M_OK, HELD_MS);
        wait_queued(i + 1);
    }
}

static void member_cells(void)
{
    struct asker a[35];

    /* 33 questions, replies held: two requests out, one more for the 31 queued. */
    fill(a, 31, NULL);
    assert(sent == 2 && queued() == 31);
    release(3);
    for (unsigned i = 0; i < 33; i++) {
        join(&a[i]);
        assert(a[i].rc == EFS_OK && a[i].salt == EFS_PUT_TICKET_ADMITTED);
    }
    assert(sent == 3 && sizes[1] == 1 && sizes[2] == 1 && sizes[3] == 31);
    net_reset();

    /* More than 32 queued: no batch is larger than 32. */
    fill(a, 33, NULL);
    release(100);
    for (unsigned i = 0; i < 35; i++) {
        join(&a[i]);
        assert(a[i].rc == EFS_OK);
    }
    for (int i = 1; i <= sent; i++)
        assert(sizes[i] <= 32);
    net_reset();

    /* One batch, a verdict each; the same ticket twice gets the same one. */
    const uint8_t marks[6] = {M_OK, M_FENCED, M_REJECTED, M_LATER, M_FENCED, M_OK};
    fill(a, 6, marks);
    release(3);
    for (unsigned i = 0; i < 8; i++)
        join(&a[i]);
    assert(a[2].rc == EFS_OK && a[3].rc == EFS_ERR_FENCED);
    assert(a[4].rc == EFS_OK && a[4].salt == EFS_PUT_TICKET_REJECTED);
    assert(a[5].rc == EFS_ERR_BUSY && a[6].rc == EFS_ERR_FENCED && a[7].rc == EFS_OK);
    assert(sent == 3 && !a[3].salt && !a[5].salt && alone == 1); /* only the not-admitted one asks again */
    net_reset();

    /* The mount asks to tell a published image from a rejected one: the state
     * comes back through the batch, as it did from the single form. */
    const uint8_t settled[3] = {M_PUBLISHED, M_REJECTED, M_GONE};
    fill(a, 3, settled);
    release(3);
    for (unsigned i = 0; i < 5; i++)
        join(&a[i]);
    assert(a[2].rc == EFS_OK && a[2].salt == EFS_PUT_TICKET_PUBLISHED);
    assert(a[3].rc == EFS_OK && a[3].salt == EFS_PUT_TICKET_REJECTED);
    assert(a[4].rc == EFS_ERR_NOT_FOUND && !a[4].salt);
    assert(sent == 3 && alone == 3);
    net_reset();

    /* A question queued after a batch left is answered by a later one: a fence
     * that lands in between is seen. */
    refuse_from = 3;
    fill(a, 4, NULL);
    release(3);
    for (unsigned i = 0; i < 6; i++)
        join(&a[i]);
    assert(a[0].rc == EFS_OK && a[1].rc == EFS_OK);
    for (unsigned i = 2; i < 6; i++)
        assert(a[i].rc == EFS_ERR_FENCED);
    net_reset();

    /* A reply one short of the batch admits nobody in it. */
    short_count = 1;
    fill(a, 3, NULL);
    release(3);
    for (unsigned i = 0; i < 5; i++) {
        join(&a[i]);
        assert(a[i].rc == EFS_ERR_BUSY && !a[i].salt);
    }
    net_reset();

    /* A failed request refuses its own question and strands none of the 31 behind it. */
    fail_request = 1;
    fill(a, 31, NULL);
    release(3);
    for (unsigned i = 0; i < 33; i++)
        join(&a[i]);
    assert(a[0].rc == EFS_ERR_IO && a[1].rc == EFS_OK);
    for (unsigned i = 2; i < 33; i++)
        assert(a[i].rc == EFS_OK);
    net_reset();

    /* A question that expires while queued leaves and refuses only itself. */
    start(&a[0], M_OK, HELD_MS);
    wait_sent(1);
    start(&a[1], M_OK, HELD_MS);
    wait_sent(2);
    start(&a[2], M_OK, 30);
    join(&a[2]);
    assert(a[2].rc == EFS_ERR_BUSY && sent == 2 && !queued());
    release(2);
    join(&a[0]);
    join(&a[1]);
    net_reset();

    /* One that expires while in flight leaves its place; the sender writes nothing to it. */
    start(&a[0], M_OK, HELD_MS);
    wait_sent(1);
    start(&a[1], M_OK, HELD_MS);
    wait_sent(2);
    start(&a[2], M_OK, HELD_MS); /* oldest queued: will send */
    wait_queued(1);
    start(&a[3], M_OK, 300); /* rides in that batch */
    wait_queued(2);
    release(1);
    wait_sent(3);
    join(&a[3]);
    assert(a[3].rc == EFS_ERR_BUSY && sizes[3] == 2);
    release(3);
    for (unsigned i = 0; i < 3; i++) {
        join(&a[i]);
        assert(a[i].rc == EFS_OK);
    }
    net_reset();
}

static uint32_t batch(uint8_t *cmd, unsigned n, const uint8_t *mark, const uint8_t *session)
{
    memset(cmd, 0, 2 + n * EFS_PUT_TICKET_WIRE_LEN);
    cmd[0] = EFS_MD_REQ_PUT_TICKET_STATUS_BATCH;
    cmd[1] = (uint8_t)n;
    for (unsigned i = 0; i < n; i++) {
        cmd[2 + i * EFS_PUT_TICKET_WIRE_LEN] = mark[i];
        cmd[3 + i * EFS_PUT_TICKET_WIRE_LEN] = session[i];
    }
    return 2 + n * EFS_PUT_TICKET_WIRE_LEN;
}
static unsigned verdict(const struct efs_msg_raft_mkfs_reply *r, unsigned i){return (unsigned)(r->salt >> (2 * i)) & 3u;}
static struct efs_msg_raft_mkfs_reply serve(const uint8_t *cmd, uint32_t len)
{
    struct efs_raft_host h = {0};
    struct efs_msg_raft_mkfs_reply r = {.leader_hint = -1};
    reads = pairs = owner_asks = 0;
    host_status_batch_serve(&h, EFS_RAFT_GROUP_SHARD, cmd, len, &r);
    return r;
}

static void leader_cells(void)
{
    static uint8_t cmd[2 + 32 * EFS_PUT_TICKET_WIRE_LEN];
    uint8_t mark[32], session[32];
    memset(mark, M_OK, sizeof(mark));
    memset(session, 2, sizeof(session)); /* sessions owned by the lane group */
    mark[5] = M_FENCED;
    mark[31] = M_REJECTED;
    uint32_t len = batch(cmd, 32, mark, session);
    struct efs_msg_raft_mkfs_reply r = serve(cmd, len);
    assert(r.rc == EFS_OK && r.index == 32 && reads == 1 && !pairs && !owner_asks);
    for (unsigned i = 0; i < 32; i++)
        assert(verdict(&r, i) == (i == 5 ? STATUS_FENCED : i == 31 ? STATUS_REFUSED : STATUS_ADMITTED));

    /* sessions of the other group, hosted here: one paired proof, no request */
    session[1] = session[2] = 3;
    len = batch(cmd, 32, mark, session);
    r = serve(cmd, len);
    assert(r.rc == EFS_OK && pairs == 1 && !reads && !owner_asks && verdict(&r, 1) == STATUS_ADMITTED);
    /* the pair fails: those tickets retry, the others get their verdicts */
    pair_rc = EFS_ERR_BUSY;
    r = serve(cmd, len);
    assert(r.rc == EFS_OK && verdict(&r, 1) == STATUS_RETRY && verdict(&r, 2) == STATUS_RETRY);
    assert(verdict(&r, 0) == STATUS_ADMITTED && verdict(&r, 5) == STATUS_FENCED);
    pair_rc = 0;

    /* K329: hosted but followed: no wait for the local copy, ONE request for all 32 tickets */
    leads_other = 0;
    owner_salt = STATUS_ADMITTED;
    r = serve(cmd, len);
    assert(r.rc == EFS_OK && owner_asks == 1 && owner_entries == 1 && !pairs && reads == 1);
    assert(verdict(&r, 1) == STATUS_ADMITTED && verdict(&r, 2) == STATUS_ADMITTED);
    leads_other = 1;

    /* not hosted: ONE request for all of them, one entry per distinct session */
    hosts_other = 0;
    for (unsigned i = 0; i < 32; i++)
        session[i] = i & 1 ? 3 : i & 2 ? 5 : 2;
    len = batch(cmd, 32, mark, session);
    owner_salt = STATUS_ADMITTED | STATUS_REFUSED << 2; /* session 3 admitted, 5 refused: order of appearance */
    r = serve(cmd, len);
    assert(r.rc == EFS_OK && owner_asks == 1 && owner_entries == 2 && reads == 1);
    assert(verdict(&r, 1) == STATUS_ADMITTED && verdict(&r, 2) == STATUS_REFUSED);
    assert(verdict(&r, 0) == STATUS_ADMITTED && verdict(&r, 31) == STATUS_REFUSED /* its own row */);
    assert(verdict(&r, 5) == STATUS_FENCED);
    /* that group unreachable: retry for its tickets only */
    owner_rc = EFS_ERR_BUSY;
    r = serve(cmd, len);
    assert(r.rc == EFS_OK && verdict(&r, 1) == STATUS_RETRY && verdict(&r, 2) == STATUS_RETRY &&
           verdict(&r, 0) == STATUS_ADMITTED);
    owner_rc = 0;
    hosts_other = 1;

    /* the single form's refusals keep their meaning */
    memset(session, 2, sizeof(session));
    session[1] = 4;
    admits_fail_session = 4;
    mark[0] = M_GONE;
    mark[2] = M_LATER;
    len = batch(cmd, 3, mark, session);
    admit_error = EFS_ERR_BUSY;
    r = serve(cmd, len);
    assert(verdict(&r, 0) == STATUS_REFUSED && verdict(&r, 1) == STATUS_RETRY && verdict(&r, 2) == STATUS_RETRY);
    admit_error = EFS_ERR_STALE;
    r = serve(cmd, len);
    assert(verdict(&r, 1) == STATUS_REFUSED);
    admits_fail_session = -1;

    read_rc = EFS_ERR_BUSY;
    r = serve(cmd, len);
    assert(r.rc == EFS_ERR_BUSY && !r.salt);
    read_rc = 0;
    leader = 0;
    r = serve(cmd, len);
    assert(r.rc == EFS_ERR_NOT_PRIMARY && r.leader_hint == 2 && !reads && !r.salt);
    leader = 1;
    assert(serve(cmd, len - 1).rc == EFS_ERR_INVAL);
    cmd[1] = 33;
    assert(serve(cmd, len).rc == EFS_ERR_INVAL);
    cmd[1] = 3;
    cmd[4] = 1; /* a lane of the other group */
    assert(serve(cmd, len).rc == EFS_ERR_INVAL);
}

static void owner_cells(void)
{
    struct efs_raft_host h = {0};
    uint8_t cmd[2 + 3 * STATUS_OWNER_ENTRY] = {EFS_MD_REQ_SESSION_ADMIT_LIST, 3};
    for (unsigned i = 0; i < 3; i++) {
        cmd[2 + i * STATUS_OWNER_ENTRY] = (uint8_t)(3 + 2 * i); /* sessions 3, 5, 7 */
        wr32be(cmd + 2 + i * STATUS_OWNER_ENTRY + 16, 1);
    }
    struct efs_msg_raft_mkfs_reply r = {.leader_hint = -1};
    admits_fail_session = 5;
    admit_error = EFS_ERR_STALE;
    reads = pairs = 0;
    host_status_owner_serve(&h, EFS_RAFT_GROUP_SHARD2, cmd, sizeof(cmd), &r);
    assert(r.rc == EFS_OK && r.index == 3 && reads == 1);
    assert(verdict(&r, 0) == STATUS_ADMITTED && verdict(&r, 1) == STATUS_REFUSED && verdict(&r, 2) == STATUS_ADMITTED);
    /* An owner never says FENCED (the asking leader has no mapping for it): a session it no
     * longer accepts is REFUSED, above. Whatever else arrives is "retry". */
    admit_error = EFS_ERR_FENCED;
    host_status_owner_serve(&h, EFS_RAFT_GROUP_SHARD2, cmd, sizeof(cmd), &r);
    assert(verdict(&r, 0) == STATUS_ADMITTED && verdict(&r, 1) == STATUS_RETRY && verdict(&r, 2) == STATUS_ADMITTED);
    host_status_owner_serve(&h, EFS_RAFT_GROUP_SHARD, cmd, sizeof(cmd), &r);
    assert(r.rc == EFS_ERR_INVAL); /* sessions this group does not own */
    hosts_other = 0;
    host_status_owner_serve(&h, EFS_RAFT_GROUP_SHARD2, cmd, sizeof(cmd), &r);
    assert(r.rc == EFS_ERR_NOT_PRIMARY && r.leader_hint == 3);
    hosts_other = 1;
    leads_other = 0; /* asked as the leader after it moved: says so, takes no read */
    r = (struct efs_msg_raft_mkfs_reply){.leader_hint = -1};
    reads = 0;
    host_status_owner_serve(&h, EFS_RAFT_GROUP_SHARD2, cmd, sizeof(cmd), &r);
    assert(r.rc == EFS_ERR_NOT_PRIMARY && r.leader_hint == 3 && !reads);
    leads_other = 1;
    assert(STATUS_OWNER_ENTRY == 24 && rd32be(cmd + 18) == 1);
}

/* K408: a queued question's budget does not move with the wall clock (a stubbed step). Both
 * senders are taken, so this one waits; the fake wait expires at once. */
static void clock_cells(void)
{
#ifdef __APPLE__
    puts("K408 ticket STATUS clock: NOTRUN, Linux only (pthread_condattr_setclock)");
#else
    const long long steps[] = {0, -600000, 600000};
    const uint8_t cmd[1 + EFS_PUT_TICKET_WIRE_LEN] = {EFS_MD_REQ_PUT_TICKET_STATUS, M_OK};
    struct efs_raft_host h = {0};
    int ok = 1;
    k408_on = 1;
    status_queues[0].out = STATUS_BATCH_OUT;
    for (int i = 0; i < 3; i++) {
        struct efs_msg_raft_mkfs_reply rep;
        k408_step_ms = steps[i];
        k408_waited_ms = -1;
        budget_ms = 5000;
        assert(host_status_forward(&h, EFS_RAFT_GROUP_SHARD, cmd, sizeof(cmd), &rep, -1) == EFS_ERR_BUSY);
        fprintf(stderr, "K408 ticket STATUS: wall clock stepped %lld ms, wait lasts %lld ms\n", k408_step_ms, k408_waited_ms);
        ok &= k408_waited_ms > 300 && k408_waited_ms <= 400;
    }
    assert(ok);
    status_queues[0].out = 0;
    k408_on = 0;
#endif
}

int main(void)
{
    clock_cells();
    member_cells();
    leader_cells();
    owner_cells();
    puts("ticket STATUS batches: 33 questions in 3 requests, two out at most, 32 a batch, per-ticket verdicts, "
         "a published or rejected ticket keeps its state, a later question gets a later proof, short/failed replies admit nobody, deadlines in queue and in "
         "flight, one proof and one owner request per batch PASS");
}
