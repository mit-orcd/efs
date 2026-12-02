/* I23 revocation barrier coordinator; see include/efs/session_revoke.h. */
#include "efs/session_revoke.h"
#include "efs/kv_key.h"
#include "efs/meta_cmd.h"
#include "efs/network.h"
#include "efs/raft.h"
#include "efs/session.h"
#include <pthread.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

static void wr32be_sess(uint8_t *p, uint32_t v)
{
    for (unsigned i = 0; i < 4; i++)
        p[i] = (uint8_t)(v >> (24 - 8 * i));
}


static int sess_rpc(const struct efs_session_rpc *rpc, const uint8_t *payload, uint32_t plen,
                    struct efs_msg_raft_mkfs_reply *out)
{
    return rpc->submit(rpc->ctx, payload, plen, out);
}

/* Repeating this exact monotonic certificate barrier cannot reopen a session.
 * A cold peer pool can temporarily reject a configured storage member; retain
 * the UUID/epoch and cap the entire retry sequence, including socket waits.
 * K163: the same 15 s loop serves the steps that are definite on NOT_PRIMARY
 * alone (BEGIN, session reads, ACK): after a member is killed the survivors
 * name it as leader until the election, and one pass of sess_rpc ends first. */
static int sess_retry_until(const struct efs_session_rpc *rpc,
                            const uint8_t *payload, uint32_t plen,
                            struct efs_msg_raft_mkfs_reply *out, int retry_busy)
{
    struct timespec now;
    if(clock_gettime(CLOCK_MONOTONIC,&now)) return EFS_ERR_IO;
    uint64_t saved=efs_net_deadline_ms();
    uint64_t deadline=(uint64_t)now.tv_sec*1000+now.tv_nsec/1000000+15000;
    if(saved && saved<deadline) deadline=saved;
    efs_net_set_deadline_ms(deadline);
    int rc;
    do {
        rc=sess_rpc(rpc,payload,plen,out);
        /* NOT_PRIMARY is definite non-admission. The inner routing window
         * can expire during a capacity handoff before this barrier's own
         * existing 15 s deadline. Keep the same UUID/epoch/payload while
         * reselecting, as for BUSY; never resend an ambiguous transport error. */
        if(rc!=EFS_ERR_NOT_PRIMARY && !(retry_busy && rc==EFS_ERR_BUSY)) break;
        if(efs_net_remaining_ms(0x7fffffff)<=0) break;
        usleep(100000);
    } while(efs_net_remaining_ms(0x7fffffff)>0);
    efs_net_set_deadline_ms(saved);
    return rc;
}

int efs_session_storage_barrier(const struct efs_session_rpc *rpc,
                                const uint8_t *payload, uint32_t plen,
                                struct efs_msg_raft_mkfs_reply *out)
{
    return sess_retry_until(rpc,payload,plen,out,1);
}

/* Only NOT_PRIMARY is retried (the plain fence steps). */
static int sess_rpc_np(const struct efs_session_rpc *rpc, const uint8_t *payload,
                       uint32_t plen, struct efs_msg_raft_mkfs_reply *out)
{
    return sess_retry_until(rpc,payload,plen,out,0);
}

/* BEGIN also retries BUSY, though a BUSY of BEGIN carries no no-op certificate (the
 * rule of cleanup steps): a repeat of the same bytes is safe in every state BEGIN
 * can meet (efs_session_begin_fence): FENCING is a no-op OK, ACTIVE raises the
 * epoch once, a record not found changes nothing. If another coordinator finished
 * the fence between the two sends, the repeat opens a new epoch, which the GET
 * that follows reads and every later step is bound to (a stale epoch is refused
 * STALE, never completed). Server-side BUSY before an append (pool or dial
 * failure to a dead leader, raft.c) is a definite non-admission labelled BUSY. */
static int sess_rpc_begin(const struct efs_session_rpc *rpc, const uint8_t *payload,
                          uint32_t plen, struct efs_msg_raft_mkfs_reply *out)
{
    return sess_retry_until(rpc,payload,plen,out,1);
}

static void sess_pack_hdr(uint8_t *payload, uint8_t group, uint8_t sub,
                          const uint8_t uuid[EFS_OPID_UUID_LEN])
{
    payload[0] = group;
    payload[1] = EFS_MD_CMD_SESSION;
    payload[2] = sub;
    memcpy(payload + 3, uuid, EFS_OPID_UUID_LEN);
}

/* One RPC proposes at most eight exact lease/lock deletions. Stop on an
 * ambiguous transport result: reselection is allowed only after a definite
 * successful reply, and the durable epoch floor preserves replay safety. */
int efs_session_cleanup_bounded(const struct efs_session_rpc *rpc,
                                const uint8_t uuid[EFS_OPID_UUID_LEN],
                                uint32_t old_epoch, uint32_t shard, int appends, int once,
                                struct efs_msg_raft_mkfs_reply *reply,
                                uint64_t *last_wait_reason)
{
    uint64_t last_wait=0;
    if (last_wait_reason) *last_wait_reason=0;
    uint8_t payload[27] = {0};
    uint32_t length=sizeof(payload);
    if(appends) {
        payload[0]=efs_raft_shard_group(shard);payload[1]=EFS_MD_REQ_SESSION_APPEND_NEXT;
        memcpy(payload+2,uuid,16);wr32be_sess(payload+18,old_epoch);
        wr32be_sess(payload+22,shard);length=26;
    } else {
        sess_pack_hdr(payload, efs_raft_shard_group(shard), EFS_MD_SESS_LEASE_LOCK_NEXT, uuid);
        wr32be_sess(payload + 19, old_epoch);wr32be_sess(payload + 23, shard);
    }
    /* An invocation has a finite work budget; unfinished ownership remains
     * durable and must not be reported as a completed cleanup. K42: 20 s,
     * inside the 30 s no-progress window of the client stop tooling, so a
     * shard still refused at the end fails the revoke with its reason. */
    struct timespec start;
    if (clock_gettime(CLOCK_MONOTONIC, &start)) return EFS_ERR_IO;
    uint64_t saved = efs_net_deadline_ms();
    uint64_t deadline = (uint64_t)start.tv_sec * 1000 + start.tv_nsec / 1000000 +
                        EFS_SESSION_CLEANUP_BUDGET_MS;
    if (saved && saved < deadline) deadline = saved;
    efs_net_set_deadline_ms(deadline);
    int result = EFS_ERR_BUSY, refused = 0;
    for (unsigned batch = 0; batch < 4096; batch++) {
        if (efs_net_remaining_ms(0x7fffffff) <= 0) break;
        memset(reply,0,sizeof(*reply));
        reply->leader_hint=-1;
        int rc = sess_rpc(rpc, payload, length, reply);
        if (rc!=EFS_OK) reply->rc=rc; /* no reply still has its transport error */
        /* NOT_PRIMARY explicitly rejects proposal admission. Cold owners can
         * remain leaderless beyond sess_rpc's redirect window. Retry only
         * that definite rejection, or a BUSY the server certifies as a
         * no-op step (efs_session_cleanup_retry_ok: refused selection, or
         * K42 an append step waiting on another session's OPEN append, the
         * frontier, an aborted PREPARE or REAP), with the same
         * UUID/epoch/shard and the original invocation deadline (also
         * bounding socket waits). */
        if (rc == EFS_ERR_NOT_PRIMARY ||
            (rc == EFS_ERR_BUSY && efs_session_cleanup_retry_ok(reply, appends))) {
            last_wait=rc==EFS_ERR_BUSY ? reply->salt : 0;
            refused=rc==EFS_ERR_NOT_PRIMARY;
            if (once && !refused) { /* the certified refusal is the answer */
                if (last_wait_reason) *last_wait_reason=last_wait;
                break;
            }
            usleep(50000);
            continue;
        }
        if (rc != EFS_OK) {
            result=rc;
            if (rc==EFS_ERR_BUSY) last_wait=0; /* uncertified: the step may have applied */
            if (rc==EFS_ERR_NET && last_wait && efs_net_remaining_ms(0x7fffffff)<=0)
                result=EFS_ERR_BUSY; /* exhausted wait, never a completed cleanup */
            break;
        }
        last_wait=0; /* progress supersedes an earlier blocking observation */
        refused=0;
        if (reply->salt == 1) { result = EFS_OK; break; }
        if (reply->salt != 0) { result = EFS_ERR_PROTO; break; }
    }
    /* The budget ended on NOT_PRIMARY (no member admitted the step): say so,
     * not an uncertified BUSY. */
    if (result==EFS_ERR_BUSY && refused && efs_net_remaining_ms(0x7fffffff)<=0)
        result=EFS_ERR_NOT_PRIMARY;
    if (last_wait_reason && result==EFS_ERR_BUSY &&
        efs_net_remaining_ms(0x7fffffff)<=0) *last_wait_reason=last_wait;
    efs_net_set_deadline_ms(saved);
    return result;
}

static void wr64be_sess(uint8_t *p, uint64_t v)
{
    for (unsigned i = 0; i < 8; i++)
        p[i] = (uint8_t)(v >> (56 - 8 * i));
}

static uint64_t sess_now_ms(void)
{
    struct timespec now;
    if (clock_gettime(CLOCK_MONOTONIC, &now))
        return 0;
    return (uint64_t)now.tv_sec * 1000 + (uint64_t)now.tv_nsec / 1000000;
}

/* The touched shards of one bitmap word that share a Raft group: one
 * FENCE_LOC and one ACK cover them all. */
struct sess_unit {
    uint32_t word;
    uint64_t mask;
};

/* sess_item_step: every shard of the unit was attempted and at least one stayed
 * refused (recorded in the stage). Not an EFS code. */
#define SESS_REFUSED 1

/* One stage of work spread over rpc->parallel workers, one unit per item:
 * the fence stage runs FENCE_LOC+ACK, the cleanup stage one probe
 * (EFS_MD_REQ_SESSION_CLEANUP_PROBE) and both cleanup phases for every
 * shard the probe could not prove empty. Items are independent within a stage; the stages stay ordered by
 * the caller. Concurrent proposals share their group's fsync, so a session
 * with thousands of touched shards no longer pays one commit latency per
 * shard and step (A11 finding 1). A failure stops new items; in-flight
 * items finish. Every step is idempotent.
 * K205: in the cleanup stage a shard the server keeps refusing (a certified
 * BUSY) is not such a failure: the other shards are still cleaned, so one of
 * them does not keep a dead session's OPEN reservations. After the first
 * refusal a later one is not waited for. The shards left are reported; a
 * later fence cleans them again (K233: every epoch before it), and cleanup-leases
 * and cleanup-appends resume them one shard at a time. */
struct sess_stage {
    const struct efs_session_rpc *rpc;
    const uint8_t *uuid;
    const struct sess_unit *units;
    uint32_t n, total, ssh, epoch, old_epoch;
    int cleanup;
    uint64_t deadline;
    const char *label;
    pthread_mutex_t mu;
    uint32_t next, done, pending, probe_failed;
    int rc;
    int stop;         /* take no further item */
    uint32_t refused; /* cleanup shards left refused */
    uint64_t left[EFS_SESSION_BITS / 64];
    uint32_t failed;
    uint64_t reason; /* salt of the reply that failed the stage */
    uint64_t waited; /* the certified wait a stopping failure followed: its outcome is unknown */
    uint64_t visited[EFS_SESSION_BITS / 64]; /* cleanup shards whose step ended: proved empty, cleaned, refused */
    const char *phase;
    struct efs_msg_raft_mkfs_reply last;
};

/* Record what the stage reports (shard, phase, reason, reply): the first refusal,
 * replaced by the first failure that stops the stage. Under st->mu. */
static void sess_stage_fail(struct sess_stage *st, int stop, int rc, uint32_t shard, const char *phase,
                            uint64_t reason, const struct efs_msg_raft_mkfs_reply *r)
{
    if (stop ? st->stop : st->rc != EFS_OK)
        return;
    st->stop |= stop;
    st->rc = rc;
    st->failed = shard;
    st->phase = phase;
    if (stop && reason) { /* a stop after a certified wait: the step may have applied, so the wait says nothing now */
        st->waited = reason;
        reason = 0;
    }
    st->reason = stop ? 0 : reason ? reason : r->salt; /* a BUSY that stops is no certificate: its salt says nothing */
    st->last = *r;
}

static int sess_item_step(struct sess_stage *st, uint32_t i,
                          struct efs_msg_raft_mkfs_reply *r, const char **phase,
                          uint32_t *failed, uint64_t *last_wait_reason)
{
    *last_wait_reason=0;
    _Static_assert(EFS_MD_SESSION_CLEANUP_PROBE_LEN <= EFS_MD_SESS_FENCE_LOC_LEN,
                   "one payload buffer for both requests");
    uint8_t payload[1 + EFS_MD_SESS_FENCE_LOC_LEN];
    const struct sess_unit *u = &st->units[i];
    uint8_t group = efs_raft_shard_group(u->word * 64u + (uint32_t)__builtin_ctzll(u->mask));
    int rc;

    if (st->cleanup) {
        /* A probe only narrows the work: any failure, or a shard it does
         * not prove empty, takes the per-shard path with its own proofs. */
        uint64_t pending = u->mask;
        memset(payload, 0, sizeof(payload));
        payload[0] = group;
        payload[1] = EFS_MD_REQ_SESSION_CLEANUP_PROBE;
        memcpy(payload + 2, st->uuid, EFS_OPID_UUID_LEN);
        wr32be_sess(payload + 2 + EFS_OPID_UUID_LEN, st->old_epoch);
        wr32be_sess(payload + 6 + EFS_OPID_UUID_LEN, u->word);
        wr64be_sess(payload + 10 + EFS_OPID_UUID_LEN, u->mask);
        if (sess_rpc(st->rpc, payload, 1 + EFS_MD_SESSION_CLEANUP_PROBE_LEN, r) == EFS_OK)
            pending &= r->salt;
        else
            __atomic_fetch_add(&st->probe_failed, 1, __ATOMIC_RELAXED);
        __atomic_fetch_add(&st->pending, (uint32_t)__builtin_popcountll(pending), __ATOMIC_RELAXED);
        __atomic_fetch_or(&st->visited[u->word], u->mask & ~pending, __ATOMIC_RELAXED);
        *phase = "cleanup";
        int held = EFS_OK;
        for (uint32_t b = 0; b < 64; b++) {
            uint32_t sh = u->word * 64u + b;
            if (!(pending >> b & 1))
                continue;
            *failed = sh;
            int once = __atomic_load_n(&st->refused, __ATOMIC_RELAXED) != 0;
            rc = efs_session_cleanup_bounded(st->rpc, st->uuid, st->old_epoch, sh, 0, once, r, last_wait_reason);
            if (rc == EFS_OK)
                rc = efs_session_cleanup_bounded(st->rpc, st->uuid, st->old_epoch, sh, 1, once, r, last_wait_reason);
            if (rc == EFS_OK) {
                __atomic_fetch_or(&st->visited[u->word], 1ull << b, __ATOMIC_RELAXED);
                continue;
            }
            /* No answer, no leader or an unknown outcome stops the stage. */
            if (rc != EFS_ERR_BUSY || r->rc != EFS_ERR_BUSY || !*last_wait_reason)
                return rc;
            pthread_mutex_lock(&st->mu);
            sess_stage_fail(st, 0, rc, sh, *phase, *last_wait_reason, r);
            st->left[sh / 64u] |= 1ull << (sh % 64u);
            __atomic_fetch_or(&st->visited[u->word], 1ull << b, __ATOMIC_RELAXED);
            __atomic_store_n(&st->refused, st->refused + 1, __ATOMIC_RELAXED);
            pthread_mutex_unlock(&st->mu);
            held = SESS_REFUSED;
        }
        return held;
    }
    memset(payload, 0, sizeof(payload));
    sess_pack_hdr(payload, group, EFS_MD_SESS_FENCE_LOC, st->uuid);
    wr32be_sess(payload + 3 + EFS_OPID_UUID_LEN, st->epoch);
    wr32be_sess(payload + 3 + EFS_OPID_UUID_LEN + 4, u->word);
    wr64be_sess(payload + 3 + EFS_OPID_UUID_LEN + 8, u->mask);
    *phase = "participant-floor";
    rc = efs_session_storage_barrier(st->rpc, payload, 1 + EFS_MD_SESS_FENCE_LOC_LEN, r);
    if (rc != EFS_OK)
        return rc;
    memset(payload, 0, sizeof(payload));
    sess_pack_hdr(payload, efs_raft_shard_group(st->ssh), EFS_MD_SESS_ACK, st->uuid);
    wr32be_sess(payload + 3 + EFS_OPID_UUID_LEN, st->epoch);
    wr32be_sess(payload + 3 + EFS_OPID_UUID_LEN + 4, u->word);
    wr64be_sess(payload + 3 + EFS_OPID_UUID_LEN + 8, u->mask);
    *phase = "participant-ack";
    return sess_rpc_np(st->rpc, payload, 1 + EFS_MD_SESS_ACK_LEN, r);
}

static void *sess_stage_worker(void *arg)
{
    struct sess_stage *st = arg;
    struct efs_msg_raft_mkfs_reply r = {.leader_hint = -1};
    uint64_t saved = efs_net_deadline_ms();

    efs_net_set_deadline_ms(st->deadline);
    for (;;) {
        const char *phase = NULL;
        uint32_t i, done, failed = 0;
        int rc;

        pthread_mutex_lock(&st->mu);
        i = !st->stop && st->next < st->n ? st->next++ : st->n;
        pthread_mutex_unlock(&st->mu);
        if (i >= st->n)
            break;
        uint64_t last_wait_reason=0;
        rc = sess_item_step(st, i, &r, &phase, &failed, &last_wait_reason);
        pthread_mutex_lock(&st->mu);
        if (rc == EFS_OK) {
            if (st->rc == EFS_OK) st->last = r; /* retain the first failing reply */
            st->done += (uint32_t)__builtin_popcountll(st->units[i].mask);
        } else if (rc != SESS_REFUSED) {
            sess_stage_fail(st, 1, rc, failed, phase, last_wait_reason, &r);
        }
        done = st->done;
        pthread_mutex_unlock(&st->mu);
        if (rc == EFS_OK && st->rpc->progress)
            st->rpc->progress(st->rpc->ctx, st->label, done, st->total);
    }
    efs_net_set_deadline_ms(saved);
    return NULL;
}

static int sess_stage_run(struct sess_stage *st)
{
    pthread_t workers[EFS_SESSION_REVOKE_PARALLEL_MAX];
    unsigned want = st->rpc->parallel, started = 0;

    if (want > EFS_SESSION_REVOKE_PARALLEL_MAX)
        want = EFS_SESSION_REVOKE_PARALLEL_MAX;
    if (want > st->n)
        want = st->n;
    st->deadline = efs_net_deadline_ms();
    if (pthread_mutex_init(&st->mu, NULL))
        return EFS_ERR_NOMEM;
    /* The caller is one worker; a thread that cannot start only narrows
     * the stage. */
    while (started + 1 < want &&
           !pthread_create(&workers[started], NULL, sess_stage_worker, st))
        started++;
    sess_stage_worker(st);
    for (unsigned w = 0; w < started; w++)
        pthread_join(workers[w], NULL);
    pthread_mutex_destroy(&st->mu);
    return st->rc;
}

int efs_session_rc_transient(int rc)
{
    return rc == EFS_ERR_NOT_PRIMARY || rc == EFS_ERR_BUSY || rc == EFS_ERR_IO || rc == EFS_ERR_NET ||
           rc == EFS_ERR_NO_QUORUM;
}

int efs_session_collect_sweep(const struct efs_session_rpc *rpc, const uint8_t uuid[EFS_OPID_UUID_LEN],
                              uint32_t epoch, uint64_t ack_op, uint64_t ack_wait,
                              struct efs_session_collect_result *res)
{
    uint8_t payload[1 + EFS_MD_SESS_COLLECT_LEN];
    struct efs_msg_raft_mkfs_reply r = {.leader_hint = -1};
    uint32_t ssh = efs_kv_session_shard(uuid);
    struct efs_session_collect_result out = {0};
    int rc = EFS_OK;

    if (!rpc || !epoch || (!ack_op && !ack_wait))
        return EFS_ERR_INVAL;
    /* A refused word must not starve the later ones: go on. The caller gets the first error, except that a transient
     * one (a retry may change it) wins over an answer, so the retry timer is armed for the word that needs it. */
    for (uint32_t word = 0; word < EFS_SESSION_BITMAP / 8u; word++) {
        int wrc;
        memset(payload, 0, sizeof(payload));
        sess_pack_hdr(payload, efs_raft_shard_group(ssh), 0, uuid);
        wr32be_sess(payload + 3 + EFS_OPID_UUID_LEN, EFS_SESSION_BITS + word);
        wrc = sess_rpc_np(rpc, payload, 1 + 18 + 4, &r);
        if (wrc != EFS_OK) {
            if (rc == EFS_OK || (!efs_session_rc_transient(rc) && efs_session_rc_transient(wrc)))
                rc = wrc;
            continue;
        }
        uint64_t bits = r.salt;
        out.ntouch += (uint32_t)__builtin_popcountll(bits);
        /* Odd and even shards of a word are in different groups. */
        for (uint32_t b = 0; b < 2; b++) {
            uint64_t mask = bits & (b ? 0x5555555555555555ull : 0xaaaaaaaaaaaaaaaaull);
            if (!mask)
                continue;
            memset(payload, 0, sizeof(payload));
            sess_pack_hdr(payload, efs_raft_shard_group(word * 64u + (uint32_t)__builtin_ctzll(mask)),
                          EFS_MD_SESS_COLLECT, uuid);
            wr32be_sess(payload + 3 + EFS_OPID_UUID_LEN, epoch);
            wr32be_sess(payload + 3 + EFS_OPID_UUID_LEN + 4, word);
            wr64be_sess(payload + 3 + EFS_OPID_UUID_LEN + 8, mask);
            wr64be_sess(payload + 3 + EFS_OPID_UUID_LEN + 16, ack_op);
            wr64be_sess(payload + 3 + EFS_OPID_UUID_LEN + 24, ack_wait);
            wrc = sess_rpc_np(rpc, payload, 1 + EFS_MD_SESS_COLLECT_LEN, &r);
            if (wrc == EFS_OK) {
                out.commands++;
                out.skipped += (uint32_t)__builtin_popcountll(r.salt & mask);
            } else if (rc == EFS_OK || (!efs_session_rc_transient(rc) && efs_session_rc_transient(wrc))) {
                rc = wrc;
            }
        }
    }
    if (res)
        *res = out;
    return rc;
}

/* Coordinator-driven I23 barrier (10.5c-35c). BEGIN freezes touched[],
 * FENCE_LOC+ACK every set bit, FINISH, then bounded lease/append cleanup on
 * each touched shard. GET shard>=4096 reads one word of the bitmap. */
int efs_session_revoke(const struct efs_session_rpc *rpc,
                       const uint8_t uuid[EFS_OPID_UUID_LEN],
                       struct efs_session_revoke_result *res)
{
    uint8_t payload[1 + 26];
    struct efs_msg_raft_mkfs_reply r = {.leader_hint = -1};
    uint32_t ssh, epoch = 0, old_epoch = 0, state = 0, word, ntouch = 0, nunit = 0, stopped = 0;
    uint32_t cleaned = 0, probe_failed = 0;
    const char *reason = "", *waited = "";
    uint64_t todo[EFS_SESSION_BITS / 64] = {0};
    uint32_t unfinished = 0;
    static __thread struct sess_unit units[2 * (EFS_SESSION_BITMAP / 8u)];
    struct sess_stage stage;
    uint64_t t0 = sess_now_ms(), t_fence = 0, t_cleanup = 0, mark;
    int rc;
    const char *phase = "begin";

    memset(&stage, 0, sizeof(stage)); /* read at out: on every path */
    ssh = efs_kv_session_shard(uuid);
    memset(payload, 0, sizeof(payload));
    sess_pack_hdr(payload, efs_raft_shard_group(ssh), EFS_MD_SESS_BEGIN, uuid);
    rc = sess_rpc_begin(rpc, payload, 1 + 18, &r);
    if (rc != EFS_OK)
        goto out;
    memset(payload, 0, sizeof(payload));
    sess_pack_hdr(payload, efs_raft_shard_group(ssh), 0, uuid);
    wr32be_sess(payload + 3 + EFS_OPID_UUID_LEN, ssh);
    rc = sess_rpc_np(rpc, payload, 1 + 18 + 4, &r);
    if (rc != EFS_OK)
        goto out;
    epoch = (uint32_t)(r.salt & 0xffffffffull);
    state = (uint32_t)((r.salt >> 32) & 0xffull);
    if (state != 2 || epoch == 0) {
        rc = EFS_ERR_BUSY;
        goto out;
    }
    old_epoch = epoch - 1;
    /* Seal a strict majority of the configured storage members before
     * acknowledging metadata shards (K54, K109). A non-hosting member cannot
     * be inferred from the metadata Raft quorum; a member that is down or
     * answers that it did not seal is not counted and does not fail the revoke. */
    memset(payload,0,sizeof(payload));
    sess_pack_hdr(payload,efs_raft_shard_group(ssh),EFS_MD_SESS_STORAGE_FENCE,uuid);
    wr32be_sess(payload+3+EFS_OPID_UUID_LEN,epoch);
    phase = "storage-fence";
    rc=efs_session_storage_barrier(rpc,payload,1+22,&r);
    if(rc!=EFS_OK)goto out;

    for (word = 0; word < (EFS_SESSION_BITMAP / 8u); word++) {
        uint64_t bits;
        uint32_t b;

        memset(payload, 0, sizeof(payload));
        sess_pack_hdr(payload, efs_raft_shard_group(ssh), 0, uuid);
        wr32be_sess(payload + 3 + EFS_OPID_UUID_LEN, EFS_SESSION_BITS + word);
        rc = sess_rpc_np(rpc, payload, 1 + 18 + 4, &r);
        if (rc != EFS_OK)
            goto out;
        bits = r.salt;
        /* Odd shards and even shards of a word are in different groups
         * (efs_raft_shard_group); a FENCE_LOC never mixes them. */
        for (b = 0; b < 2; b++) {
            uint64_t mask = bits & (b ? 0x5555555555555555ull : 0xaaaaaaaaaaaaaaaaull);
            if (mask)
                units[nunit++] = (struct sess_unit){word, mask};
        }
        ntouch += (uint32_t)__builtin_popcountll(bits);
    }
    memset(&stage, 0, sizeof(stage));
    stage.rpc = rpc; stage.uuid = uuid; stage.units = units; stage.n = nunit;
    stage.total = ntouch;
    stage.ssh = ssh; stage.epoch = epoch; stage.old_epoch = old_epoch;
    stage.label = "fence"; stage.last = r;
    mark = sess_now_ms();
    rc = sess_stage_run(&stage);
    t_fence = sess_now_ms() - mark;
    r = stage.last;
    if (rc != EFS_OK) {
        phase = stage.phase;
        goto out;
    }
    memset(payload, 0, sizeof(payload));
    sess_pack_hdr(payload, efs_raft_shard_group(ssh), EFS_MD_SESS_FINISH, uuid);
    /* Freeze the epoch captured after BEGIN. Repeated storage verification
     * must never finish a later epoch advanced by another coordinator. */
    wr32be_sess(payload + 3 + EFS_OPID_UUID_LEN, epoch);
    phase = "finish";
    rc = efs_session_storage_barrier(rpc, payload, 1 + 22, &r);
    if (rc != EFS_OK)
        goto out;
    phase = "cleanup";
    /* K233: a fence cleans the epoch it ends, and the epochs before it too: an earlier fence that stopped (a refused
     * shard) left its rows under its own epoch, and nothing else would take them. Oldest first; the first epoch that
     * stops or has a refused shard ends the loop and is the one reported (resume it with cleanup-*). A clean
     * epoch costs one probe per word and group. */
    for (uint32_t e = 1; e <= old_epoch; e++) {
        memset(&stage, 0, sizeof(stage));
        stage.rpc = rpc; stage.uuid = uuid; stage.units = units; stage.n = nunit;
        stage.total = ntouch;
        stage.ssh = ssh; stage.epoch = epoch; stage.old_epoch = e;
        stage.cleanup = 1; stage.label = "cleanup"; stage.last = r;
        mark = sess_now_ms();
        rc = sess_stage_run(&stage);
        t_cleanup += sess_now_ms() - mark;
        r = stage.last;
        cleaned += stage.pending;
        probe_failed += stage.probe_failed;
        if (rc != EFS_OK) { /* a refused shard answers BUSY too */
            old_epoch = e; /* the epochs e+1..old are not visited */
            break;
        }
    }
    if (rc != EFS_OK) {
        stopped = stage.failed;
        reason = stage.waited ? "outcome-unknown" : efs_session_cleanup_reason(stage.reason, rc);
        if (stage.waited)
            waited = efs_session_cleanup_reason(stage.waited, EFS_ERR_BUSY);
        for (uint32_t i = 0; i < nunit; i++)
            todo[units[i].word] |= units[i].mask & ~stage.visited[units[i].word];
        todo[stopped / 64u] &= ~(1ull << (stopped % 64u)); /* the stop line names it */
        for (uint32_t w = 0; w < EFS_SESSION_BITS / 64; w++)
            unfinished += (uint32_t)__builtin_popcountll(todo[w]);
        goto out;
    }
    memset(payload, 0, sizeof(payload));
    sess_pack_hdr(payload, efs_raft_shard_group(ssh), 0, uuid);
    wr32be_sess(payload + 3 + EFS_OPID_UUID_LEN, ssh);
    rc = sess_rpc_np(rpc, payload, 1 + 18 + 4, &r);
    if (rc != EFS_OK)
        goto out;
    epoch = (uint32_t)(r.salt & 0xffffffffull);
    state = (uint32_t)((r.salt >> 32) & 0xffull);
    if (state != 1) {
        rc = EFS_ERR_BUSY;
        goto out;
    }
out:
    if (res) {
        res->epoch = epoch;
        res->state = state;
        res->ntouch = ntouch;
        res->old_epoch = old_epoch;
        res->shard = stopped;
        res->phase = phase;
        res->last = r;
        res->fence_ms = t_fence;
        res->cleanup_ms = t_cleanup;
        res->total_ms = sess_now_ms() - t0;
        res->cleaned = cleaned;
        res->probe_failed = probe_failed;
        res->reason = reason;
        res->waited = waited;
        res->unfinished = unfinished;
        memcpy(res->todo, todo, sizeof(res->todo));
        res->refused = stage.refused;
        memcpy(res->left, stage.left, sizeof(res->left));
    }
    return rc;
}

void efs_session_revoke_report(FILE *f, const char *pfx, const uint8_t uuid[EFS_OPID_UUID_LEN],
                               const struct efs_session_revoke_result *res)
{
    char hex[2 * EFS_OPID_UUID_LEN + 1];

    for (unsigned i = 0; i < EFS_OPID_UUID_LEN; i++)
        snprintf(hex + 2 * i, 3, "%02x", uuid[i]);
    flockfile(f); /* one line is many calls; a mount's stderr is shared with its other threads */
    /* The first refused shard is the one the stop line names. */
    for (uint32_t sh = 0; sh < EFS_SESSION_BITS; sh++)
        if ((res->left[sh / 64] >> (sh % 64) & 1) && sh != res->shard)
            fprintf(f, "%ssession cleanup refused: uuid=%s epoch=%u shard=%u (a later fence cleans it again)\n",
                    pfx, hex, res->old_epoch, sh);
    if (!res->unfinished) {
        funlockfile(f);
        return;
    }
    fprintf(f, "%ssession cleanup unfinished: uuid=%s epoch=%u shards=%u list=", pfx, hex, res->old_epoch,
            res->unfinished);
    for (uint32_t sh = 0, n = 0; sh < EFS_SESSION_BITS; sh++)
        if (res->todo[sh / 64] >> (sh % 64) & 1)
            fprintf(f, n++ ? ",%u" : "%u", sh);
    fprintf(f, "; resume each with cleanup-leases and cleanup-appends <uuid> <epoch> <shard>\n");
    funlockfile(f);
}
