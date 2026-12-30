#include "efs/busy_pace.h"
#include "efs/metrics.h"
#include "efs/settings.h"
#include "client_internal.h"
#include "degraded_reason.h"
#include "efs/opid.h"
#include "efs/request_receipt.h"
#include "efs/protocol.h"
#include "efs/network.h"
#include "efs/raft.h"
#include "efs/kv_key.h"
#include "efs/meta_cmd.h"
#include "efs/publication.h"
#include "efs/put_ticket.h"
#include "efs/session.h"
#include "efs/delegation.h"
#include "efs/session_revoke.h"
#include "metadata_read_route.h"
#include <errno.h>
#include <stddef.h>
#include <string.h>
#include <stdio.h>
#include <stdlib.h>
#include <time.h>
#include <unistd.h>
#include <fcntl.h>
#include <poll.h>
#include <pthread.h>

/* EFS_RPC_PROF: split inode-RPC wall time into conn checkout vs send vs
 * recv vs BUSY backoff. Recv is the server+wire wait (the parked H3
 * question). Checkout is pool serialization (16 conns/node). Off unless
 * the env is set — empty still counts as on, same as EFS_LOCK_PROF. */
static int efs_rpc_prof_on = -1;
static unsigned long long efs_rpc_calls;
static unsigned long long efs_rpc_checkout_us;
static unsigned long long efs_rpc_send_us;
static unsigned long long efs_rpc_recv_us;
static unsigned long long efs_rpc_busy_us;
static unsigned long long efs_rpc_busy_n;
static unsigned long long efs_rpc_checkout_wait_n;
static unsigned long long efs_rpc_n_op[256];
static unsigned long long efs_rpc_recv_us_op[256];
static unsigned long long efs_rpc_busy_n_op[256];
static unsigned long long efs_rpc_last_dump_us;

static unsigned long long rpc_prof_now_us(void)
{
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (unsigned long long)ts.tv_sec * 1000000ull +
           (unsigned long long)ts.tv_nsec / 1000ull;
}

/* An inode RPC that returned OK only after the retry loop had already
 * spent a second. attempts is the try that succeeded (1 = first try, so
 * the second was a single slow round, not the BUSY ladder). The holder
 * go-timeouts had no line at all. */
static void rpc_note_slow_ok(uint8_t type, int attempt, int saw_busy,
                             int status, unsigned long long t0)
{
    unsigned long long us;

    if (status != EFS_INODE_RPC_OK || t0 == 0)
        return;
    us = rpc_prof_now_us() - t0;
    if (us < 1000000ull)
        return;
    fprintf(stderr, "inode-rpc: slow-ok type=%u attempts=%d saw_busy=%d "
            "status=%d us=%llu\n",
            type, attempt + 1, saw_busy, status, us);
}

/* W155: what the current rpc_send_recv_* call put on the wire. Bit nid-1
 * of rpc_tl_sent: a send of the call's request to nid succeeded.
 * rpc_tl_lost: replies lost after a successful send (receive failure or
 * timeout), i.e. sends whose outcome the client does not know. */
static __thread uint64_t rpc_tl_sent;
static __thread uint32_t rpc_tl_answer_nid, rpc_tl_answer_status; /* K237: the member that answered last and what it said */
static __thread unsigned rpc_tl_lost;
static __thread unsigned rpc_tl_cut; /* K589: a stopping member cut this call's request */
static __thread int rpc_tl_expired; /* K684: this call ended because its time was up, not by an answer */
int efs_client_rpc_ended_by_time(void) { return rpc_tl_expired; }
/* K171: set around a lookup's re-send: the member its query got no answer from, tried last. */
static __thread efs_node_id_t rpc_tl_avoid;

static __thread int rpc_tl_busy_to_caller; /* K410: a BUSY SETATTR, and its GETATTR probe, go back to the caller */

/* K465: the loop's own bound on the thread, taken off on every way out. It bounds what a scope does not: a connection
 * checkout and the wait for a reply. Set only where the caller had no deadline, so taking it off restores it. */
static void rpc_unbind_request_end(const int *bound)
{
    if (*bound)
        efs_client_rpc_set_deadline_ms(0);
}

/* 1 for a directory mutation framed with its op-id suffix (I16). */
static int rpc_identified(uint8_t type, uint32_t req_len)
{
    return (type == EFS_MSG_INODE_CREATE &&
            req_len == sizeof(struct efs_msg_inode_create) + EFS_OPID_WIRE_LEN) ||
           (type == EFS_MSG_INODE_UNLINK &&
            req_len == sizeof(struct efs_msg_inode_unlink) + EFS_OPID_WIRE_LEN) ||
           (type == EFS_MSG_INODE_LINK &&
            req_len == sizeof(struct efs_msg_inode_link) + EFS_OPID_WIRE_LEN) ||
           (type == EFS_MSG_INODE_RENAME_AT &&
            req_len == sizeof(struct efs_msg_inode_rename_at) + EFS_OPID_WIRE_LEN);
}

/* G1/G4: the request identity for log lines. An identified directory op
 * prints uuid8/epoch/seq from its op-id suffix (native u32 epoch, native
 * u64 seq); a REPORT prints uuid8/epoch/mint:seq from its session and
 * publication suffixes (big-endian); anything else "-". The same strings
 * appear in the server's opid-receipt / report-receipt lines. */
static const char *rpc_req_ident(uint8_t type, const void *req, uint32_t len,
                                 char *buf, size_t cap)
{
    const uint8_t *p = req;

    snprintf(buf, cap, "-");
    if (!req)
        return buf;
    if (rpc_identified(type, len)) {
        uint32_t epoch;
        uint64_t seq;
        const uint8_t *q = p + len - EFS_OPID_WIRE_LEN;
        memcpy(&epoch, q + EFS_OPID_UUID_LEN, 4);
        memcpy(&seq, q + EFS_OPID_UUID_LEN + 4, 8);
        snprintf(buf, cap, "%02x%02x%02x%02x/%u/%llu", q[0], q[1], q[2], q[3], epoch,
                 (unsigned long long)seq);
    } else if (type == EFS_MSG_REPORT_CHUNKS &&
               len >= sizeof(struct efs_msg_report_chunks) + EFS_REPORT_SESSION_LEN) {
        const struct efs_msg_report_chunks *hdr = req;
        uint32_t flags;
        const uint8_t *sp = p + len - EFS_REPORT_SESSION_LEN;
        uint32_t epoch = 0;
        uint64_t mint = 0, seq = 0;
        memcpy(&flags, &hdr->sync, sizeof(flags));
        if (!(flags & EFS_REPORT_F_SESSION))
            return buf;
        for (unsigned i = 0; i < 4; i++)
            epoch = (epoch << 8) | sp[16 + i];
        if ((flags & EFS_REPORT_F_PUBID) &&
            len >= sizeof(*hdr) + EFS_REPORT_SESSION_LEN + EFS_REPORT_PUBID_LEN) {
            const uint8_t *pp = sp - EFS_REPORT_PUBID_LEN;
            for (unsigned i = 0; i < 8; i++) {
                mint = (mint << 8) | pp[i];
                seq = (seq << 8) | pp[8 + i];
            }
        }
        snprintf(buf, cap, "%02x%02x%02x%02x/%u/%llx:%llu", sp[0], sp[1], sp[2], sp[3],
                 epoch, (unsigned long long)mint, (unsigned long long)seq);
    }
    return buf;
}

/* W155: how long a client may spend resolving a request whose reply was
 * lost, on top of the budget that expired: 8000 ms, built in (A8; was
 * EFS_RESOLVE_MS, which no test or launch set to another value). */
static uint64_t rpc_resolve_ms(void)
{
    return 8000;
}

/* The publisher shares this existing resolution allowance across retries;
 * it must not allocate a fresh receipt window after each PARTIAL result. */
uint64_t efs_client_rpc_resolve_budget_ms(void)
{
    return rpc_resolve_ms();
}

static int rpc_prof_enabled(void)
{
    /* K83: any thread may be first; read and set atomically (as W143). */
    int on = __atomic_load_n(&efs_rpc_prof_on, __ATOMIC_ACQUIRE);
    if (on < 0) {
        on = getenv("EFS_RPC_PROF") != NULL;
        __atomic_store_n(&efs_rpc_prof_on, on, __ATOMIC_RELEASE);
    }
    return on;
}

static void rpc_prof_add(uint8_t type, unsigned long long checkout_us,
                         unsigned long long send_us, unsigned long long recv_us,
                         unsigned long long busy_us)
{
    if (!rpc_prof_enabled())
        return;
    __atomic_add_fetch(&efs_rpc_calls, 1, __ATOMIC_RELAXED);
    __atomic_add_fetch(&efs_rpc_checkout_us, checkout_us, __ATOMIC_RELAXED);
    __atomic_add_fetch(&efs_rpc_send_us, send_us, __ATOMIC_RELAXED);
    __atomic_add_fetch(&efs_rpc_recv_us, recv_us, __ATOMIC_RELAXED);
    __atomic_add_fetch(&efs_rpc_busy_us, busy_us, __ATOMIC_RELAXED);
    if (busy_us) {
        __atomic_add_fetch(&efs_rpc_busy_n, 1, __ATOMIC_RELAXED);
        __atomic_add_fetch(&efs_rpc_busy_n_op[type], 1, __ATOMIC_RELAXED);
    }
    if (checkout_us >= 100ull)
        __atomic_add_fetch(&efs_rpc_checkout_wait_n, 1, __ATOMIC_RELAXED);
    __atomic_add_fetch(&efs_rpc_n_op[type], 1, __ATOMIC_RELAXED);
    __atomic_add_fetch(&efs_rpc_recv_us_op[type], recv_us, __ATOMIC_RELAXED);
    unsigned long long now = rpc_prof_now_us();
    unsigned long long last = __atomic_load_n(&efs_rpc_last_dump_us,
                                            __ATOMIC_RELAXED);
    if (last && now - last < 2000000ull)
        return;
    if (!__atomic_compare_exchange_n(&efs_rpc_last_dump_us, &last, now, 0,
                                     __ATOMIC_RELAXED, __ATOMIC_RELAXED))
        return;
    fprintf(stderr,
            "RPC-PROF calls=%llu checkout_us=%llu send_us=%llu recv_us=%llu "
            "busy_us=%llu busy_n=%llu checkout_wait_n=%llu "
            "lookup=%llu/%lluus getattr=%llu/%lluus create=%llu/%lluus "
            "setattr=%llu/%lluus readdir=%llu/%lluus unlink=%llu/%lluus "
            "append=%llu/%lluus report=%llu/%lluus getchunks=%llu/%lluus "
            "lookup_path=%llu/%lluus\n",
            __atomic_load_n(&efs_rpc_calls, __ATOMIC_RELAXED),
            __atomic_load_n(&efs_rpc_checkout_us, __ATOMIC_RELAXED),
            __atomic_load_n(&efs_rpc_send_us, __ATOMIC_RELAXED),
            __atomic_load_n(&efs_rpc_recv_us, __ATOMIC_RELAXED),
            __atomic_load_n(&efs_rpc_busy_us, __ATOMIC_RELAXED),
            __atomic_load_n(&efs_rpc_busy_n, __ATOMIC_RELAXED),
            __atomic_load_n(&efs_rpc_checkout_wait_n, __ATOMIC_RELAXED),
            __atomic_load_n(&efs_rpc_n_op[EFS_MSG_INODE_LOOKUP], __ATOMIC_RELAXED),
            __atomic_load_n(&efs_rpc_recv_us_op[EFS_MSG_INODE_LOOKUP],
                            __ATOMIC_RELAXED),
            __atomic_load_n(&efs_rpc_n_op[EFS_MSG_INODE_GETATTR], __ATOMIC_RELAXED),
            __atomic_load_n(&efs_rpc_recv_us_op[EFS_MSG_INODE_GETATTR],
                            __ATOMIC_RELAXED),
            __atomic_load_n(&efs_rpc_n_op[EFS_MSG_INODE_CREATE], __ATOMIC_RELAXED),
            __atomic_load_n(&efs_rpc_recv_us_op[EFS_MSG_INODE_CREATE],
                            __ATOMIC_RELAXED),
            __atomic_load_n(&efs_rpc_n_op[EFS_MSG_INODE_SETATTR], __ATOMIC_RELAXED),
            __atomic_load_n(&efs_rpc_recv_us_op[EFS_MSG_INODE_SETATTR],
                            __ATOMIC_RELAXED),
            __atomic_load_n(&efs_rpc_n_op[EFS_MSG_INODE_READDIR], __ATOMIC_RELAXED),
            __atomic_load_n(&efs_rpc_recv_us_op[EFS_MSG_INODE_READDIR],
                            __ATOMIC_RELAXED),
            __atomic_load_n(&efs_rpc_n_op[EFS_MSG_INODE_UNLINK], __ATOMIC_RELAXED),
            __atomic_load_n(&efs_rpc_recv_us_op[EFS_MSG_INODE_UNLINK],
                            __ATOMIC_RELAXED),
            __atomic_load_n(&efs_rpc_n_op[EFS_MSG_INODE_APPEND], __ATOMIC_RELAXED),
            __atomic_load_n(&efs_rpc_recv_us_op[EFS_MSG_INODE_APPEND],
                            __ATOMIC_RELAXED),
            __atomic_load_n(&efs_rpc_n_op[EFS_MSG_REPORT_CHUNKS], __ATOMIC_RELAXED),
            __atomic_load_n(&efs_rpc_recv_us_op[EFS_MSG_REPORT_CHUNKS],
                            __ATOMIC_RELAXED),
            __atomic_load_n(&efs_rpc_n_op[EFS_MSG_INODE_GETCHUNKS],
                            __ATOMIC_RELAXED),
            __atomic_load_n(&efs_rpc_recv_us_op[EFS_MSG_INODE_GETCHUNKS],
                            __ATOMIC_RELAXED),
            __atomic_load_n(&efs_rpc_n_op[EFS_MSG_INODE_LOOKUP_PATH],
                            __ATOMIC_RELAXED),
            __atomic_load_n(&efs_rpc_recv_us_op[EFS_MSG_INODE_LOOKUP_PATH],
                            __ATOMIC_RELAXED));
}

static int rpc_status_to_efs(uint8_t st)
{
    switch (st) {
    case EFS_INODE_RPC_OK:          return EFS_OK;
    case EFS_INODE_RPC_NOT_FOUND:   return EFS_ERR_NOT_FOUND;
    case EFS_INODE_RPC_EXIST:       return EFS_ERR_EXIST;
    case EFS_INODE_RPC_QUOTA:       return EFS_ERR_QUOTA;
    case EFS_INODE_RPC_BUSY:        return EFS_ERR_BUSY;
    case EFS_INODE_RPC_LOCKED:      return EFS_ERR_AGAIN;
    case EFS_INODE_RPC_LOCK_LIMIT:  return EFS_ERR_NOLCK;
    case EFS_INODE_RPC_INVAL:       return EFS_ERR_INVAL;
    case EFS_INODE_RPC_NOT_PRIMARY: return EFS_ERR_NOT_PRIMARY;
    case EFS_INODE_RPC_NOT_EMPTY:   return EFS_ERR_NOT_EMPTY;
    case EFS_INODE_RPC_ISDIR:       return EFS_ERR_ISDIR;
    case EFS_INODE_RPC_NOTDIR:      return EFS_ERR_NOTDIR;
    case EFS_INODE_RPC_STALE:
    case EFS_INODE_RPC_MOVED:       return EFS_ERR_STALE;
    case EFS_INODE_RPC_NODATA:      return EFS_ERR_NODATA;
    case EFS_INODE_RPC_OVERFLOW:    return EFS_ERR_OVERFLOW;
    case EFS_INODE_RPC_FENCED:
        efs_client_session_fence(EFS_ERR_FENCED);
        return EFS_ERR_FENCED;
    case EFS_INODE_RPC_UNREGISTERED: return EFS_ERR_UNREGISTERED;
    case EFS_INODE_RPC_FOREIGN_OPEN: return EFS_ERR_FOREIGN_OPEN;
    case EFS_INODE_RPC_DELEGATION: return EFS_ERR_DELEGATION;
    case EFS_INODE_RPC_REPORT_ABORTED: return EFS_ERR_REPORT_ABORTED;
    case EFS_INODE_RPC_SYMLINK:
    case EFS_INODE_RPC_DEEP:        return EFS_ERR_PROTO;
    default:                        return EFS_ERR_IO;
    }
}

/* Namespace mutations whose txn may PREPARE STALE against a moved dentry,
 * child row or emptiness witness. None of them has committed anything when
 * the server says STALE, and each re-evaluates from scratch, so the client
 * retries them like BUSY. REPORT_CHUNKS / APPEND own their STALE. */
static int stale_retryable(uint8_t type)
{
    return type == EFS_MSG_INODE_CREATE || type == EFS_MSG_INODE_UNLINK ||
           type == EFS_MSG_INODE_LINK || type == EFS_MSG_INODE_RENAME_AT;
}

/* K165: a rename answered STALE goes back to efs_client_rename_at at once. Its request carries the destination
 * victim the caller observed (K126), so resending the identical request after a pause cannot succeed where a new
 * observation might: efs_client_rename_at looks again, resends under a new identity, inside its own deadline.
 * Only a STALE that names ANOTHER member as the participant leader (primary_id: its replica's version disagreed)
 * keeps the redirect below: looking again on the same coordinator cannot resolve that drift. The reply's hint is
 * also filled with the answering member's own group leader (set_inode_rc copies any hint), so a hint equal to the
 * member just asked (every rename STALE in the K131 cell: 0 without a hint, 0 naming another member) is no
 * redirect: it would be a paced identical resend to the same member. */
static int stale_names_other(efs_node_id_t hint, efs_node_id_t nid)
{
    return hint && hint <= EFS_MAX_NODES && hint != nid;
}

static int stale_to_caller(uint8_t type)
{
    return type == EFS_MSG_INODE_RENAME_AT;
}

/* I16 op-id for the directory mutations above (§7.9). One identity per
 * mount (random uuid, epoch 1), one seq space, and an in-flight table:
 * the contiguous ack sent with every request is (lowest in-flight seq)
 * - 1, so a server window advances past seqs it never served. A slot is
 * held from before the first send to after the final return — every
 * BUSY / STALE / NOT_PRIMARY retry inside rpc_send_recv_* preserves the
 * identity and operation payload. Retries may advance only their contiguous
 * ACK as older operations finish. Table full = the op
 * receives BUSY before any RPC; no mutation loses its identity. */
static pthread_mutex_t opid_mu = PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t opid_cv; /* CLOCK_MONOTONIC: opid_turn_cv_init */

static void opid_seed_locked(void)
{
    int fd, got = 0;

    if (g_client.opid_next)
        return;
    fd = open("/dev/urandom", O_RDONLY | O_CLOEXEC);
    if (fd >= 0) {
        ssize_t n = read(fd, g_client.opid_uuid, EFS_OPID_UUID_LEN);
        close(fd);
        got = n == (ssize_t)EFS_OPID_UUID_LEN;
    }
    if (!got) {
        uint64_t a = (uint64_t)getpid() * 0x9E3779B97F4A7C15ull ^
                     (uint64_t)time(NULL);
        uint64_t b = (uint64_t)(uintptr_t)&g_client ^ 0xD1B54A32D192ED03ull;
        memcpy(g_client.opid_uuid, &a, 8);
        memcpy(g_client.opid_uuid + 8, &b, 8);
    }
    g_client.opid_uuid[0] |= 1; /* never the all-zero "no identity" */
    g_client.opid_epoch = 1;
    g_client.opid_next = 1;
    memset(g_client.opid_inflight, 0, sizeof(g_client.opid_inflight));
}

int efs_client_publication_id(uint64_t sequence, struct efs_opid *out)
{
    if(!sequence || !out)return EFS_ERR_INVAL;
    memset(out,0,sizeof(*out));
    pthread_mutex_lock(&opid_mu);opid_seed_locked();
    memcpy(out->client_uuid,g_client.opid_uuid,EFS_OPID_UUID_LEN);
    out->session_epoch=g_client.opid_epoch;out->seq=sequence;
    pthread_mutex_unlock(&opid_mu);return EFS_OK;
}

int efs_client_put_id(struct efs_opid *out)
{
    if (!out) return EFS_ERR_INVAL;
    memset(out,0,sizeof(*out));
    pthread_mutex_lock(&opid_mu);opid_seed_locked();
    if (!g_client.put_next) g_client.put_next=1;
    if (g_client.put_next==UINT64_MAX) {
        pthread_mutex_unlock(&opid_mu);return EFS_ERR_BUSY;
    }
    memcpy(out->client_uuid,g_client.opid_uuid,EFS_OPID_UUID_LEN);
    out->session_epoch=g_client.opid_epoch;out->seq=g_client.put_next++;
    pthread_mutex_unlock(&opid_mu);return EFS_OK;
}

/* K171: appends asleep for an identity, ordered by when each first slept. */
static struct efs_append_turn *opid_turns; /* opid_mu, as the next two */
static uint64_t opid_turn_order;
static uint64_t opid_turn_used; /* opid_changes when the last one left: one leaves per change */
/* Those sleepers' own condition, woken with opid_cv. Both run on CLOCK_MONOTONIC, so a stepped wall clock
 * stretches no identity sleep. Not pthread_cond_clockwait: a ThreadSanitizer that does not intercept it takes
 * opid_mu for held through the sleep (gcc 11's libtsan reported so). */
static pthread_cond_t opid_turn_cv;
__attribute__((constructor)) static void opid_turn_cv_init(void)
{
    pthread_condattr_t attr; /* on a realtime condition the deadline would read as past: fail closed */
    if (pthread_condattr_init(&attr) || pthread_condattr_setclock(&attr, CLOCK_MONOTONIC) ||
        pthread_cond_init(&opid_turn_cv, &attr) || pthread_cond_init(&opid_cv, &attr))
        abort();
    pthread_condattr_destroy(&attr);
}

/* opid_mu held. The two conditions of opid_take_locked, to decide only whether to leave the sleep. */
static int opid_room_locked(void)
{
    uint64_t low = 0;
    int room = 0;
    for (unsigned i = 0; i < EFS_OPID_INFLIGHT; i++) {
        uint64_t seq = g_client.opid_inflight[i];
        if (!seq) room = 1;
        else if (!low || seq < low) low = seq;
    }
    return room && (!low || g_client.opid_next - low < EFS_OPID_REPLY_CACHE);
}

/* Sleep until, after a change no other sleeper has left on, an identity can be taken and no append that first slept
 * earlier is asleep for one; or for max_ms. So each change lets at most one go, the oldest, instead of all racing
 * for each freed identity. It orders the sleepers only: opid_take_locked admits every caller as before, so one that
 * is not asleep may take ahead of them, and one that has left and then blocks elsewhere holds nobody back. Who leaves
 * calls efs_client_opid_notify once it has taken or given up: the next one looks then. */
int efs_client_append_turn_wait(struct efs_append_turn *me, unsigned max_ms)
{
    struct timespec until;
    clock_gettime(CLOCK_MONOTONIC, &until);
    until.tv_sec += max_ms / 1000;
    until.tv_nsec += (long)(max_ms % 1000) * 1000000;
    if (until.tv_nsec >= 1000000000) { until.tv_sec++; until.tv_nsec -= 1000000000; }
    int cancel; /* *me is on this stack and linked: no cancellation inside the sleep */
    pthread_setcancelstate(PTHREAD_CANCEL_DISABLE, &cancel);
    pthread_mutex_lock(&opid_mu);
    if (!me->order) me->order = ++opid_turn_order;
    struct efs_append_turn **at = &opid_turns;
    while (*at && (*at)->order < me->order) at = &(*at)->next;
    me->next = *at; *at = me;
    int turned = 0; /* left as the head, an identity having ended */
    for (;;) {
        if (opid_turns == me && g_client.opid_changes != opid_turn_used && opid_room_locked()) {
            opid_turn_used = g_client.opid_changes;
            turned = 1;
            break;
        }
        if (pthread_cond_timedwait(&opid_turn_cv, &opid_mu, &until)) break;
    }
    for (at = &opid_turns; *at != me; at = &(*at)->next) {}
    *at = me->next;
    pthread_mutex_unlock(&opid_mu);
    pthread_setcancelstate(cancel, NULL);
    return turned;
}

/* opid_mu is held. Allocation and the receipt-window check are one action;
 * both waiting namespace admission and lock-owning lease admission use it.
 * `who` names the admitting call site for the diagnostics. */
static int opid_take_locked(struct efs_opid_req *q, const void *who)
{
    /* Admission diagnostics (EFS_OPID_STATS=1, observability only): why
     * takes are refused, and how old the oldest unresolved identity is when
     * the sequence window blocks. Function-local so the tests that compile
     * this function alone keep working; every field is guarded by opid_mu. */
    static struct {
        uint64_t start_ms[EFS_OPID_INFLIGHT];
        const void *who[EFS_OPID_INFLIGHT];
        uint64_t taken, refused_slot, refused_window, last_report_ms, age_max_ms;
        const void *age_max_who;
    } st;
    static int st_on_s = -1; /* any thread may be first: atomic, local copy (TSan) */
    int st_on = __atomic_load_n(&st_on_s, __ATOMIC_ACQUIRE);
    int slot=-1,low_slot=-1;uint64_t low=0,now_ms=0;
    opid_seed_locked();
    if (st_on < 0) {
        st_on = getenv("EFS_OPID_STATS") != NULL;
        __atomic_store_n(&st_on_s, st_on, __ATOMIC_RELEASE);
    }
    if (st_on) {
        struct timespec t;
        clock_gettime(CLOCK_MONOTONIC, &t);
        now_ms = (uint64_t)t.tv_sec * 1000 + t.tv_nsec / 1000000;
    }
    for(unsigned i=0;i<EFS_OPID_INFLIGHT;i++) {
        uint64_t seq=g_client.opid_inflight[i];
        if(!seq){if(slot<0)slot=(int)i;}
        else if(!low || seq<low){low=seq;low_slot=(int)i;}
    }
    if(g_client.opid_next==UINT64_MAX)return -2;
    if(slot<0 || (low && g_client.opid_next-low>=EFS_OPID_REPLY_CACHE)) {
        if (st_on) {
            uint64_t age = low_slot >= 0 ? now_ms - st.start_ms[low_slot] : 0;
            if (slot >= 0) st.refused_window++; else st.refused_slot++;
            if (age > st.age_max_ms) { st.age_max_ms = age; st.age_max_who = st.who[low_slot]; }
            if (now_ms - st.last_report_ms >= 1000) {
                st.last_report_ms = now_ms;
                fprintf(stderr, "opid-stats: taken=%llu refused_window=%llu refused_slot=%llu "
                        "oldest_age_ms=%llu oldest_who=%p max_age_ms=%llu max_who=%p\n",
                        (unsigned long long)st.taken, (unsigned long long)st.refused_window,
                        (unsigned long long)st.refused_slot, (unsigned long long)age,
                        low_slot >= 0 ? st.who[low_slot] : NULL,
                        (unsigned long long)st.age_max_ms, st.age_max_who);
                st.age_max_ms = 0;
            }
        }
        return -1;
    }
    if (st_on) {
        st.taken++;
        st.start_ms[slot] = now_ms;
        st.who[slot] = who;
    }
    uint64_t seq=g_client.opid_next++;
    g_client.opid_inflight[slot]=seq;
    memcpy(q->id.client_uuid,g_client.opid_uuid,EFS_OPID_UUID_LEN);
    q->id.session_epoch=g_client.opid_epoch;q->id.seq=seq;
    q->ack=(low?low:seq)-1;
    return slot;
}

/* Fill q and take a slot (returned; -1 = none, q left invalid). */
static int opid_begin(struct efs_opid_req *q)
{
    /* W143: read once, per-op path. Any thread may be first: the static is
     * read and set atomically and the function uses its local copy (TSan). */
    static int env_opid_verbose_s = -1;
    int env_opid_verbose = __atomic_load_n(&env_opid_verbose_s, __ATOMIC_ACQUIRE);
    if (env_opid_verbose < 0) {
        env_opid_verbose = getenv("EFS_OPID_TRACE_VERBOSE") != NULL;
        __atomic_store_n(&env_opid_verbose_s, env_opid_verbose, __ATOMIC_RELEASE);
    }
    memset(q,0,sizeof(*q));
    /* A later known reply still occupies the server cache until the oldest
     * unresolved identity finishes. Reserve space for that oldest identity:
     * never issue more sequence positions than the smallest receipt cache.
     * Otherwise later replies fill it and the missing oldest cannot commit. */
    struct timespec started;
    clock_gettime(CLOCK_MONOTONIC, &started);
    uint64_t deadline = efs_client_rpc_deadline_ms();
    /* K171: in a wait scope the sleep ends as the operation's waits do, and an
     * identity that ends renews it; `deadline` then only paces the sleep. Without
     * a scope or a deadline: one second. */
    const int scoped = efs_wait_current() && efs_client_rpc_bounded();
    /* K518: a call inside a FUSE request (LL_REQUEST) waits for room as the request does: the request's end, read
     * again on each pass (so it has only the time left), renewed when an operation of this mount ends. Without a
     * request, scope or deadline: one second, as before. A killed call ends at once. */
    const int in_request = !scoped && efs_request_end_ms() != 0;
    if (!deadline && !in_request)
        deadline = (uint64_t)started.tv_sec * 1000 + started.tv_nsec / 1000000 + 1000;
    struct efs_wait w __attribute__((cleanup(efs_wait_done)));
    efs_wait_begin(&w);
    uint64_t seen = 0;
    int looked = 0;
    for (;;) {
        struct timespec now;
        clock_gettime(CLOCK_MONOTONIC, &now);
        uint64_t now_ms = (uint64_t)now.tv_sec * 1000 + now.tv_nsec / 1000000;
        uint64_t limit = deadline;
        if (in_request) {
            uint64_t req = efs_request_end_ms();
            if (req && (!limit || req < limit)) limit = req;
        }
        if (efs_wait_cancelled()) break; /* K518: a pending SIGKILL ends the call at once; an ordinary signal does not */
        if (scoped ? efs_wait_over(&w) :
            now_ms >= limit || efs_client_rpc_past_deadline()) break;
        pthread_mutex_lock(&opid_mu);
        int slot=opid_take_locked(q, __builtin_return_address(0));
        if(slot>=0) {
            pthread_mutex_unlock(&opid_mu);
            if (env_opid_verbose)
                fprintf(stderr,"opid-begin: seq=%llu ack=%llu slot=%d thread=%lu deadline_ms=%llu\n",
                    (unsigned long long)q->id.seq,(unsigned long long)q->ack,slot,
                    (unsigned long)pthread_self(),(unsigned long long)efs_client_rpc_deadline_ms());
            return slot;
        }
        if (slot == -2) {
            pthread_mutex_unlock(&opid_mu);
            return -2; /* sequence exhaustion is permanent */
        }
        /* No identity has been issued. Wait for an owner to finish within
         * the caller's existing budget, rather than exhausting an unrelated
         * one-second poll count while a valid older operation still runs.
         * Periodic wakeups recheck cancellation/deadline without holding
         * the mutex needed by the finishing owner. */
        if (scoped && looked && g_client.opid_changes != seen)
            efs_wait_moved(&w, now_ms);
        if (in_request && looked && g_client.opid_changes != seen)
            efs_request_end_renew(); /* K518: an operation of this mount ended, the oldest one included */
        seen = g_client.opid_changes;
        looked = 1;
        uint64_t wait_ms = limit > now_ms ? limit - now_ms : 50;
        if (wait_ms > 50) wait_ms = 50;
        struct timespec until;
        clock_gettime(CLOCK_MONOTONIC, &until);
        until.tv_nsec += (long)wait_ms * 1000000;
        until.tv_sec += until.tv_nsec / 1000000000;
        until.tv_nsec %= 1000000000;
        pthread_cond_timedwait(&opid_cv, &opid_mu, &until);
        pthread_mutex_unlock(&opid_mu);
    }
    uint64_t oldest=0,next;unsigned live=0;
    pthread_mutex_lock(&opid_mu);
    next=g_client.opid_next;
    for(unsigned i=0;i<EFS_OPID_INFLIGHT;i++) {
        uint64_t seq=g_client.opid_inflight[i];
        if(seq){live++;if(!oldest || seq<oldest)oldest=seq;}
    }
    pthread_mutex_unlock(&opid_mu);
    fprintf(stderr,"opid-admission: BUSY oldest=%llu next=%llu live=%u window=%u\n",
        (unsigned long long)oldest,(unsigned long long)next,live,EFS_OPID_REPLY_CACHE);
    return -1;
}


static void collect_idle_edge(void);
static void opid_end(int slot)
{
    /* W143: read once, per-op path. Any thread may be first: the static is
     * read and set atomically and the function uses its local copy (TSan). */
    static int env_opid_verbose_s = -1;
    int env_opid_verbose = __atomic_load_n(&env_opid_verbose_s, __ATOMIC_ACQUIRE);
    if (env_opid_verbose < 0) {
        env_opid_verbose = getenv("EFS_OPID_TRACE_VERBOSE") != NULL;
        __atomic_store_n(&env_opid_verbose_s, env_opid_verbose, __ATOMIC_RELEASE);
    }
    if (slot < 0 || slot >= 2 * EFS_OPID_INFLIGHT)
        return;
    pthread_mutex_lock(&opid_mu);
    uint64_t *cell = slot >= EFS_OPID_INFLIGHT ? &g_client.wait_inflight[slot - EFS_OPID_INFLIGHT]
                                              : &g_client.opid_inflight[slot];
    uint64_t seq = *cell;
    *cell = 0;
    g_client.opid_changes++;
    pthread_cond_broadcast(&opid_cv);
    pthread_cond_broadcast(&opid_turn_cv);
    /* The space this identity belonged to is what the collector may sweep: a blocking lock wait that
     * holds a wait slot must not keep the op space's windows from being collected. */
    const uint64_t *space = slot >= EFS_OPID_INFLIGHT ? g_client.wait_inflight : g_client.opid_inflight;
    int idle=1;
    for (unsigned i=0;i<EFS_OPID_INFLIGHT && idle;i++)
        idle=!space[i];
    pthread_mutex_unlock(&opid_mu);
    if (idle)
        collect_idle_edge();
    if (env_opid_verbose)
        fprintf(stderr,"opid-end: seq=%llu slot=%d thread=%lu\n",
            (unsigned long long)seq,slot,(unsigned long)pthread_self());
}

/* Wait until any identity ends or max_ms passes. Callers retry a refused
 * admission after it: a retry then runs as soon as the window can move
 * instead of after a fixed 1 ms sleep, and never later than one. */
void efs_client_opid_wait(unsigned max_ms)
{
    struct timespec until;
    clock_gettime(CLOCK_MONOTONIC, &until);
    until.tv_nsec += (long)max_ms * 1000000;
    until.tv_sec += until.tv_nsec / 1000000000;
    until.tv_nsec %= 1000000000;
    pthread_mutex_lock(&opid_mu);
    pthread_cond_timedwait(&opid_cv, &opid_mu, &until);
    pthread_mutex_unlock(&opid_mu);
}

/* Change counter: bumped when an identity ends and by efs_client_opid_notify.
 * Read it before an attempt and hand it to efs_client_opid_wait_changed: a
 * change that lands between the attempt's BUSY and the wait is seen and
 * nothing sleeps. */
uint64_t efs_client_opid_sig(void)
{
    pthread_mutex_lock(&opid_mu);
    uint64_t sig=g_client.opid_changes;
    pthread_mutex_unlock(&opid_mu);
    return sig;
}

/* Something a BUSY retry waits on moved outside the identity set (a lock-wait
 * node freed, a ledger no longer busy): wake the sleepers. */
void efs_client_opid_notify(void)
{
    pthread_mutex_lock(&opid_mu);
    g_client.opid_changes++;
    pthread_cond_broadcast(&opid_cv);
    pthread_cond_broadcast(&opid_turn_cv);
    pthread_mutex_unlock(&opid_mu);
}

void efs_client_opid_wait_changed(uint64_t sig,unsigned max_ms)
{
    struct timespec until;
    clock_gettime(CLOCK_MONOTONIC, &until);
    until.tv_nsec += (long)max_ms * 1000000;
    until.tv_sec += until.tv_nsec / 1000000000;
    until.tv_nsec %= 1000000000;
    pthread_mutex_lock(&opid_mu);
    while (g_client.opid_changes==sig && pthread_cond_timedwait(&opid_cv, &opid_mu, &until)==0) {}
    pthread_mutex_unlock(&opid_mu);
}

void efs_client_append_end(int slot)
{
    opid_end(slot);
}

/* Append the wire suffix after `slen` bytes of struct; new length. */
static uint32_t opid_suffix(uint8_t *buf, uint32_t slen, const struct efs_opid_req *q)
{
    if (!efs_opid_req_valid(q))
        return slen;
    efs_opid_req_pack(q, buf + slen);
    return slen + EFS_OPID_WIRE_LEN;
}

/* The identity is immutable, but its contiguous ACK may advance while a
 * retry waits behind older operations. Never ACK this operation itself. */
static void opid_refresh_window_ack(struct efs_opid_req *q, const uint64_t *window)
{
    if (!efs_opid_req_valid(q)) return;
    uint64_t low=0;int owned=0;
    pthread_mutex_lock(&opid_mu);
    for (unsigned i=0;i<EFS_OPID_INFLIGHT;i++) {
        uint64_t seq=window[i];
        if (seq==q->id.seq) owned=1;
        if (seq && (!low || seq<low)) low=seq;
    }
    if (owned && low && low-1>q->ack && low<=q->id.seq &&
        q->id.session_epoch==g_client.opid_epoch &&
        !memcmp(q->id.client_uuid,g_client.opid_uuid,EFS_OPID_UUID_LEN))
        q->ack=low-1;
    pthread_mutex_unlock(&opid_mu);
}
static void opid_refresh_ack(struct efs_opid_req *q)
{
    opid_refresh_window_ack(q, g_client.opid_inflight);
}
static void opid_retry_ack(void *packet, uint32_t length)
{
    struct efs_opid_req q;
    uint8_t *suffix=(uint8_t *)packet+length-EFS_OPID_WIRE_LEN;
    efs_opid_req_unpack(&q,suffix);
    opid_refresh_ack(&q);
    efs_opid_req_pack(&q,suffix);
}

/* The blocking-WAIT window acks only its own sequence space. */
static void opid_refresh_wait_ack(struct efs_opid_req *q)
{
    opid_refresh_window_ack(q, g_client.wait_inflight);
}
/* Phase 2b: the metadata primary is the lowest-id live node. Mutations must
 * reach it (the meta-flush thread is primary-only). */
static struct efs_conn *rpc_primary_conn(efs_node_id_t *nid_out)
{
    efs_node_id_t live[EFS_MAX_NODES];
    uint32_t nlive = 0;
    for (uint32_t i = 0; i < __atomic_load_n(&g_client.node_count, __ATOMIC_ACQUIRE) && nlive < EFS_MAX_NODES; i++) {
        efs_node_id_t id = g_client.nodes[i].id;
        if (efs_client_node_is_down(id))
            continue;
        live[nlive++] = id;
    }
    efs_node_id_t best = efs_shard_owner_of(0, 1, live, nlive);
    if (best == 0)
        return NULL;
    struct efs_conn *conn = efs_client_conn_get(best);
    if (conn)
        *nid_out = best;
    return conn;
}

/* Route to the owner of an explicit shard id (not an inode). Do not
 * invent an ino to fake this — crafted inos collide with ROOT and
 * mis-route GETCHUNKS/REPORT after extent sharding. */

/* The metadata engine is the Raft+KV host, never the in-memory table.
 * Shards map to Raft groups by the
 * compiled-in rule (odd shard -> group 0, even -> group 2;
 * include/efs/raft.h), and each group's voters are a fixed node set
 * (group 0 = nodes 1,2,3; group 2 = nodes 2,3,4 for a 4-node cluster).
 * Any voter can answer or bounce the RPC to the leader, and
 * rpc_send_recv_shard follows the primary_id hint, so the client only
 * needs to reach *a* live voter of the right group. */
static uint32_t raft_group_voters(uint8_t group, int n)
{
    if (n <= 3)
        return (1u << n) - 1u;
    if (group == EFS_RAFT_GROUP_SHARD)
        return 0x7u; /* nodes 1,2,3 = raft ids 0,1,2 */
    return 0xeu;     /* nodes 2,3,4 = raft ids 1,2,3 */
}

/* Leader of each metadata group as the last OK reply named it
 * (set_inode_rc puts the ReadIndex group's leader in primary_id on OK
 * too). A follower-served read is a ReadIndex round trip to the leader
 * plus a catch-up wait before the KV get; sending it to the leader
 * removes that hop (Spark du Oct 2: 2.5 ms per stat on the follower
 * host vs 1.4 on the leader host). A wrong note costs the old path: the
 * leader forwards or answers NOT_PRIMARY with the hint and the reply
 * corrects the note. 0 = unknown; indexed by group >> 1. */
static efs_node_id_t g_group_leader[2];
static struct efs_meta_read_routes g_read_routes={.mu=PTHREAD_MUTEX_INITIALIZER};

void (*efs_client_leader_moved)(void);

static void rpc_note_leader(uint8_t group, efs_node_id_t nid)
{
    unsigned gi = group >> 1;

    if (gi >= 2 || nid == 0 || nid > EFS_RAFT_MAX_PEERS)
        return;
    efs_node_id_t previous=__atomic_exchange_n(&g_group_leader[gi],nid,__ATOMIC_RELAXED);
    if (previous != nid) {
        efs_meta_read_route_reset(&g_read_routes);
        void (*moved)(void) = __atomic_load_n(&efs_client_leader_moved, __ATOMIC_ACQUIRE);
        if (moved)
            moved();
    }
}

static efs_node_id_t rpc_leader_of(uint8_t group)
{
    unsigned gi = group >> 1;

    if (gi >= 2)
        return 0;
    return __atomic_load_n(&g_group_leader[gi], __ATOMIC_RELAXED);
}

/* K395 client rule: N consecutive hintless BUSY answers from one member move the call to another voter, which is
 * then skipped for the rest of the call. The pacing is the standard BUSY curve. Per group (gi = group >> 1) the member
 * that last gave a terminal answer is picked first when the leader cache does not name one. 0 = none yet. */
#define RPC_BUSY_MOVE_N 3
/* chmod(), chown() and utimensat() resend as new sends (K410): for them the run and the skipped member are the call's. */
/* K395's skipped member, and the voters that have since answered NOT_PRIMARY with no hint or could not be reached. */
struct rpc_busy_skip { efs_node_id_t nid; uint64_t refused; };
static __thread __attribute__((unused)) struct { unsigned run; efs_node_id_t nid; struct rpc_busy_skip gone; } rpc_busy_call;
/* Once every other voter has, the skipped member is the best left: it becomes the target (the skip forgot it as leader,
 * so no pick would find it by itself). */
static __attribute__((unused)) void rpc_busy_skip_ends(struct rpc_busy_skip *s, uint32_t voters, efs_node_id_t refuser,
                                                       efs_node_id_t *target, efs_node_id_t *skip)
{
    if (!s->nid || !refuser || refuser > 64)
        return;
    s->refused |= 1ull << (refuser - 1);
    for (efs_node_id_t id = 1; id <= 32 && id <= (efs_node_id_t)__atomic_load_n(&g_client.node_count, __ATOMIC_ACQUIRE); id++)
        if ((voters & (1u << (id - 1))) && id != s->nid && !(s->refused & (1ull << (id - 1))) &&
            !efs_client_node_is_down(id))
            return;
    s->refused = 0;
    *target = s->nid;
    *skip = 0;
}
static efs_node_id_t g_last_ok[2];

static void rpc_note_ok(uint8_t group, efs_node_id_t nid)
{
    unsigned gi = group >> 1;

    if (gi < 2 && nid)
        __atomic_store_n(&g_last_ok[gi], nid, __ATOMIC_RELAXED);
}

/* `nid` refused a request of `group` (NOT_PRIMARY, naming `hint` when it
 * knows the leader, else 0) or failed it: leadership moved or that member is
 * unwell. Drop every read route (they name the member that served a key, and
 * a route outlives the leadership it was learned under) and forget the noted
 * leader when it is `nid` or disagrees with the hint. Before, only a no-hint
 * refusal by the noted leader cleared the note and routes were reset only
 * when a read reply noted a new leader: after a transfer every request of
 * the group still went to the old leader first, and once that member stopped
 * answering (SIGSTOP, hung host: TCP open, no reply) the next request waited
 * the 30 s transport timeout on it instead of asking the live members: EBUSY
 * on create, a 30 s readdir (K104, Task FF). A newer note learned
 * concurrently by another worker is never erased by a stale refusal. */
static void rpc_forget_leader(uint8_t group, efs_node_id_t nid, efs_node_id_t hint)
{
    unsigned gi = group >> 1;

    efs_meta_read_route_reset(&g_read_routes);
    if (gi >= 2)
        return;
    efs_node_id_t cur = __atomic_load_n(&g_group_leader[gi], __ATOMIC_RELAXED);
    if (cur && (cur == nid || (hint && cur != hint)))
        __atomic_compare_exchange_n(&g_group_leader[gi], &cur, 0, 0,
                                    __ATOMIC_RELAXED, __ATOMIC_RELAXED);
}

/* The last OK LOOKUP/GETATTR reply's leader note, keyed by the group of
 * the inode the reply describes (a LOOKUP's hint is the child's group,
 * host_read_inode_lanes sets it last). */
static void rpc_learn_leader(const struct efs_msg_inode_reply *r)
{
    if (!r || r->status != EFS_INODE_RPC_OK || r->primary_id == 0 ||
        r->inode.ino == 0)
        return;
    rpc_note_leader(efs_raft_shard_group(efs_kv_inode_shard(r->inode.ino)),
                    r->primary_id);
}

/* First live voter of the shard's group, not `skip`; the host bounces to
 * the leader and the retry loop follows primary_id, so any voter is a
 * fine entry point. The group's noted leader goes first when it is a live
 * voter (see g_group_leader). `skip` is the voter that just answered NOT_PRIMARY
 * with no hint: this pick is deterministic, so without it the same node
 * was asked 16 times over 10.3 s and the op failed EBUSY (Sep 29, fstor007
 * ecopy: 810 such lines, SETATTR/CREATE/RENAME_AT, both terms stable).
 * When every other voter is down the skipped one is still the answer. */
static struct efs_conn *raft_voter_conn_skip(uint32_t shard,
                                             efs_node_id_t *nid_out,
                                             efs_node_id_t skip)
{
    uint8_t group = efs_raft_shard_group(shard);
    int n = (int)__atomic_load_n(&g_client.node_count, __ATOMIC_ACQUIRE);
    uint32_t voters = raft_group_voters(group, n);
    efs_node_id_t lead = rpc_leader_of(group);
    int pass;

    if (lead && lead != skip && lead <= (efs_node_id_t)n &&
        (voters & (1u << (lead - 1))) && !efs_client_node_avoid(lead)) {
        struct efs_conn *conn = efs_client_conn_get(lead);
        if (conn) {
            *nid_out = lead;
            return conn;
        }
    }
    efs_node_id_t ok = __atomic_load_n(&g_last_ok[group >> 1], __ATOMIC_RELAXED);
    if (ok && ok != skip && ok <= (efs_node_id_t)n && (voters & (1u << (ok - 1))) &&
        !efs_client_node_avoid(ok)) {
        struct efs_conn *conn = efs_client_conn_get(ok);
        if (conn) {
            *nid_out = ok;
            return conn;
        }
    }
    for (pass = 0; pass < 2; pass++) {
        for (int rid = 0; rid < n && rid < EFS_RAFT_MAX_PEERS; rid++) {
            if (!(voters & (1u << rid)))
                continue;
            efs_node_id_t id = (efs_node_id_t)(rid + 1);
            if (pass == 0 && skip && id == skip)
                continue;
            if (efs_client_node_avoid(id))
                continue;
            struct efs_conn *conn = efs_client_conn_get(id);
            if (conn) {
                *nid_out = id;
                return conn;
            }
        }
        if (!skip)
            break;
    }
    return rpc_primary_conn(nid_out);
}

/* raft_voter_conn_skip over the voters not in `dead` (bit n-1 = node n): the cached leader first when untried, then the
 * first live untried voter. When every voter is dead, the plain pick decides. */
static struct efs_conn *raft_voter_conn_avoid(uint32_t shard, efs_node_id_t *nid_out,
                                              efs_node_id_t skip, uint64_t dead)
{
    uint8_t group = efs_raft_shard_group(shard);
    int n = (int)__atomic_load_n(&g_client.node_count, __ATOMIC_ACQUIRE);
    uint32_t voters = raft_group_voters(group, n);
    efs_node_id_t lead = rpc_leader_of(group);

    if (lead && lead != skip && lead <= (efs_node_id_t)n && (voters & (1u << (lead - 1))) &&
        !(dead & (1ull << (lead - 1))) && !efs_client_node_avoid(lead)) {
        struct efs_conn *conn = efs_client_conn_get(lead);
        if (conn) {
            *nid_out = lead;
            return conn;
        }
    }
    for (int rid = 0; rid < n && rid < EFS_RAFT_MAX_PEERS; rid++) {
        efs_node_id_t id = (efs_node_id_t)(rid + 1);
        if (!(voters & (1u << rid)) || id == skip || (dead & (1ull << rid)) || efs_client_node_avoid(id))
            continue;
        struct efs_conn *conn = efs_client_conn_get(id);
        if (conn) {
            *nid_out = id;
            return conn;
        }
    }
    return raft_voter_conn_skip(shard, nid_out, skip);
}

static struct efs_conn *raft_voter_conn(uint32_t shard,
                                        efs_node_id_t *nid_out)
{
    return raft_voter_conn_skip(shard, nid_out, 0);
}

/* A voter of EVERY metadata group. Reports carry recs for many inos whose
 * inode groups and lane groups differ, and only a dual-host can apply the
 * whole batch locally (the server forwards otherwise — this just saves the
 * hop). Whenever both groups are writable some dual-host is up: with the
 * compiled-in 4-node mapping (voters {1,2,3} and {2,3,4}) two quorums
 * always share a live node. Falls back to any group-0 voter when no
 * dual-host is reachable — the server side forwards from there. */
static struct efs_conn *raft_dual_voter_conn(efs_node_id_t *nid_out,
                                            efs_node_id_t skip)
{
    int n = (int)__atomic_load_n(&g_client.node_count, __ATOMIC_ACQUIRE);
    uint32_t dual = raft_group_voters(EFS_RAFT_GROUP_SHARD, n) &
                    raft_group_voters(EFS_RAFT_GROUP_SHARD2, n);

    efs_node_id_t ok = __atomic_load_n(&g_last_ok[EFS_RAFT_GROUP_SHARD >> 1], __ATOMIC_RELAXED);
    if (ok && ok != skip && ok <= (efs_node_id_t)n && (dual & (1u << (ok - 1))) &&
        !efs_client_node_avoid(ok)) {
        struct efs_conn *conn = efs_client_conn_get(ok);
        if (conn) {
            *nid_out = ok;
            return conn;
        }
    }
    /* Try the excluded peer only after the other dual hosts. Checking out
     * its socket first can consume the whole RPC deadline on a failed peer
     * or a full pool before the healthy alternative is even attempted. */
    for (unsigned pass = 0; pass < 2; pass++) {
        for (int rid = 0; rid < n && rid < EFS_RAFT_MAX_PEERS; rid++) {
            efs_node_id_t id = (efs_node_id_t)(rid + 1);
            if (!(dual & (1u << rid)) ||
                (pass == 0 ? id == skip : !skip || id != skip) ||
                efs_client_node_avoid(id))
                continue;
            struct efs_conn *conn = efs_client_conn_get(id);
            if (conn) {
                *nid_out = id;
                return conn;
            }
        }
    }
    return raft_voter_conn(EFS_ROOT_INO, nid_out);
}

static struct efs_conn *rpc_owner_conn_shard(uint32_t shard,
                                             efs_node_id_t *nid_out)
{
    return raft_voter_conn(shard, nid_out);
}


/* The connection for a retry loop's next attempt: the hinted member unless it
 * is marked down (a NOT_PRIMARY hint can name the member whose wait was just
 * cut; its conn is refused for the down cooldown), else another live voter,
 * the one that just failed last. */
static struct efs_conn *rpc_hint_or_voter(uint32_t shard, efs_node_id_t *target,
                                          efs_node_id_t skip, efs_node_id_t *nid)
{
    if (*target && efs_client_node_is_down(*target))
        *target = 0;
    *nid = *target;
    return *target ? efs_client_conn_get(*target)
                   : raft_voter_conn_skip(shard, nid, skip);
}

static int rpc_writer_retry_pause(unsigned attempt);
/* K387: a checkout gives NULL undialled for a member at its connection cap with no conn held, until a probe is
 * answered. For the calls with no retry loop of their own: ask again with that loop's pause while a voter of the
 * shard is in that state. Any other NULL is returned at once. `pauses` is one count for the whole call, 15 at
 * most: a conn got and then lost does not start them again, with or without a deadline. */
static struct efs_conn *rpc_paced_conn(uint32_t shard, efs_node_id_t *target,
                                       efs_node_id_t skip, efs_node_id_t *nid,
                                       unsigned *pauses)
{
    for (;;) {
        struct efs_conn *conn = rpc_hint_or_voter(shard, target, skip, nid);
        if (conn)
            return conn;
        int n = (int)__atomic_load_n(&g_client.node_count, __ATOMIC_ACQUIRE);
        uint32_t voters = raft_group_voters(efs_raft_shard_group(shard), n);
        int full = 0;
        for (int rid = 0; rid < n && rid < EFS_RAFT_MAX_PEERS; rid++)
            full |= (voters & (1u << rid)) && efs_client_node_full_unheld((efs_node_id_t)(rid + 1));
        if (!full)
            return NULL;
        if (*target) { /* the hinted member gave none: walk the other voters at once */
            skip = *target;
            *target = 0;
        } else if (*pauses >= 15 || rpc_writer_retry_pause((*pauses)++) != EFS_OK) {
            return NULL;
        }
    }
}
/* A NOT_PRIMARY without a hint (a stopping member, an election): the next pick skips the refuser and
 * asks another voter at once, with no new wait. The existing backoff applies only after every voter of
 * the group has refused. Returns EFS_OK to go on, else the backoff's refusal. */
static int rpc_hintless_refused(uint32_t shard, efs_node_id_t nid, efs_node_id_t *target,
                                efs_node_id_t *skip, unsigned *refusals, unsigned attempt)
{
    *target = 0;
    *skip = nid;
    /* Every pick that is not the skip tries the noted leader first, so a refusing noted leader would be asked
     * again once the skip moves on. Forgetting it is not marking it down. */
    rpc_forget_leader(efs_raft_shard_group(shard), nid, 0);
    unsigned voters = (unsigned)__builtin_popcount(raft_group_voters(
        efs_raft_shard_group(shard), (int)__atomic_load_n(&g_client.node_count, __ATOMIC_ACQUIRE)));
    if (++*refusals < voters)
        return EFS_OK;
    return rpc_writer_retry_pause(attempt);
}

/* K675 test hook: while the named file exists, this mount's metadata requests are not sent (a mount cut off). */
#if EFS_FAULTS
static int rpc_fault_cut(const char *env)
{
    const char *gate = getenv(env);
    static int said[2]; /* once each: the cell asserts the cut was taken */
    int poll = strstr(env, "POLL") != NULL;
    if (!gate || access(gate, F_OK) != 0)
        return 0;
    if (!__atomic_exchange_n(&said[poll], 1, __ATOMIC_RELAXED))
        fprintf(stderr, "host-fault: %s taken\n", env);
    return 1;
}
#endif
static int rpc_send_recv_dual(uint8_t type, const void *req, uint32_t req_len,
                              uint8_t expect, void *reply, uint32_t reply_len,
                              int recv_ms);
static int rpc_send_recv_dual_once(uint8_t type, const void *req, uint32_t req_len,
                                   uint8_t expect, void *reply, uint32_t reply_len,
                                   int recv_ms);

/* Send to the owner of `shard`. Retry NOT_PRIMARY. */

#if EFS_FAULTS
/* Test-only one-shot loss of a successful REMOVE reply. The ordinary RPC
 * loop must resend the same operation identity; no production retry policy
 * or verdict is changed. Marker is consumed only for the named test xattr. */
static int rpc_fault_xattr_reply(uint8_t type, const void *buf, uint32_t len,
                                 uint8_t rtype, const void *payload, uint32_t plen)
{
    static pthread_mutex_t mu = PTHREAD_MUTEX_INITIALIZER;
    const char *marker = getenv("EFS_FAULT_XATTR_REMOVE_REPLY_FILE");
    const char name[] = "user.soak-replay";
    if (!marker || type != EFS_MSG_XATTR || rtype != EFS_MSG_XATTR_REPLY ||
        len < sizeof(struct efs_msg_xattr) ||
        plen < offsetof(struct efs_msg_xattr_reply, data)) return 0;
    const struct efs_msg_xattr *req = buf;
    const struct efs_msg_xattr_reply *reply = payload;
    if (req->op != EFS_XATTR_REMOVE || req->nlen != sizeof(name)-1 || req->vlen ||
        len != sizeof(*req)+req->nlen+EFS_OPID_WIRE_LEN ||
        memcmp((const uint8_t *)buf+sizeof(*req),name,sizeof(name)-1) ||
        reply->status != EFS_INODE_RPC_OK) return 0;
    int dropped = 0;
    pthread_mutex_lock(&mu);
    if (!unlink(marker)) {
        struct efs_opid_req q;
        efs_opid_req_unpack(&q,(const uint8_t *)buf+len-EFS_OPID_WIRE_LEN);
        fprintf(stderr,"test-xattr-reply-lost seq=%llu\n",(unsigned long long)q.id.seq);
        dropped = EFS_ERR_NET;
    }
    pthread_mutex_unlock(&mu);
    return dropped;
}

/* Test-only (K154): after a committed UNLINK/RMDIR reply, park on the FIFO named by the env var until the
 * test writes a byte, then lose that one reply so the ordinary RPC loop resends the same operation identity.
 * The stderr line `test-unlink-reply-parked` tells the test when it may order a split and a re-create. */
static int rpc_fault_unlink_reply(uint8_t type, const void *buf, uint32_t len,
                                  uint8_t rtype, const void *payload, uint32_t plen)
{
    const char *gate = getenv("EFS_FAULT_UNLINK_REPLY_LOST_FILE");
    char b;
    int fd;

    if (!gate || type != EFS_MSG_INODE_UNLINK || rtype != EFS_MSG_INODE_UNLINK_REPLY ||
        len != sizeof(struct efs_msg_inode_unlink) + EFS_OPID_WIRE_LEN ||
        plen != sizeof(struct efs_msg_inode_reply) || !buf ||
        ((const struct efs_msg_inode_reply *)payload)->status != EFS_INODE_RPC_OK ||
        (fd = open(gate, O_RDWR)) < 0)
        return 0;
    fprintf(stderr, "test-unlink-reply-parked\n");
    if (read(fd, &b, 1) == 1)
        unlink(gate); /* one shot: the resend passes */
    close(fd);
    fprintf(stderr, "test-unlink-reply-lost\n");
    return EFS_ERR_NET;
}

/* Test-only: consume a committed CREATE reply, then hide a replay as BUSY.
 * Retained FUSE CREATE uses separate framing and may switch submit/probe or
 * advance its ACK. Its creation arguments, identity and durable result must
 * stay identical; an unresolved probe is never a committed reply. */
static int rpc_fault_create_reply(uint8_t type, const void *req, uint32_t len,
                                  uint8_t rtype, void *payload, uint32_t plen)
{
    static pthread_mutex_t mu = PTHREAD_MUTEX_INITIALIZER;
    static unsigned stage;
    static struct efs_msg_inode_create original;
    static struct efs_opid identity;
    static efs_ino_t ino;
    static uint64_t generation;
    static uint32_t shard;
    static int original_retained;
    const char *marker = getenv("EFS_FAULT_CREATE_RETRY_FILE");
    if (!marker || access(marker,F_OK)) return 0;
    const struct efs_msg_inode_create *create;
    struct efs_msg_inode_reply *reply;
    struct efs_msg_create_retained_reply *retained_reply = NULL;
    struct efs_opid_req q;
    if (type == EFS_MSG_CREATE_RETAINED &&
        len == sizeof(struct efs_msg_create_retained) &&
        rtype == EFS_MSG_CREATE_RETAINED_REPLY &&
        plen == sizeof(struct efs_msg_create_retained_reply)) {
        const struct efs_msg_create_retained *r = req;
        retained_reply = payload;
        if (!retained_reply->known || !retained_reply->routed ||
            !retained_reply->generation) return 0;
        create = &r->create; q = r->q; reply = &retained_reply->rpc;
    } else if (type == EFS_MSG_INODE_CREATE &&
               len == sizeof(*create)+EFS_OPID_WIRE_LEN &&
               rtype == EFS_MSG_INODE_CREATE_REPLY &&
               plen == sizeof(*reply)) {
        create = req; reply = payload;
        efs_opid_req_unpack(&q,(const uint8_t *)req+sizeof(*create));
    } else return 0;
    if (strcmp(create->name,"w58-live-retry") || reply->status != EFS_INODE_RPC_OK)
        return 0;
    pthread_mutex_lock(&mu);
    if (stage >= 3) { pthread_mutex_unlock(&mu); return 0; }
    if (!stage) {
        original = *create; identity = q.id; ino = reply->inode.ino;
        original_retained = retained_reply != NULL;
        if (retained_reply) {
            generation = retained_reply->generation; shard = retained_reply->shard;
        }
    }
    if (memcmp(&original,create,sizeof(original)) ||
        identity.seq != q.id.seq || identity.session_epoch != q.id.session_epoch ||
        memcmp(identity.client_uuid,q.id.client_uuid,EFS_OPID_UUID_LEN) ||
        ino != reply->inode.ino || original_retained != (retained_reply != NULL) ||
        (retained_reply && (generation != retained_reply->generation ||
                            shard != retained_reply->shard))) abort();
    fprintf(stderr,"test-create-retry: stage=%u seq=%llu ino=%llu identical=1\n",
            stage,(unsigned long long)q.id.seq,(unsigned long long)ino);
    unsigned current=stage++;
    if (current == 1) {
        reply->status=EFS_INODE_RPC_BUSY;
        if (retained_reply) {
            retained_reply->known=0; retained_reply->generation=0;
            memset(&reply->inode,0,sizeof(reply->inode));
        }
    }
    pthread_mutex_unlock(&mu);
    /* W58 mounted gate: let the fixture transfer leadership after the
     * committed reply and before a retry of this identity can be sent. */
    const char *fifo = getenv("EFS_FAULT_CREATE_REPLAY_FIFO");
    if (current == 0 && fifo) {
        FILE *release = fopen(fifo, "r");
        if (!release || fgetc(release) != 'R') abort();
        fclose(release);
        fprintf(stderr, "test-create-retry: transfer released seq=%llu\n",
                (unsigned long long)q.id.seq);
    }
    return current == 0 ? -1 : 0;
}
#endif

/* A transport failure invalidates this attempt's hint. Preserve the
 * request identity while retrying another voter, and never erase a newer
 * leader learned concurrently by another worker. Pool admission failure
 * is not evidence that a peer is down. */
static void rpc_retry_peer(uint32_t shard, efs_node_id_t nid,
                            efs_node_id_t *target, efs_node_id_t *skip, int failed)
{
    *target = 0;
    *skip = nid;
    if (!nid) return;
    if (failed) efs_client_node_note_fail(nid);
    rpc_forget_leader(efs_raft_shard_group(shard), nid, 0);
}

/* 1 when this request changes session-owned metadata (K5 coverage table in
 * docs/how-it-works/protocols/sessions.md). Reads and probes are not gated. */
static int rpc_type_mutates(uint8_t type, const void *req, uint32_t req_len)
{
    switch (type) {
    case EFS_MSG_INODE_CREATE: case EFS_MSG_INODE_UNLINK:
    case EFS_MSG_INODE_LINK: case EFS_MSG_INODE_RENAME_AT:
    case EFS_MSG_INODE_SETATTR: case EFS_MSG_INODE_APPEND:
    case EFS_MSG_INODE_HOLD: case EFS_MSG_REPORT_CHUNKS:
        return 1;
    case EFS_MSG_CREATE_RETAINED:
        return !(req && req_len >= sizeof(struct efs_msg_create_retained) &&
                 ((const struct efs_msg_create_retained *)req)->probe);
    case EFS_MSG_INODE_FLOCK: {
        uint32_t op = 0;
        if (req && req_len >= sizeof(struct efs_msg_inode_flock))
            memcpy(&op, (const uint8_t *)req +
                   offsetof(struct efs_msg_inode_flock, op), sizeof(op));
        return !(op & EFS_FLOCK_GETLK);
    }
    case EFS_MSG_XATTR: {
        uint8_t op = 0;
        if (req && req_len >= sizeof(struct efs_msg_xattr))
            op = ((const struct efs_msg_xattr *)req)->op;
        return op == EFS_XATTR_SET || op == EFS_XATTR_REMOVE;
    }
    default:
        return 0;
    }
}

/* K106 (a), K114 fix 1: 1 when a silent member's verdict may cut the wait for this reply:
 * a read, or a mutation whose identity makes a second execution harmless: a directory op with
 * its op-id, a truncate (SETATTR with mask SIZE or SIZE|MTIME and its op-id: the truncate receipt), an APPEND with
 * its ack suffix (append receipt), CREATE_RETAINED with probe=0 (directory op-id window).
 * chmod, chown and utimens (every valid SETATTR mask with its op-id), XATTR set and remove, HOLD and
 * nonblocking FLOCK (grant or unlock) join with their full op-id suffix (K114, U4 receipts: a stored
 * terminal result answers a delayed first copy, tests/test_k114_false_cut.py). A blocking WAIT never
 * joins: it needs cancellation and duplicate-waiter semantics. A REPORT with a publication id
 * joins (K106): its repeat is the same bytes under the same id, as after its 8 s expiry. A late first
 * copy is refused at apply by the ticket floor or, before the settle, by late_image, with the exception
 * docs/status/k/K122.md still lists: a direct PUT carries no byte order, so late_image falls back to
 * ticket order and an older flush can publish over a direct write. The 30 s expiry allows that order too. */
static int rpc_reply_wait_cut(uint8_t type, const void *req, uint32_t req_len)
{
    if (!rpc_type_mutates(type, req, req_len) || rpc_identified(type, req_len))
        return 1;
    switch (type) {
    case EFS_MSG_INODE_SETATTR: {
        /* The masks the host executes (raft_host setattr): a truncate (SIZE, MTIME at most), a chmod/chown
         * (MODE, UID, GID) or a utimens (MTIME, ATIME), never two kinds; any other mask is INVAL there. */
        uint32_t mask, own, times;
        if (!req || req_len != sizeof(struct efs_msg_inode_setattr) + EFS_OPID_WIRE_LEN)
            return 0;
        mask = ((const struct efs_msg_inode_setattr *)req)->mask;
        own = mask & (EFS_SETATTR_MODE | EFS_SETATTR_UID | EFS_SETATTR_GID);
        times = mask & (EFS_SETATTR_MTIME | EFS_SETATTR_ATIME);
        if (mask & ~(own | times | EFS_SETATTR_SIZE))
            return 0;
        if (mask & EFS_SETATTR_SIZE)
            return !own && !(mask & EFS_SETATTR_ATIME);
        return (own != 0) != (times != 0);
    }
    case EFS_MSG_INODE_HOLD:
        return req_len == sizeof(struct efs_msg_inode_hold) + EFS_OPID_WIRE_LEN;
    case EFS_MSG_INODE_FLOCK: {
        uint32_t op = 0;
        if (!req || req_len < sizeof(struct efs_msg_inode_flock))
            return 0;
        memcpy(&op, (const uint8_t *)req + offsetof(struct efs_msg_inode_flock, op), sizeof(op));
        return !(op & (EFS_FLOCK_WAIT | EFS_FLOCK_RETAINED)) && (op & (EFS_FLOCK_NB | EFS_FLOCK_UN)) &&
               req_len == sizeof(struct efs_msg_inode_flock) + EFS_FLOCK_RANGE_LEN + EFS_FLOCK_ORDER_LEN + EFS_OPID_WIRE_LEN;
    }
    case EFS_MSG_XATTR: {
        const struct efs_msg_xattr *x = req;
        return x && req_len >= sizeof(*x) && (x->op == EFS_XATTR_SET || x->op == EFS_XATTR_REMOVE) &&
               req_len == sizeof(*x) + (uint32_t)x->nlen + x->vlen + EFS_OPID_WIRE_LEN;
    }
    case EFS_MSG_INODE_APPEND:
        return req_len == sizeof(struct efs_msg_inode_append) + EFS_APPEND_ACK_LEN;
    case EFS_MSG_CREATE_RETAINED:
        return req_len == sizeof(struct efs_msg_create_retained);
    case EFS_MSG_REPORT_CHUNKS:
        return req && req_len >= sizeof(struct efs_msg_report_chunks) &&
               (((const struct efs_msg_report_chunks *)req)->sync & EFS_REPORT_F_PUBID);
    default:
        return 0;
    }
}

static int rpc_send_recv_shard_once(uint32_t shard, uint8_t type, const void *req,
                                    uint32_t req_len, uint8_t expect, void *reply,
                                    uint32_t reply_len, uint32_t copy_cap,
                                    uint32_t *copied, uint64_t *dead)
{
#if EFS_FAULTS
    if (rpc_fault_cut("EFS_FAULT_CLIENT_CUT_FILE"))
        return EFS_ERR_NET;
#endif
    rpc_tl_answer_nid = rpc_tl_answer_status = 0;
    rpc_tl_sent = 0;
    rpc_tl_lost = 0;
    rpc_tl_expired = 0;
    if (rpc_type_mutates(type, req, req_len)) {
        int ready = efs_client_session_check();
        if (ready != EFS_OK)
            return ready;
    }
    efs_node_id_t target = 0; /* 0 = compute the owner from our view */
    struct rpc_busy_skip own_gone = {0}, *gone = rpc_tl_busy_to_caller ? &rpc_busy_call.gone : &own_gone;
    efs_node_id_t skip = gone->nid; /* answered NOT_PRIMARY with no hint, or K395 */
    int prof = rpc_prof_enabled();
    int saw_busy = 0;
    int deadline_bounded = efs_client_rpc_bounded();
    /* K465: a metadata read of a caller with no end of its own gets a fixed one, one no-progress budget (D64) after it
     * began. Nothing renews it: a read has no intermediate state, only its answer is progress. Declared before w, so
     * the scope is left after the wait. */
    struct efs_wait_scope own __attribute__((cleanup(efs_wait_scope_leave))) = {0};
    const uint64_t request_end = deadline_bounded ? 0 : efs_request_end_ms();
    const int own_end = !deadline_bounded && (request_end ||
        type == EFS_MSG_INODE_LOOKUP || type == EFS_MSG_INODE_LOOKUP_PATH || type == EFS_MSG_INODE_GETATTR ||
         type == EFS_MSG_INODE_READLINK ||
         (type == EFS_MSG_XATTR && req_len >= sizeof(struct efs_msg_xattr) &&
          (((const struct efs_msg_xattr *)req)->op == EFS_XATTR_GET ||
           ((const struct efs_msg_xattr *)req)->op == EFS_XATTR_LIST)));
    const int bound __attribute__((cleanup(rpc_unbind_request_end))) = request_end != 0;
    if (own_end) {
        efs_wait_scope_enter(&own, request_end ? request_end : efs_wait_now_ms() + EFS_WAIT_B_MS);
        deadline_bounded = 1;
    }
    if (bound)
        efs_client_rpc_set_deadline_ms(request_end);
    int unheard = 0; /* the last attempt got no reply */
    struct efs_wait w __attribute__((cleanup(efs_wait_done)));
    efs_wait_begin(&w);
    int attempt = 0, tried = 0;
    unsigned last_status = 255;
    int read_route = type == EFS_MSG_INODE_LOOKUP || type == EFS_MSG_INODE_GETATTR;
    struct efs_lookup_path_anc lookup_parent = {0};
    uint64_t failed_read_hints = 0; /* this read only; never receipt routing */
    int bypass_read_cache = 0;
    uint64_t read_key = read_route ? efs_meta_read_route_key(type,req,req_len) : 0;
    unsigned long long t_start = rpc_prof_now_us();
    union { struct efs_msg_inode_create create; struct efs_msg_inode_unlink unlink;
            struct efs_msg_inode_link link; struct efs_msg_inode_rename_at rename;
            struct efs_msg_inode_append append; } mutation;
    uint8_t create_retry[sizeof(mutation)+EFS_OPID_WIRE_LEN];
    int identified_create=(type==EFS_MSG_INODE_CREATE && req_len==sizeof(mutation.create)+EFS_OPID_WIRE_LEN) ||
        (type==EFS_MSG_INODE_UNLINK && req_len==sizeof(mutation.unlink)+EFS_OPID_WIRE_LEN) ||
        (type==EFS_MSG_INODE_LINK && req_len==sizeof(mutation.link)+EFS_OPID_WIRE_LEN) ||
        (type==EFS_MSG_INODE_RENAME_AT && req_len==sizeof(mutation.rename)+EFS_OPID_WIRE_LEN);
    /* K211: before each send an append request is re-stamped with the time left, and says once this call has followed a hint. */
    int stamped_append = type == EFS_MSG_INODE_APPEND &&
        req_len == sizeof(mutation.append) + EFS_APPEND_ACK_LEN;
    int hinted = 0; /* this call has followed a NOT_PRIMARY hint */
    efs_node_id_t busy_nid = 0; /* K395: the member of the current hintless-BUSY run */
    unsigned busy_run = 0;
    if (identified_create || stamped_append) { memcpy(create_retry,req,req_len);req=create_retry; }
    /* A caller deadline bounds transient admission/routing refusals. A
     * fixed attempt count can expire first while the quorum is progressing.
     * Deadline-less library callers retain the existing finite cap. */
    for (; deadline_bounded || attempt < 16; attempt++) {
        if (identified_create) opid_retry_ack(create_retry,req_len);
        if (efs_wait_over(&w))
            goto exhausted;
        tried = attempt + 1;
        efs_node_id_t nid = 0;
        struct efs_conn *conn;
        struct efs_metric_scope pool_metric = efs_metric_begin(EM_RPC_POOL);
        unsigned long long t0 = prof ? rpc_prof_now_us() : 0;
        if (target != 0) {
            conn = efs_client_conn_get(target);
            nid = target;
        } else if (read_route) {
            nid = bypass_read_cache ? 0 : efs_meta_read_route_get(&g_read_routes,read_key);
            bypass_read_cache = 0;
            conn = nid && nid != skip && nid <= __atomic_load_n(&g_client.node_count, __ATOMIC_ACQUIRE) &&
                   !(failed_read_hints & (1ull << (nid - 1))) &&
                   !efs_client_node_avoid(nid) ? efs_client_conn_get(nid) : NULL;
            if (!conn)
                conn = raft_voter_conn_skip(shard, &nid, skip);
        } else {
            conn = dead ? raft_voter_conn_avoid(shard, &nid, skip, *dead)
                        : raft_voter_conn_skip(shard, &nid, skip);
        }
        efs_metric_end(&pool_metric);
        unsigned long long t1 = prof ? rpc_prof_now_us() : 0;
        if (stamped_append) { /* after the connection: a dial spends the caller's time */
            struct timespec ts;
            clock_gettime(CLOCK_MONOTONIC, &ts);
            uint64_t now = (uint64_t)ts.tv_sec * 1000ull + (uint64_t)ts.tv_nsec / 1000000ull;
            uint64_t end = efs_client_rpc_deadline_ms(), left = end > now ? end - now : 0;
            struct efs_msg_inode_append a;
            memcpy(&a, create_retry, sizeof(a));
            a.remaining_ms = left > UINT32_MAX ? UINT32_MAX : (uint32_t)left;
            if (hinted)
                a.flags |= EFS_APPEND_F_HINTED;
            memcpy(create_retry, &a, sizeof(a));
        }
        struct efs_metric_scope send_metric = efs_metric_begin(EM_RPC_SEND);
        int metric_send_rc = conn ? efs_conn_send_msg(conn, type, req, req_len) : -1;
        efs_metric_end(&send_metric);
        if (!conn || metric_send_rc != 0) {
            unheard = 1;
            if (conn)
                efs_client_conn_drop(nid, conn);
            if (read_route && nid && nid <= 64 &&
                (conn || efs_client_node_is_down(nid)))
                failed_read_hints |= 1ull << (nid - 1);
            rpc_retry_peer(shard, nid, &target, &skip, conn != NULL);
            rpc_busy_skip_ends(gone, raft_group_voters(efs_raft_shard_group(shard), (int)__atomic_load_n(&g_client.node_count, __ATOMIC_ACQUIRE)), nid, &target, &skip);
            /* One dropped conn is not a failed create. Same 16-attempt
             * budget as BUSY; a hard NET only after it is used up
             * (dir_many_files EIO on a single recv failure). */
            if (deadline_bounded || attempt + 1 < 16) {
                fprintf(stderr, "inode-rpc: retry type=%u attempt=%d why=send\n",
                        type, attempt);
                if (rpc_writer_retry_pause((unsigned)attempt) != EFS_OK)
                    goto exhausted;
                continue;
            }
            return EFS_ERR_NET;
        }
        unsigned long long t2 = prof ? rpc_prof_now_us() : 0;
        if (nid && nid <= 64)
            rpc_tl_sent |= 1ull << (nid - 1);
        uint8_t rtype = 0;
        void *payload = NULL;
        uint32_t plen = 0;
        /* K106 (a): a halted member's silence cuts only a replay-safe wait: a read, or
         * a directory op carrying its op-id; any other mutation waits as before. */
        int fault_ms = 0;
#if EFS_FAULTS
        /* Test-only (K154): EFS_FAULT_REMOVE_RECV_MS shortens this one reply wait of an UNLINK (rmdir is the same message) so
         * the ordinary resend of the same op-id comes at once, while the server holds the first copy. */
        if (type == EFS_MSG_INODE_UNLINK && getenv("EFS_FAULT_REMOVE_RECV_MS")) {
            fault_ms = atoi(getenv("EFS_FAULT_REMOVE_RECV_MS"));
            if (fault_ms > 0)
                efs_conn_set_recv_timeout(conn, fault_ms);
        }
#endif
        if (fault_ms <= 0 && rpc_reply_wait_cut(type, req, req_len))
            efs_client_conn_await_reply(nid, conn);
        struct efs_metric_scope wait_metric = efs_metric_begin(EM_RPC_WAIT);
        int rc = efs_conn_recv_msg(conn, &rtype, &payload, &plen);
        efs_metric_end(&wait_metric);
        if (fault_ms > 0)
            efs_conn_set_recv_timeout(conn, 0);
#if EFS_FAULTS
        if (!rc) rc=rpc_fault_xattr_reply(type,req,req_len,rtype,payload,plen);
        if (!rc) rc=rpc_fault_create_reply(type,req,req_len,rtype,payload,plen);
        if (!rc) rc=rpc_fault_unlink_reply(type,req,req_len,rtype,payload,plen);
#endif
        unsigned long long t3 = prof ? rpc_prof_now_us() : 0;
        if (rc != 0) {
            char ident[64];
            free(payload);
            rpc_tl_lost++;
            unheard = 1;
            efs_client_conn_drop(nid, conn);
            if (read_route && nid && nid <= 64)
                failed_read_hints |= 1ull << (nid - 1);
            rpc_retry_peer(shard, nid, &target, &skip, 1);
            rpc_busy_skip_ends(gone, raft_group_voters(efs_raft_shard_group(shard), (int)__atomic_load_n(&g_client.node_count, __ATOMIC_ACQUIRE)), nid, &target, &skip);
            if (dead && nid && nid <= 64)
                *dead |= 1ull << (nid - 1); /* K372: a silent voter is not tried again while an untried one remains */
            if (deadline_bounded || attempt + 1 < 16) {
                fprintf(stderr, "inode-rpc: retry type=%u attempt=%d why=recv rc=%d "
                        "nid=%u id=%s\n", type, attempt, rc, nid,
                        rpc_req_ident(type, req, req_len, ident, sizeof(ident)));
                if (rpc_writer_retry_pause((unsigned)attempt) != EFS_OK)
                    goto exhausted;
                continue;
            }
            return EFS_ERR_NET;
        }
        unheard = 0;
        efs_client_conn_release(nid, conn);
        efs_client_node_note_ok(nid);
        if (efs_client_rpc_past_deadline()) {
            free(payload);
            rpc_tl_lost++; /* a reply arrived too late to be used */
            goto exhausted;
        }
        if (rtype != expect || plen < reply_len ||
            (expect == EFS_MSG_INODE_LOOKUP_REPLY && plen != sizeof(struct efs_msg_inode_lookup_reply))) {
            fprintf(stderr, "inode-rpc: proto type=%u rtype=%u plen=%u "
                    "reply_len=%u nid=%u\n",
                    type, rtype, plen, reply_len, nid);
            free(payload);
            return EFS_ERR_PROTO;
        }
        {
            uint32_t cap = copy_cap ? copy_cap : reply_len;
            uint32_t ncopy;

            if (cap < reply_len) {
                free(payload);
                return EFS_ERR_PROTO;
            }
            ncopy = plen < cap ? plen : cap;
            memcpy(reply, payload, ncopy);
            if (copied)
                *copied = ncopy;
        }
        free(payload);
        struct efs_msg_inode_reply *r = reply;
        if (type == EFS_MSG_INODE_LOOKUP && req_len == sizeof(struct efs_msg_inode_lookup) &&
            reply_len == sizeof(struct efs_msg_inode_lookup_reply)) {
            struct efs_msg_inode_lookup_reply *lookup = reply;
            efs_ino_t parent = ((const struct efs_msg_inode_lookup *)req)->parent;
            if (lookup->parent_state == EFS_LOOKUP_PARENT_PRESENT && lookup->parent.ino == parent)
                lookup_parent = lookup->parent;
            else if (lookup_parent.ino && lookup->parent_state == EFS_LOOKUP_PARENT_NONE &&
                     r->status != EFS_INODE_RPC_OK && r->status != EFS_INODE_RPC_NOT_FOUND) {
                /* Retry routing must not erase a parent proof already read
                 * during this call. Never infer one from a child answer. */
                lookup->parent = lookup_parent;
                lookup->parent_state = EFS_LOOKUP_PARENT_PRESENT;
            }
        }
        last_status = r->status;
        if (r->status == EFS_INODE_RPC_NOT_PRIMARY && r->uncached && efs_msg_stop_cut_marked(type)) {
            rpc_tl_cut = 1;
            rpc_tl_lost++; /* as a lost reply: the same-identity resolve may still settle it */
        }
        if (read_route && r->status == EFS_INODE_RPC_OK && r->read_node_id &&
            r->read_node_id <= __atomic_load_n(&g_client.node_count, __ATOMIC_ACQUIRE)) {
            rpc_learn_leader(r);
            efs_meta_read_route_note(&g_read_routes,read_key,r->read_node_id);
        }
        if (r->status == EFS_INODE_RPC_BUSY) {
            saw_busy = 1;
            /* INODE_APPEND uses BUSY as the unflushed-reservation barrier.
             * The caller must flush + report before retrying; spinning here
             * holds g_append_mu for ~10s and deadlocks concurrent O_APPEND. */
            /* FLOCK has distinct terminal LOCKED/LOCK_LIMIT statuses.
             * BUSY is only transient authority/proposal admission, for both
             * grants and releases. Retry the same owner/session/range under
             * the unchanged attempt/deadline bounds. A real nonblocking
             * conflict returns immediately through the terminal path. */
            if (r->status == EFS_INODE_RPC_BUSY &&
                (type == EFS_MSG_INODE_APPEND ||
                type == EFS_MSG_CREATE_RETAINED ||
                ((type == EFS_MSG_INODE_SETATTR || type == EFS_MSG_INODE_GETATTR) && rpc_tl_busy_to_caller))) {
                if (type == EFS_MSG_INODE_SETATTR && rpc_tl_busy_to_caller && !r->primary_id) {
                    rpc_busy_call.run = nid == rpc_busy_call.nid ? rpc_busy_call.run + 1 : 1;
                    rpc_busy_call.nid = nid;
                    if (rpc_busy_call.run >= RPC_BUSY_MOVE_N) {
                        rpc_busy_call.run = 0;
                        rpc_busy_call.gone = (struct rpc_busy_skip){nid, 0};
                        rpc_forget_leader(efs_raft_shard_group(shard), nid, 0);
                    }
                }
                rpc_prof_add(type, t1 - t0, t2 - t1, t3 - t2, 0);
                return EFS_OK;
            }
            /* K395: N hintless BUSYs in a row from one member: the call skips it from here on. */
            if (r->primary_id == 0) {
                busy_run = nid == busy_nid ? busy_run + 1 : 1;
                busy_nid = nid;
                if (busy_run >= RPC_BUSY_MOVE_N) {
                    busy_run = 0;
                    busy_nid = 0;
                    target = 0;
                    skip = nid;
                    *gone = (struct rpc_busy_skip){nid, 0};
                    rpc_forget_leader(efs_raft_shard_group(shard), nid, 0);
                }
            } else {
                busy_run = 0;
                busy_nid = 0;
            }
            /* Extra-shard owner is still assembling pages after restart.
             * Same target — do not flip to another node. */
            unsigned long long sleep_start = rpc_prof_now_us();
            if ((!deadline_bounded && attempt == 15) || rpc_writer_retry_pause((unsigned)attempt) != EFS_OK)
                goto exhausted;
            unsigned long long sleep_us = rpc_prof_now_us() - sleep_start;
            rpc_prof_add(type, t1 - t0, t2 - t1, t3 - t2, sleep_us);
            continue;
        }
        if (r->status == EFS_INODE_RPC_STALE && stale_retryable(type) && !(stale_to_caller(type) && !stale_names_other(r->primary_id, nid))) {
            /* PREPARE can report the participant leader whose canonical
             * version disagreed with this replica. Re-reading repeatedly on
             * the same coordinator cannot resolve that replica-local drift. */
            target = r->primary_id && r->primary_id <= EFS_MAX_NODES &&
                     r->primary_id != nid ? r->primary_id : 0;
            skip = target ? 0 : nid;
            /* A directory-op txn lands STALE when a same-name dentry, the
             * child row, or an emptiness witness moved between its read
             * and its PREPARE (the parent row itself is a commutative
             * reduce since §7.2 and never conflicts). Nothing committed;
             * re-running re-evaluates against the new state (EEXIST /
             * ENOENT / ENOTEMPTY as appropriate), so retry like BUSY.
             * REPORT_CHUNKS owns its STALE (W1 refetch+overlay) — never
             * retried here. */
            saw_busy = 1;
            unsigned long long sleep_start = rpc_prof_now_us();
            if ((!deadline_bounded && attempt == 15) || rpc_writer_retry_pause((unsigned)attempt) != EFS_OK)
                goto exhausted;
            unsigned long long sleep_us = rpc_prof_now_us() - sleep_start;
            rpc_prof_add(type, t1 - t0, t2 - t1, t3 - t2, sleep_us);
            continue;
        }
        rpc_prof_add(type, t1 - t0, t2 - t1, t3 - t2, 0);
        if (t3 > t2 && t3 - t2 > 10000)
            fprintf(stderr, "inode-rpc: slow-recv type=%u us=%llu\n",
                    type, t3 - t2);
        if (r->status != EFS_INODE_RPC_NOT_PRIMARY) {
            rpc_note_ok(efs_raft_shard_group(shard), nid);
            rpc_note_slow_ok(type, attempt, saw_busy, r->status, t_start);
            efs_request_end_renew();
            return EFS_OK;
        }
        /* NOT_PRIMARY: retry on the server-reported primary. No hint (or
         * the hint is the node that just answered) = an election is in
         * progress or a stale leader just stepped down and has not heard
         * the new one yet (0.5-1 s). That is transient, same as BUSY:
         * back off and re-pick, do not fail. Failing here turned into
         * ENOENT/EIO at every caller (stat_ino maps any rc to NOT_FOUND),
         * e.g. GETATTR of a just-made dir right after a leader freeze. */
        if (r->primary_id == 0 || r->primary_id == nid) {
            unsigned long long sleep_start = rpc_prof_now_us();
            saw_busy = 1;
            target = 0;
            skip = nid;
            /* The noted leader no longer is one: forget it so the
             * re-pick does not land here again. */
            rpc_forget_leader(efs_raft_shard_group(shard), nid, 0);
            rpc_busy_skip_ends(gone, raft_group_voters(efs_raft_shard_group(shard), (int)__atomic_load_n(&g_client.node_count, __ATOMIC_ACQUIRE)), nid, &target, &skip);
            fprintf(stderr, "inode-rpc: retry type=%u attempt=%d why=no-hint from=%u\n",
                    type, attempt, nid);
            if ((!deadline_bounded && attempt == 15) || rpc_writer_retry_pause((unsigned)attempt) != EFS_OK)
                goto exhausted;
            rpc_prof_add(type, t1 - t0, t2 - t1, t3 - t2,
                         rpc_prof_now_us() - sleep_start);
            continue;
        }
        if (read_route && r->primary_id && r->primary_id <= 64 &&
            (failed_read_hints & (1ull << (r->primary_id - 1)))) {
            /* A responsive follower can keep advertising the stopped leader.
             * Do not alternate that stale hint and its failed socket until
             * this read returns EIO: ask another voter. Keep the existing
             * attempts/deadline and all mutation/receipt routing unchanged. */
            fprintf(stderr, "inode-rpc: retry type=%u attempt=%d why=failed-hint from=%u hint=%u\n",
                    type, attempt, nid, r->primary_id);
            rpc_retry_peer(shard, nid, &target, &skip, 0);
            /* Explore another voter once, not a permanent exclusion: that
             * voter may legitimately redirect here after the peer recovers. */
            failed_read_hints &= ~(1ull << (r->primary_id - 1));
            bypass_read_cache = 1;
            continue;
        }
        hinted = 1;
        /* As GETCHUNKS does: past the 16 attempts a hint is paused on too, two members naming each other (K421). */
        if (deadline_bounded && attempt >= 15 && rpc_writer_retry_pause((unsigned)attempt) != EFS_OK)
            goto exhausted;
        rpc_forget_leader(efs_raft_shard_group(shard), nid, r->primary_id);
        target = r->primary_id;
        if (rpc_writer_retry_pause((unsigned)attempt) != EFS_OK)
            goto exhausted;
    }
exhausted:
    {
        char ident[64];
        int expired = efs_client_rpc_past_deadline();
        rpc_tl_expired = expired;
        int stalled = !expired && deadline_bounded && efs_wait_over(&w);
        fprintf(stderr, "inode-rpc: retry-stop type=%u attempts=%d reason=%s "
                "last_status=%u elapsed_ms=%llu deadline_ms=%llu id=%s\n",
                type, tried, expired ? "deadline" :
                stalled ? "no-progress" : "attempt-cap",
                last_status, (rpc_prof_now_us() - t_start) / 1000ull,
                (unsigned long long)efs_client_rpc_deadline_ms(),
                rpc_req_ident(type, req, req_len, ident, sizeof(ident)));
        if (own_end) /* the codes the 16 attempts gave */
            return unheard ? EFS_ERR_NET : saw_busy ? EFS_ERR_BUSY : EFS_ERR_NOT_PRIMARY;
        return saw_busy || expired || stalled ? EFS_ERR_BUSY : EFS_ERR_NOT_PRIMARY;
    }
}

/* W155: an identified directory op (I16 op-id) whose reply was lost after
 * a successful send, and whose retry loop then ran out of budget, has an
 * unknown outcome: the server may have applied it. Its durable receipt is
 * the op-id window on the serving shard, which answers a same-identity
 * re-send with the recorded verdict instead of running it again
 * (`opid-receipt: replay` on the server). So resolve by re-sending the
 * identical request under a fresh, bounded deadline (rpc_resolve_ms): an
 * applied op returns its original reply, an unapplied one runs now. Only
 * when the bound also passes without an answer does the caller see the
 * error, and the line says the outcome is unknown. */
static int rpc_resolve_identified(int dual, uint32_t shard, uint8_t type,
                                  const void *req, uint32_t req_len, uint8_t expect,
                                  void *reply, uint32_t reply_len, uint32_t copy_cap,
                                  uint32_t *copied, int recv_ms, int rc)
{
    char ident[64];
    uint64_t bound = rpc_resolve_ms();
    uint64_t previous, start, end;
    unsigned passes = 0, lost = rpc_tl_lost;
    int first = rc;

    if (!bound || !rpc_identified(type, req_len) || !rpc_tl_lost ||
        (rc != EFS_ERR_BUSY && rc != EFS_ERR_NET))
        return rc;
    rpc_req_ident(type, req, req_len, ident, sizeof(ident));
    previous = efs_client_rpc_deadline_ms();
    start = rpc_prof_now_us() / 1000ull;
    end = start + bound;
    fprintf(stderr, "inode-rpc: resolve type=%u id=%s rc=%d lost=%u: reply lost, "
            "same-identity lookup for %llu ms\n", type, ident, rc, lost,
            (unsigned long long)bound);
    while (rpc_prof_now_us() / 1000ull < end) {
        efs_client_rpc_set_deadline_ms(end);
        passes++;
        rc = dual ? rpc_send_recv_dual_once(type, req, req_len, expect, reply, reply_len,
                                            recv_ms)
                  : rpc_send_recv_shard_once(shard, type, req, req_len, expect, reply,
                                             reply_len, copy_cap, copied, NULL);
        lost += rpc_tl_lost;
        if (rc != EFS_ERR_BUSY && rc != EFS_ERR_NET)
            break;
    }
    efs_client_rpc_set_deadline_ms(previous);
    if (rc == EFS_OK)
        fprintf(stderr, "inode-rpc: resolve type=%u id=%s outcome=answered status=%u "
                "passes=%u ms=%llu\n", type, ident,
                ((const struct efs_msg_inode_reply *)reply)->status, passes,
                (unsigned long long)(rpc_prof_now_us() / 1000ull - start));
    else
        fprintf(stderr, "inode-rpc: resolve type=%u id=%s outcome=%s rc=%d first_rc=%d "
                "passes=%u lost=%u ms=%llu\n", type, ident,
                rc == EFS_ERR_BUSY || rc == EFS_ERR_NET ? "unknown" : "refused", rc, first,
                passes, lost, (unsigned long long)(rpc_prof_now_us() / 1000ull - start));
    return rc;
}

/* K589: a stopping member cut the request (it may have been carried out) and no later answer settled it: the caller
 * gets EIO, never EBUSY or a retry that says nothing was done. */
static int rpc_cut_end(uint8_t type, const void *req, uint32_t req_len, const void *reply, int rc)
{
    char ident[64];

    if (!rpc_tl_cut || (rc == EFS_OK && *(const uint8_t *)reply != EFS_INODE_RPC_BUSY))
        return rc;
    fprintf(stderr, "inode-rpc: outcome-unknown type=%u id=%s rc=%d: cut by a stopping member, not settled, EIO\n",
            type, rpc_req_ident(type, req, req_len, ident, sizeof(ident)), rc);
    return EFS_ERR_IO;
}

static int rpc_send_recv_shard(uint32_t shard, uint8_t type, const void *req,
                               uint32_t req_len, uint8_t expect, void *reply,
                               uint32_t reply_len, uint32_t copy_cap,
                               uint32_t *copied)
{
    EFS_METRIC_SCOPE(EM_RPC);
    rpc_tl_cut = 0;
    int rc = rpc_send_recv_shard_once(shard, type, req, req_len, expect, reply,
                                      reply_len, copy_cap, copied, NULL);
    rc = rpc_resolve_identified(0, shard, type, req, req_len, expect, reply, reply_len,
                                copy_cap, copied, 0, rc);
    return rpc_cut_end(type, req, req_len, reply, rc);
}

static int rpc_send_recv_owner(efs_ino_t ino, uint8_t type, const void *req,
                               uint32_t req_len, uint8_t expect, void *reply,
                               uint32_t reply_len)
{
    /* The KV shard space is the fixed 12-bit one (ino & 0xFFF). */
    return rpc_send_recv_shard(efs_export_shard_of(ino, EFS_KV_SHARD_BITS),
                               type, req, req_len, expect, reply, reply_len,
                               0, NULL);
}

/* rpc_send_recv_owner for a caller that makes one exchange per attempt and carries its failed voters across them
 * (K372 abandon: a silent owner must not be the first voter of every later attempt). The abandon type is not an
 * identified request, so no same-identity resolve applies. */
static int rpc_send_recv_owner_avoid(efs_ino_t ino, uint8_t type, const void *req,
                                     uint32_t req_len, uint8_t expect, void *reply,
                                     uint32_t reply_len, uint64_t *dead)
{
    return rpc_send_recv_shard_once(efs_export_shard_of(ino, EFS_KV_SHARD_BITS), type, req, req_len, expect,
                                    reply, reply_len, 0, NULL, dead);
}

/* Client-admitted mutation (K5): admit the target shard for this mount's
 * session (cached per shard), send, and on an UNREGISTERED refusal drop the
 * cached admission, admit again and resend the identical request once. The
 * reply's first byte is the inode RPC status for every caller. */
static int rpc_send_recv_admitted(uint32_t shard, const struct efs_opid *id,
                                  uint8_t type, const void *req, uint32_t req_len,
                                  uint8_t expect, void *reply, uint32_t reply_len,
                                  uint32_t copy_cap, uint32_t *copied)
{
    for (int pass = 0;; pass++) {
        int rc = efs_client_session_admit(shard, id);
        if (rc != EFS_OK)
            return rc;
        rc = rpc_send_recv_shard(shard, type, req, req_len, expect, reply,
                                 reply_len, copy_cap, copied);
        if (rc != EFS_OK || pass ||
            *(const uint8_t *)reply != EFS_INODE_RPC_UNREGISTERED)
            return rc;
        efs_client_session_forget(shard);
    }
}

int efs_client_rpc_lookup_path(efs_export_id_t export_id, efs_ino_t start,
                               const char *path, uint32_t flags,
                               struct efs_msg_inode_lookup_path_reply *out)
{
    struct efs_msg_inode_lookup_path req;
    memset(&req, 0, sizeof(req));
    req.export_id = export_id;
    req.flags = flags;
    req.start = start ? start : EFS_ROOT_INO;
    if (path)
        strncpy(req.path, path, sizeof(req.path) - 1);
    struct efs_msg_inode_lookup_path_reply r;
    int rc = rpc_send_recv_owner(req.start, EFS_MSG_INODE_LOOKUP_PATH, &req,
                                 sizeof(req), EFS_MSG_INODE_LOOKUP_PATH_REPLY,
                                 &r, sizeof(r));
    if (rc != EFS_OK)
        return rc;
    if (r.status != EFS_INODE_RPC_OK)
        return rpc_status_to_efs(r.status);
    if (out)
        *out = r;
    return EFS_OK;
}

/* K126: what this client last learned of a file's (generation, revision)
 * from a LOOKUP, GETATTR, CREATE or truncate reply, so UNLINK and RENAME can
 * name the victim without a round trip. Direct-mapped and lossy: a miss means
 * "ask". An entry is valid only while no lane-moving RPC of this client has
 * been sent for the inode since (g_vic_epoch[slot] is bumped by each such
 * RPC; a slot shared by two inodes only over-invalidates). Another client's
 * change is not seen here: the server refuses the request (STALE) and the
 * caller looks again. */
#define VIC_SLOTS 1024u
static struct { efs_ino_t ino; uint64_t gen, rev, size, nlink; uint32_t epoch; } g_vic[VIC_SLOTS];
static uint32_t g_vic_epoch[VIC_SLOTS];
static pthread_mutex_t g_vic_mu = PTHREAD_MUTEX_INITIALIZER;

/* The low 12 bits of an inode number are its shard: the files of one
 * directory share them, so hash the whole number. */
static uint32_t vic_slot(efs_ino_t ino)
{
    return (uint32_t)(((uint64_t)ino * 0x9E3779B97F4A7C15ull) >> 54);
}

static void vic_mut(efs_ino_t ino)
{
    __atomic_fetch_add(&g_vic_epoch[vic_slot(ino)], 1, __ATOMIC_RELAXED);
}

static void vic_note(const struct efs_inode *in)
{
    uint32_t slot;

    if (!in || !in->ino || !in->generation)
        return;
    if (S_ISREG(in->mode))
        efs_client_published_note(in->ino, in->content_epoch, in->size);
    slot = vic_slot(in->ino);
    pthread_mutex_lock(&g_vic_mu);
    g_vic[slot].ino = in->ino;
    g_vic[slot].gen = in->generation;
    g_vic[slot].rev = S_ISREG(in->mode) ? in->revision : 0;
    g_vic[slot].size = S_ISREG(in->mode) ? in->size : 0;
    g_vic[slot].nlink = S_ISREG(in->mode) ? in->nlink : 0;
    g_vic[slot].epoch = __atomic_load_n(&g_vic_epoch[slot], __ATOMIC_RELAXED);
    pthread_mutex_unlock(&g_vic_mu);
}

/* 1 and the tuple when this client knows the inode's current state. A
 * regular file's revision must be known; other inodes need only (ino, gen). */
int efs_client_victim_known(efs_ino_t ino, int regular, struct efs_victim *v)
{
    uint32_t slot = vic_slot(ino);
    int ok;

    pthread_mutex_lock(&g_vic_mu);
    ok = g_vic[slot].ino == ino &&
         g_vic[slot].epoch == __atomic_load_n(&g_vic_epoch[slot], __ATOMIC_RELAXED) &&
         (!regular || g_vic[slot].rev);
    if (ok) {
        v->ino = ino;
        v->generation = g_vic[slot].gen;
        v->revision = g_vic[slot].rev;
        v->size = g_vic[slot].size;
        v->nlink = g_vic[slot].nlink;
    }
    pthread_mutex_unlock(&g_vic_mu);
    return ok;
}

/* The victim of `name` under `parent` from the server (one LOOKUP): zeros
 * when the name is absent. */
int efs_client_victim_lookup(efs_ino_t parent, const char *name, struct efs_victim *v)
{
    struct efs_inode in;
    int rc;

    memset(v, 0, sizeof(*v));
    rc = efs_client_rpc_lookup(g_client.export_id, parent, name, &in);
    if (rc == EFS_ERR_NOT_FOUND)
        return EFS_OK;
    if (rc != EFS_OK)
        return rc;
    v->ino = in.ino;
    v->generation = in.generation;
    v->revision = S_ISREG(in.mode) ? in.revision : 0;
    v->size = S_ISREG(in.mode) ? in.size : 0;
    v->nlink = S_ISREG(in.mode) ? in.nlink : 0;
    return EFS_OK;
}

/* K204: an attribute read whose retry budget ran out is not "busy": stat(), fstat(), open() and ftruncate() have no EBUSY for it
 * in POSIX, the caller's errno is EIO (NO_QUORUM maps to it). The name lookup keeps BUSY here: unlink(), rmdir() and rename() list
 * EBUSY (K126: the victim kept moving), and only the FUSE lookup op maps it. */
static int getattr_exhausted(int rc)
{
    return rc == EFS_ERR_BUSY || rc == EFS_ERR_NOT_PRIMARY ? EFS_ERR_NO_QUORUM : rc;
}

__thread int efs_client_row_uncached;
int efs_client_rpc_lookup_parent(efs_export_id_t export_id, efs_ino_t parent,
    const char *name, struct efs_inode *out, struct efs_inode *parent_out)
{
    if(!parent || !name || !*name || strlen(name)>=EFS_MAX_NAME || !out || !parent_out)
        return EFS_ERR_INVAL;
    efs_client_row_uncached = 0;
    memset(parent_out,0,sizeof(*parent_out));
    struct efs_msg_inode_lookup req;
    memset(&req,0,sizeof(req));req.export_id=export_id;req.parent=parent;
    strcpy(req.name,name);
    struct efs_msg_inode_lookup_reply r;
    memset(&r,0,sizeof(r));
    int rc=rpc_send_recv_owner(parent,EFS_MSG_INODE_LOOKUP,&req,sizeof(req),
                              EFS_MSG_INODE_LOOKUP_REPLY,&r,sizeof(r));
    if (rc != EFS_OK) {
        /* The bounded retry loop can finish after an earlier valid parent
         * read. Preserve that permission proof even when its child failed. */
        if (r.parent_state == EFS_LOOKUP_PARENT_PRESENT && r.parent.ino == parent) {
            parent_out->ino=parent;parent_out->mode=r.parent.mode;
            parent_out->uid=r.parent.uid;parent_out->gid=r.parent.gid;
        }
        return rc;
    }
    if(r.parent_state==EFS_LOOKUP_PARENT_ABSENT) {
        if(r.parent.ino!=parent || r.rpc.status!=EFS_INODE_RPC_NOT_FOUND)
            return EFS_ERR_PROTO;
        return EFS_ERR_NOT_FOUND;
    }
    if(r.parent_state==EFS_LOOKUP_PARENT_NONE) {
        if(r.rpc.status==EFS_INODE_RPC_OK || r.rpc.status==EFS_INODE_RPC_NOT_FOUND)
            return EFS_ERR_PROTO;
        return rpc_status_to_efs(r.rpc.status);
    }
    if(r.parent_state!=EFS_LOOKUP_PARENT_PRESENT || r.parent.ino!=parent)
        return EFS_ERR_PROTO;
    parent_out->ino=parent;parent_out->mode=r.parent.mode;
    parent_out->uid=r.parent.uid;parent_out->gid=r.parent.gid;
    if(r.rpc.status!=EFS_INODE_RPC_OK)return rpc_status_to_efs(r.rpc.status);
    if(!r.rpc.inode.ino || r.rpc.inode.parent!=parent ||
       !memchr(r.rpc.inode.name,0,sizeof(r.rpc.inode.name)) || strcmp(r.rpc.inode.name,name))
        return EFS_ERR_PROTO;
    rpc_learn_leader(&r.rpc);
    efs_client_row_uncached = r.rpc.uncached;
    *out=r.rpc.inode;
    return EFS_OK;
}

/* Victim observation follows caller authorization; it is never name authority. */
void efs_client_lookup_note(const struct efs_inode *row)
{
    vic_note(row);
}

int efs_client_rpc_lookup(efs_export_id_t export_id, efs_ino_t parent,
                          const char *name, struct efs_inode *out)
{
    struct efs_inode row,permission;
    int rc=efs_client_rpc_lookup_parent(export_id,parent,name,&row,&permission);
    if(rc!=EFS_OK)return rc;
    efs_client_lookup_note(&row);
    if(out)*out=row;
    return EFS_OK;
}

static int rpc_create_target(efs_export_id_t export_id, efs_ino_t parent,
                             const char *name, uint32_t mode, uid_t uid, gid_t gid,
                             uint32_t flags, const uint8_t *target,
                             uint32_t target_len, efs_ino_t *out_ino,
                             struct efs_inode *out)
{
    if (flags & EFS_CREATE_F_SYMLINK) {
        if (flags != EFS_CREATE_F_SYMLINK || mode != (S_IFLNK | 0777) ||
            !target || !target_len || target_len >= EFS_MAX_PATH ||
            memchr(target, 0, target_len))
            return EFS_ERR_INVAL;
    } else if (target || target_len) {
        return EFS_ERR_INVAL;
    }
    /* W143: read once, per-op path. Any thread may be first: the static is
     * read and set atomically and the function uses its local copy (TSan). */
    static int env_opid_trace_s = -1;
    int env_opid_trace = __atomic_load_n(&env_opid_trace_s, __ATOMIC_ACQUIRE);
    if (env_opid_trace < 0) {
        env_opid_trace = getenv("EFS_OPID_TRACE") != NULL;
        __atomic_store_n(&env_opid_trace_s, env_opid_trace, __ATOMIC_RELEASE);
    }
    /* W143: read once, per-op path. Any thread may be first: the static is
     * read and set atomically and the function uses its local copy (TSan). */
    static int env_opid_verbose_s = -1;
    int env_opid_verbose = __atomic_load_n(&env_opid_verbose_s, __ATOMIC_ACQUIRE);
    if (env_opid_verbose < 0) {
        env_opid_verbose = getenv("EFS_OPID_TRACE_VERBOSE") != NULL;
        __atomic_store_n(&env_opid_verbose_s, env_opid_verbose, __ATOMIC_RELEASE);
    }
    uint8_t buf[sizeof(struct efs_msg_inode_create) + EFS_OPID_WIRE_LEN];
    struct efs_msg_inode_create *req = (struct efs_msg_inode_create *)buf;
    struct efs_opid_req q;
    uint32_t slen;
    int slot;

    memset(buf, 0, sizeof(buf));
    req->export_id = export_id;
    req->parent = parent;
    if (name)
        strncpy(req->name, name, EFS_MAX_NAME - 1);
    req->mode = mode;
    req->uid = (uint32_t)uid;
    req->gid = (uint32_t)gid;
    req->flags = flags;
    if ((flags & EFS_CREATE_F_HOLD) && !g_client.flock_token)
        g_client.flock_token = 1;
    req->owner = (flags & EFS_CREATE_F_SYMLINK) ? 0 : g_client.flock_token;
    req->target_len = target_len;
    if (target_len)
        memcpy(req->target, target, target_len);
    /* Establish the mount before allocating a file-mutation identity. A
     * BUSY bootstrap has sent no CREATE, so it can wait inside the caller's
     * existing envelope without consuming the finite receipt window. */
    int ready = efs_client_session_check();
    unsigned bootstrap_attempt = 0;
    while (ready == EFS_ERR_BUSY && efs_client_rpc_deadline_ms() &&
           !efs_client_rpc_past_deadline()) {
        if (rpc_writer_retry_pause(bootstrap_attempt++) != EFS_OK)
            break;
        ready = efs_client_session_check();
    }
    if (ready != EFS_OK)
        return ready;
    slot = opid_begin(&q);
    /* A full local receipt window has sent no CREATE and allocated no
     * identity. Wait only inside an existing caller deadline, as retained
     * regular CREATE does; admitted transport retries keep one identity. */
    while (slot == -1 && efs_client_rpc_deadline_ms() &&
           !efs_client_rpc_past_deadline())
        slot = opid_begin(&q);
    if (slot < 0)
        return EFS_ERR_BUSY;
    if (env_opid_verbose)
        fprintf(stderr,"opid-owner: seq=%llu kind=%s parent=%llu name=%s\n",
            (unsigned long long)q.id.seq,S_ISDIR(mode)?"MKDIR":"CREATE",
            (unsigned long long)parent,name?name:"");
    slen = opid_suffix(buf, sizeof(*req), &q);
    struct efs_msg_inode_reply r;
    /* Files co-locate with the parent (one group). MKDIR scatters the
     * child inode, so a parent-group-only voter has to bounce the whole
     * RPC to a dual-host — an extra RTT on ~half of mkdirs. Send dirs
     * to a dual-host so both groups are local. */
    int rc = S_ISDIR(mode)
                 ? rpc_send_recv_dual(EFS_MSG_INODE_CREATE, buf, slen,
                                      EFS_MSG_INODE_CREATE_REPLY, &r,
                                      sizeof(r), 0)
                 : rpc_send_recv_owner(parent, EFS_MSG_INODE_CREATE, buf,
                                       slen, EFS_MSG_INODE_CREATE_REPLY,
                                       &r, sizeof(r));
    if (env_opid_trace && S_ISDIR(mode))
        fprintf(stderr,"opid-mkdir: parent=%llu name=%s seq=%llu transport_rc=%d status=%u\n",
            (unsigned long long)parent,name?name:"",(unsigned long long)q.id.seq,
            rc,rc==EFS_OK?r.status:255u);
    opid_end(slot);
    if (rc != EFS_OK)
        return rc;
    if (r.status != EFS_INODE_RPC_OK)
        return rpc_status_to_efs(r.status);
    if (r.inode.parent != parent ||
        (name && strncmp(r.inode.name, name, EFS_MAX_NAME - 1) != 0))
        fprintf(stderr,
                "rpc-create: REPLY MISMATCH req parent=%llu name=%s -> "
                "got ino=%llu parent=%llu name=%s mode=%o\n",
                (unsigned long long)parent, name ? name : "",
                (unsigned long long)r.inode.ino,
                (unsigned long long)r.inode.parent, r.inode.name,
                r.inode.mode);
    vic_note(&r.inode);
    if (out_ino)
        *out_ino = r.inode.ino;
    if (out)
        *out = r.inode;
    return EFS_OK;
}

int efs_client_rpc_create(efs_export_id_t export_id, efs_ino_t parent,
                          const char *name, uint32_t mode, uid_t uid, gid_t gid,
                          uint32_t flags, efs_ino_t *out_ino,
                          struct efs_inode *out)
{
    return rpc_create_target(export_id, parent, name, mode, uid, gid, flags,
                             NULL, 0, out_ino, out);
}

int efs_client_rpc_symlink(efs_export_id_t export_id, efs_ino_t parent,
                           const char *name, const uint8_t *target,
                           uint32_t target_len, uid_t uid, gid_t gid,
                           struct efs_inode *out)
{
    return rpc_create_target(export_id, parent, name, S_IFLNK | 0777, uid, gid,
                             EFS_CREATE_F_SYMLINK, target, target_len, NULL, out);
}

/* Remember established participant floors, not ACTIVE authority or ticket
 * permission. Every mutation still validates its server-side fence; PUT
 * STATUS/ADMIT additionally checks fresh owner authority on every request. */
int efs_client_session_admit(uint32_t shard,const struct efs_opid *identity)
{
    if(shard>=4096 || !identity || !identity->session_epoch)return EFS_ERR_INVAL;
    unsigned nonzero=0;
    for(unsigned i=0;i<EFS_OPID_UUID_LEN;i++)nonzero|=identity->client_uuid[i];
    if(!nonzero)return EFS_ERR_INVAL;
    uint32_t byte=shard/8;uint8_t bit=(uint8_t)(1u<<(shard%8));
    pthread_mutex_lock(&opid_mu);
    int same=g_client.append_session_epoch==identity->session_epoch &&
        !memcmp(g_client.append_session_uuid,identity->client_uuid,EFS_OPID_UUID_LEN);
    int established=same && (g_client.append_session_shards[byte]&bit);
    pthread_mutex_unlock(&opid_mu);
    if(established)return EFS_OK;
    int rc=efs_client_rpc_publication_session(shard,identity);
    if(rc!=EFS_OK)return rc;
    pthread_mutex_lock(&opid_mu);
    if(g_client.append_session_epoch!=identity->session_epoch ||
       memcmp(g_client.append_session_uuid,identity->client_uuid,EFS_OPID_UUID_LEN)) {
        memset(g_client.append_session_shards,0,sizeof(g_client.append_session_shards));
        memcpy(g_client.append_session_uuid,identity->client_uuid,EFS_OPID_UUID_LEN);
        g_client.append_session_epoch=identity->session_epoch;
    }
    g_client.append_session_shards[byte]|=bit;
    pthread_mutex_unlock(&opid_mu);return EFS_OK;
}

int efs_client_create_begin(struct efs_client_create_request *r,efs_ino_t parent,
                             const char *name,uint32_t mode,uid_t uid,gid_t gid)
{
    /* W143: read once, per-op path. Any thread may be first: the static is
     * read and set atomically and the function uses its local copy (TSan). */
    static int env_opid_verbose_s = -1;
    int env_opid_verbose = __atomic_load_n(&env_opid_verbose_s, __ATOMIC_ACQUIRE);
    if (env_opid_verbose < 0) {
        env_opid_verbose = getenv("EFS_OPID_TRACE_VERBOSE") != NULL;
        __atomic_store_n(&env_opid_verbose_s, env_opid_verbose, __ATOMIC_RELEASE);
    }
    if(!r || !parent || !name || !name[0] ||
       strnlen(name,EFS_MAX_NAME)>=EFS_MAX_NAME || !S_ISREG(mode))return EFS_ERR_INVAL;
    if(r->active)return EFS_ERR_BUSY;
    struct efs_opid_req q;int slot=opid_begin(&q);
    if(slot<0)return EFS_ERR_BUSY;
    if(env_opid_verbose)
        fprintf(stderr,"opid-owner: seq=%llu kind=RETAINED_CREATE parent=%llu name=%s\n",
            (unsigned long long)q.id.seq,(unsigned long long)parent,name);
    memset(r,0,sizeof(*r));r->slot=slot;r->active=1;
    r->wire.q=q;r->wire.create.export_id=g_client.export_id;
    r->wire.create.parent=parent;r->wire.create.mode=mode;
    r->wire.create.uid=uid;r->wire.create.gid=gid;
    r->wire.create.flags=EFS_CREATE_F_PENDING;
    memcpy(r->wire.create.name,name,strlen(name)+1);
    return EFS_OK;
}

static int create_request_rpc(struct efs_client_create_request *r,int probe)
{
    /* W143: read once, per-op path. Any thread may be first: the static is
     * read and set atomically and the function uses its local copy (TSan). */
    static int env_opid_trace_s = -1;
    int env_opid_trace = __atomic_load_n(&env_opid_trace_s, __ATOMIC_ACQUIRE);
    if (env_opid_trace < 0) {
        env_opid_trace = getenv("EFS_OPID_TRACE") != NULL;
        __atomic_store_n(&env_opid_trace_s, env_opid_trace, __ATOMIC_RELEASE);
    }
    /* K372 (b): the probe, admission and ACK refresh may have used up the wait budget. An
     * identity never sent is released with BUSY (nothing reached the server); a sent one keeps
     * its recovery owner. The check precedes attempted=1, so a refused first send stays unattempted. */
    if(!probe) {
        if(!r->attempted && efs_client_rpc_past_deadline())return EFS_ERR_BUSY;
        r->attempted=1;
    }
    struct efs_msg_create_retained request=r->wire;
    request.probe=probe;
    struct efs_msg_create_retained_reply reply={0};
    int rc=rpc_send_recv_owner(request.create.parent,EFS_MSG_CREATE_RETAINED,
        &request,sizeof(request),EFS_MSG_CREATE_RETAINED_REPLY,&reply,sizeof(reply));
    if(rc!=EFS_OK)return rc;
    if(reply.known>1 || reply.routed>1 || (reply.known && !reply.routed) ||
       (reply.routed && reply.shard>=EFS_SESSION_BITS) ||
       (r->wire.routed && reply.routed && r->wire.shard!=reply.shard))return EFS_ERR_PROTO;
    if(reply.routed){r->wire.routed=1;r->wire.shard=reply.shard;}
    rc=rpc_status_to_efs(reply.rpc.status);
    /* A successful submission without a replay receipt is still ambiguous.
     * Keep the same identity/slot and retry until durable terminal proof;
     * returning OK here makes FUSE stop its retry loop before completion. */
    if(!reply.known && rc==EFS_OK)rc=EFS_ERR_BUSY;
    if(reply.known) {
        if(rc==EFS_ERR_BUSY || rc==EFS_ERR_NOT_PRIMARY ||
           (rc==EFS_OK && (!reply.rpc.inode.ino || !reply.generation)))return EFS_ERR_PROTO;
        r->inode=reply.rpc.inode;r->generation=reply.generation;
        r->complete=1;r->result=rc;opid_end(r->slot);r->slot=-1;
    }
    if(r->attempted && !reply.known && env_opid_trace)
        fprintf(stderr,"opid-create: unresolved seq=%llu parent=%llu shard=%u routed=%u rc=%d probe=%d\n",
            (unsigned long long)r->wire.q.id.seq,(unsigned long long)r->wire.create.parent,
            r->wire.shard,r->wire.routed,rc,probe);
    return rc;
}

static int create_request_revocation(struct efs_client_create_request *r,int rc)
{
    if(!r->complete && (rc==EFS_ERR_STALE || rc==EFS_ERR_FENCED || rc==EFS_ERR_NOT_FOUND)) {
        int revoked=0;
        if(efs_client_rpc_identity_revoked(&r->wire.q.id,&revoked)==EFS_OK && revoked) {
            r->revoked=1;r->complete=1;r->result=EFS_ERR_STALE;
            opid_end(r->slot);r->slot=-1;return EFS_ERR_STALE;
        }
    }
    return rc;
}

int efs_client_create_resume(struct efs_client_create_request *r,int probe_only)
{
    if(!r || !r->active || probe_only<0 || probe_only>1)return EFS_ERR_INVAL;
    if(r->complete)return r->result;
    int rc=create_request_rpc(r,1);
    if(r->complete || probe_only || rc!=EFS_ERR_BUSY)return create_request_revocation(r,rc);
    /* K372 (b): an identity whose wait ended unresolved is sealed or probed by the abandon exchange, never submitted. */
    if(r->abandon)return EFS_ERR_BUSY;
    /* The parent read-index may be BUSY before the server can resolve the
     * dentry shard. This is a valid unresolved probe, not malformed proof.
     * Retain the identity and let the caller retry without submitting. */
    if(!r->wire.routed)return EFS_ERR_BUSY;
    if(!r->admitted) {
        rc=efs_client_session_admit(r->wire.shard,&r->wire.q.id);
        if(rc!=EFS_OK)return create_request_revocation(r,rc);
        r->admitted=1;
    }
    opid_refresh_ack(&r->wire.q);
    return create_request_revocation(r,create_request_rpc(r,0));
}

/* K372: the verdict line, for a probe that completed: rc is the create's result. Called only once per identity. */
static void efs_k372_log_known(const struct efs_client_create_request *r,int rc)
{
    fprintf(stderr,"k372: create verdict known: parent=%llu seq=%llu rc=%d\n",
        (unsigned long long)r->wire.create.parent,(unsigned long long)r->wire.q.id.seq,rc);
}
/* K372 (b): the identity's wait ended unresolved. Seal it at the owner (EFS_MSG_RETAINED_ABANDON) until a verdict
 * comes back or the deadline end_ms passes. EFS_K372_SEALED_RC (EIO): sealed for good, nothing was or will be created
 * under this identity; the mount log says "abandoned, not created". EFS_OK or a recorded verdict (EXIST, OVERFLOW): the
 * seal found the create applied or refused, and the receipt is probed for the result. EFS_ERR_IO: no verdict by end_ms,
 * or the probe failed; the mount log says the outcome is unknown and the name may appear. From the first call on,
 * r->abandon is set and efs_client_create_resume never submits CREATE_RETAINED for this identity again: a later drain
 * (efs_pending_create_step) re-sends the abandon until a verdict, so the client never creates after it reported EIO. */
/* The errno of a sealed identity: one constant (fable, D146/D152: EIO is the class's errno; the difference is in the log). */
#define EFS_K372_SEALED_RC EFS_ERR_IO
int efs_client_create_abandon(struct efs_client_create_request *r, uint64_t end_ms)
{
    if(!r || !r->active || r->complete || !r->wire.routed)return EFS_ERR_IO;
    r->abandon=1;
    uint64_t previous=efs_client_rpc_deadline_ms();
    efs_client_rpc_set_deadline_ms(end_ms);
    struct efs_msg_retained_abandon req;
    memset(&req,0,sizeof(req));
    req.kind=EFS_RETAINED_OP_CREATE;req.shard=r->wire.shard;req.q=r->wire.q;
    /* Zeroed up front: the loop may not run when end_ms has passed on entry. */
    struct efs_msg_retained_abandon_reply reply;
    memset(&reply,0,sizeof(reply));
    int rc=EFS_ERR_IO;
    unsigned attempt=0;
    /* K372 claim 5: a fenced mount (the latch, set by any FENCED reply) or a FENCED reply ends the exchange at once. */
    while(!efs_client_rpc_past_deadline() && !efs_client_session_fenced()) {
        memset(&reply,0,sizeof(reply));
        int t=rpc_send_recv_owner_avoid(r->wire.create.parent,EFS_MSG_RETAINED_ABANDON,&req,sizeof(req),
            EFS_MSG_RETAINED_ABANDON_REPLY,&reply,sizeof(reply),&r->dead_voters);
        if(t==EFS_OK && reply.rpc.status==EFS_INODE_RPC_FENCED) {
            efs_client_session_fence(EFS_ERR_FENCED);
            break;
        }
        /* Every status without a verdict (BUSY, NOT_PRIMARY, ERROR) waits the standard pause and sends again until the
         * deadline; the pause ends at the bound (rpc_writer_retry_pause). */
        if(t==EFS_OK && reply.known)break;
        if(rpc_writer_retry_pause(attempt++)!=EFS_OK)break;
    }
    if(!reply.known && efs_client_session_fenced()) {
        efs_client_rpc_set_deadline_ms(previous);
        return EFS_ERR_FENCED; /* no verdict: the identity stays unresolved and the drain drops it on the latch */
    }
    if(reply.known && reply.sealed) {
        r->complete=1;r->result=EFS_K372_SEALED_RC;r->revoked=1;opid_end(r->slot);r->slot=-1;
        rc=EFS_K372_SEALED_RC;
        fprintf(stderr,"k372: create abandoned, not created: parent=%llu seq=%llu (this name will not appear from this call; a retry starts clean)\n",
            (unsigned long long)r->wire.create.parent,(unsigned long long)r->wire.q.id.seq);
    } else if(reply.known && reply.rpc.status==EFS_INODE_RPC_OK && reply.rpc.inode.ino && reply.generation) {
        /* K372 fix 1b: the seal answered a receipt that created the name; it carries the inode, so no probe is needed */
        r->inode=reply.rpc.inode;r->generation=reply.generation;
        r->complete=1;r->result=EFS_OK;opid_end(r->slot);r->slot=-1;
        rc=EFS_OK;
        efs_k372_log_known(r,rc);
    } else if(reply.known && reply.rpc.status==EFS_INODE_RPC_EXIST) {
        /* K372 fix 1b: the receipt says the name existed before this create: the verdict is EXIST, no probe */
        r->complete=1;r->result=EFS_ERR_EXIST;opid_end(r->slot);r->slot=-1;
        rc=EFS_ERR_EXIST;
        efs_k372_log_known(r,rc);
    } else if(reply.known) {
        /* D152 (wait and know): the receipt holds the verdict; repeat the probe, paced as the abandon is, until it resolves
         * to the inode (OK) or the refusal, the fence latch is set, or the bound passes. Unresolved at the bound: EIO, the
         * identity stays queued for the background settle (D145) and nothing is logged as a verdict. */
        unsigned probe_attempt=0;
        for(;;) {
            if(efs_client_session_fenced())break; /* K372 fix 5: a fence that landed during the pause sends no probe */
            (void)create_request_rpc(r,1);
            if(r->complete || efs_client_session_fenced())break;
            if(rpc_writer_retry_pause(probe_attempt++)!=EFS_OK)break;
        }
        rc=r->complete?r->result:(efs_client_session_fenced()?EFS_ERR_FENCED:EFS_ERR_IO);
        if(r->complete)efs_k372_log_known(r,rc);
    }
    efs_client_rpc_set_deadline_ms(previous);
    return rc;
}

int efs_client_create_reset(struct efs_client_create_request *r)
{
    if(!r)return EFS_ERR_INVAL;
    if(r->active && !r->complete)return EFS_ERR_BUSY;
    memset(r,0,sizeof(*r));return EFS_OK;
}
/* Ends the identity's opid slot for a request that is dropped unresolved (the caller logs the outcome). */
void efs_client_create_drop(struct efs_client_create_request *r)
{
    if(r->active && !r->complete)opid_end(r->slot);
    memset(r,0,sizeof(*r));
}
int efs_client_create_cancel(struct efs_client_create_request *r)
{
    if(!r)return EFS_ERR_INVAL;
    if(r->active && r->attempted && !r->complete)return EFS_ERR_BUSY;
    if(r->active && !r->complete)opid_end(r->slot);
    memset(r,0,sizeof(*r));return EFS_OK;
}

int efs_client_rpc_getattr(efs_export_id_t export_id, efs_ino_t ino,
                           struct efs_inode *out)
{
    efs_client_row_uncached = 0;
    struct efs_msg_inode_getattr req;
    memset(&req, 0, sizeof(req));
    req.export_id = export_id;
    req.ino = ino;
    struct efs_msg_inode_reply r;
    int rc = rpc_send_recv_owner(ino, EFS_MSG_INODE_GETATTR, &req, sizeof(req),
                                 EFS_MSG_INODE_GETATTR_REPLY, &r, sizeof(r));
    if (rc != EFS_OK)
        return getattr_exhausted(rc);
    if (r.status != EFS_INODE_RPC_OK)
        return rpc_status_to_efs(r.status);
    rpc_learn_leader(&r);
    efs_client_row_uncached = r.uncached;
    efs_client_epoch_note(ino, r.inode.content_epoch);
    vic_note(&r.inode);
    if (out)
        *out = r.inode;
    return EFS_OK;
}

/* DAC asks current ownership/mode without consuming data-path epoch or
 * victim-hint observations. A permission question must not change the
 * publication/replay path of an already-open writer. */
int efs_client_rpc_getattr_permissions(efs_export_id_t export_id, efs_ino_t ino,
                           struct efs_inode *out)
{
    struct efs_msg_inode_getattr req;
    memset(&req, 0, sizeof(req));
    req.export_id = export_id;
    req.ino = ino;
    struct efs_msg_inode_reply r;
    int rc = rpc_send_recv_owner(ino, EFS_MSG_INODE_GETATTR, &req, sizeof(req),
                                 EFS_MSG_INODE_GETATTR_REPLY, &r, sizeof(r));
    if (rc != EFS_OK)
        return getattr_exhausted(rc);
    if (r.status != EFS_INODE_RPC_OK)
        return rpc_status_to_efs(r.status);
    rpc_learn_leader(&r);
    if (out)
        *out = r.inode;
    return EFS_OK;
}

static uint64_t getattr_route_key(efs_export_id_t export_id, efs_ino_t ino)
{
    struct efs_msg_inode_getattr req;
    memset(&req, 0, sizeof(req));
    req.export_id = export_id;
    req.ino = ino;
    return efs_meta_read_route_key(EFS_MSG_INODE_GETATTR, &req, sizeof(req));
}

/* The member that answered the last GETATTR of this inode, or 0. It hosted every group that answer needed. */
static efs_node_id_t getattr_route(efs_export_id_t export_id, efs_ino_t ino)
{
    efs_node_id_t nid = efs_meta_read_route_get(&g_read_routes, getattr_route_key(export_id, ino));
    return nid <= __atomic_load_n(&g_client.node_count, __ATOMIC_ACQUIRE) ? nid : 0;
}

/* K263: a GETATTR sent ahead of the caller's GETCHUNKS and collected after it. One attempt on one connection: anything
 * but a clean OK reply is a failure the caller answers with its serial sequence, which owns routing and retries. Every
 * connection _send returns goes to _recv: none returns to the pool with a reply unread. */
struct efs_conn *efs_client_rpc_getattr_send(efs_ino_t ino, efs_node_id_t *nid)
{
    struct efs_msg_inode_getattr req;
    struct efs_conn *conn = NULL;
    memset(&req, 0, sizeof(req));
    req.export_id = g_client.export_id;
    req.ino = ino;
    *nid = getattr_route(req.export_id, ino);
    if (*nid && !efs_client_node_is_down(*nid))
        conn = efs_client_conn_get(*nid);
#if EFS_FAULTS
    if (conn && rpc_fault_cut("EFS_FAULT_CLIENT_CUT_FILE")) {
        efs_client_conn_release(*nid, conn);
        conn = NULL;
    }
#endif
    if (!conn)
        conn = raft_voter_conn_skip(efs_export_shard_of(ino, EFS_KV_SHARD_BITS), nid, 0);
    if (conn && efs_conn_send_msg(conn, EFS_MSG_INODE_GETATTR, &req, sizeof(req)) != 0) {
        efs_client_conn_drop_one(*nid, conn);
        conn = NULL;
    }
    return conn;
}

int efs_client_rpc_getattr_recv(efs_ino_t ino, efs_node_id_t nid, struct efs_conn *conn,
                                struct efs_inode *out)
{
    uint8_t rtype = 0;
    void *payload = NULL;
    uint32_t plen = 0;
    int rc = EFS_ERR_PROTO;
    efs_client_row_uncached = 0;
    /* The caller's GETCHUNKS may have run out the wait that found this member silent. This connection was not waiting
     * then, so no cut ended it: do not start a second wait, let the serial sequence ask a live member. */
    if (efs_client_node_is_down(nid)) {
        efs_client_conn_drop_one(nid, conn);
        return EFS_ERR_NET;
    }
    efs_client_conn_await_reply(nid, conn);
    if (efs_conn_recv_msg(conn, &rtype, &payload, &plen) != 0) {
        free(payload);
        efs_client_conn_drop_one(nid, conn);
        return EFS_ERR_NET;
    }
    efs_client_conn_release(nid, conn);
    efs_client_node_note_ok(nid);
    const struct efs_msg_inode_reply *r = payload;
    if (rtype == EFS_MSG_INODE_GETATTR_REPLY && plen >= sizeof(*r)) {
        rc = r->status != EFS_INODE_RPC_OK ? rpc_status_to_efs(r->status)
             : efs_client_rpc_past_deadline() ? EFS_ERR_BUSY : EFS_OK;
        if (rc == EFS_OK) { /* what efs_client_rpc_getattr() learns from the same reply */
            rpc_learn_leader(r); /* first: a changed leader note drops every route */
            if (r->read_node_id && r->read_node_id <= __atomic_load_n(&g_client.node_count, __ATOMIC_ACQUIRE))
                efs_meta_read_route_note(&g_read_routes, getattr_route_key(g_client.export_id, ino), r->read_node_id);
            efs_client_row_uncached = r->uncached;
            efs_client_epoch_note(ino, r->inode.content_epoch);
            vic_note(&r->inode);
            *out = r->inode;
        }
    }
    free(payload);
    return rc;
}

int efs_client_rpc_readlink(efs_export_id_t export_id, efs_ino_t ino,
                            uint8_t *target, uint32_t *length)
{
    if (!ino || !target || !length) return EFS_ERR_INVAL;
    struct efs_msg_inode_getattr req = {0};
    req.export_id = export_id;
    req.ino = ino;
    struct efs_msg_inode_readlink_reply r;
    int rc = rpc_send_recv_owner(ino, EFS_MSG_INODE_READLINK, &req, sizeof(req),
                                EFS_MSG_INODE_READLINK_REPLY, &r, sizeof(r));
    if (rc != EFS_OK) return rc;
    if (r.rpc.status != EFS_INODE_RPC_OK) return rpc_status_to_efs(r.rpc.status);
    if (!r.target_len || r.target_len >= EFS_MAX_PATH ||
        memchr(r.target, 0, r.target_len)) return EFS_ERR_PROTO;
    if (*length < r.target_len) { *length = r.target_len; return EFS_ERR_OVERFLOW; }
    memcpy(target, r.target, r.target_len);
    *length = r.target_len;
    return EFS_OK;
}

/* K155: the sessions with OPEN append rows on ino (read-only). */
int efs_client_rpc_append_holders(efs_export_id_t export_id, efs_ino_t ino,
                                  struct efs_msg_append_holders_reply *out)
{
    if (!ino || !out) return EFS_ERR_INVAL;
    struct efs_msg_inode_getattr req = {0};
    req.export_id = export_id;
    req.ino = ino;
    int rc = rpc_send_recv_owner(ino, EFS_MSG_INODE_APPEND_HOLDERS, &req, sizeof(req),
                                EFS_MSG_INODE_APPEND_HOLDERS_REPLY, out, sizeof(*out));
    if (rc != EFS_OK) return rc;
    if (out->rpc.status != EFS_INODE_RPC_OK) return rpc_status_to_efs(out->rpc.status);
    if (out->n > EFS_APPEND_HOLDERS_MAX) return EFS_ERR_PROTO;
    return EFS_OK;
}

/* Raft-mode readdir: the KV scans a dir in NAME order, so pagination uses
 * the server's (src, name) resume cookie, not an ino cursor (name order !=
 * ino order — an ino filter skips entries). src_io/name_io are in/out:
 * pass 0/"" for the first page, then the previous reply's cookie verbatim.
 * done_out=1 when the scan is exhausted. */
int efs_client_rpc_readdir_cur(efs_export_id_t export_id, efs_ino_t parent,
                               struct efs_inode *ents, uint32_t *inout_count,
                               uint32_t *src_io, char *name_io,
                               uint32_t *done_out)
{
    struct efs_msg_inode_readdir req;
    struct efs_conn *conn;
    efs_node_id_t nid = 0, target = 0, skip = 0;
    uint8_t rtype = 0;
    void *payload = NULL;
    uint32_t plen = 0;
    uint32_t shard = efs_kv_inode_shard(parent);
    int rc;
    unsigned attempt = 0, refusals = 0, transports = 0; /* own counter: a dropped connection is not a refusal */
    unsigned pauses = 0; /* K387: see rpc_paced_conn */
retry:
    payload = NULL;
    plen = 0;
    if (efs_client_rpc_past_deadline())
        return EFS_ERR_BUSY;
    if (inout_count && !*inout_count)
        return EFS_ERR_INVAL;
    memset(&req, 0, sizeof(req));
    req.format = EFS_READDIR_FORMAT;
    req.export_id = export_id;
    req.parent = parent;
    req.max_ents = inout_count ? *inout_count : EFS_READDIR_MAX;
    if (req.max_ents > EFS_READDIR_MAX)
        req.max_ents = EFS_READDIR_MAX;
    req.after_src = src_io ? *src_io : 0;
    if (name_io)
        strncpy(req.after_name, name_io, EFS_MAX_NAME - 1);
    int prof = rpc_prof_enabled();
    unsigned long long t0 = prof ? rpc_prof_now_us() : 0;
    efs_node_id_t none = 0; /* a read: any live voter, never a hint */
    conn = rpc_paced_conn(shard, &none, skip, &nid, &pauses);
    unsigned long long t1 = prof ? rpc_prof_now_us() : 0;
    if (!conn)
        goto transport_retry;
    if (efs_conn_send_msg(conn, EFS_MSG_INODE_READDIR, &req, sizeof(req)) != 0) {
        efs_client_conn_drop(nid, conn);
        goto transport_retry;
    }
    unsigned long long t2 = prof ? rpc_prof_now_us() : 0;
    /* A failed attempt publishes neither entries nor a cursor. Repeating
     * this read starts at the same name/source cookie; the server supplies
     * fresh page proofs, not a mutation receipt or a pinned snapshot. */
    efs_client_conn_await_reply(nid, conn);
    rc = efs_conn_recv_msg(conn, &rtype, &payload, &plen);
    unsigned long long t3 = prof ? rpc_prof_now_us() : 0;
    if (rc != 0) {
        efs_readdir_trace("client", nid, parent, req.max_ents, req.after_src,
                          req.after_name, EFS_ERR_NET, NULL);
        free(payload);
        efs_client_conn_drop(nid, conn);
        goto transport_retry;
    }
    efs_client_conn_release(nid, conn);
    if (efs_client_rpc_past_deadline()) {
        efs_readdir_trace("client", nid, parent, req.max_ents, req.after_src,
                          req.after_name, EFS_ERR_BUSY, NULL);
        free(payload);
        return EFS_ERR_BUSY;
    }
    rpc_prof_add(EFS_MSG_INODE_READDIR, t1 - t0, t2 - t1, t3 - t2, 0);
    if (rtype != EFS_MSG_INODE_READDIR_REPLY ||
        efs_readdir_reply_for_req_ok(&req, payload, plen) != EFS_OK) {
        efs_readdir_trace("client", nid, parent, req.max_ents, req.after_src,
                          req.after_name, EFS_ERR_PROTO, NULL);
        free(payload);
        return EFS_ERR_PROTO;
    }
    efs_readdir_trace("client", nid, parent, req.max_ents, req.after_src,
                      req.after_name, 0, payload);
    {
        struct efs_msg_inode_readdir_reply *r = payload;
        uint32_t n;
        if (r->status == EFS_INODE_RPC_NOT_PRIMARY) {
            /* A stopping member or an election: the member answered correctly, so it is not marked
             * down; the next pick skips it (see rpc_hintless_refused). */
            free(payload);
            payload = NULL;
            if (attempt < 15 &&
                rpc_hintless_refused(shard, nid, &target, &skip, &refusals, attempt) == EFS_OK) {
                attempt++;
                goto retry;
            }
            return EFS_ERR_NOT_PRIMARY;
        }
        if (r->status != EFS_INODE_RPC_OK) {
            int st = rpc_status_to_efs(r->status);
            free(payload);
            payload = NULL;
            /* A changing split can exhaust this reply's scan budget before
             * its layout cut is publishable. Retry from the unchanged cookie,
             * with fresh server proofs and the existing operation deadline. */
            if (st == EFS_ERR_BUSY && attempt < 15 &&
                rpc_writer_retry_pause(attempt++) == EFS_OK)
                goto retry;
            return st;
        }
        if (r->count > req.max_ents || r->next_done > 1 ||
            !memchr(r->next_name, 0, sizeof(r->next_name)) ||
            (!r->next_done && (r->next_src < req.after_src ||
             (r->next_src == req.after_src &&
              strcmp(r->next_name, req.after_name) <= 0)))) {
            free(payload);
            return EFS_ERR_PROTO;
        }
        n = r->count;
        if (inout_count && n > *inout_count)
            n = *inout_count;
        if (ents)
            for (uint32_t i = 0; i < n; i++) {
                memset(&ents[i], 0, sizeof(ents[i]));
                ents[i].ino = r->ents[i].ino;
                ents[i].mode = r->ents[i].mode;
                ents[i].parent = parent;
                memcpy(ents[i].name, r->ents[i].name, EFS_MAX_NAME);
            }
        if (inout_count)
            *inout_count = n;
        if (src_io)
            *src_io = r->next_src;
        if (name_io) {
            strncpy(name_io, r->next_name, EFS_MAX_NAME - 1);
            name_io[EFS_MAX_NAME - 1] = 0;
        }
        if (done_out)
            *done_out = r->next_done;
    }
    free(payload);
    return EFS_OK;
transport_retry:
    rpc_retry_peer(shard, nid, &target, &skip, conn != NULL);
    /* One immediate retry per other voter, no pause: the next pick skips the
     * peer that just failed, and the caller's deadline still bounds it. */
    if (++transports < (unsigned)__builtin_popcount(raft_group_voters(
            efs_raft_shard_group(shard), (int)__atomic_load_n(&g_client.node_count, __ATOMIC_ACQUIRE))))
        goto retry;
    return efs_client_rpc_past_deadline() ? EFS_ERR_BUSY : EFS_ERR_NET;
}

int efs_client_rpc_writer_view(efs_ino_t ino, uint64_t gen, uint32_t ci,
                                struct efs_msg_inode_writer_view_reply *out)
{
    vic_mut(ino);
    if (!ino || !out)
        return EFS_ERR_INVAL;
    struct efs_msg_inode_writer_view req = {ino, gen, ci, 0};
    uint32_t shard = efs_kv_inode_shard(ino);
    efs_node_id_t target = 0, skip = 0;
    unsigned refusals = 0;
    unsigned pauses = 0; /* K387: see rpc_paced_conn */
    for (unsigned attempt = 0; attempt < 8; ++attempt) {
        if (efs_client_rpc_past_deadline())
            return EFS_ERR_BUSY;
        efs_node_id_t nid;
        struct efs_conn *conn = rpc_paced_conn(shard, &target, skip, &nid, &pauses);
        if (!conn)
            return EFS_ERR_NET;
        if (efs_conn_send_msg(conn, EFS_MSG_INODE_WRITER_VIEW, &req, sizeof(req))) {
            efs_client_conn_drop(nid, conn);
            return EFS_ERR_NET;
        }
        uint8_t type = 0;
        uint32_t len = 0;
        void *payload = NULL;
        /* K106: a read; a halted member's cut fails the receive and the same view is asked of another voter. */
        efs_client_conn_await_reply(nid, conn);
        if (efs_conn_recv_msg(conn, &type, &payload, &len)) {
            free(payload);
            efs_client_conn_drop(nid, conn);
            rpc_retry_peer(shard, nid, &target, &skip, 1);
            continue;
        }
        efs_client_conn_release(nid, conn);
        if (efs_client_rpc_past_deadline()) {
            free(payload);
            return EFS_ERR_BUSY;
        }
        if (type != EFS_MSG_INODE_WRITER_VIEW_REPLY || len != sizeof(*out)) {
            free(payload);
            return EFS_ERR_PROTO;
        }
        struct efs_msg_inode_writer_view_reply reply;
        memcpy(&reply, payload, sizeof(reply));
        free(payload);
        if (reply.status == EFS_INODE_RPC_NOT_PRIMARY && reply.primary_id &&
            reply.primary_id != nid) {
            target = reply.primary_id;
            continue;
        }
        if (reply.status == EFS_INODE_RPC_NOT_PRIMARY) {
            if (rpc_hintless_refused(shard, nid, &target, &skip, &refusals, attempt) != EFS_OK)
                return EFS_ERR_BUSY;
            continue;
        }
        if (reply.status == EFS_INODE_RPC_BUSY) {
            if (attempt == 7 || rpc_writer_retry_pause(attempt) != EFS_OK)
                return EFS_ERR_BUSY;
            continue;
        }
        int rc = rpc_status_to_efs(reply.status);
        if (rc != EFS_OK)
            return rc;
        rc = efs_writer_view_reply_valid(&req, &reply);
        if (rc == EFS_OK)
            *out = reply;
        return rc;
    }
    return EFS_ERR_BUSY;
}

/* The standard retry pause. Its clock is efs_wait_now_ms, so the unit harnesses drive it with their own clock. */
static int rpc_writer_retry_pause(unsigned attempt)
{
    unsigned delay = EFS_BUSY_PACE_MS(attempt) * 1000u;
    uint64_t deadline = efs_client_rpc_deadline_ms();
    if (efs_client_rpc_past_deadline())
        return EFS_ERR_BUSY;
    if (deadline) {
        uint64_t now = efs_wait_now_ms();
        if (now >= deadline)
            return EFS_ERR_BUSY;
        uint64_t remaining = deadline - now;
        if (remaining < (delay + 999u) / 1000u)
            delay = (unsigned)(remaining * 1000u);
    }
    /* D64: a call with an end of its own (K465) and no thread deadline ends at it, not one pause later. */
    uint64_t end = efs_wait_scope_end_ms(), at = end ? efs_wait_now_ms() : 0;
    if (end && end <= at) /* the end is reached: no pause; the caller's own check ends the call */
        return efs_client_rpc_past_deadline() ? EFS_ERR_BUSY : EFS_OK;
    if (end && end - at < delay / 1000u)
        delay = (unsigned)(end - at) * 1000u;
    usleep(delay);
    return efs_client_rpc_past_deadline() ? EFS_ERR_BUSY : EFS_OK;
}

/* The same pause for the retry loops outside this file (the unmount drain). */
int efs_client_retry_pause(unsigned attempt)
{
    return rpc_writer_retry_pause(attempt);
}

/* K106: one exchange of an identical raft command or delegation read whose caller re-sends the same body to another voter when
 * the exchange is lost (PUT ticket, session and lease-edge commands, degraded mark: each is idempotent or
 * answered from a stored verdict by its identity). It calls the node-waiter hook itself and does not go
 * through rpc_reply_wait_cut (K114): efs_client_conn_await_reply runs one real exchange after
 * EFS_NODE_PROBE_MS and, on silence, marks the member down and shuts this conn down (a slow live member is
 * left waiting). Without it the wait was the 30 s transport timeout, and a halted leader held the op-id
 * slots and PUT windows of every request behind it. Returns 0 or an error; the caller drops the conn. */
static int rpc_mkfs_exchange(efs_node_id_t nid,struct efs_conn *conn,const uint8_t *body,uint32_t len,
                             uint8_t *type,void **payload,uint32_t *bytes)
{
#if EFS_FAULTS
    if(rpc_fault_cut("EFS_FAULT_CLIENT_CUT_FILE"))return -1;
#endif
    if(!conn || efs_conn_send_msg(conn,EFS_MSG_RAFT_MKFS,body,len))return -1;
    efs_client_conn_await_reply(nid,conn);
    int lost=efs_conn_recv_msg(conn,type,payload,bytes);
#if EFS_FAULTS
    /* a cut also loses the reply of a request already waiting at the member */
    if(!lost && rpc_fault_cut("EFS_FAULT_CLIENT_CUT_FILE"))return -1;
#endif
    return lost;
}

/* Raw session replies carry an EFS rc, not an inode status byte. Keep this
 * separate from rpc_send_recv_shard so a Raft rc cannot be misinterpreted. */
__thread int (*efs_client_session_stop)(void);

static int session_command_reply(uint32_t shard,const uint8_t *command,uint32_t bytes,
    uint64_t *known,int probe)
{
    uint8_t body[EFS_MD_SESS_LEASE_EDGE_LEN+1];
    if(known)*known=0;
    if (bytes>sizeof(body)-1) return EFS_ERR_INVAL;
    if(probe==2 && (!known || bytes!=22 || command[0]!=EFS_MD_CMD_SESSION ||
                    command[1]!=0))return EFS_ERR_INVAL;
    body[0]=efs_raft_shard_group(shard);memcpy(body+1,command,bytes);
    efs_node_id_t target=0,skip=0;
    int lost=0,unformed=0;
    /* OPEN/CLOSE and session establishment share the caller's existing
     * deadline. Eight mixed redirects/lost exchanges can expire far before
     * it while a surviving quorum is still making progress, surfacing NET
     * as an application EIO. Keep the same immutable command/receipt until
     * that bound; deadline-less background callers retain eight attempts. */
    int bounded=efs_client_rpc_bounded();
    struct efs_wait w __attribute__((cleanup(efs_wait_done)));
    efs_wait_begin(&w);
    for (unsigned attempt=0;bounded || attempt<8;attempt++) {
        if (efs_wait_over(&w)) return unformed?EFS_ERR_UNFORMED:lost?EFS_ERR_NET:EFS_ERR_BUSY;
        if (efs_client_session_stop && efs_client_session_stop()) return EFS_ERR_BUSY;
        efs_node_id_t nid;
        struct efs_conn *conn=rpc_hint_or_voter(shard,&target,skip,&nid); /* K232: not a member marked down */
        uint8_t type=0;uint32_t len=0;void *payload=NULL;
        /* K34: a group leader in orderly stop closes its connections; one
         * failed exchange is not the verdict. Re-pick another voter after a
         * pause (the identical identified command: same UUID, epoch, seq),
         * as inode RPCs do; NET only once the attempts or the budget are
         * used up, so the caller keeps the request as unknown. */
        if (rpc_mkfs_exchange(nid,conn,body,bytes+1,&type,&payload,&len)) {
            free(payload);
            if (conn) efs_client_conn_drop(nid,conn);
            rpc_retry_peer(shard,nid,&target,&skip,conn!=NULL);
            lost=1;
            if (rpc_writer_retry_pause(attempt)!=EFS_OK) return EFS_ERR_NET;
            continue;
        }
        efs_client_conn_release(nid,conn);
        if (type!=EFS_MSG_RAFT_MKFS_REPLY || len!=sizeof(struct efs_msg_raft_mkfs_reply)) {
            free(payload);return EFS_ERR_PROTO;
        }
        struct efs_msg_raft_mkfs_reply reply;memcpy(&reply,payload,sizeof(reply));free(payload);
        if (efs_client_rpc_past_deadline()) return EFS_ERR_BUSY;
        /* K289: the formation notice reaches members one at a time, so one that has not recorded it yet is
         * skipped like a voter with no leader to name. UNFORMED is returned only if that stays the answer. */
        unformed=reply.rc==EFS_ERR_UNFORMED;
        if (unformed) {reply.rc=EFS_ERR_NOT_PRIMARY;reply.leader_hint=-1;skip=nid;}
        /* Session/lease commands name their authoritative group as inode
         * replies do. Retain only a validated successful routing hint; this
         * cache is never session authority or proof of a stored verdict. */
        if (reply.rc==EFS_OK && reply.leader_hint>=0 &&
            reply.leader_hint<EFS_MAX_NODES)
            rpc_note_leader(body[0],(efs_node_id_t)(reply.leader_hint+1));
        if(reply.rc==EFS_OK) efs_wait_event(); /* answered: progress */
        if(probe==2 && reply.rc==EFS_OK){*known=reply.salt;return EFS_OK;}
        if(known && probe!=2) {
            /* 3 (D83): a stored verdict of a create's open step that also gave the caller the file's cache rights */
            if((reply.salt>1 && !(reply.salt==3 && reply.rc==EFS_OK)) || (reply.salt &&
               (reply.rc==EFS_ERR_NOT_PRIMARY || reply.rc==EFS_ERR_NO_QUORUM)))
                return EFS_ERR_PROTO;
            if(reply.salt) {*known=reply.salt;return reply.rc;}
            if(reply.rc==EFS_OK)return EFS_ERR_PROTO; /* no proof of stored result */
            if(probe && reply.rc==EFS_ERR_BUSY)return EFS_ERR_BUSY;
        }
        if (reply.rc==EFS_ERR_NOT_PRIMARY) {
            if (reply.leader_hint < -1 || reply.leader_hint >= EFS_MAX_NODES) return EFS_ERR_PROTO;
            rpc_forget_leader(body[0],nid,reply.leader_hint>=0?(efs_node_id_t)(reply.leader_hint+1):0);
            target=reply.leader_hint>=0 && (efs_node_id_t)(reply.leader_hint+1)!=nid ?
                (efs_node_id_t)(reply.leader_hint+1):0;
            /* K232: a caller with a deadline or wait scope follows a hint naming another member at once; past the
             * 16 attempts it is paused on too (K171: two members naming each other). One without (mount startup)
             * keeps all eight paced attempts: against a stale hint to a stopped member every second attempt is a
             * lost exchange, and unpaused refusals would halve the wait it has for the election. */
            if (bounded && target && attempt < 15) continue;
        } else if (reply.rc!=EFS_ERR_BUSY && reply.rc!=EFS_ERR_NO_QUORUM) {
            if (reply.rc==EFS_ERR_FENCED) efs_client_session_fence(reply.rc);
            return reply.rc;
        }
        if (rpc_writer_retry_pause(attempt)!=EFS_OK) return unformed?EFS_ERR_UNFORMED:EFS_ERR_BUSY;
    }
    return unformed?EFS_ERR_UNFORMED:lost?EFS_ERR_NET:EFS_ERR_BUSY;
}

int efs_client_rpc_identity_revoked(const struct efs_opid *id,int *revoked)
{
    if(!revoked)return EFS_ERR_INVAL;
    *revoked=0;
    if(!id || !id->session_epoch)return EFS_ERR_INVAL;
    unsigned nonzero=0;for(unsigned i=0;i<EFS_OPID_UUID_LEN;i++)nonzero|=id->client_uuid[i];
    if(!nonzero)return EFS_ERR_INVAL;
    uint8_t query[22]={EFS_MD_CMD_SESSION,0};
    memcpy(query+2,id->client_uuid,EFS_OPID_UUID_LEN);
    uint64_t view=0;
    int rc=session_command_reply(efs_kv_session_shard(id->client_uuid),query,sizeof(query),&view,2);
    if(rc!=EFS_OK)return rc;
    uint32_t epoch=(uint32_t)view;unsigned state=(unsigned)((view>>32)&255u);
    if((view>>41) || !epoch || (state!=EFS_SESSION_ACTIVE && state!=EFS_SESSION_FENCING))
        return EFS_ERR_PROTO;
    *revoked=state==EFS_SESSION_ACTIVE && epoch>id->session_epoch;
    return EFS_OK;
}

static int publication_session_command(uint32_t shard,const uint8_t *command,uint32_t bytes)
{return session_command_reply(shard,command,bytes,NULL,0);}

static void lease_command_be(uint8_t *out,uint64_t value,unsigned bytes)
{while(bytes){out[--bytes]=(uint8_t)value;value>>=8;}}

/* Identity, generation and body belong to the caller across ambiguity. Probe
 * never registers a session or invents an edge. known=1 is durable result proof;
 * an ordinary error with known=0 is not permission to forget pending ownership. */
int efs_client_rpc_lease_edge(efs_ino_t ino,uint64_t generation,
    const struct efs_opid_req *q,unsigned flags,uint64_t pending_token,
    int probe,uint64_t *known)
{
    vic_mut(ino);
    if(!known)return EFS_ERR_INVAL;
    *known=0;
    if(!ino || !generation || !q || !efs_opid_req_valid(q) ||
       !q->id.session_epoch || q->ack>=q->id.seq || probe<0 || probe>1 ||
       !flags || (flags&~15u) || (flags&3u)==3u || ((flags&EFS_LEASE_EDGE_GIVE_BACK) && !(flags&EFS_LEASE_EDGE_CLOSE)) ||
       !!(flags&EFS_LEASE_EDGE_CLEAR_PENDING)!=!!pending_token)return EFS_ERR_INVAL;
    uint8_t command[EFS_MD_SESS_LEASE_EDGE_LEN]={EFS_MD_CMD_SESSION,
        probe?EFS_MD_SESS_LEASE_PROBE_DEFERRED:EFS_MD_SESS_LEASE_EDGE_DEFERRED};
    memcpy(command+2,q->id.client_uuid,EFS_OPID_UUID_LEN);
    lease_command_be(command+18,q->id.session_epoch,4);
    lease_command_be(command+22,q->id.seq,8);lease_command_be(command+30,q->ack,8);
    lease_command_be(command+38,ino,8);lease_command_be(command+46,generation,8);
    lease_command_be(command+54,flags,4);lease_command_be(command+58,pending_token,8);
    return session_command_reply(efs_kv_inode_shard(ino),command,sizeof(command),known,probe);
}

/* Call before byte admission. CREATE does not reset an existing session;
 * REGISTER and host-side ESTABLISH check its authoritative epoch/fence.
 * Retry the same UUID/epoch after an ambiguous reply, never mint a replacement
 * identity to bypass a fence. Queries and retirement do not call this helper. */
/* ---- Mount session lifecycle (K5, I23) -------------------------------
 * One session per mount: a random uuid at epoch 1, created on its owner
 * shard before the first mutation. A touched shard is admitted (REGISTER on
 * the owner, then ESTABLISH on the shard) before the client's first
 * mutation there and cached per shard; an UNREGISTERED refusal drops the
 * cached bit and admits again. A FENCED refusal, or an owner that no longer
 * knows or has moved past this epoch, latches the mount fenced: mutations
 * then fail locally and are never resent under the old epoch. Re-mount to
 * obtain a new session. */
void efs_client_session_fence(int rc)
{
    /* Every access to both latches is atomic (S3): the exchange makes the
     * first fencer, and only it, log; checkers read without opid_mu. */
    int first=!__atomic_exchange_n(&g_client.session_fenced,1,__ATOMIC_ACQ_REL);
    efs_buf_pressure_progress(); /* writers waiting on pressure re-check the fence */
    if (first) {
        char hex[2*EFS_OPID_UUID_LEN+1];
        for (unsigned i=0;i<EFS_OPID_UUID_LEN;i++)
            snprintf(hex+2*i,3,"%02x",g_client.opid_uuid[i]);
        fprintf(stderr,"efs-client: session %s epoch %u fenced (%s); "
                "mutations now fail EIO until re-mount\n",hex,g_client.opid_epoch,
                efs_strerror(rc));
    }
}

static int other_cluster_seen;

int efs_client_other_cluster(void)
{
    return __atomic_load_n(&other_cluster_seen,__ATOMIC_ACQUIRE);
}

void efs_client_cluster_replaced(uint32_t foreign, uint32_t members)
{
    if (!__atomic_exchange_n(&other_cluster_seen,1,__ATOMIC_ACQ_REL))
        fprintf(stderr,"efs-client: %u of %u members answer as another cluster (the cluster was re-formatted). "
                "Every call now fails EIO (.efs files still answer): unmount, then mount again.\n", foreign, members);
    efs_client_session_fence(EFS_ERR_FENCED);
}

int efs_client_session_fenced(void)
{
    return __atomic_load_n(&g_client.session_fenced,__ATOMIC_ACQUIRE);
}

void efs_client_session_forget(uint32_t shard)
{
    if (shard>=4096) return;
    pthread_mutex_lock(&opid_mu);
    g_client.append_session_shards[shard/8]&=(uint8_t)~(1u<<(shard%8));
    pthread_mutex_unlock(&opid_mu);
}

/* Owner view: (epoch, state) of this uuid. NOT_FOUND = no session. */
static int session_owner_view(const struct efs_opid *id,uint32_t shard,uint64_t *view)
{
    uint8_t query[22]={EFS_MD_CMD_SESSION,0};
    memcpy(query+2,id->client_uuid,EFS_OPID_UUID_LEN);
    lease_command_be(query+18,shard,4);
    *view=0;
    int rc=session_command_reply(efs_kv_session_shard(id->client_uuid),query,
                                 sizeof(query),view,2);
    if(rc!=EFS_OK)return rc;
    uint32_t epoch=(uint32_t)*view;unsigned state=(unsigned)((*view>>32)&255u);
    if((*view>>41) || !epoch || (state!=EFS_SESSION_ACTIVE && state!=EFS_SESSION_FENCING))
        return EFS_ERR_PROTO;
    return EFS_OK;
}

/* K668: the clock of the kept view and of the session proof (ms since boot); 0 when it cannot be read. */
uint64_t efs_client_boot_ms(void)
{
    struct timespec ts;
    return clock_gettime(CLOCK_BOOTTIME, &ts) ? 0 : (uint64_t)ts.tv_sec * 1000u + (uint64_t)ts.tv_nsec / 1000000u;
}

/* D92 (c): a cache right is used only on a mount that is not known fenced and whose session the owner group showed
 * ACTIVE at this epoch less than one no-progress budget (D64) ago. Asked at use, no timer. The stamp is the send time,
 * on a clock that counts suspend. */
static uint64_t session_proof_ms;
int efs_client_session_usable(uint64_t age_ms)
{
    if (efs_client_session_fenced()) return EFS_ERR_FENCED;
    struct timespec ts;
    if (clock_gettime(CLOCK_BOOTTIME,&ts)) return EFS_ERR_IO;
    uint64_t now=(uint64_t)ts.tv_sec*1000u+(uint64_t)ts.tv_nsec/1000000u;
    uint64_t proof=__atomic_load_n(&session_proof_ms,__ATOMIC_ACQUIRE);
    if (proof && now-proof<age_ms) return EFS_OK;
    struct efs_opid id;
    uint64_t view=0;
    int rc=efs_client_publication_id(1,&id);
    if (rc==EFS_OK) rc=session_owner_view(&id,efs_kv_session_shard(id.client_uuid),&view);
    if (rc==EFS_ERR_NOT_FOUND ||
        (rc==EFS_OK && ((uint32_t)view!=id.session_epoch || ((view>>32)&255u)!=EFS_SESSION_ACTIVE))) {
        efs_client_session_fence(EFS_ERR_FENCED);
        return EFS_ERR_FENCED;
    }
    if (rc!=EFS_OK) return EFS_ERR_NO_QUORUM;
    __atomic_store_n(&session_proof_ms,now,__ATOMIC_RELEASE);
    return EFS_OK;
}

static int session_start_once(void)
{
    struct efs_opid id;
    int rc=efs_client_publication_id(1,&id); /* seeds the mount identity */
    if(rc!=EFS_OK)return rc;
    if(efs_client_session_fenced())return EFS_ERR_FENCED;
    if(__atomic_load_n(&g_client.session_started,__ATOMIC_ACQUIRE))return EFS_OK;
    uint32_t owner=efs_kv_session_shard(id.client_uuid);
    uint64_t view=0;
    rc=session_owner_view(&id,owner,&view);
    if(rc==EFS_ERR_NOT_FOUND) {
        /* CREATE is a no-op when the same (uuid, epoch) already exists, so
         * an ambiguous first reply is safe to repeat; any other epoch for
         * this uuid is refused by the owner. */
        uint8_t command[22]={EFS_MD_CMD_SESSION,EFS_MD_SESS_CREATE};
        memcpy(command+2,id.client_uuid,EFS_OPID_UUID_LEN);
        lease_command_be(command+18,id.session_epoch,4);
        rc=publication_session_command(owner,command,sizeof(command));
        if(rc==EFS_OK)rc=session_owner_view(&id,owner,&view);
    }
    if(rc!=EFS_OK)return rc;
    if((uint32_t)view!=id.session_epoch ||
       ((view>>32)&255u)!=EFS_SESSION_ACTIVE) {
        efs_client_session_fence(EFS_ERR_FENCED);
        return EFS_ERR_FENCED;
    }
    __atomic_store_n(&g_client.session_started,1,__ATOMIC_RELEASE);
    return EFS_OK;
}

/* Bootstrap is one operation per mount, not one CREATE per worker. All
 * waiters share its established latch, but retain their own deadlines.
 * No file identity has been allocated while waiting for this owner. */
static pthread_mutex_t session_start_mu=PTHREAD_MUTEX_INITIALIZER;
int efs_client_session_start(void)
{
    struct timespec ts;
    if (clock_gettime(CLOCK_MONOTONIC,&ts)) return EFS_ERR_IO;
    uint64_t end=(uint64_t)ts.tv_sec*1000u+ts.tv_nsec/1000000u+EFS_IO_TIMEOUT_MS;
    for (;;) {
        if (efs_client_session_fenced()) return EFS_ERR_FENCED;
        if (__atomic_load_n(&g_client.session_started,__ATOMIC_ACQUIRE)) return EFS_OK;
        if (efs_client_rpc_past_deadline()) return EFS_ERR_BUSY;
        int rc=pthread_mutex_trylock(&session_start_mu);
        if (!rc) break;
        if (rc!=EBUSY) return EFS_ERR_IO;
        if (clock_gettime(CLOCK_MONOTONIC,&ts)) return EFS_ERR_IO;
        uint64_t now=(uint64_t)ts.tv_sec*1000u+ts.tv_nsec/1000000u;
        if (now>=end) return EFS_ERR_BUSY;
        usleep(1000);
    }
    int rc=efs_client_rpc_past_deadline()?EFS_ERR_BUSY:session_start_once();
    pthread_mutex_unlock(&session_start_mu);
    return rc;
}

int efs_client_session_check(void)
{
    if(efs_client_session_fenced())return EFS_ERR_FENCED;
    if(__atomic_load_n(&g_client.session_started,__ATOMIC_ACQUIRE))return EFS_OK;
    return efs_client_session_start();
}


/* REGISTER/ESTABLISH refuse an epoch that is no longer the owner's ACTIVE
 * epoch, or that lies below the participant's rejection floor, with STALE:
 * for this mount that is a fence. */
static int admission_verdict(int rc)
{
    if (rc==EFS_ERR_STALE || rc==EFS_ERR_FENCED) {
        efs_client_session_fence(EFS_ERR_FENCED);
        return EFS_ERR_FENCED;
    }
    return rc;
}

int efs_client_rpc_publication_session(uint32_t shard,const struct efs_opid *identity)
{
    if (!identity || shard>=4096 || !identity->session_epoch) return EFS_ERR_INVAL;
    unsigned nonzero=0;
    for (unsigned i=0;i<EFS_OPID_UUID_LEN;i++) nonzero|=identity->client_uuid[i];
    if (!nonzero) return EFS_ERR_INVAL;
    int rc=efs_client_session_check();
    if (rc!=EFS_OK) return rc;
    uint8_t command[26]={EFS_MD_CMD_SESSION,0};
    memcpy(command+2,identity->client_uuid,EFS_OPID_UUID_LEN);
    uint32_t owner=efs_kv_session_shard(identity->client_uuid);
    uint64_t view=0;
    rc=session_owner_view(identity,shard,&view);
    int registered=0;
    if(rc==EFS_ERR_NOT_FOUND) {
        /* The session this mount created is gone (re-format or cleanup):
         * never create a replacement under the same identity. */
        efs_client_session_fence(EFS_ERR_FENCED);
        return EFS_ERR_FENCED;
    }
    if(rc!=EFS_OK)return rc;
    {
        uint32_t epoch=(uint32_t)view;unsigned state=(unsigned)((view>>32)&255u);
        if(epoch!=identity->session_epoch) {
            efs_client_session_fence(EFS_ERR_FENCED);
            return EFS_ERR_FENCED;
        }
        if(state==EFS_SESSION_FENCING)return EFS_ERR_BUSY;
        registered=!!(view&(1ull<<40));
    }
    lease_command_be(command+18,identity->session_epoch,4);
    lease_command_be(command+22,shard,4);
    if(!registered && efs_raft_shard_group(owner)==efs_raft_shard_group(shard)) {
        /* One replicated transition checks the owner epoch and participant
         * rejection floor atomically. Cross-group admission must still register
         * durably before establishing the participant. */
        command[1]=EFS_MD_SESS_REGISTER_ESTABLISH;
        return admission_verdict(publication_session_command(shard,command,sizeof(command)));
    }
    if(!registered) {
        command[1]=EFS_MD_SESS_REGISTER;
        rc=admission_verdict(publication_session_command(owner,command,sizeof(command)));
        if(rc)return rc;
    }
    /* ESTABLISH always rechecks fresh owner authority and the participant's
     * durable rejection floor. This is an RPC-local proof, not a client cache. */
    command[1]=EFS_MD_SESS_ESTABLISH;
    return admission_verdict(publication_session_command(shard,command,sizeof(command)));
}

/* Production ownership primitive: an unknown reply never frees its ACK slot
 * or permits replacing identity/body. Namespace and publication use the same
 * full mount UUID; legacy append/HOLD still need a versioned adoption bridge. */
/* Lease callers own an inode edge stripe. An older retained identity can
 * need that stripe to finish: waiting for its receipt capacity here would
 * keep both operations blocked until the new caller's deadline. Allocate
 * once, or leave q invalid so the caller can release its stripe and retry.
 * This changes no identity, ACK, capacity or inherited deadline. */
static int opid_try_begin(struct efs_opid_req *q)
{
    /* W143: read once, per-op path. Any thread may be first: the static is
     * read and set atomically and the function uses its local copy (TSan). */
    static int env_opid_verbose_s = -1;
    int env_opid_verbose = __atomic_load_n(&env_opid_verbose_s, __ATOMIC_ACQUIRE);
    if (env_opid_verbose < 0) {
        env_opid_verbose = getenv("EFS_OPID_TRACE_VERBOSE") != NULL;
        __atomic_store_n(&env_opid_verbose_s, env_opid_verbose, __ATOMIC_RELEASE);
    }
    memset(q,0,sizeof(*q));
    if(efs_client_rpc_past_deadline())return -1;
    pthread_mutex_lock(&opid_mu);
    int slot=opid_take_locked(q, __builtin_return_address(0));
    pthread_mutex_unlock(&opid_mu);
    if(slot>=0 && env_opid_verbose)
        fprintf(stderr,"opid-begin: seq=%llu ack=%llu slot=%d thread=%lu deadline_ms=%llu\n",
            (unsigned long long)q->id.seq,(unsigned long long)q->ack,slot,
            (unsigned long)pthread_self(),(unsigned long long)efs_client_rpc_deadline_ms());
    return slot;
}

/* The append take, made under the append stripe just before the send: it does
 * not wait (K171). The identity then lives across the whole FUSE BUSY retry
 * loop, not one transport attempt. It shares namespace's contiguous-ACK
 * tracker (append's distinct KV kind keeps the result namespace separate) and
 * the full mount UUID with lease and lock ownership. */
int efs_client_append_try_begin(struct efs_opid_req *q)
{
    /* W143: read once, per-op path. Any thread may be first: the static is
     * read and set atomically and the function uses its local copy (TSan). */
    static int env_opid_verbose_s = -1;
    int env_opid_verbose = __atomic_load_n(&env_opid_verbose_s, __ATOMIC_ACQUIRE);
    if (env_opid_verbose < 0) {
        env_opid_verbose = getenv("EFS_OPID_TRACE_VERBOSE") != NULL;
        __atomic_store_n(&env_opid_verbose_s, env_opid_verbose, __ATOMIC_RELEASE);
    }
    int slot = opid_try_begin(q);
    if (slot >= 0 && env_opid_verbose)
        fprintf(stderr,"opid-owner: seq=%llu kind=APPEND\n",(unsigned long long)q->id.seq);
    return slot;
}

/* K21: set when an admission or a release in this thread's call was refused only because something has to end first
 * (a full identity window, a release still in flight): the caller may wait for a change and ask again. Any other BUSY
 * (a request of the same owner in flight) is an answer. */
static __thread int t_busy_retry;
void efs_client_busy_retry_note(void){t_busy_retry=1;}
int efs_client_busy_retry_take(void){int v=t_busy_retry;t_busy_retry=0;return v;}

#if EFS_FAULTS
/* K21 test hook: the file named by EFS_FAULT_FLOCK_ADMIT_BUSY_FILE holds a count; while it is above zero every
 * non-WAIT admission is refused with BUSY (a full identity window) and the count goes down. */
static int fault_count_take(const char *env)
{
    static pthread_mutex_t mu=PTHREAD_MUTEX_INITIALIZER;
    const char *f=getenv(env);
    if(!f)return 0;
    int hit=0;
    pthread_mutex_lock(&mu);
    FILE *fp=fopen(f,"r");
    if(fp) {
        unsigned n=0;
        if(fscanf(fp,"%u",&n)==1 && n) {
            hit=1;fclose(fp);fp=fopen(f,"w");
            if(fp){fprintf(fp,"%u\n",n-1);}
        }
        if(fp)fclose(fp);
    }
    pthread_mutex_unlock(&mu);
    return hit;
}
#define flock_admit_fault() fault_count_take("EFS_FAULT_FLOCK_ADMIT_BUSY_FILE")
/* K226 test hook: while the file named by EFS_FAULT_PLOCK_RELEASE_NET_FILE holds a count above zero, a record-lock
 * unlock (what close() sends, whole file or by ranges) answers a network error without leaving the mount: the release
 * is unanswered, at once, with every member up. */
#define plock_release_fault(op) (((op)&EFS_FLOCK_UN) && (op)&EFS_FLOCK_FCNTL && \
                                 fault_count_take("EFS_FAULT_PLOCK_RELEASE_NET_FILE"))
#else
#define flock_admit_fault() 0
#define plock_release_fault(op) 0
#endif

/* This owner uses the same admission/ACK lifetime as retained lease edges.
 * The transport callback is deliberately separate from the old stateless WAIT
 * wire; wiring FUSE must retain this object through close and drain. */
int efs_client_wait_begin(struct efs_client_wait_request *r,efs_export_id_t export_id,
                           efs_ino_t ino,uint64_t generation,uint32_t op,
                           uint64_t owner,uint64_t start,uint64_t end)
{
    uint32_t allowed=EFS_FLOCK_WAIT|EFS_FLOCK_FCNTL|EFS_FLOCK_SH|EFS_FLOCK_EX|EFS_FLOCK_UN|EFS_FLOCK_NB;
    if(!r || !ino || !generation || (op&~allowed) ||
       ((op&EFS_FLOCK_UN)?!!(op&(EFS_FLOCK_WAIT|EFS_FLOCK_SH|EFS_FLOCK_EX)):
        !!(op&EFS_FLOCK_SH)==!!(op&EFS_FLOCK_EX)) ||
       ((op&EFS_FLOCK_WAIT) && (op&EFS_FLOCK_NB)) || start>=end ||
       (!(op&EFS_FLOCK_FCNTL) && (start || end!=UINT64_MAX)))return EFS_ERR_INVAL;
    if(r->active)return EFS_ERR_BUSY;
    struct efs_opid_req q;int slot;
    if(op&EFS_FLOCK_WAIT) {
        /* Blocking WAIT: own sequence space and window (see client_internal.h).
         * At most EFS_OPID_REPLY_CACHE of them; ordinary requests never see them. */
        memset(&q,0,sizeof(q));
        if(efs_client_rpc_past_deadline())return EFS_ERR_BUSY;
        pthread_mutex_lock(&opid_mu);
        slot=-1;uint64_t low=0;
        opid_seed_locked();
        if(!g_client.wait_next)g_client.wait_next=1;
        for(unsigned i=0;i<EFS_OPID_INFLIGHT;i++) {
            uint64_t s=g_client.wait_inflight[i];
            if(!s){if(slot<0)slot=(int)i;}
            else if(!low || s<low)low=s;
        }
        if(slot>=0 && g_client.wait_next!=UINT64_MAX &&
           !(low && g_client.wait_next-low>=EFS_OPID_REPLY_CACHE)) {
            uint64_t seq=g_client.wait_next++;
            g_client.wait_inflight[slot]=seq;
            memcpy(q.id.client_uuid,g_client.opid_uuid,EFS_OPID_UUID_LEN);
            q.id.session_epoch=g_client.opid_epoch;q.id.seq=seq;q.ack=(low?low:seq)-1;
            slot+=EFS_OPID_INFLIGHT;
        } else slot=-1;
        pthread_mutex_unlock(&opid_mu);
    } else slot=flock_admit_fault()?-1:opid_try_begin(&q);
    if(slot<0){if(!(op&EFS_FLOCK_WAIT))efs_client_busy_retry_note();return EFS_ERR_BUSY;}
    *r=(struct efs_client_wait_request){.q=q,.export_id=export_id,.ino=ino,
        .generation=generation,.op=op,.owner=owner,.start=start,.end=end,
        .slot=slot,.active=1};
    return EFS_OK;
}

static int wait_request_complete(struct efs_client_wait_request *r,int rc)
{
    r->result=rc;r->complete=1;opid_end(r->slot);r->slot=-1;
    return rc;
}

int efs_client_wait_resume(struct efs_client_wait_request *r,
                            efs_client_wait_submit_fn submit,void *ctx)
{
    if(!r || !r->active)return EFS_ERR_INVAL;
    if(r->complete)return r->result;
    if(!submit)return EFS_ERR_INVAL;
    if(efs_client_rpc_past_deadline())return EFS_ERR_NET;
    if(r->op&EFS_FLOCK_WAIT)opid_refresh_wait_ack(&r->q);else opid_refresh_ack(&r->q);
    int known=0;r->attempted=1;
    int rc=submit(ctx,r,r->cancel_requested,&known);
    if(!known)return rc==EFS_OK?EFS_ERR_BUSY:rc; /* no proof, no success */
    if(known!=1 || (rc!=EFS_OK && rc!=EFS_ERR_AGAIN && rc!=EFS_ERR_NOLCK &&
       rc!=EFS_ERR_STALE && rc!=EFS_ERR_NOT_FOUND && rc!=EFS_ERR_INVAL))
        return EFS_ERR_PROTO;
    return wait_request_complete(r,rc);
}

int efs_client_wait_cancel(struct efs_client_wait_request *r,
                            efs_client_wait_submit_fn submit,void *ctx)
{
    if(!r || !r->active)return EFS_ERR_INVAL;
    if(r->complete)return r->result;
    if(r->attempted && !(r->op&EFS_FLOCK_WAIT))return EFS_ERR_INVAL;
    r->cancel_requested=1; /* sticky even when the cancel reply is unknown */
    if(!r->attempted)return wait_request_complete(r,EFS_ERR_AGAIN);
    return efs_client_wait_resume(r,submit,ctx);
}

int efs_client_wait_reset(struct efs_client_wait_request *r)
{
    if(!r)return EFS_ERR_INVAL;
    if(r->active && !r->complete)return EFS_ERR_BUSY;
    memset(r,0,sizeof(*r));return EFS_OK;
}

int efs_client_lease_begin(struct efs_client_lease_request *r,efs_ino_t ino,
                           uint64_t generation,unsigned flags,uint64_t token)
{
    /* W143: read once, per-op path. Any thread may be first: the static is
     * read and set atomically and the function uses its local copy (TSan). */
    static int env_opid_verbose_s = -1;
    int env_opid_verbose = __atomic_load_n(&env_opid_verbose_s, __ATOMIC_ACQUIRE);
    if (env_opid_verbose < 0) {
        env_opid_verbose = getenv("EFS_OPID_TRACE_VERBOSE") != NULL;
        __atomic_store_n(&env_opid_verbose_s, env_opid_verbose, __ATOMIC_RELEASE);
    }
    if (!r || !ino || !generation || !flags || (flags & ~15u) ||
        ((flags & EFS_LEASE_EDGE_GIVE_BACK) && !(flags & EFS_LEASE_EDGE_CLOSE)) ||
        (flags & 3u) == 3u ||
        !!(flags & EFS_LEASE_EDGE_CLEAR_PENDING) != !!token)
        return EFS_ERR_INVAL;
    if (r->active) return EFS_ERR_BUSY;
    struct efs_opid_req q;
    int slot = opid_try_begin(&q);
    if (slot < 0) return EFS_ERR_BUSY;
    if(env_opid_verbose)
        fprintf(stderr,"opid-owner: seq=%llu kind=LEASE ino=%llu flags=%u\n",
            (unsigned long long)q.id.seq,(unsigned long long)ino,flags);
    *r = (struct efs_client_lease_request){.q=q,.ino=ino,
        .generation=generation,.pending_token=token,.flags=flags,
        .slot=slot,.active=1};
#if EFS_FAULTS
    /* Corrupt only the guarded request's FileID before its first send. The
     * caller retains CREATE's correct generation for pending-only cleanup. */
    const char *marker=getenv("EFS_FAULT_CREATE_ADOPT_NEGATIVE_FILE");
    if (flags==(EFS_LEASE_EDGE_OPEN|EFS_LEASE_EDGE_CLEAR_PENDING) &&
        marker && unlink(marker)==0) {
        r->generation=generation==UINT64_MAX ? generation-1 : generation+1;
        fprintf(stderr,"test-create-adopt-negative-request ino=%llu generation=%llu original=%llu\n",
            (unsigned long long)ino,(unsigned long long)r->generation,(unsigned long long)generation);
    }
#endif
    return EFS_OK;
}

static int lease_request_result(struct efs_client_lease_request *r,int rc,
                                 uint64_t known)
{
    /* W143: read once, per-op path. Any thread may be first: the static is
     * read and set atomically and the function uses its local copy (TSan). */
    static int env_opid_trace_s = -1;
    int env_opid_trace = __atomic_load_n(&env_opid_trace_s, __ATOMIC_ACQUIRE);
    if (env_opid_trace < 0) {
        env_opid_trace = getenv("EFS_OPID_TRACE") != NULL;
        __atomic_store_n(&env_opid_trace_s, env_opid_trace, __ATOMIC_RELEASE);
    }
    if(!known && env_opid_trace)
        fprintf(stderr,"opid-lease: unresolved seq=%llu ino=%llu flags=%u rc=%d\n",
            (unsigned long long)r->q.id.seq,(unsigned long long)r->ino,r->flags,rc);
    if (known & 1) {
        r->complete=1;
        r->result=rc;
        r->granted=rc==EFS_OK && known==3;
        opid_end(r->slot);
        r->slot=-1;
    }
    if(!r->complete && (rc==EFS_ERR_STALE || rc==EFS_ERR_FENCED || rc==EFS_ERR_NOT_FOUND)) {
        int revoked=0;
        if(efs_client_rpc_identity_revoked(&r->q.id,&revoked)==EFS_OK && revoked) {
            r->revoked=1;r->complete=1;r->result=EFS_ERR_STALE;
            opid_end(r->slot);r->slot=-1;return EFS_ERR_STALE;
        }
    }
    return rc;
}

int efs_client_lease_resume(struct efs_client_lease_request *r,int probe_only)
{
    if (!r || !r->active || probe_only<0 || probe_only>1)
        return EFS_ERR_INVAL;
    if (r->complete) return r->result;
    uint64_t known=0;
    int rc;
    if (r->attempted || probe_only) {
        rc=efs_client_rpc_lease_edge(r->ino,r->generation,&r->q,r->flags,
                                     r->pending_token,1,&known);
        if (known || probe_only || rc!=EFS_ERR_BUSY)
            return lease_request_result(r,rc,known);
        /* Unknown probe is not success; retry only the retained exact edge. */
    }
    if (!r->admitted) {
        /* Reuse only a completed establishment for this exact UUID, epoch
         * and shard. The guarded edge still validates server revocation. */
        rc=efs_client_session_admit(efs_kv_inode_shard(r->ino),&r->q.id);
        if (rc!=EFS_OK) return lease_request_result(r,rc,0);
        r->admitted=1;
    }
    opid_refresh_ack(&r->q);
    r->attempted=1;
    rc=efs_client_rpc_lease_edge(r->ino,r->generation,&r->q,r->flags,
                                 r->pending_token,0,&known);
#if EFS_FAULTS
    /* Private functional gate: hide one consumed durable combined-adoption
     * reply. Leave the exact request active so normal cleanup must prove its
     * receipt before compensating CLOSE; no descriptor was acknowledged. */
    const char *marker=getenv("EFS_FAULT_CREATE_ADOPT_REPLY_FILE");
    if (rc==EFS_OK && (known&1) &&
        r->flags==(EFS_LEASE_EDGE_OPEN|EFS_LEASE_EDGE_CLEAR_PENDING) &&
        marker && unlink(marker)==0) {
        fprintf(stderr,"test-create-adopt-reply-loss seq=%llu ino=%llu known=1 hidden=1\n",
                (unsigned long long)r->q.id.seq,(unsigned long long)r->ino);
        return lease_request_result(r,EFS_ERR_NET,0);
    }
#endif
    return lease_request_result(r,rc,known);
}

int efs_client_lease_reset(struct efs_client_lease_request *r)
{
    if (!r) return EFS_ERR_INVAL;
    if (r->active && !r->complete) return EFS_ERR_BUSY;
    memset(r,0,sizeof(*r));
    return EFS_OK;
}

/* probe_only 0: ADMIT, 1: STATUS, 2: SETTLE of n tickets of one stream
 * (*state = how many leading tickets are retired); K32: 3: ADMIT_BATCH,
 * 4: SETTLE_BATCH of 2..EFS_PUT_TICKET_BATCH_MAX tickets of one group
 * (*state = bit i set when ticket i is ADMITTED / retired). */
static int rpc_put_ticket(const struct efs_put_ticket *ticket,uint32_t n,int probe_only,
                          uint32_t *state)
{
    if(!state)return EFS_ERR_INVAL;
    *state=0;
    int reject_only=probe_only==5; /* K225: SETTLE that retires nothing */
    if(reject_only)probe_only=2;
    if(probe_only<0 || probe_only>4 || !n ||
       n>(probe_only==2?EFS_PUT_TICKET_SETTLE_MAX:probe_only>2?EFS_PUT_TICKET_BATCH_MAX:1u) ||
       (probe_only>2 && n<2))
        return EFS_ERR_INVAL;
    if(probe_only!=1) {
        int ready=efs_client_session_check();
        if(ready!=EFS_OK)return ready;
    }
    _Static_assert(EFS_PUT_TICKET_BATCH_MAX<=32u,"batch reply mask is 32 bits");
    uint8_t body[4+(EFS_PUT_TICKET_SETTLE_MAX>EFS_PUT_TICKET_BATCH_MAX?
                    EFS_PUT_TICKET_SETTLE_MAX:EFS_PUT_TICKET_BATCH_MAX)*EFS_PUT_TICKET_WIRE_LEN];
    uint32_t len;
    uint8_t *at=body+2;
    if(probe_only>=2){body[2]=reject_only?1:(uint8_t)(n>>8);body[3]=(uint8_t)n;at=body+4;}
    for(uint32_t i=0;i<n;i++){
        int rc=efs_put_ticket_encode(&ticket[i],at+i*EFS_PUT_TICKET_WIRE_LEN);if(rc!=EFS_OK)return rc;
        vic_mut(ticket[i].ino); /* K126: a ticket moves the lane before its reply */
    }
    len=(uint32_t)(at-body)+n*EFS_PUT_TICKET_WIRE_LEN;
    uint32_t shard=efs_kv_lane_shard(ticket->ino,ticket->ci%EFS_META_LANES);
    body[0]=efs_raft_shard_group(shard);
    static const uint8_t tag[5]={EFS_MD_CMD_PUT_TICKET_ADMIT,EFS_MD_REQ_PUT_TICKET_STATUS,
        EFS_MD_CMD_PUT_TICKET_SETTLE,EFS_MD_CMD_PUT_TICKET_ADMIT_BATCH,
        EFS_MD_CMD_PUT_TICKET_SETTLE_BATCH};
    body[1]=tag[probe_only];
    efs_node_id_t target=0,skip=0;
    int lost=0;
    /* A stale hint can alternate with a lost exchange while the surviving
     * quorum elects. The foreground owner already supplied its deadline;
     * retain this exact ticket body until that bound, not eight exchanges.
     * Deadline-less background settlement retains its finite attempt cap. */
    int bounded=efs_client_rpc_bounded();
    struct efs_wait w __attribute__((cleanup(efs_wait_done)));
    efs_wait_begin(&w);
    for(unsigned attempt=0;bounded || attempt<8;attempt++) {
        /* K397 (D64): the operation is marked stalled, so a caller that asks again gets no new budget unless
         * something moved for the call since. */
        if(efs_wait_over(&w)){efs_wait_operation_stalled(&w);return lost?EFS_ERR_NET:EFS_ERR_BUSY;}
        efs_node_id_t nid=target;
        struct efs_conn *conn=target?efs_client_conn_get(target):raft_voter_conn_skip(shard,&nid,skip);
        uint8_t type=0;uint32_t bytes=0;void *payload=NULL;
        /* K39: the lane group's leader in orderly stop (a member down) closes
         * its connections; one lost exchange is not the verdict. Every
         * command here is idempotent on the host (ADMIT of an admitted
         * ticket is OK, SETTLE of a retired one is OK, STATUS reads), so
         * re-pick another voter after a pause, the identical body, as
         * session_command_reply does (K34). NET only once the attempts or
         * the budget are used up; the ledger keeps a sent ticket for its
         * settle. It was NET at the first loss: a write placed around the
         * stopped member failed EIO (test_k35_fsync_degraded.py case 7). */
        if(rpc_mkfs_exchange(nid,conn,body,len,&type,&payload,&bytes)) {
            free(payload);
            if(conn)efs_client_conn_drop(nid,conn);
            rpc_retry_peer(shard,nid,&target,&skip,conn!=NULL);
            lost=1;
            int last=(!bounded && attempt+1==8) || rpc_writer_retry_pause(attempt)!=EFS_OK;
            fprintf(stderr,"put-ticket: lost exchange op=%d shard=%u nid=%u attempt=%u%s\n",
                    probe_only,shard,nid,attempt,last?" -> NET":"; another voter");
            if(last)return EFS_ERR_NET;
            continue;
        }
        efs_client_conn_release(nid,conn);
        if(type!=EFS_MSG_RAFT_MKFS_REPLY || bytes!=sizeof(struct efs_msg_raft_mkfs_reply)) {
            free(payload);return EFS_ERR_PROTO;
        }
        struct efs_msg_raft_mkfs_reply reply;memcpy(&reply,payload,bytes);free(payload);
        if(efs_client_rpc_past_deadline())return EFS_ERR_BUSY;
        if(reply.rc==EFS_OK && probe_only>2) {
            if(reply.salt>>n)return EFS_ERR_PROTO;
            efs_wait_event(); /* answered: progress */
            *state=(uint32_t)reply.salt;return EFS_OK;
        }
        if(reply.rc==EFS_OK) {
            if(probe_only==2 ? reply.salt>n :
               (reply.salt!=EFS_PUT_TICKET_ADMITTED && reply.salt!=EFS_PUT_TICKET_PUBLISHED &&
                reply.salt!=EFS_PUT_TICKET_REJECTED))
                return EFS_ERR_PROTO;
            if(!probe_only && reply.salt!=EFS_PUT_TICKET_ADMITTED)return EFS_ERR_STALE;
            efs_wait_event(); /* answered: progress */
            *state=(uint32_t)reply.salt;return EFS_OK;
        }
        if(reply.salt)return EFS_ERR_PROTO;
        if(reply.rc==EFS_ERR_UNFORMED) {reply.rc=EFS_ERR_NOT_PRIMARY;reply.leader_hint=-1;skip=nid;} /* K289 */
        /* A full stream ends by a settle, which the ticket's owner waits for:
         * asking again from here would poll. */
        if(reply.rc==EFS_ERR_BUSY && !probe_only && efs_client_put_stream_full(ticket))
            return EFS_ERR_BUSY;
        if(reply.rc==EFS_ERR_NOT_PRIMARY) {
            if(reply.leader_hint< -1 || reply.leader_hint>=EFS_MAX_NODES)return EFS_ERR_PROTO;
            rpc_forget_leader(body[0],nid,reply.leader_hint>=0?(efs_node_id_t)(reply.leader_hint+1):0);
            target=reply.leader_hint>=0 && (efs_node_id_t)(reply.leader_hint+1)!=nid?
                (efs_node_id_t)(reply.leader_hint+1):0;
        } else if(reply.rc!=EFS_ERR_BUSY && reply.rc!=EFS_ERR_NO_QUORUM) {
            if(reply.rc==EFS_ERR_FENCED)efs_client_session_fence(reply.rc);
            return reply.rc;
        }
        if(rpc_writer_retry_pause(attempt)!=EFS_OK)return EFS_ERR_BUSY;
    }
    return EFS_ERR_BUSY;
}

int efs_client_rpc_put_ticket(const struct efs_put_ticket *ticket,int probe_only,uint32_t *state)
{
    if (!state) return EFS_ERR_INVAL;
    *state=0;
    return probe_only<0 || probe_only>1 ? EFS_ERR_INVAL : rpc_put_ticket(ticket,1,probe_only,state);
}
int efs_client_rpc_put_ticket_settle(const struct efs_put_ticket *tickets,uint32_t n,
                                     uint32_t *retired)
{
    return rpc_put_ticket(tickets,n,2,retired);
}

/* K225: rejects one ADMITTED ticket without retiring it; the state reads back with efs_client_rpc_put_ticket. */
int efs_client_rpc_put_ticket_reject(const struct efs_put_ticket *ticket)
{
    uint32_t retired=0;
    return rpc_put_ticket(ticket,1,5,&retired);
}

int efs_client_rpc_put_ticket_batch(const struct efs_put_ticket *tickets,uint32_t n,
                                    int settle,uint32_t *mask)
{
    return rpc_put_ticket(tickets,n,settle?4:3,mask);
}

/* K35: propose the degraded mark of one published object's fragment on the
 * lane shard's group and wait for its verdict. */
int efs_client_rpc_degraded_mark(efs_ino_t ino,uint64_t inode_gen,uint64_t object,
                                 uint32_t ci,uint32_t fi,efs_node_id_t node)
{
    vic_mut(ino);
    if(!ino || !inode_gen || !object || fi>=EFS_NUM_FRAGMENTS || !node || node>EFS_MAX_NODES)
        return EFS_ERR_INVAL;
    uint8_t body[1+EFS_MD_DEGRADED_MARK_LEN];
    uint32_t shard=efs_kv_lane_shard(ino,(uint8_t)(ci%EFS_META_LANES));
    body[0]=efs_raft_shard_group(shard);
    body[1]=EFS_MD_CMD_DEGRADED_MARK;
    for(int i=0;i<8;i++){
        body[2+i]=(uint8_t)(ino>>(56-8*i));
        body[10+i]=(uint8_t)(inode_gen>>(56-8*i));
        body[18+i]=(uint8_t)(object>>(56-8*i));
    }
    for(int i=0;i<4;i++){
        body[26+i]=(uint8_t)(ci>>(24-8*i));
        body[31+i]=(uint8_t)((uint32_t)node>>(24-8*i));
    }
    body[30]=(uint8_t)fi;
    efs_node_id_t target=0,skip=0;
    int lost=0;
    /* The mark is idempotent and shares the existing fsync deadline, just
     * like ticket admission/settlement. Never renew that caller's bound. */
    int bounded=efs_client_rpc_bounded();
    struct efs_wait w __attribute__((cleanup(efs_wait_done)));
    efs_wait_begin(&w);
    for(unsigned attempt=0;bounded || attempt<8;attempt++) {
        if(efs_wait_over(&w))return lost?EFS_ERR_NET:EFS_ERR_BUSY;
        efs_node_id_t nid=target;
        struct efs_conn *conn=target?efs_client_conn_get(target):raft_voter_conn_skip(shard,&nid,skip);
        uint8_t type=0;uint32_t bytes=0;void *payload=NULL;
        /* K39: fsync with a member down marks on the lane group, whose
         * leader may be that member. The host applies a mark once (a
         * repeat adds nothing), so a lost exchange re-picks another voter
         * as rpc_put_ticket does. */
        if(rpc_mkfs_exchange(nid,conn,body,sizeof(body),&type,&payload,&bytes)) {
            free(payload);
            if(conn)efs_client_conn_drop(nid,conn);
            rpc_retry_peer(shard,nid,&target,&skip,conn!=NULL);
            lost=1;
            int last=(!bounded && attempt+1==8) || rpc_writer_retry_pause(attempt)!=EFS_OK;
            fprintf(stderr,"degraded-mark: lost exchange ino=%llu ci=%u nid=%u attempt=%u%s\n",
                    (unsigned long long)ino,ci,nid,attempt,last?" -> NET":"; another voter");
            if(last)return EFS_ERR_NET;
            continue;
        }
        efs_client_conn_release(nid,conn);
        if(type!=EFS_MSG_RAFT_MKFS_REPLY || bytes!=sizeof(struct efs_msg_raft_mkfs_reply)) {
            free(payload);return EFS_ERR_PROTO;
        }
        struct efs_msg_raft_mkfs_reply reply;memcpy(&reply,payload,bytes);free(payload);
        if(reply.rc==EFS_ERR_UNFORMED) {reply.rc=EFS_ERR_NOT_PRIMARY;reply.leader_hint=-1;skip=nid;} /* K289 */
        if(reply.rc==EFS_ERR_NOT_PRIMARY) {
            if(reply.leader_hint< -1 || reply.leader_hint>=EFS_MAX_NODES)return EFS_ERR_PROTO;
            rpc_forget_leader(body[0],nid,reply.leader_hint>=0?(efs_node_id_t)(reply.leader_hint+1):0);
            target=reply.leader_hint>=0 && (efs_node_id_t)(reply.leader_hint+1)!=nid?
                (efs_node_id_t)(reply.leader_hint+1):0;
        } else if(reply.rc!=EFS_ERR_BUSY && reply.rc!=EFS_ERR_NO_QUORUM) {
            return reply.rc;
        }
        if(rpc_writer_retry_pause(attempt)!=EFS_OK)return EFS_ERR_BUSY;
    }
    return EFS_ERR_BUSY;
}

int efs_client_rpc_publication(const struct efs_msg_publication *request, int query_only,
                               struct efs_msg_publication_reply *out)
{
    if (!query_only && request)
        vic_mut(request->rec.ino);
    struct efs_meta_pub p;uint8_t digest[EFS_HASH_SIZE];
    if(query_only<0 || query_only>2 || !out || !request)return EFS_ERR_INVAL;
    struct efs_msg_publication req=*request;
    memset(out,0,sizeof(*out));
    /* W154: a two-fragment object publishes as degraded (not in the digest). */
    req.rec.publish_flags|=efs_client_degraded_flags(req.rec.ino,req.rec.chunk_index,
                                                     req.rec.chunk_generation);
    if(efs_publication_from_request(&req,&p)!=EFS_OK)return EFS_ERR_INVAL;
    if(efs_publication_digest(&p,digest)!=EFS_OK)return EFS_ERR_INVAL;
    if(!query_only) {
        int ready=efs_client_session_check();
        if(ready!=EFS_OK)return ready;
    }
    uint32_t shard=efs_kv_lane_shard(req.rec.ino,req.rec.chunk_index%EFS_META_LANES);
    efs_node_id_t target=0,skip=0;
    unsigned refusals=0;
    unsigned pauses = 0; /* K387: see rpc_paced_conn */
    for(unsigned attempt=0;attempt<8;attempt++) {
        if(efs_client_rpc_past_deadline())return EFS_ERR_BUSY;
        efs_node_id_t nid;
        struct efs_conn *conn=rpc_paced_conn(shard,&target,skip,&nid,&pauses);
        if(!conn)return EFS_ERR_NET;
        uint8_t msg=query_only==2?EFS_MSG_PUBLICATION_RETIRE:query_only?EFS_MSG_PUBLICATION_STATUS:EFS_MSG_PUBLICATION;
        if(efs_conn_send_msg(conn,msg,&req,sizeof(req))) {
            efs_client_conn_drop(nid,conn);return EFS_ERR_NET;
        }
        uint8_t type=0;uint32_t len=0;void *payload=NULL;
        /* K106: submit and status carry the digest the host answers from its stored outcome (the caller's
         * progress re-reads it); a halted member's cut repeats the exchange on another voter. */
        if(query_only!=2)efs_client_conn_await_reply(nid,conn);
        if(efs_conn_recv_msg(conn,&type,&payload,&len)) {
            free(payload);efs_client_conn_drop(nid,conn);
            if(query_only==2)return EFS_ERR_NET;
            rpc_retry_peer(shard,nid,&target,&skip,1);continue;
        }
        if(query_only==2) efs_client_node_note_reply(nid); /* K538: not awaited, so the release notes nothing */
        efs_client_conn_release(nid,conn);
        if(type!=(query_only==2?EFS_MSG_PUBLICATION_RETIRE_REPLY:query_only?EFS_MSG_PUBLICATION_STATUS_REPLY:EFS_MSG_PUBLICATION_REPLY) || len!=sizeof(*out)) {
            free(payload);return EFS_ERR_PROTO;
        }
        struct efs_msg_publication_reply reply;memcpy(&reply,payload,sizeof(reply));free(payload);
        if(reply.rpc.status==EFS_INODE_RPC_NOT_PRIMARY && reply.rpc.primary_id && reply.rpc.primary_id!=nid) {
            target=reply.rpc.primary_id;continue;
        }
        if (reply.rpc.status == EFS_INODE_RPC_NOT_PRIMARY) {
            if (rpc_hintless_refused(shard, nid, &target, &skip, &refusals, attempt) != EFS_OK)
                return EFS_ERR_BUSY;
            continue;
        }
        if(reply.rpc.status==EFS_INODE_RPC_BUSY) {
            if(rpc_writer_retry_pause(attempt)!=EFS_OK)return EFS_ERR_BUSY;
            continue;
        }
        int rc=rpc_status_to_efs(reply.rpc.status);if(rc!=EFS_OK)return rc;
        if ((reply.receipt_index && (!reply.receipt_term ||
             reply.receipt_group!=efs_raft_shard_group(shard))) ||
            (!reply.receipt_index && (reply.receipt_term || reply.receipt_group)))
            return EFS_ERR_PROTO;
        if(memcmp(digest,reply.digest,sizeof(digest)) ||
           (reply.state!=EFS_PUBLICATION_COMMITTED && reply.state!=EFS_PUBLICATION_REJECTED && reply.state!=EFS_PUBLICATION_RETIRED && reply.state!=EFS_PUBLICATION_PENDING && reply.state!=EFS_PUBLICATION_APPLY_PENDING) ||
           (reply.state==EFS_PUBLICATION_RETIRED && reply.verdict!=EFS_META_PUBLICATION_RETIRED) ||
           ((reply.state==EFS_PUBLICATION_PENDING || reply.state==EFS_PUBLICATION_APPLY_PENDING) && reply.verdict!=EFS_META_PUBLICATION_PENDING) ||
           (reply.state==EFS_PUBLICATION_APPLY_PENDING && !reply.receipt_index) ||
           (query_only==2 && reply.state!=EFS_PUBLICATION_RETIRED && reply.state!=EFS_PUBLICATION_PENDING) ||
           (reply.state==EFS_PUBLICATION_COMMITTED && reply.verdict!=EFS_OK) ||
           (reply.state==EFS_PUBLICATION_REJECTED && reply.verdict!=EFS_ERR_STALE && reply.verdict!=EFS_ERR_INVAL &&
            reply.verdict!=EFS_ERR_FENCED && reply.verdict!=EFS_ERR_UNREGISTERED && reply.verdict!=EFS_ERR_DELEGATION))
            return EFS_ERR_PROTO;
        if(reply.state==EFS_PUBLICATION_REJECTED && reply.verdict==EFS_ERR_FENCED)
            efs_client_session_fence(EFS_ERR_FENCED);
        if(efs_client_rpc_past_deadline())return EFS_ERR_BUSY;
        if(reply.state==EFS_PUBLICATION_COMMITTED || reply.state==EFS_PUBLICATION_RETIRED)
            efs_client_degraded_drop(req.rec.ino,req.rec.chunk_index,req.rec.chunk_generation);
        *out=reply;return EFS_OK;
    }
    return EFS_ERR_BUSY;
}

int efs_client_rpc_lane_writer_view(efs_ino_t ino, uint64_t gen, uint32_t ci, uint32_t cs,
                                struct efs_msg_lane_writer_view_reply *out)
{
    vic_mut(ino);
    if (!ino || !gen || !out || !efs_chunk_size_valid(cs))
        return EFS_ERR_INVAL;
    struct efs_msg_lane_writer_view req = {ino, gen, ci, cs};
    uint32_t shard = efs_kv_lane_shard(ino, ci % 64u);
    efs_node_id_t target = 0, skip = 0;
    unsigned refusals = 0;
    unsigned pauses = 0; /* K387: see rpc_paced_conn */
    for (unsigned attempt = 0; attempt < 8; ++attempt) {
        if (efs_client_rpc_past_deadline())
            return EFS_ERR_BUSY;
        efs_node_id_t nid;
        struct efs_conn *conn = rpc_paced_conn(shard, &target, skip, &nid, &pauses);
        if (!conn)
            return EFS_ERR_NET;
        if (efs_conn_send_msg(conn, EFS_MSG_LANE_WRITER_VIEW, &req, sizeof(req))) {
            efs_client_conn_drop(nid, conn);
            return EFS_ERR_NET;
        }
        uint8_t type = 0;
        uint32_t len = 0;
        void *payload = NULL;
        /* K106: a read; a halted member's cut fails the receive and the same view is asked of another voter. */
        efs_client_conn_await_reply(nid, conn);
        if (efs_conn_recv_msg(conn, &type, &payload, &len)) {
            free(payload);
            efs_client_conn_drop(nid, conn);
            rpc_retry_peer(shard, nid, &target, &skip, 1);
            continue;
        }
        efs_client_conn_release(nid, conn);
        if (efs_client_rpc_past_deadline()) {
            free(payload);
            return EFS_ERR_BUSY;
        }
        if (type != EFS_MSG_LANE_WRITER_VIEW_REPLY || len != sizeof(*out)) {
            free(payload);
            return EFS_ERR_PROTO;
        }
        struct efs_msg_lane_writer_view_reply reply;
        memcpy(&reply, payload, sizeof(reply));
        free(payload);
        if (reply.view.status == EFS_INODE_RPC_NOT_PRIMARY && reply.view.primary_id &&
            reply.view.primary_id != nid) {
            target = reply.view.primary_id;
            continue;
        }
        if (reply.view.status == EFS_INODE_RPC_NOT_PRIMARY) {
            if (rpc_hintless_refused(shard, nid, &target, &skip, &refusals, attempt) != EFS_OK)
                return EFS_ERR_BUSY;
            continue;
        }
        if (reply.view.status == EFS_INODE_RPC_BUSY) {
            if (rpc_writer_retry_pause(attempt) != EFS_OK)
                return EFS_ERR_BUSY;
            continue;
        }
        int rc = rpc_status_to_efs(reply.view.status);
        if (rc != EFS_OK)
            return rc;
        rc = efs_lane_writer_view_reply_valid(&req, &reply);
        if (rc == EFS_OK)
            *out = reply;
        return rc;
    }
    return EFS_ERR_BUSY;
}

int efs_client_rpc_lane_bootstrap(efs_export_id_t export_id, efs_ino_t ino, uint64_t gen, uint32_t ci, uint32_t cs,
                                struct efs_msg_lane_writer_view_reply *out)
{
    vic_mut(ino);
    if (!ino || !gen || !out || !efs_chunk_size_valid(cs))
        return EFS_ERR_INVAL;
    struct efs_msg_lane_bootstrap req = {export_id, ino, gen, ci, cs};
    uint32_t shard = efs_kv_inode_shard(ino);
    efs_node_id_t target = 0, skip = 0;
    unsigned refusals = 0;
    unsigned pauses = 0; /* K387: see rpc_paced_conn */
    for (unsigned attempt = 0; attempt < 8; ++attempt) {
        if (efs_client_rpc_past_deadline())
            return EFS_ERR_BUSY;
        efs_node_id_t nid;
        struct efs_conn *conn = rpc_paced_conn(shard, &target, skip, &nid, &pauses);
        if (!conn)
            return EFS_ERR_NET;
        if (efs_conn_send_msg(conn, EFS_MSG_LANE_BOOTSTRAP, &req, sizeof(req))) {
            efs_client_conn_drop(nid, conn);
            return EFS_ERR_NET;
        }
        uint8_t type = 0;
        uint32_t len = 0;
        void *payload = NULL;
        if (efs_conn_recv_msg(conn, &type, &payload, &len)) {
            free(payload);
            efs_client_conn_drop(nid, conn);
            return EFS_ERR_NET;
        }
        efs_client_conn_release(nid, conn);
        if (efs_client_rpc_past_deadline()) {
            free(payload);
            return EFS_ERR_BUSY;
        }
        if (type != EFS_MSG_LANE_BOOTSTRAP_REPLY || len != sizeof(*out)) {
            free(payload);
            return EFS_ERR_PROTO;
        }
        struct efs_msg_lane_writer_view_reply reply;
        memcpy(&reply, payload, sizeof(reply));
        free(payload);
        if (reply.view.status == EFS_INODE_RPC_NOT_PRIMARY && reply.view.primary_id &&
            reply.view.primary_id != nid) {
            target = reply.view.primary_id;
            continue;
        }
        if (reply.view.status == EFS_INODE_RPC_NOT_PRIMARY) {
            if (rpc_hintless_refused(shard, nid, &target, &skip, &refusals, attempt) != EFS_OK)
                return EFS_ERR_BUSY;
            continue;
        }
        if (reply.view.status == EFS_INODE_RPC_BUSY) {
            if (rpc_writer_retry_pause(attempt) != EFS_OK)
                return EFS_ERR_BUSY;
            continue;
        }
        int rc = rpc_status_to_efs(reply.view.status);
        if (rc != EFS_OK)
            return rc;
        struct efs_msg_lane_writer_view validation = {ino, gen, ci, cs};
        rc = efs_lane_writer_view_reply_valid(&validation, &reply);
        if (rc == EFS_OK)
            *out = reply;
        return rc;
    }
    return EFS_ERR_BUSY;
}

int efs_client_rpc_writer_admission_view(efs_export_id_t export_id, efs_ino_t ino,
                                          uint64_t gen, uint32_t ci, uint32_t cs,
                                          struct efs_msg_lane_writer_view_reply *out)
{
    vic_mut(ino);
    if (!ino || !gen || !out || !efs_chunk_size_valid(cs))
        return EFS_ERR_INVAL;
    if (efs_client_rpc_past_deadline())
        return EFS_ERR_BUSY;
    struct efs_msg_lane_writer_view_reply view;
    int rc = efs_client_rpc_lane_writer_view(ino, gen, ci, cs, &view);
    /* Only authoritative absence is a bootstrap request. BUSY/STALE/I/O errors
     * never fall back to an inode lookup or mutate authority implicitly. */
    if (rc == EFS_ERR_NOT_FOUND && !efs_client_rpc_past_deadline())
        rc = efs_client_rpc_lane_bootstrap(export_id, ino, gen, ci, cs, &view);
    if (efs_client_rpc_past_deadline())
        return EFS_ERR_BUSY;
    if (rc != EFS_OK)
        return rc;
    struct efs_msg_lane_writer_view req = {ino, gen, ci, cs};
    rc = efs_lane_writer_view_reply_valid(&req, &view);
    if (rc == EFS_OK)
        *out = view;
    return rc;
}

int efs_client_rpc_getchunks_fileid(efs_export_id_t export_id, efs_ino_t ino,
                                    uint64_t generation,
                             uint32_t start, struct efs_chunk_rec *recs,
                             uint32_t *inout_count, uint64_t *resolved_generation)
{
    struct efs_msg_inode_getchunks req;
    memset(&req, 0, sizeof(req));
    req.export_id = export_id;
    req.ino = ino;
    req.generation = generation;
    req.start = start;
    req.max = inout_count ? *inout_count : EFS_GETCHUNKS_MAX;
    /* Enter at the inode's shard; the host walks the file's lane shards
     * itself and bounces when it does not host them. */
    uint32_t shard = efs_export_shard_of(ino, EFS_KV_SHARD_BITS);
    struct efs_msg_inode_getchunks_reply *r = NULL;
    void *payload = NULL;
    efs_node_id_t target = 0, skip = 0;
    /* K171: a data wait asks until it ends (its scope); a caller with a deadline
     * only keeps the 16 attempts. K465: one with no end of its own gets the
     * fixed one, as the other metadata reads do. */
    struct efs_wait_scope own __attribute__((cleanup(efs_wait_scope_leave))) = {0};
    const int own_end = !efs_client_rpc_bounded();
    const uint64_t request_end = own_end ? efs_request_end_ms() : 0;
    const int bound __attribute__((cleanup(rpc_unbind_request_end))) = request_end != 0;
    if (own_end)
        efs_wait_scope_enter(&own, request_end ? request_end : efs_wait_now_ms() + EFS_WAIT_B_MS);
    if (bound)
        efs_client_rpc_set_deadline_ms(request_end);
    int unheard = 0; /* the last attempt got no reply */
    const int scoped = efs_wait_current() && efs_client_rpc_bounded();
    struct efs_wait w __attribute__((cleanup(efs_wait_done)));
    efs_wait_begin(&w);
    for (unsigned attempt = 0; scoped || attempt < 16; attempt++) {
        if (efs_wait_over(&w))
            return own_end && unheard ? EFS_ERR_NET : EFS_ERR_BUSY;
        const int last = !scoped && attempt == 15;
        efs_node_id_t nid = 0;
        int prof = rpc_prof_enabled();
        unsigned long long t0 = prof ? rpc_prof_now_us() : 0;
        /* K263: first ask the member that answered this inode's GETATTR, which need not forward. A stale note costs
         * that one try: no connection means the usual pick at once, and any refusal or loss is retried unpaused. */
        efs_node_id_t routed = attempt ? 0 : getattr_route(export_id, ino);
        struct efs_conn *conn = routed ? efs_client_conn_get(routed) : NULL; /* NULL if marked down */
        if (conn) {
            nid = routed;
        } else {
            routed = 0;
            conn = target ? efs_client_conn_get(target) : raft_voter_conn_skip(shard, &nid, skip);
            if (target)
                nid = target;
        }
        unsigned long long t1 = prof ? rpc_prof_now_us() : 0;
        if (!conn || efs_conn_send_msg(conn, EFS_MSG_INODE_GETCHUNKS, &req,
                                      sizeof(req)) != 0) {
            if (conn) efs_client_conn_drop(nid, conn);
            /* This immutable read is safe to repeat after endpoint loss.
             * Drop a dead leader hint and choose a different live voter;
             * preserve FileID, range, outputs and the original deadline. */
            skip = nid; target = 0;
            unheard = 1;
            if (last) return EFS_ERR_NET;
            if (!routed && rpc_writer_retry_pause(attempt) != EFS_OK)
                return EFS_ERR_BUSY;
            continue;
        }
        unsigned long long t2 = prof ? rpc_prof_now_us() : 0;
        uint8_t rtype = 0;
        uint32_t plen = 0;
        payload = NULL;
        /* K114 fix 2: an immutable read; a silent member's cut fails the receive and the loop below
         * repeats it on another voter. */
        efs_client_conn_await_reply(nid, conn);
        int rc = efs_conn_recv_msg(conn, &rtype, &payload, &plen);
        unsigned long long t3 = prof ? rpc_prof_now_us() : 0;
        if (rc != 0) {
            free(payload);
            efs_client_conn_drop(nid, conn);
            payload = NULL;
            skip = nid; target = 0;
            unheard = 1;
            if (last) return EFS_ERR_NET;
            if (!routed && rpc_writer_retry_pause(attempt) != EFS_OK)
                return EFS_ERR_BUSY;
            continue;
        }
        efs_client_conn_release(nid, conn);
        if (efs_client_rpc_past_deadline()) {
            free(payload);
            return EFS_ERR_BUSY;
        }
        rpc_prof_add(EFS_MSG_INODE_GETCHUNKS, t1 - t0, t2 - t1, t3 - t2, 0);
        /* Variable length: only recs[0..count) are present and read. */
        if (rtype != EFS_MSG_INODE_GETCHUNKS_REPLY ||
            efs_getchunks_reply_len_ok(payload, plen) != EFS_OK) {
            free(payload);
            return EFS_ERR_PROTO;
        }
        r = payload;
        unheard = 0;
        if (r->status == EFS_INODE_RPC_NOT_PRIMARY) {
            efs_node_id_t hint = r->primary_id;
            target = hint && hint != nid ? hint : 0;
            skip = nid;
            free(payload);
            payload = NULL;
            r = NULL;
            /* K171: past the 16 attempts a hint is paused on too: two members
             * naming each other must not spin until the data wait ends. */
            if (!routed && (!target || attempt >= 15) && (last ||
                            rpc_writer_retry_pause(attempt) != EFS_OK))
                return EFS_ERR_BUSY;
            continue;
        }
        if (r->status != EFS_INODE_RPC_BUSY)
            break;
        free(payload);
        payload = NULL;
        r = NULL;
        if (!routed && (last || rpc_writer_retry_pause(attempt) != EFS_OK))
            return EFS_ERR_BUSY;
    }
    if (!r) {
        free(payload);
        return EFS_ERR_BUSY;
    }
    efs_request_end_renew();
    if (r->status != EFS_INODE_RPC_OK) {
        int st = rpc_status_to_efs(r->status);
        free(payload);
        return st;
    }
    if (efs_getchunks_reply_valid(&req, r) != EFS_OK) {
        free(payload);
        return EFS_ERR_PROTO;
    }
    uint32_t n = r->count;
    if (inout_count && n > *inout_count)
        n = *inout_count;
    if (recs && n)
        memcpy(recs, r->recs, n * sizeof(recs[0]));
    if (inout_count)
        *inout_count = n;
    if (resolved_generation)
        *resolved_generation = r->generation;
    efs_client_epoch_note(ino, r->authority_epoch); /* also for an empty reply */
    free(payload);
    return EFS_OK;
}

/* Rare durability cleanup: inspect the complete base/span view for exactly
 * one chunk. GETCHUNKS supplies the FileID validation and ReadIndex barriers;
 * it never publishes a repair mark. Do not consult local mapping caches. */
int efs_client_rpc_object_live(efs_ino_t ino, uint64_t generation, uint32_t ci,
                               uint64_t object, int *live)
{
    if (!ino || !generation || !object || !live) return EFS_ERR_INVAL;
    /* The current server's GETCHUNKS window has a uint32_t exclusive end.
     * Its final group wraps; never interpret that empty window as absence. */
    if ((ci | (EFS_CHUNK_GROUP_SIZE - 1u)) == UINT32_MAX) return EFS_ERR_BUSY;
    struct efs_chunk_rec rec;
    uint32_t count = 1;
    uint64_t resolved = 0;
    int rc = efs_client_rpc_getchunks_fileid(g_client.export_id, ino, generation,
                                             ci, &rec, &count, &resolved);
    if (rc == EFS_ERR_NOT_FOUND) { /* the inode is absent at the read barrier */
        *live = 0;
        return EFS_OK;
    }
    if (rc != EFS_OK) return rc;
    if (resolved != generation || count > 1) return EFS_ERR_PROTO;
    int found = 0;
    if (count && rec.chunk_index == ci) {
        if (!(rec.publish_flags & EFS_CHUNK_REC_F_PACKED) &&
            rec.chunk_generation == object && rec.read_view.parts[0].len)
            found = 1;
        for (uint32_t i = 0; i < rec.delta_base_n; i++)
            if (rec.deltas[i].generation == object && rec.read_view.parts[i + 1].len)
                found = 1;
    }
    *live = found;
    return EFS_OK;
}

int efs_client_rpc_getchunks(efs_export_id_t export_id, efs_ino_t ino,
                             uint32_t start, struct efs_chunk_rec *recs,
                             uint32_t *inout_count)
{
    return efs_client_rpc_getchunks_fileid(export_id, ino, 0, start, recs,
                                          inout_count, NULL);
}

int efs_client_rpc_unlink(efs_export_id_t export_id, efs_ino_t parent,
                          const char *name, int is_dir,
                          const struct efs_victim *victim)
{
    if (victim && victim->ino)
        vic_mut(victim->ino); /* K126: its link count or content moves */
    /* W143: read once, per-op path. Any thread may be first: the static is
     * read and set atomically and the function uses its local copy (TSan). */
    static int env_opid_verbose_s = -1;
    int env_opid_verbose = __atomic_load_n(&env_opid_verbose_s, __ATOMIC_ACQUIRE);
    if (env_opid_verbose < 0) {
        env_opid_verbose = getenv("EFS_OPID_TRACE_VERBOSE") != NULL;
        __atomic_store_n(&env_opid_verbose_s, env_opid_verbose, __ATOMIC_RELEASE);
    }
    uint8_t buf[sizeof(struct efs_msg_inode_unlink) + EFS_OPID_WIRE_LEN];
    struct efs_msg_inode_unlink *req = (struct efs_msg_inode_unlink *)buf;
    struct efs_opid_req q;
    uint32_t slen;
    int slot;

    memset(buf, 0, sizeof(buf));
    req->export_id = export_id;
    req->parent = parent;
    if (name)
        strncpy(req->name, name, EFS_MAX_NAME - 1);
    req->is_dir = is_dir ? 1 : 0;
    if (victim)
        req->victim = *victim;
    slot = opid_begin(&q);
    if (slot < 0)
        return EFS_ERR_BUSY;
    if(env_opid_verbose)
        fprintf(stderr,"opid-owner: seq=%llu kind=%s parent=%llu name=%s\n",
            (unsigned long long)q.id.seq,is_dir?"RMDIR":"UNLINK",
            (unsigned long long)parent,name?name:"");
    slen = opid_suffix(buf, sizeof(*req), &q);
    struct efs_msg_inode_reply r;
    int rc = rpc_send_recv_owner(parent, EFS_MSG_INODE_UNLINK, buf, slen,
                                 EFS_MSG_INODE_UNLINK_REPLY, &r, sizeof(r));
    opid_end(slot);
    if (rc != EFS_OK)
        return rc;
    return rpc_status_to_efs(r.status);
}

int efs_client_rpc_rename_at(efs_export_id_t export_id, efs_ino_t old_parent,
                             const char *old_name, efs_ino_t new_parent,
                             const char *new_name,
                             const struct efs_victim *victim,
                             struct efs_inode *out)
{
    if (victim && victim->ino)
        vic_mut(victim->ino); /* K126: its link count or content moves */
    /* W143: read once, per-op path. Any thread may be first: the static is
     * read and set atomically and the function uses its local copy (TSan). */
    static int env_opid_verbose_s = -1;
    int env_opid_verbose = __atomic_load_n(&env_opid_verbose_s, __ATOMIC_ACQUIRE);
    if (env_opid_verbose < 0) {
        env_opid_verbose = getenv("EFS_OPID_TRACE_VERBOSE") != NULL;
        __atomic_store_n(&env_opid_verbose_s, env_opid_verbose, __ATOMIC_RELEASE);
    }
    uint8_t buf[sizeof(struct efs_msg_inode_rename_at) + EFS_OPID_WIRE_LEN];
    struct efs_msg_inode_rename_at *req = (struct efs_msg_inode_rename_at *)buf;
    struct efs_opid_req q;
    uint32_t slen;
    int slot;

    memset(buf, 0, sizeof(buf));
    req->export_id = export_id;
    req->old_parent = old_parent;
    req->new_parent = new_parent;
    if (old_name)
        strncpy(req->old_name, old_name, EFS_MAX_NAME - 1);
    if (new_name)
        strncpy(req->new_name, new_name, EFS_MAX_NAME - 1);
    if (victim)
        req->victim = *victim;
    slot = opid_begin(&q);
    if (slot < 0)
        return EFS_ERR_BUSY;
    if(env_opid_verbose)
        fprintf(stderr,"opid-owner: seq=%llu kind=RENAME parent=%llu name=%s new_parent=%llu new_name=%s\n",
            (unsigned long long)q.id.seq,(unsigned long long)old_parent,old_name?old_name:"",
            (unsigned long long)new_parent,new_name?new_name:"");
    slen = opid_suffix(buf, sizeof(*req), &q);
    struct efs_msg_inode_reply r;
    int rc = rpc_send_recv_owner(old_parent, EFS_MSG_INODE_RENAME_AT, buf,
                                 slen, EFS_MSG_INODE_RENAME_AT_REPLY,
                                 &r, sizeof(r));
    opid_end(slot);
    if (rc != EFS_OK)
        return rc;
    if (r.status != EFS_INODE_RPC_OK)
        return rpc_status_to_efs(r.status);
    if (out)
        *out = r.inode;
    return EFS_OK;
}

__thread uint64_t efs_client_metadata_seq;

int efs_client_rpc_setattr(efs_export_id_t export_id, efs_ino_t ino,
                           uint32_t mask, uint32_t mode, uid_t uid, gid_t gid,
                           uint64_t size, uint64_t mtime, uint32_t mtime_nsec,
                           uint64_t atime, uint32_t atime_nsec,
                           const uint64_t *expect, struct efs_inode *out)
{
    struct efs_msg_inode_setattr req;
    vic_mut(ino); /* K126 */
    memset(&req, 0, sizeof(req));
    req.export_id = export_id;
    req.ino = ino;
    req.mask = mask;
    req.mode = mode;
    req.uid = (uint32_t)uid;
    req.gid = (uint32_t)gid;
    req.size = size;
    req.mtime = mtime;
    req.mtime_nsec = mtime_nsec;
    req.atime = atime;
    req.atime_nsec = atime_nsec;
    req.barrier_seq = efs_client_metadata_seq;
    if (expect) {
        req.expect_revision = expect[0];
        req.expect_epoch = expect[1];
        req.expect_size = expect[2];
    }
    struct efs_msg_inode_reply r;
    int rc;
    {
        /* Every SETATTR carries the mount session (K5): the inode shard is
         * admitted first and the apply refuses a fenced or unregistered
         * identity. D25: a truncate's opid also records its result with the
         * effect; an ambiguous failure is resolved only by retrying the same
         * identity, never by issuing a new one. */
        uint8_t buf[sizeof(req) + EFS_OPID_WIRE_LEN];
        struct efs_opid_req q;
        int slot = opid_begin(&q);
        if (slot < 0)
            return EFS_ERR_BUSY;
        rc = EFS_ERR_BUSY;
        /* K510: a SIZE call with nothing bounding it (FUSE's follow_only request scope, no thread deadline) takes a plain
         * scope: its end is the progress rule (D64), so it takes the resend loop below and its sends are cut at 8 s. */
        struct efs_wait_scope sized;
        int own_scope = 0;
        if ((mask & EFS_SETATTR_SIZE) && !efs_client_rpc_bounded()) {
            efs_wait_scope_enter(&sized, 0);
            own_scope = 1;
#if EFS_FAULTS
            /* K510: the fault build's line that the unbounded SIZE branch ran; the mounted arms look for it. */
            fprintf(stderr, "inode-rpc: setattr SIZE unbounded ino=%llu\n", (unsigned long long)ino);
#endif
        }
        if (!efs_client_rpc_bounded()) {
            /* K410: nothing else bounds this caller (chmod, chown, utimens). The resends go on while the file moves and
             * end one no-progress budget (D64) after it last did, with EIO. A refusal says nothing, so GETATTR is asked: a
             * probe only, it writes no cached state. The resends are paced; this is not an event wait. */
            struct efs_wait_scope scope;
            struct efs_wait w;
            struct efs_inode seen = {0}, row;
            int have = 0;
            efs_wait_scope_enter(&scope, 0);
            efs_wait_begin(&w);
            memset(&rpc_busy_call, 0, sizeof(rpc_busy_call));
            for (unsigned t = 0; !efs_wait_over(&w); t++) {
                struct efs_wait_scope clip; /* no send or probe outlives the call's own end */
                efs_wait_scope_enter(&clip, efs_wait_until(&w, efs_wait_record()));
                opid_refresh_ack(&q);
                memcpy(buf, &req, sizeof(req));
                uint32_t slen = opid_suffix(buf, sizeof(req), &q);
                rpc_tl_busy_to_caller = 1;
                rc = rpc_send_recv_admitted(efs_kv_inode_shard(ino), &q.id,
                                            EFS_MSG_INODE_SETATTR, buf, slen,
                                            EFS_MSG_INODE_SETATTR_REPLY, &r,
                                            sizeof(r), 0, NULL);
                if (rc == EFS_OK && r.status == EFS_INODE_RPC_BUSY)
                    rc = EFS_ERR_BUSY;
                if (rc == EFS_ERR_BUSY && efs_client_rpc_getattr_permissions(export_id, ino, &row) == EFS_OK) {
                    /* What a committed change moves and a refused try does not; revision is the lanes' sequence sum. */
                    if (have && (row.revision != seen.revision || row.content_epoch != seen.content_epoch ||
                                 row.size != seen.size || row.mtime != seen.mtime ||
                                 row.mtime_nsec != seen.mtime_nsec || row.ctime != seen.ctime ||
                                 row.ctime_nsec != seen.ctime_nsec || row.mode != seen.mode ||
                                 row.uid != seen.uid || row.gid != seen.gid))
                        efs_wait_event();
                    seen = row;
                    have = 1;
                }
                rpc_tl_busy_to_caller = 0;
                efs_wait_scope_leave(&clip);
                if (rc != EFS_ERR_NET && rc != EFS_ERR_NO_QUORUM && rc != EFS_ERR_BUSY)
                    break;
                (void)rpc_writer_retry_pause(t); /* no thread deadline here: it only sleeps */
            }
            efs_wait_done(&w);
            efs_wait_scope_leave(&scope);
            if (rc == EFS_ERR_NET || rc == EFS_ERR_NO_QUORUM || rc == EFS_ERR_BUSY)
                rc = EFS_ERR_IO;
        } else {
            /* K171: one wait over the resends. Each send begins its own and is cut at
             * 8 s; the loop goes on while the call's end moves (D64), and ends at the
             * end. Without a scope this ends at the thread deadline only, as before. */
            struct efs_wait w __attribute__((cleanup(efs_wait_done)));
            efs_wait_begin(&w);
            int unknown = 0; /* the last send ended at its deadline with no answer */
            int refused = 0; /* answered refusals (K171); an unbounded SIZE call has none: its end is the wait's (D64) */
            for (int t = 0; !efs_wait_over(&w); t++) { /* D64: no count of sends ends it; the end ends it */
                if (t)
                    usleep(2000u << (unsigned)(t < 4 ? t : 4));
                opid_refresh_ack(&q);
                memcpy(buf, &req, sizeof(req));
                uint32_t slen = opid_suffix(buf, sizeof(req), &q);
                /* K510: a silent or held reply is cut at 8 s (the truncate's answer time before this change) and sent
                 * again under the same id. The receive honours only the thread deadline, so the send's deadline is
                 * narrowed to it and restored. */
                uint64_t outer = efs_client_rpc_deadline_ms(), cut = 0, send_end = 0;
                if (mask & EFS_SETATTR_SIZE) {
                    cut = efs_wait_now_ms() + 8000u;
                    uint64_t call_end = efs_wait_until(&w, efs_wait_record()); /* a send outlives neither the cut nor the call */
                    if (call_end && call_end < cut)
                        cut = call_end;
                    send_end = outer && outer < cut ? outer : cut; /* the deadline this send can end at */
                    if (!outer || outer > cut)
                        efs_client_rpc_set_deadline_ms(cut);
                }
                rc = rpc_send_recv_admitted(efs_kv_inode_shard(ino), &q.id,
                                            EFS_MSG_INODE_SETATTR, buf, slen,
                                            EFS_MSG_INODE_SETATTR_REPLY, &r,
                                            sizeof(r), 0, NULL);
                if (cut) {
                    uint64_t now_dl = efs_client_rpc_deadline_ms();
                    efs_client_rpc_set_deadline_ms(now_dl == cut ? outer : now_dl);
                }
                /* K510: a send that ended at its deadline without an answer leaves the outcome unknown, whatever its rc
                 * (the retry-stop at the deadline gives BUSY; RDMA gives BUSY). A reply to a later copy settles it. */
                if (rc == EFS_OK)
                    unknown = 0;
                else if (cut && efs_wait_now_ms() >= send_end)
                    unknown = 1;
                if (rc == EFS_OK && r.status == EFS_INODE_RPC_BUSY)
                    rc = EFS_ERR_BUSY;
                if (rc != EFS_ERR_NET && rc != EFS_ERR_NO_QUORUM && rc != EFS_ERR_BUSY)
                    break;
                /* An unbounded SIZE call's refusal is retried until the call's end (D64: 30 s without progress). */
                if (!own_scope && !(cut && efs_wait_now_ms() >= send_end) && ++refused >= 8)
                    break;
            }
            if (unknown) {
                /* K510: the last copy got no answer, so it may still apply: EBUSY, and the log names the identity. A fast
                 * NET keeps its errno, as before; a member's plain BUSY is a refusal that applied nothing: no line. */
                fprintf(stderr, "inode-rpc: setattr ino=%llu opid=%llu: outcome unknown (rc=%d)\n",
                        (unsigned long long)ino, (unsigned long long)q.id.seq, rc);
            }
        }
        if (own_scope) {
            efs_wait_scope_leave(&sized);
            /* An unbounded call's end is the K410 end: a refusal or no answer is EIO, not BUSY or NET (POSIX lists no EBUSY here). */
            if (rc == EFS_ERR_NET || rc == EFS_ERR_NO_QUORUM || rc == EFS_ERR_BUSY)
                rc = EFS_ERR_IO;
        }
        opid_end(slot);
    }
    if (rc != EFS_OK)
        return rc;
    if (r.status != EFS_INODE_RPC_OK)
        return rpc_status_to_efs(r.status);
    if (mask & EFS_SETATTR_SIZE) {
        efs_client_epoch_note(ino, r.inode.content_epoch);
        vic_note(&r.inode);
        efs_client_published_cut(ino, r.inode.size);
    }
    if (out)
        *out = r.inode;
    return EFS_OK;
}

/* K15/W64 fault build: lose the reply of every Nth granted reservation
 * (EFS_FAULT_APPEND_LOSE_EVERY=N, at most EFS_FAULT_APPEND_LOSE_MAX, default
 * 4). The server has committed the reservation; the client sees a transport
 * loss for that identity, as after a dropped connection, and gives up. */
#if EFS_FAULTS
static int append_reply_fault(const struct efs_opid_req *q, efs_ino_t ino)
{
    static pthread_mutex_t mu = PTHREAD_MUTEX_INITIALIZER;
    static unsigned granted, lost;
    const char *every = getenv("EFS_FAULT_APPEND_LOSE_EVERY");
    const char *max = getenv("EFS_FAULT_APPEND_LOSE_MAX");
    unsigned n = every ? (unsigned)strtoul(every, NULL, 10) : 0;
    unsigned cap = max ? (unsigned)strtoul(max, NULL, 10) : 4;
    if (!n) return 0;
    pthread_mutex_lock(&mu);
    int lose = ++granted % n == 0 && lost < cap;
    if (lose) lost++;
    pthread_mutex_unlock(&mu);
    if (lose) {
        fprintf(stderr, "append-reserve fault ino=%llu seq=%llu lost-reply=1\n",
                (unsigned long long)ino, (unsigned long long)q->id.seq);
        fflush(stderr);
    }
    return lose;
}
#endif

/* Cross-client O_APPEND: reserve the next len bytes at the owner.
 * new_size_out is this reservation's end; start_out is the reserved
 * offset (reply atime) when the host stamped reserved+len. */


int efs_client_rpc_append_reserve(efs_export_id_t export_id, efs_ino_t ino,
                                  uint64_t len, const struct efs_opid_req *q,
                                  uint64_t *new_size_out, uint64_t *start_out,
                                  uint64_t *epoch_out)
{
    vic_mut(ino);
    /* W143: read once, per-op path. Any thread may be first: the static is
     * read and set atomically and the function uses its local copy (TSan). */
    static int env_opid_verbose_s = -1;
    int env_opid_verbose = __atomic_load_n(&env_opid_verbose_s, __ATOMIC_ACQUIRE);
    if (env_opid_verbose < 0) {
        env_opid_verbose = getenv("EFS_OPID_TRACE_VERBOSE") != NULL;
        __atomic_store_n(&env_opid_verbose_s, env_opid_verbose, __ATOMIC_RELEASE);
    }
    uint8_t buf[sizeof(struct efs_msg_inode_append) + EFS_APPEND_ACK_LEN];
    struct efs_msg_inode_append *req = (struct efs_msg_inode_append *)buf;
    uint8_t *su = buf + sizeof(*req);
    struct efs_msg_inode_reply r;
    int rc;

    if (!efs_opid_req_valid(q) || q->ack >= q->id.seq)
        return EFS_ERR_INVAL;
    memset(buf, 0, sizeof(buf));
    req->export_id = export_id;
    req->ino = ino;
    req->len = len;
    struct efs_opid_req current = *q;
    /* BUSY may have released the per-inode append lock. Refresh only the
     * retirement watermark; preserve this operation's UUID/epoch/sequence. */
    pthread_mutex_lock(&opid_mu);
    uint64_t low = q->id.seq;
    for (int i = 0; i < EFS_OPID_INFLIGHT; i++) {
        uint64_t pending = g_client.opid_inflight[i];
        if (pending && pending < low) low = pending;
    }
    if (low - 1 > current.ack) current.ack = low - 1;
    pthread_mutex_unlock(&opid_mu);
    efs_opid_req_pack(&current, su);
    if(env_opid_verbose)
        fprintf(stderr,"opid-append-rpc: seq=%llu ino=%llu len=%llu\n",
            (unsigned long long)q->id.seq,(unsigned long long)ino,(unsigned long long)len);
    rc = rpc_send_recv_admitted(efs_kv_inode_shard(ino), &q->id,
                                EFS_MSG_INODE_APPEND, buf, sizeof(buf),
                                EFS_MSG_INODE_APPEND_REPLY, &r, sizeof(r), 0, NULL);
    if (rc != EFS_OK)
        return rc;
    if (r.status != EFS_INODE_RPC_OK)
        return rpc_status_to_efs(r.status);
#if EFS_FAULTS
    if (append_reply_fault(q, ino)) return EFS_ERR_NET;
#endif
    if (new_size_out)
        *new_size_out = r.inode.size;
    if (start_out)
        *start_out = r.inode.atime;
    if (epoch_out)
        *epoch_out = r.inode.content_epoch; /* K194: the grant's */
    return EFS_OK;
}

/* Same identity and suffix as the reserve; len carries a flag (abandon or
 * probe). The contiguous ACK is refreshed exactly as for a reserve retry and
 * never covers q itself (the caller still owns its in-flight slot). */
static int append_flagged(efs_export_id_t export_id, efs_ino_t ino,
                          uint64_t len, uint64_t flag,
                          const struct efs_opid_req *q, int *retired)
{
    uint8_t buf[sizeof(struct efs_msg_inode_append) + EFS_APPEND_ACK_LEN];
    struct efs_msg_inode_append *req = (struct efs_msg_inode_append *)buf;
    struct efs_msg_inode_reply r;
    if (retired) *retired = 0;
    if (!efs_opid_req_valid(q) || q->ack >= q->id.seq || !len ||
        (len & (EFS_APPEND_ABANDON | EFS_APPEND_PROBE | EFS_APPEND_KEEP)))
        return EFS_ERR_INVAL;
    vic_mut(ino); /* K126 */
    /* EFS_OPID_TRACE_VERBOSE: one line per flagged request (W143: atomic static, local copy; TSan) */
    static int verbose_s = -1;
    int verbose = __atomic_load_n(&verbose_s, __ATOMIC_ACQUIRE);
    if (verbose < 0) {
        verbose = getenv("EFS_OPID_TRACE_VERBOSE") != NULL;
        __atomic_store_n(&verbose_s, verbose, __ATOMIC_RELEASE);
    }
    if (verbose)
        fprintf(stderr, "opid-append-flag: %s seq=%llu ino=%llu len=%llu\n",
                (flag & EFS_APPEND_PROBE) ? "probe" : "abandon",
                (unsigned long long)q->id.seq, (unsigned long long)ino,
                (unsigned long long)len);
    memset(buf, 0, sizeof(buf));
    req->export_id = export_id;
    req->ino = ino;
    req->len = len | flag;
    struct efs_opid_req current = *q;
    pthread_mutex_lock(&opid_mu);
    uint64_t low = q->id.seq;
    for (int i = 0; i < EFS_OPID_INFLIGHT; i++) {
        uint64_t pending = g_client.opid_inflight[i];
        if (pending && pending < low) low = pending;
    }
    if (low - 1 > current.ack) current.ack = low - 1;
    pthread_mutex_unlock(&opid_mu);
    efs_opid_req_pack(&current, buf + sizeof(*req));
    int rc = rpc_send_recv_admitted(efs_kv_inode_shard(ino), &q->id,
                                    EFS_MSG_INODE_APPEND, buf, sizeof(buf),
                                    EFS_MSG_INODE_APPEND_REPLY, &r, sizeof(r), 0, NULL);
    /* Every abandon answer, and a probe answer other than FOREIGN_OPEN. */
    if (verbose && (!(flag & EFS_APPEND_PROBE) || !(rc == EFS_OK && r.status == EFS_INODE_RPC_FOREIGN_OPEN)))
        fprintf(stderr, "opid-append-flag-answer: %s seq=%llu rpc=%d status=%d\n",
                (flag & EFS_APPEND_PROBE) ? "probe" : "abandon",
                (unsigned long long)q->id.seq, rc, rc == EFS_OK ? (int)r.status : 0);
    if (rc != EFS_OK) return rc;
    if (r.status != EFS_INODE_RPC_OK) return rpc_status_to_efs(r.status);
    if (retired) *retired = (int)r.inode.nlink;
    return EFS_OK;
}

int efs_client_rpc_append_abandon(efs_export_id_t export_id, efs_ino_t ino,
                                  uint64_t len, const struct efs_opid_req *q,
                                  int *retired)
{
    return append_flagged(export_id, ino, len, EFS_APPEND_ABANDON, q, retired);
}

/* K137 fence of a refused reserve: *retired = 2 when a copy had applied and
 * was kept (replay the identity), 1 when one was retired as a hole. */
int efs_client_rpc_append_fence(efs_export_id_t export_id, efs_ino_t ino,
                                uint64_t len, const struct efs_opid_req *q,
                                int *retired)
{
    return append_flagged(export_id, ino, len, EFS_APPEND_ABANDON | EFS_APPEND_KEEP,
                          q, retired);
}

/* K137: OK = a reserve of len would not be refused for a foreign OPEN now;
 * FOREIGN_OPEN = it would. Nothing is written under q. */
int efs_client_rpc_append_probe(efs_export_id_t export_id, efs_ino_t ino,
                                uint64_t len, const struct efs_opid_req *q)
{
    return append_flagged(export_id, ino, len, EFS_APPEND_PROBE, q, NULL);
}

int efs_client_rpc_hold(efs_export_id_t export_id, efs_ino_t ino, int open,
                        uint64_t owner)
{
    uint8_t buf[sizeof(struct efs_msg_inode_hold)+EFS_OPID_WIRE_LEN];
    struct efs_msg_inode_hold *req=(struct efs_msg_inode_hold *)buf;
    struct efs_opid_req q;
    int slot=opid_begin(&q);
    if(slot<0)return EFS_ERR_BUSY;
    int rc;
    opid_refresh_ack(&q);
    memset(buf,0,sizeof(buf));
    req->export_id=export_id;req->ino=ino;req->flags=open?1u:0u;
    req->owner=owner?owner:g_client.flock_token;
    opid_suffix(buf,sizeof(*req),&q);
    struct efs_msg_inode_reply reply;
    rc=rpc_send_recv_admitted(efs_kv_inode_shard(ino),&q.id,EFS_MSG_INODE_HOLD,
                              buf,sizeof(buf),EFS_MSG_INODE_HOLD_REPLY,&reply,
                              sizeof(reply),0,NULL);
    opid_end(slot);
    return rc==EFS_OK?rpc_status_to_efs(reply.status):rc;
}

int efs_client_wait_submit_rpc(void *ctx,const struct efs_client_wait_request *r,
                                  int cancel,int *known)
{
    (void)ctx;
    if(!r || !known || cancel<0 || cancel>1 || (cancel && !(r->op&EFS_FLOCK_WAIT)))return EFS_ERR_INVAL;
    *known=0;
    uint8_t buf[sizeof(struct efs_msg_inode_flock)+EFS_FLOCK_RANGE_LEN+EFS_FLOCK_ORDER_LEN+
                EFS_OPID_WIRE_LEN+EFS_FLOCK_WAIT_EXTRA_LEN];
    struct efs_msg_inode_flock req;memset(&req,0,sizeof(req));
    req.export_id=r->export_id;req.ino=r->ino;req.op=r->op|EFS_FLOCK_RETAINED;req.owner=r->owner;
    memcpy(buf,&req,sizeof(req));uint8_t *tail=buf+sizeof(req);
    memcpy(tail,&r->start,8);memcpy(tail+8,&r->end,8);
    memcpy(tail+16,&r->order,EFS_FLOCK_ORDER_LEN);tail+=EFS_FLOCK_ORDER_LEN;
    efs_opid_req_pack(&r->q,tail+16);memcpy(tail+16+EFS_OPID_WIRE_LEN,&r->generation,8);
    tail[16+EFS_OPID_WIRE_LEN+8]=cancel?EFS_FLOCK_WAIT_CANCEL:EFS_FLOCK_WAIT_SUBMIT;
    struct efs_msg_inode_reply reply={0};
    int rc=rpc_send_recv_admitted(efs_kv_inode_shard(r->ino),&r->q.id,
          EFS_MSG_INODE_FLOCK,buf,sizeof(buf),EFS_MSG_INODE_FLOCK_REPLY,
          &reply,sizeof(reply),0,NULL);
    if(rc==EFS_OK) {
        rc=rpc_status_to_efs(reply.status);
        if(reply.inode.nlink>EFS_FLOCK_WAIT_KNOWN)return EFS_ERR_PROTO;
        if(reply.inode.nlink==EFS_FLOCK_WAIT_KNOWN) {
            if(reply.inode.ino!=r->q.id.seq || reply.inode.generation!=r->generation)
                return EFS_ERR_PROTO;
            *known=1;return rc;
        }
    }
    /* A completed global revocation also proves this identity can never
     * grant later. Querying it never initiates or infers session fencing. */
    if((rc==EFS_ERR_STALE || rc==EFS_ERR_FENCED || rc==EFS_ERR_NOT_FOUND) &&
       !efs_client_rpc_past_deadline()) {
        int revoked=0;
        if(efs_client_rpc_identity_revoked(&r->q.id,&revoked)==EFS_OK && revoked) {
            *known=1;return EFS_ERR_STALE;
        }
    }
    return rc;
}

/* K228: the answer to the cancel is the blocked SUBMIT's own (the stored AGAIN, or the grant that won the race); this
 * call's result is not looked at. r is a private copy of the request. */
int efs_client_wait_interrupt(const struct efs_client_wait_request *r)
{
    int known=0;
    if(!r || !(r->op&EFS_FLOCK_WAIT))return EFS_ERR_INVAL;
    return efs_client_wait_submit_rpc(NULL,r,1,&known);
}

int efs_client_rpc_flock(efs_export_id_t export_id, efs_ino_t ino, uint32_t op,
                         uint64_t owner)
{
    return efs_client_rpc_flock_range(export_id, ino, op, owner, 0, 0, NULL);
}

int efs_client_rpc_flock_range(efs_export_id_t export_id, efs_ino_t ino,
                               uint32_t op, uint64_t owner, uint64_t start,
                               uint64_t end, struct efs_msg_inode_reply *reply_out)
{
    return efs_client_rpc_flock_ordered(export_id, ino, op, owner, start, end, NULL, reply_out);
}

_Static_assert(sizeof(struct efs_lock_order)==EFS_FLOCK_ORDER_LEN,"the wire order block is struct efs_lock_order");

int efs_client_rpc_flock_ordered(efs_export_id_t export_id, efs_ino_t ino,
                                 uint32_t op, uint64_t owner, uint64_t start,
                                 uint64_t end, const struct efs_lock_order *order,
                                 struct efs_msg_inode_reply *reply_out)
{
    uint8_t buf[sizeof(struct efs_msg_inode_flock) + EFS_FLOCK_RANGE_LEN + EFS_FLOCK_ORDER_LEN + EFS_OPID_WIRE_LEN];
    struct efs_msg_inode_flock *req = (struct efs_msg_inode_flock *)buf;
    struct efs_msg_inode_reply r;
    uint32_t slen = sizeof(*req);
    int rc;

    /* Blocking callers must retain a request owner; this stateless API is
     * only for nonblocking mutation and GETLK. */
    if(op&EFS_FLOCK_WAIT)return EFS_ERR_INVAL;
    if(plock_release_fault(op))return EFS_ERR_NET;
    struct efs_opid identity;
    struct efs_opid_req q;
    int slot=-1;
    if(!(op&(EFS_FLOCK_GETLK|EFS_FLOCK_WAIT))) {
        slot=opid_begin(&q);if(slot<0)return EFS_ERR_BUSY;
        opid_refresh_ack(&q);identity=q.id;
    } else {
        rc=efs_client_publication_id(1,&identity);
        if(rc!=EFS_OK)return rc;
    }
    memset(buf, 0, sizeof(buf));
    req->export_id = export_id;
    req->ino = ino;
    req->op = op;
    req->owner = owner;
    /* Always send the half-open range. [0,0] is not a lock (host
     * rejects start>=end); treat that as whole-file. Skipping the
     * suffix used to default [0,~0] on the server — same for flock,
     * but a botched FCNTL [0,0] then looked like a whole-file lock. */
    if (start == 0 && end == 0)
        end = ~(uint64_t)0;
    memcpy(buf + sizeof(*req), &start, 8);
    memcpy(buf + sizeof(*req) + 8, &end, 8);
    slen += EFS_FLOCK_RANGE_LEN;
    if(!(op & EFS_FLOCK_GETLK)) {
        if(order && (order->pad || order->nexc > EFS_LOCK_EXC_MAX)){if(slot>=0)opid_end(slot);return EFS_ERR_INVAL;}
        if(order)memcpy(buf + slen, order, EFS_FLOCK_ORDER_LEN);
        slen += EFS_FLOCK_ORDER_LEN;
    }
    if(slot>=0)slen=opid_suffix(buf,slen,&q);
    else {
        memcpy(buf+slen,identity.client_uuid,EFS_OPID_UUID_LEN);
        memcpy(buf+slen+EFS_OPID_UUID_LEN,&identity.session_epoch,4);
        slen += EFS_SESS_WIRE_LEN;
    }
    /* GETLK is a leader read: it carries the identity but needs no
     * admission. Every grant and release is session-checked. */
    rc = (op & EFS_FLOCK_GETLK)
             ? rpc_send_recv_owner(ino, EFS_MSG_INODE_FLOCK, buf, slen,
                                   EFS_MSG_INODE_FLOCK_REPLY, &r, sizeof(r))
             : rpc_send_recv_admitted(efs_kv_inode_shard(ino), &identity,
                                      EFS_MSG_INODE_FLOCK, buf, slen,
                                      EFS_MSG_INODE_FLOCK_REPLY, &r, sizeof(r),
                                      0, NULL);
    if(slot>=0)opid_end(slot);
    if (rc != EFS_OK)
        return rc;
    if (reply_out)
        *reply_out = r;
    return rpc_status_to_efs(r.status);
}

int efs_client_rpc_link(efs_export_id_t export_id, efs_ino_t src_ino,
                        efs_ino_t new_parent, const char *new_name,
                        struct efs_inode *out)
{
    /* W143: read once, per-op path. Any thread may be first: the static is
     * read and set atomically and the function uses its local copy (TSan). */
    static int env_opid_verbose_s = -1;
    int env_opid_verbose = __atomic_load_n(&env_opid_verbose_s, __ATOMIC_ACQUIRE);
    if (env_opid_verbose < 0) {
        env_opid_verbose = getenv("EFS_OPID_TRACE_VERBOSE") != NULL;
        __atomic_store_n(&env_opid_verbose_s, env_opid_verbose, __ATOMIC_RELEASE);
    }
    uint8_t buf[sizeof(struct efs_msg_inode_link) + EFS_OPID_WIRE_LEN];
    struct efs_msg_inode_link *req = (struct efs_msg_inode_link *)buf;
    struct efs_opid_req q;
    uint32_t slen;
    int slot;

    vic_mut(src_ino); /* K126: the link count of the source moves */
    memset(buf, 0, sizeof(buf));
    req->export_id = export_id;
    req->src_ino = src_ino;
    req->new_parent = new_parent;
    if (new_name)
        strncpy(req->new_name, new_name, EFS_MAX_NAME - 1);
    slot = opid_begin(&q);
    if (slot < 0)
        return EFS_ERR_BUSY;
    if(env_opid_verbose)
        fprintf(stderr,"opid-owner: seq=%llu kind=LINK ino=%llu parent=%llu name=%s\n",
            (unsigned long long)q.id.seq,(unsigned long long)src_ino,
            (unsigned long long)new_parent,new_name?new_name:"");
    slen = opid_suffix(buf, sizeof(*req), &q);
    struct efs_msg_inode_reply r;
    int rc = rpc_send_recv_owner(new_parent, EFS_MSG_INODE_LINK, buf, slen,
                                 EFS_MSG_INODE_LINK_REPLY, &r, sizeof(r));
    opid_end(slot);
    if (rc != EFS_OK)
        return rc;
    if (r.status != EFS_INODE_RPC_OK)
        return rpc_status_to_efs(r.status);
    if (out)
        *out = r.inode;
    return EFS_OK;
}


void efs_client_rpc_set_deadline_ms(uint64_t mono_ms)
{
    efs_net_set_deadline_ms(mono_ms);
}

uint64_t efs_client_rpc_deadline_ms(void)
{
    return efs_net_deadline_ms();
}

static int rpc_past_deadline(void)
{
    struct timespec ts;
    uint64_t now;

    uint64_t deadline = efs_net_deadline_ms();
    if (!deadline)
        return 0;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    now = (uint64_t)ts.tv_sec * 1000ull + (uint64_t)ts.tv_nsec / 1000000ull;
    return now >= deadline;
}

int efs_client_rpc_past_deadline(void)
{
    /* K465: inside a request a killed caller's time is up: its RPCs already send nothing, so a retry loop above them
     * that looked only at the clock would spin to the deadline. */
    return rpc_past_deadline() || (efs_request_end_ms() && efs_wait_cancelled());
}

int efs_client_rpc_too_late(uint64_t *left_ms)
{
    uint64_t deadline = efs_client_rpc_deadline_ms(), now = efs_wait_now_ms();
    *left_ms = deadline > now ? deadline - now : 0;
    return deadline && *left_ms < EFS_RPC_ANSWER_MS;
}

/* rpc_send_recv_shard with the dual-host picker (raft mode reports). Same
 * NOT_PRIMARY hint-following; BUSY backs off and retries. recv_ms > 0
 * bounds the reply wait for this call instead of the conn's 30 s
 * default: a REPORT's service time grows with its record count, and a
 * recv timeout on a request the server is still executing re-sends the
 * whole request (Oct 1 2026: 8 × 20 GiB close REPORTs, attempts=6,
 * 116 s). */
static int rpc_send_recv_dual_once(uint8_t type, const void *req, uint32_t req_len,
                                   uint8_t expect, void *reply, uint32_t reply_len,
                                   int recv_ms)
{
#if EFS_FAULTS
    if (rpc_fault_cut("EFS_FAULT_CLIENT_CUT_FILE"))
        return EFS_ERR_NET;
#endif
    rpc_tl_sent = 0;
    rpc_tl_lost = 0;
    if (rpc_type_mutates(type, req, req_len)) {
        int ready = efs_client_session_check();
        if (ready != EFS_OK)
            return ready;
    }
    efs_node_id_t target = 0;
    efs_node_id_t skip = rpc_tl_avoid;
    efs_node_id_t lost = 0; /* K497: the member of the last try, if its connection closed */
    int saw_busy = 0;
    efs_node_id_t busy_nid = 0; /* K395: the member of the current hintless-BUSY run */
    unsigned busy_run = 0;
    struct rpc_busy_skip gone = {0};
    int deadline_bounded = efs_client_rpc_bounded();
    struct efs_wait w __attribute__((cleanup(efs_wait_done)));
    efs_wait_begin(&w);
    int attempt = 0, tried = 0;
    unsigned last_status = 255;
    int prof = rpc_prof_enabled();
    unsigned long long t_start = rpc_prof_now_us();
    union { struct efs_msg_inode_create create; struct efs_msg_inode_unlink unlink;
            struct efs_msg_inode_link link; struct efs_msg_inode_rename_at rename; } mutation;
    uint8_t create_retry[sizeof(mutation)+EFS_OPID_WIRE_LEN];
    int identified_create=(type==EFS_MSG_INODE_CREATE && req_len==sizeof(mutation.create)+EFS_OPID_WIRE_LEN) ||
        (type==EFS_MSG_INODE_UNLINK && req_len==sizeof(mutation.unlink)+EFS_OPID_WIRE_LEN) ||
        (type==EFS_MSG_INODE_LINK && req_len==sizeof(mutation.link)+EFS_OPID_WIRE_LEN) ||
        (type==EFS_MSG_INODE_RENAME_AT && req_len==sizeof(mutation.rename)+EFS_OPID_WIRE_LEN);
    if (identified_create) { memcpy(create_retry,req,req_len);req=create_retry; }
    /* Preserve the caller's deadline and immutable request, not a second
     * attempt-count deadline. Deadline-less callers still get 16 tries. */
    for (; deadline_bounded || attempt < 16; attempt++) {
        if (identified_create) opid_retry_ack(create_retry,req_len);
        /* In a scope without a thread deadline no pause ends this loop. */
        if (efs_wait_current() && efs_wait_over(&w))
            goto exhausted;
        efs_node_id_t nid = 0;
        struct efs_conn *conn;
        unsigned long long t0;
        if (rpc_past_deadline())
            goto exhausted;
        tried = attempt + 1;
        t0 = prof ? rpc_prof_now_us() : 0;
        if (target != 0) {
            conn = efs_client_conn_get(target);
            nid = target;
        } else {
            conn = raft_dual_voter_conn(&nid, skip);
        }
        unsigned long long t1 = prof ? rpc_prof_now_us() : 0;
        if (!conn || efs_conn_send_msg(conn, type, req, req_len) != 0) {
            /* A failed dial sent no copy: it leaves the count as it was. */
            int again = conn && nid == lost;
            if (conn) {
                lost = nid;
                efs_client_conn_drop(nid, conn);
            }
            if (deadline_bounded || attempt + 1 < 16) {
                /* A redirect is only a routing hint. If its endpoint is
                 * lost, every command (including MKDIR) must try another
                 * dual voter with the same request identity and deadline.
                 * Otherwise one closed connection is repeated at the same
                 * member, whose receipt answers a lost REPORT reply; a second
                 * in a row leaves it (K497: an unformed member closes every
                 * time). */
                if (target || again) {
                    target = 0; skip = nid;
                    rpc_busy_skip_ends(&gone, raft_group_voters(EFS_RAFT_GROUP_SHARD, (int)__atomic_load_n(&g_client.node_count, __ATOMIC_ACQUIRE)) &
                                       raft_group_voters(EFS_RAFT_GROUP_SHARD2, (int)__atomic_load_n(&g_client.node_count, __ATOMIC_ACQUIRE)), nid, &target, &skip);
                }
                if (rpc_writer_retry_pause((unsigned)attempt) != EFS_OK)
                    goto exhausted;
                continue;
            }
            return EFS_ERR_NET;
        }
        unsigned long long t2 = prof ? rpc_prof_now_us() : 0;
        if (nid && nid <= 64)
            rpc_tl_sent |= 1ull << (nid - 1);
        uint8_t rtype = 0;
        void *payload = NULL;
        uint32_t plen = 0;
        if (recv_ms > 0)
            efs_conn_set_recv_timeout(conn, recv_ms);
        unsigned long long t_recv = rpc_prof_now_us();
        /* K114 fix 3: same cut as rpc_send_recv_shard_once (a directory op with its op-id), so a halted
         * dual voter does not hold a MKDIR for the 30 s default, nor a REPORT its publication slot (K106).
         * Not when this call sets a bound under the default: the hook's probe exchange can take about 6 s,
         * which a shorter caller bound must not wait for. A REPORT's bound is the default or more. */
        if ((recv_ms == 0 || recv_ms >= EFS_IO_TIMEOUT_MS) && rpc_reply_wait_cut(type, req, req_len))
            efs_client_conn_await_reply(nid, conn);
        int rc = efs_conn_recv_msg(conn, &rtype, &payload, &plen);
        unsigned long long t3 = prof ? rpc_prof_now_us() : 0;
        if (rc != 0) {
            char ident[64];
            free(payload);
            rpc_tl_lost++;
            int cut = efs_client_conn_was_cut(nid, conn); /* the drop frees the slot */
            efs_client_conn_drop(nid, conn);
            if (deadline_bounded || attempt + 1 < 16) {
                /* recv_ms is the configured bound and wait_ms what this
                 * receive waited; cut= says what ended it: the call's
                 * deadline (a sync REPORT's 8 s budget), the bound, or the
                 * connection. A11 finding 2 read recv_ms=30001 on a receive
                 * the 8 s budget had cut. */
                int bound = recv_ms > 0 ? recv_ms : EFS_IO_TIMEOUT_MS;
                unsigned long long waited = (rpc_prof_now_us() - t_recv) / 1000ull;
                /* As the send branch above. A wait that was cut, or ran into its bound or the
                 * deadline, is not a close: that member may still run it. */
                int closed = !cut && !rpc_past_deadline() && waited + 50u < (unsigned long long)bound;
                int again = closed && nid == lost;
                lost = closed ? nid : 0;
                if (target || again) {
                    target = 0; skip = nid;
                    rpc_busy_skip_ends(&gone, raft_group_voters(EFS_RAFT_GROUP_SHARD, (int)__atomic_load_n(&g_client.node_count, __ATOMIC_ACQUIRE)) &
                                       raft_group_voters(EFS_RAFT_GROUP_SHARD2, (int)__atomic_load_n(&g_client.node_count, __ATOMIC_ACQUIRE)), nid, &target, &skip);
                }
                fprintf(stderr, "inode-rpc: retry type=%u attempt=%d why=recv rc=%d "
                        "req_len=%u recv_ms=%d wait_ms=%llu cut=%s nid=%u id=%s\n",
                        type, attempt, rc, req_len, bound, waited,
                        rpc_past_deadline() ? "deadline" :
                        waited + 50u >= (unsigned long long)bound ? "bound" : "conn", nid,
                        rpc_req_ident(type, req, req_len, ident, sizeof(ident)));
                if (rpc_writer_retry_pause((unsigned)attempt) != EFS_OK)
                    goto exhausted;
                continue;
            }
            return EFS_ERR_NET;
        }
        if (recv_ms > 0)
            efs_conn_set_recv_timeout(conn, 0); /* pooled conn: default again */
        efs_client_conn_release(nid, conn);
        lost = 0;
        if (efs_client_rpc_past_deadline()) {
            free(payload);
            rpc_tl_lost++; /* a reply arrived too late to be used */
            goto exhausted;
        }
        if (rtype != expect || plen < reply_len) {
            fprintf(stderr, "inode-rpc: proto type=%u rtype=%u plen=%u "
                    "reply_len=%u nid=%u\n",
                    type, rtype, plen, reply_len, nid);
            free(payload);
            return EFS_ERR_PROTO;
        }
        memcpy(reply, payload, reply_len);
        free(payload);
        struct efs_msg_inode_reply *r = reply;
        last_status = r->status;
        if (r->status == EFS_INODE_RPC_NOT_PRIMARY && r->uncached && efs_msg_stop_cut_marked(type)) {
            rpc_tl_cut = 1;
            rpc_tl_lost++; /* as a lost reply: the same-identity resolve may still settle it */
        }
        rpc_tl_answer_nid = nid;
        rpc_tl_answer_status = r->status;
        if (r->status == EFS_INODE_RPC_BUSY) {
            saw_busy = 1;
            /* REPORT retries carry one immutable publication identity. A
             * live coordinator's BUSY is not evidence of a failed peer:
             * switching coordinators just adds redirects and receipt joins.
             * Keep it until a network failure or NOT_PRIMARY says otherwise.
             * Backoff, attempt cap and the caller's deadline are unchanged. */
            if (r->primary_id == 0) {
                busy_run = nid == busy_nid ? busy_run + 1 : 1;
                busy_nid = nid;
            } else {
                busy_run = 0;
                busy_nid = 0;
            }
            if (busy_run >= RPC_BUSY_MOVE_N) {
                /* K395: N hintless BUSYs in a row: the call skips this member from here on. */
                busy_run = 0;
                busy_nid = 0;
                target = 0;
                skip = nid;
                gone = (struct rpc_busy_skip){nid, 0};
            } else if (r->primary_id == 0 && type != EFS_MSG_REPORT_CHUNKS) {
                target = 0; /* same member again until N */
            } else {
                target = type == EFS_MSG_REPORT_CHUNKS ? nid : 0;
                skip = target ? 0 : nid;
            }
            unsigned long long sleep_start = rpc_prof_now_us();
            if ((!deadline_bounded && attempt == 15) || rpc_writer_retry_pause((unsigned)attempt) != EFS_OK)
                goto exhausted;
            unsigned long long sleep_us = rpc_prof_now_us() - sleep_start;
            rpc_prof_add(type, t1 - t0, t2 - t1, t3 - t2, sleep_us);
            continue;
        }
        if (r->status == EFS_INODE_RPC_STALE && stale_retryable(type) && !(stale_to_caller(type) && !stale_names_other(r->primary_id, nid))) {
            /* PREPARE can report the participant leader whose canonical
             * version disagreed with this replica. Re-reading repeatedly on
             * the same coordinator cannot resolve that replica-local drift. */
            target = r->primary_id && r->primary_id <= EFS_MAX_NODES &&
                     r->primary_id != nid ? r->primary_id : 0;
            skip = target ? 0 : nid;
            /* See rpc_send_recv_shard: a directory-op txn that lost a
             * dentry / witness race committed nothing; re-run it.
             * REPORT_CHUNKS owns its STALE (W1). */
            saw_busy = 1;
            unsigned long long sleep_start = rpc_prof_now_us();
            if ((!deadline_bounded && attempt == 15) || rpc_writer_retry_pause((unsigned)attempt) != EFS_OK)
                goto exhausted;
            unsigned long long sleep_us = rpc_prof_now_us() - sleep_start;
            rpc_prof_add(type, t1 - t0, t2 - t1, t3 - t2, sleep_us);
            continue;
        }
        if (r->status != EFS_INODE_RPC_NOT_PRIMARY) {
            rpc_prof_add(type, t1 - t0, t2 - t1, t3 - t2, 0);
            rpc_note_ok(EFS_RAFT_GROUP_SHARD, nid);
            rpc_note_ok(EFS_RAFT_GROUP_SHARD2, nid);
            rpc_note_slow_ok(type, attempt, saw_busy, r->status, t_start);
            efs_request_end_renew();
            return EFS_OK;
        }
        if (r->primary_id == 0 || r->primary_id == nid) {
            /* Hintless NOT_PRIMARY = election in progress; transient,
             * back off like BUSY (see rpc_send_recv_shard). */
            unsigned long long sleep_start = rpc_prof_now_us();
            saw_busy = 1;
            target = 0;
            skip = nid; /* the re-pick must not land on the member that just refused */
            rpc_busy_skip_ends(&gone, raft_group_voters(EFS_RAFT_GROUP_SHARD, (int)__atomic_load_n(&g_client.node_count, __ATOMIC_ACQUIRE)) &
                               raft_group_voters(EFS_RAFT_GROUP_SHARD2, (int)__atomic_load_n(&g_client.node_count, __ATOMIC_ACQUIRE)), nid, &target, &skip);
            if ((!deadline_bounded && attempt == 15) || rpc_writer_retry_pause((unsigned)attempt) != EFS_OK)
                goto exhausted;
            unsigned long long sleep_us = rpc_prof_now_us() - sleep_start;
            rpc_prof_add(type, t1 - t0, t2 - t1, t3 - t2, sleep_us);
            continue;
        }
        rpc_prof_add(type, t1 - t0, t2 - t1, t3 - t2, 0);
        target = r->primary_id;
        if (rpc_writer_retry_pause((unsigned)attempt) != EFS_OK)
            goto exhausted;
    }
exhausted:
    {
        char ident[64];
        int expired = efs_client_rpc_past_deadline();
        int stalled = !expired && deadline_bounded && efs_wait_over(&w);
        fprintf(stderr, "inode-rpc: retry-stop type=%u attempts=%d reason=%s "
                "last_status=%u elapsed_ms=%llu deadline_ms=%llu id=%s\n",
                type, tried, expired ? "deadline" :
                stalled ? "no-progress" : "attempt-cap",
                last_status, (rpc_prof_now_us() - t_start) / 1000ull,
                (unsigned long long)efs_client_rpc_deadline_ms(),
                rpc_req_ident(type, req, req_len, ident, sizeof(ident)));
        return saw_busy || expired || stalled ? EFS_ERR_BUSY : EFS_ERR_NOT_PRIMARY;
    }
}

static int rpc_send_recv_dual(uint8_t type, const void *req, uint32_t req_len,
                              uint8_t expect, void *reply, uint32_t reply_len,
                              int recv_ms)
{
    rpc_tl_cut = 0;
    int rc = rpc_send_recv_dual_once(type, req, req_len, expect, reply, reply_len, recv_ms);
    rc = rpc_resolve_identified(1, 0, type, req, req_len, expect, reply, reply_len, 0,
                                NULL, recv_ms, rc);
    return rpc_cut_end(type, req, req_len, reply, rc);
}

uint64_t efs_client_rpc_last_sent(void)
{
    return rpc_tl_sent;
}

/* K237: the member (0: none yet) and the status of the last reply this thread took from a member. */
void efs_client_rpc_last_answer(uint32_t *nid, uint32_t *status)
{
    *nid = rpc_tl_answer_nid;
    *status = rpc_tl_answer_status;
}

/* One member's turn in a lookup; then the next is asked. */
#define EFS_RECEIPT_TURN_MS 2000

/* W155: ask nid for its receipt of an earlier REPORT (EFS_REPORT_F_RECEIPT).
 * Runs nothing on the host. EFS_OK and *out filled when nid answered.
 * K171: over TCP, an answer that has not begun within its turn leaves the
 * connection in *held; a later call looks at it without waiting and sends
 * nothing. The caller drops what is left.
 * shortcut: over RDMA there is nothing to poll, so the connection is dropped and
 * the next pass asks again: a member always slower than its turn is never
 * heard there. */
static int rpc_report_receipt_query(efs_node_id_t nid, const struct efs_opid *session,
                                    const struct efs_report_pubid *pubid,
                                    struct efs_msg_report_receipt_reply *out,
                                    struct efs_conn **held)
{
    uint8_t buf[sizeof(struct efs_msg_report_chunks) + EFS_REPORT_PUBID_LEN +
                EFS_REPORT_SESSION_LEN];
    struct efs_msg_report_chunks *hdr = (struct efs_msg_report_chunks *)buf;
    struct efs_conn *conn = *held;
    uint8_t rtype = 0;
    void *payload = NULL;
    uint32_t plen = 0;
    int turn = 0, rc;

    *held = NULL;
    if (!conn) {
        memset(buf, 0, sizeof(buf));
        hdr->export_id = g_client.export_id;
        hdr->sync = EFS_REPORT_F_SESSION | EFS_REPORT_F_PUBID | EFS_REPORT_F_RECEIPT;
        efs_report_pubid_pack(buf + sizeof(*hdr), pubid);
        efs_report_session_pack(buf + sizeof(*hdr) + EFS_REPORT_PUBID_LEN, session);
        conn = efs_client_conn_get(nid);
        if (!conn)
            return EFS_ERR_NET;
        if (efs_conn_send_msg(conn, EFS_MSG_REPORT_CHUNKS, buf, sizeof(buf)) != 0) {
            efs_client_conn_drop(nid, conn);
            return EFS_ERR_NET;
        }
        turn = EFS_RECEIPT_TURN_MS;
    }
    if (!conn->rc) {
        /* Wait for the answer to begin: a receive that timed out inside a
         * frame cannot be taken up again. */
        struct pollfd p = {.fd = conn->fd, .events = POLLIN};
        uint64_t deadline = efs_client_rpc_deadline_ms(), now = rpc_prof_now_us() / 1000ull;
        if (turn && deadline && deadline < now + (uint64_t)turn)
            turn = deadline > now ? (int)(deadline - now) : 0;
        if (poll(&p, 1, turn) <= 0) {
            *held = conn;
            return EFS_ERR_NET;
        }
    }
    efs_conn_set_recv_timeout(conn, EFS_RECEIPT_TURN_MS);
    rc = efs_conn_recv_msg(conn, &rtype, &payload, &plen);
    if (rc != 0) {
        free(payload);
        efs_client_conn_drop(nid, conn);
        return EFS_ERR_NET;
    }
    efs_conn_set_recv_timeout(conn, 0);
    efs_client_conn_release(nid, conn);
    if (rtype != EFS_MSG_REPORT_CHUNKS_REPLY || plen < sizeof(*out)) {
        free(payload);
        return EFS_ERR_PROTO;
    }
    memcpy(out, payload, sizeof(*out));
    free(payload);
    return out->rpc.status == EFS_INODE_RPC_OK ? EFS_OK : rpc_status_to_efs(out->rpc.status);
}

/* REPORT rcs that say nothing definite about the request. */
static int report_rc_transient(int rc)
{
    return rc == EFS_ERR_NET || rc == EFS_ERR_BUSY || rc == EFS_ERR_NO_QUORUM ||
           rc == EFS_ERR_NOT_PRIMARY || rc == EFS_ERR_NOT_FOUND;
}

__thread struct efs_unknown_report efs_last_unknown_report;
__thread int efs_capture_shared_report;

int efs_client_rpc_report_resolve(efs_export_id_t export_id,
                                  const struct efs_chunk_rec *recs, uint32_t count,
                                  const struct efs_ino_size_rec *irecs,
                                  uint32_t ino_count, int sync,
                                  const struct efs_report_pubid *pubid, uint64_t sent,
                                  int rc, efs_ino_t ino)
{
    struct efs_opid session;
    struct efs_receipt_key key;
    char ident[64];
    /* K171: in a wait scope the lookup has its own bound B, cut by the
     * caller's end; without one, the 8 s inside the caller's deadline. */
    const int scoped = efs_wait_current() && efs_client_rpc_bounded();
    uint64_t bound = scoped ? EFS_WAIT_B_MS : rpc_resolve_ms(), previous, start, end;
    struct efs_wait w __attribute__((cleanup(efs_wait_done))) = {0};
    struct efs_step step;
    struct efs_conn *held[64] = {0}; /* queries not answered yet */
    unsigned queries = 0, resends = 0, pass = 0;
    const char *outcome = "unknown", *why_over = "no";
    efs_node_id_t from = 0;
    int first = rc, last_asked = 0, last_none = 0;
    struct efs_msg_report_receipt_reply partial;
    char stuck[192] = "";

    if (!pubid || !sent || !bound || !report_rc_transient(rc))
        return rc;
    if (efs_client_publication_id(1, &session) != EFS_OK ||
        !efs_report_session_valid(&session))
        return rc;
    memset(&key, 0, sizeof(key));
    memset(&partial, 0, sizeof(partial));
    memcpy(key.uuid, session.client_uuid, sizeof(key.uuid));
    key.epoch = session.session_epoch;
    key.mint_ns = pubid->mint_ns;
    key.seq = pubid->seq;
    efs_receipt_key_format(&key, ident, sizeof(ident));
    previous = efs_client_rpc_deadline_ms();
    start = rpc_prof_now_us() / 1000ull;
    end = start + bound;
    if (previous && previous < end)
        end = previous;
    if (scoped) {
        efs_wait_begin(&w);
        end = efs_wait_until(&w, NULL);
        /* Whoever waits behind this REPORT waits out the lookup. */
        efs_step_begin(&step, EFS_WAIT_B_MS);
    }
    fprintf(stderr, "report-resolve id=%s ino=%llu recs=%u rc=%d sent=%llx: outcome not "
            "known; same-identity lookup for %llu ms\n", ident, (unsigned long long)ino,
            count, rc, (unsigned long long)sent, (unsigned long long)bound);
    for (;;) {
        int pending = 0, none = 0, asked = 0;
        /* Past the end, or with the operation cancelled (K171: a pending
         * SIGKILL), only the queries still unanswered are looked at: an
         * answer that has arrived counts. */
        const int over = rpc_prof_now_us() / 1000ull >= end || efs_wait_cancelled();
        why_over = !over ? "no" : efs_wait_cancelled() ? "signal" : "deadline";
        efs_node_id_t silent = 0;

        efs_client_rpc_set_deadline_ms(over ? 0 : end);

        for (efs_node_id_t nid = 1; nid <= 64 && nid <= __atomic_load_n(&g_client.node_count, __ATOMIC_ACQUIRE); nid++) {
            struct efs_msg_report_receipt_reply rr;

            if (!(sent & (1ull << (nid - 1))) || (over && !held[nid - 1]))
                continue;
            asked++;
            queries += !held[nid - 1];
            if (rpc_report_receipt_query(nid, &session, pubid, &rr, &held[nid - 1]) != EFS_OK) {
                silent = nid;
                continue;
            }
            if (rr.state == EFS_RECEIPT_STATE_PENDING) {
                pending = 1;
            } else if (rr.state == EFS_RECEIPT_STATE_DONE) {
                if (rr.outcome == EFS_RECEIPT_OUT_APPLIED) {
                    rc = EFS_OK;
                    outcome = "applied";
                    from = nid;
                    goto done;
                }
                if (rr.outcome == EFS_RECEIPT_OUT_PARTIAL) {
                    rc = EFS_ERR_STALE;
                    outcome = "partial";
                    from = nid;
                    partial = rr;
                    goto done;
                }
                if (rr.outcome == EFS_RECEIPT_OUT_NONE)
                    none++;
            }
        }
        if (over)
            break;
        last_asked = asked;
        last_none = none;
        if (!pending) {
            /* Nothing proves it applied: send the same identity again. A
             * host that applied it answers from its receipt or skips the
             * committed records; one that did not runs it now. */
            resends++;
            rpc_tl_avoid = silent;
            rc = efs_client_rpc_report_dirty_pub(export_id, recs, count, irecs, ino_count,
                                                 sync, pubid);
            rpc_tl_avoid = 0;
            sent |= rpc_tl_sent;
            if (rc == EFS_OK) {
                outcome = "resent";
                goto done;
            }
            if (!report_rc_transient(rc)) {
                outcome = "answered"; /* a definite verdict, e.g. STALE */
                goto done;
            }
        }
        if (rpc_writer_retry_pause(pass < 3 ? pass : 3) != EFS_OK)
            end = 0;
        pass++;
    }
done:
    for (unsigned i = 0; i < 64; i++)
        if (held[i])
            efs_client_conn_drop((efs_node_id_t)(i + 1), held[i]);
    efs_client_rpc_set_deadline_ms(previous);
    if (scoped && rc == EFS_OK)
        efs_step_progress(&step);
    else if (scoped)
        efs_step_end(&step);
    if (rc == EFS_OK)
        efs_client_stripes_published(recs, count);
    /* K38: name the record that stayed behind (the host's first CAS loser,
     * with this REPORT's object for it), so the error is traceable from
     * this line alone. */
    if (!strcmp(outcome, "partial")) {
        uint64_t gen = 0;
        for (uint32_t i = 0; i < count && partial.stale_ino; i++)
            if (recs[i].ino == partial.stale_ino && recs[i].chunk_index == partial.stale_ci)
                gen = recs[i].chunk_generation;
        if (partial.stale_ino)
            snprintf(stuck, sizeof(stuck), " stuck=%llu:%u gen=%llx span=%u+%u base=%llx "
                     "committed=%llx why=%.*s", (unsigned long long)partial.stale_ino,
                     partial.stale_ci, (unsigned long long)gen, partial.stale_span_off,
                     partial.stale_span_len, (unsigned long long)partial.stale_want,
                     (unsigned long long)partial.stale_have,
                     (int)strnlen(partial.stale_why, sizeof(partial.stale_why)),
                     partial.stale_why);
        else
            snprintf(stuck, sizeof(stuck), " stuck=unrecorded (an apply-time CAS loser)");
    }
    /* none=a/b: of the b hosts asked last, a held a receipt saying nothing
     * was proposed. That is not proof (a host can restart or evict), so an
     * unresolved request stays unknown. */
    fprintf(stderr, "report-resolve id=%s ino=%llu outcome=%s rc=%d first_rc=%d from=%u "
            "queries=%u resends=%u none=%d/%d ms=%llu over=%s%s%s\n", ident, (unsigned long long)ino,
            outcome, rc, first, from, queries, resends, last_none, last_asked,
            (unsigned long long)(rpc_prof_now_us() / 1000ull - start), why_over, stuck,
            strcmp(outcome, "unknown") ? "" : " -> EIO, outcome unknown after the bound");
    if (!strcmp(outcome, "unknown")) {
        /* The optional last-close shortcut applies only to a single owned
         * object, without append-settlement obligations or other files. */
        if (sync && ino && count == 1 && recs[0].ino == ino &&
            recs[0].file_generation && (recs[0].delegation_grant || (efs_capture_shared_report && !recs[0].delta_len)) &&
            ino_count == 1 && irecs[0].ino == ino && !irecs[0].owed_end)
            efs_last_unknown_report = (struct efs_unknown_report){
                ino, recs[0].file_generation, recs[0].delegation_grant, session, *pubid,
                recs[0].chunk_generation, recs[0].put_seq, recs[0].chunk_index, 0
            };
        return EFS_ERR_IO;
    }
    return rc;
}

#if EFS_FAULTS
/* Private EOF-contract fault: omit one size record after valid construction.
 * File contains OMIT_SIZE <ino>; OFF or a missing file disables it. */
static uint64_t report_fault_omit_size(void)
{
    const char *path = getenv("EFS_FAULT_REPORT_SIZE_FILE");
    unsigned long long ino = 0;
    if (!path || !*path) return 0;
    FILE *f = fopen(path, "r");
    if (!f) return 0;
    if (fscanf(f, "OMIT_SIZE %llu", &ino) != 1) ino = 0;
    fclose(f);
    return (uint64_t)ino;
}
#endif

int efs_client_rpc_report_dirty_raft(efs_export_id_t export_id,
                                     const struct efs_chunk_rec *recs,
                                     uint32_t count,
                                     const struct efs_ino_size_rec *irecs,
                                     uint32_t ino_count, int sync)
{
    return efs_client_rpc_report_dirty_pub(export_id, recs, count, irecs,
                                           ino_count, sync, NULL);
}

int efs_client_rpc_report_dirty_pub(efs_export_id_t export_id,
                                    const struct efs_chunk_rec *recs,
                                    uint32_t count,
                                    const struct efs_ino_size_rec *irecs,
                                    uint32_t ino_count, int sync,
                                    const struct efs_report_pubid *pubid)
{
    rpc_tl_sent = 0; /* W155: what this call sends, for report-resolve */
    rpc_tl_lost = 0;
    if (count == 0 && ino_count == 0 && !sync)
        return EFS_OK;
    if ((count && !recs) || (ino_count && !irecs))
        return EFS_ERR_INVAL;
    if (efs_client_rpc_past_deadline())
        return EFS_ERR_BUSY;
    size_t limit = EFS_MSG_MAX_LEN - 1u;
    size_t len = sizeof(struct efs_msg_report_chunks) + EFS_REPORT_SESSION_LEN +
                 (pubid ? EFS_REPORT_PUBID_LEN : 0u);
    /* Reject impossible counts before touching arrays or allocating. Keep
     * every subtraction in size_t and the eventual wire cast representable. */
    if (ino_count > (limit - len) / sizeof(struct efs_ino_size_rec))
        return EFS_ERR_INVAL;
    len += (size_t)ino_count * sizeof(struct efs_ino_size_rec);
    if (count > (limit - len) / offsetof(struct efs_chunk_rec, deltas))
        return EFS_ERR_INVAL;
    /* K126: after the bounds, before anything is sent */
    for (uint32_t vi = 0; recs && vi < count; vi++)
        vic_mut(recs[vi].ino);
    for (uint32_t vi = 0; irecs && vi < ino_count; vi++)
        vic_mut(irecs[vi].ino);
    uint32_t i;
    for (i = 0; i < count; i++) {
        if (!(i & 255u) && efs_client_rpc_past_deadline())
            return EFS_ERR_BUSY;
        if (recs[i].delta_base_n > EFS_CHUNK_DELTA_MAX)
            return EFS_ERR_INVAL;
        size_t bytes = efs_chunk_rec_wire_size(&recs[i]);
        if (bytes > limit - len)
            return EFS_ERR_INVAL;
        len += bytes;
    }
    struct efs_opid session;
    /* Query the shared mount identity; this does not allocate/ACK an operation. */
    int identity_rc = efs_client_publication_id(1, &session);
    if (identity_rc != EFS_OK) return identity_rc;
    if (!efs_report_session_valid(&session)) return EFS_ERR_INVAL;
    uint8_t *buf = malloc(len);
    if (!buf)
        return EFS_ERR_NOMEM;
    struct efs_msg_report_chunks *hdr = (struct efs_msg_report_chunks *)buf;
    hdr->export_id = export_id;
    hdr->count = count;
    hdr->sync = (sync ? EFS_REPORT_F_SYNC : 0u) | EFS_REPORT_F_SESSION |
                (pubid ? EFS_REPORT_F_PUBID : 0u);
    hdr->ino_count = ino_count;
    uint8_t *p = buf + sizeof(*hdr);
    if (count) {
        for (i = 0; i < count; i++) {
            /* W154: a two-fragment object publishes as degraded. */
            uint32_t dgf = efs_client_degraded_flags(recs[i].ino, recs[i].chunk_index,
                                                     recs[i].chunk_generation);
            size_t n;
            if (dgf) {
                struct efs_chunk_rec stamped = recs[i];
                stamped.publish_flags |= dgf;
                n = efs_chunk_rec_pack(p, len - (size_t)(p - buf), &stamped);
            } else {
                n = efs_chunk_rec_pack(p, len - (size_t)(p - buf), &recs[i]);
            }
            if (n == 0) {
                free(buf);
                return EFS_ERR_NOMEM;
            }
            p += n;
        }
    }
#if EFS_FAULTS
    uint64_t omit = report_fault_omit_size();
    hdr->ino_count = 0;
    for (i = 0; i < ino_count; i++) {
        if (omit && irecs[i].ino == omit) continue;
        memcpy(p, &irecs[i], sizeof(*irecs));
        p += sizeof(*irecs);
        hdr->ino_count++;
    }
#else
    if (ino_count)
        memcpy(p, irecs, (size_t)ino_count * sizeof(*irecs));
    p += (size_t)ino_count * sizeof(*irecs);
#endif
    if (pubid) {
        efs_report_pubid_pack(p, pubid);
        p += EFS_REPORT_PUBID_LEN;
    }
    efs_report_session_pack(p, &session);
    uint32_t wire_len = (uint32_t)(p + EFS_REPORT_SESSION_LEN - buf);
    struct efs_msg_inode_reply r;
    /* Reply wait sized to the work: the server packs, publishes and
     * waits for a Raft commit per record (13 us/rec alone, 8 concurrent
     * 160k-rec REPORTs went past 30 s). 0.5 ms per record on top of the
     * default; D24's periodic REPORT keeps a sequential writer's close
     * near 8192 records, so this is the bound for the rest. */
    int recv_ms = EFS_IO_TIMEOUT_MS + (int)(count / 2u);
    int rc = rpc_send_recv_dual(EFS_MSG_REPORT_CHUNKS, buf, wire_len,
                                EFS_MSG_REPORT_CHUNKS_REPLY, &r, sizeof(r),
                                recv_ms);
    free(buf);
    if (rc != EFS_OK)
        return rc;
    rc = rpc_status_to_efs(r.status);
    if (rc == EFS_OK)
        efs_client_stripes_published(recs, count);
    if (rc == EFS_OK && efs_client_degraded_pending())
        for (i = 0; i < count; i++)
            efs_client_degraded_drop(recs[i].ino, recs[i].chunk_index,
                                     recs[i].chunk_generation);
    return rc;
}

int efs_client_rpc_xattr(efs_export_id_t export_id, efs_ino_t ino, uint8_t op,
                         uint32_t flags, const void *name, uint16_t nlen,
                         const void *val, uint32_t vlen, void *out,
                         uint32_t *out_len)
{
    uint8_t reqbuf[sizeof(struct efs_msg_xattr) + EFS_XATTR_NAME_MAX +
                   EFS_XATTR_VALUE_MAX + EFS_OPID_WIRE_LEN];
    struct efs_msg_xattr_reply rep;
    struct efs_msg_xattr *req;
    uint32_t req_len, got = 0, hdr;
    int rc;

    if (nlen > EFS_XATTR_NAME_MAX || vlen > EFS_XATTR_VALUE_MAX)
        return EFS_ERR_INVAL;
    if ((nlen && !name) || (vlen && !val))
        return EFS_ERR_INVAL;
    req = (struct efs_msg_xattr *)reqbuf;
    memset(req, 0, sizeof(*req));
    req->export_id = export_id;
    req->flags = flags;
    req->ino = ino;
    req->vlen = vlen;
    req->nlen = nlen;
    req->op = op;
    if (nlen)
        memcpy(reqbuf + sizeof(*req), name, nlen);
    if (vlen)
        memcpy(reqbuf + sizeof(*req) + nlen, val, vlen);
    req_len = (uint32_t)sizeof(*req) + (uint32_t)nlen + vlen;
    hdr = (uint32_t)offsetof(struct efs_msg_xattr_reply, data);
    memset(&rep, 0, hdr);
    if (op == EFS_XATTR_SET || op == EFS_XATTR_REMOVE) {
        /* One identity survives every transport retry. GET/LIST stay reads. */
        struct efs_opid_req q;
        int slot = opid_begin(&q);
        if (slot < 0) return EFS_ERR_BUSY;
        opid_refresh_ack(&q);
        req_len = opid_suffix(reqbuf, req_len, &q);
        rc = rpc_send_recv_admitted(efs_kv_inode_shard(ino), &q.id,
                                    EFS_MSG_XATTR, reqbuf, req_len,
                                    EFS_MSG_XATTR_REPLY, &rep, hdr, sizeof(rep),
                                    &got);
        opid_end(slot);
    } else
        rc = rpc_send_recv_shard(efs_export_shard_of(ino, EFS_KV_SHARD_BITS),
                                 EFS_MSG_XATTR, reqbuf, req_len,
                                 EFS_MSG_XATTR_REPLY, &rep, hdr, sizeof(rep), &got);
    if (rc != EFS_OK)
        return rc;
    if (rep.status != EFS_INODE_RPC_OK)
        return rpc_status_to_efs(rep.status);
    if (got < hdr || rep.nbytes > got - hdr || rep.nbytes > EFS_XATTR_BLOB_MAX)
        return EFS_ERR_PROTO;
    if (out_len) {
        if (out && *out_len < rep.nbytes) {
            *out_len = rep.nbytes;
            return EFS_ERR_INVAL;
        }
        if (out && rep.nbytes)
            memcpy(out, rep.data, rep.nbytes);
        *out_len = rep.nbytes;
    }
    return EFS_OK;
}

static int query_snapshot_rpc(const struct efs_msg_query_snapshot *req,uint32_t req_len,
                                struct efs_msg_query_snapshot_reply *reply,char **text,efs_node_id_t preferred)
{
    if (!req || !reply || !text) return EFS_ERR_INVAL;
    *text=NULL;memset(reply,0,sizeof(*reply));
    efs_node_id_t target=preferred,skip=0,pinned=0;
    if (req->version==EFS_QUERY_PAGE_VERSION) {
        uint64_t token=((const struct efs_msg_query_snapshot_v4 *)req)->token;
        if (token) target=pinned=(efs_node_id_t)(token>>56);
    }
    int last=EFS_ERR_BUSY;
    for (unsigned attempt=0;attempt<16;attempt++) {
        if (efs_client_rpc_past_deadline()) return EFS_ERR_BUSY;
        efs_node_id_t nid=target;
        struct efs_conn *conn=target ? efs_client_conn_get(target) : raft_dual_voter_conn(&nid,skip);
        if (!conn) {
            last=EFS_ERR_NET;
            if (pinned) return last;
            skip=nid;target=0;
        }
        else {
            uint8_t type=0;void *payload=NULL;uint32_t len=0;
            int qrc=efs_conn_send_msg(conn,EFS_MSG_QUERY_SNAPSHOT,req,req_len);
            if (!qrc) {
                /* K114 fix 2: a read; cut only where a failed receive is repeated on another voter (not pinned). */
                if (!pinned) efs_client_conn_await_reply(nid,conn);
                qrc=efs_conn_recv_msg(conn,&type,&payload,&len);
            }
            if (qrc) {
                efs_client_conn_drop(nid,conn);free(payload);last=EFS_ERR_NET;
                if (pinned) return last;
                skip=nid;target=0;
            } else {
                if (pinned) efs_client_node_note_reply(nid); /* K538: not awaited, so the release notes nothing */
                efs_client_conn_release(nid,conn);
                if (type!=EFS_MSG_QUERY_SNAPSHOT_REPLY || len<sizeof(*reply)) { free(payload);return EFS_ERR_PROTO; }
                memcpy(reply,payload,sizeof(*reply));
                if (reply->version!=req->version || reply->text_len>req->max_output ||
                    len!=sizeof(*reply)+reply->text_len || (reply->status && reply->text_len)) {
                    free(payload);return EFS_ERR_PROTO;
                }
                last=reply->status;
                if (!last) {
                    /* Local routing metadata: repeated unpinned FUSE callbacks
                     * must return to the publisher that created this page. */
                    reply->primary_id=nid;
                    *text=malloc((size_t)reply->text_len+1);
                    if (!*text) { free(payload);return EFS_ERR_NOMEM; }
                    if (memchr((uint8_t *)payload+sizeof(*reply),0,reply->text_len)) {
                        free(*text);*text=NULL;free(payload);return EFS_ERR_PROTO;
                    }
                    memcpy(*text,(uint8_t *)payload+sizeof(*reply),reply->text_len);
                    (*text)[reply->text_len]=0;free(payload);return EFS_OK;
                }
                free(payload);
                if (last!=EFS_ERR_BUSY && last!=EFS_ERR_NOT_PRIMARY && last!=EFS_ERR_NO_QUORUM) return last;
                if (pinned) return last;
                target=last==EFS_ERR_NOT_PRIMARY && reply->primary_id<=EFS_MAX_NODES ? reply->primary_id : 0;
                skip=target ? 0 : nid;
            }
        }
        if (attempt+1<16 && rpc_writer_retry_pause(attempt)!=EFS_OK) return EFS_ERR_BUSY;
    }
    return last;
}

int efs_client_rpc_query_snapshot(const struct efs_msg_query_snapshot *req,
                                    struct efs_msg_query_snapshot_reply *reply,char **text)
{
    if (!req || req->version!=EFS_QUERY_VERSION || req->operation!=EFS_QUERY_STATS) return EFS_ERR_INVAL;
    return query_snapshot_rpc(req,sizeof(*req),reply,text,0);
}

/* Preferred owner is a recoverable first-page hint; token ownership remains strict. */
int efs_client_rpc_query_snapshot_v4_at(const struct efs_msg_query_snapshot_v4 *req,
                                       efs_node_id_t preferred,
                                       struct efs_msg_query_snapshot_reply *reply,char **text)
{
    if (!req || preferred>EFS_MAX_NODES || req->base.version!=EFS_QUERY_PAGE_VERSION) return EFS_ERR_INVAL;
    return query_snapshot_rpc(&req->base,sizeof(*req),reply,text,preferred);
}

/* Transport of the shared revocation coordinator (session_revoke.h): one
 * EFS_MSG_RAFT_MKFS to a voter of the payload's group, NOT_PRIMARY redirects,
 * BUSY repeated only where efs_session_busy_retry_ok allows. A transport
 * failure moves on to another voter (every ladder step is idempotent). */
static int session_revoke_submit(void *ctx,const uint8_t *payload,uint32_t plen,
                                 struct efs_msg_raft_mkfs_reply *out)
{
    (void)ctx;
    /* Any shard of the group routes to its voters; its anchor will do. */
    uint32_t shard=payload[0]==EFS_RAFT_GROUP_SHARD?1u:2u;
    efs_node_id_t target=0,skip=0,named_by=0;
    memset(out,0,sizeof(*out));out->leader_hint=-1;out->rc=EFS_ERR_BUSY;
    for (unsigned attempt=0;attempt<8;attempt++) {
        if (efs_client_rpc_past_deadline()) return out->rc=EFS_ERR_BUSY;
        efs_node_id_t nid=target;
        struct efs_conn *conn=target?efs_client_conn_get(target):raft_voter_conn_skip(shard,&nid,skip);
        if (!conn) {
            /* K54: the hint named a member that is down (a step only a
             * member hosting both groups can run is sent to the first such
             * member, which may be the dead one): ask another voter. */
            if (!target) return out->rc=EFS_ERR_NET;
            rpc_retry_peer(shard,target,&target,&skip,1);
            skip=named_by; /* the voter that sent us to a dead member knows no better */
            out->rc=EFS_ERR_NOT_PRIMARY;
            if (rpc_writer_retry_pause(attempt)!=EFS_OK) return out->rc;
            continue;
        }
        uint8_t type=0;uint32_t len=0;void *reply=NULL;
        /* K488: a DELEGATE is judged by the revision it names, so it can be asked again of another member when this
         * one is silent (K106). BEGIN and the rest of the ladder keep the raw exchange: see delegation_query. */
        int lost = plen>2 && payload[1]==EFS_MD_CMD_SESSION && payload[2]==EFS_MD_SESS_DELEGATE ?
            rpc_mkfs_exchange(nid,conn,payload,plen,&type,&reply,&len) :
            efs_conn_send_msg(conn,EFS_MSG_RAFT_MKFS,payload,plen) ||
            efs_conn_recv_msg(conn,&type,&reply,&len);
        if (lost) {
            /* K54: a member killed while this client held a pooled connection
             * to it fails here, and its group leader hint points at it until
             * the election. Every step of the revoke ladder is idempotent and
             * resumable (a repeat BEGIN is a no-op while the session is FENCING, and raises
             * the epoch only from ACTIVE, src/meta/session.c), so ask another
             * voter instead of failing the unmount. */
            free(reply);efs_client_conn_drop(nid,conn);
            out->rc=EFS_ERR_NET;
            rpc_retry_peer(shard,nid,&target,&skip,1);
            if (rpc_writer_retry_pause(attempt)!=EFS_OK) return out->rc;
            continue;
        }
        efs_client_conn_release(nid,conn);
        if (type!=EFS_MSG_RAFT_MKFS_REPLY || len!=sizeof(*out)) {
            free(reply);return out->rc=EFS_ERR_PROTO;
        }
        memcpy(out,reply,sizeof(*out));free(reply);
        if (out->rc==EFS_ERR_UNFORMED) {out->rc=EFS_ERR_NOT_PRIMARY;out->leader_hint=-1;} /* K289 */
        if (out->rc==EFS_ERR_BUSY && efs_session_busy_retry_ok(payload,plen)) {
            if (rpc_writer_retry_pause(attempt)!=EFS_OK) return out->rc;
            continue;
        }
        if (out->rc!=EFS_ERR_NOT_PRIMARY) return out->rc;
        if (out->leader_hint<-1 || out->leader_hint>=EFS_MAX_NODES) return out->rc=EFS_ERR_PROTO;
        /* A capacity handoff can leave the old leader with no hint. Do
         * not let the cached leader choose that same refusing voter on
         * every retry. This is a definite non-admission, not an ambiguous
         * transport retry; preserve the existing attempt/deadline bounds. */
        rpc_retry_peer(shard,nid,&target,&skip,0);
        named_by=nid;
        target=out->leader_hint>=0 && (efs_node_id_t)(out->leader_hint+1)!=nid ?
            (efs_node_id_t)(out->leader_hint+1):0;
        if (target) skip=0;
        if (rpc_writer_retry_pause(attempt)!=EFS_OK) return out->rc;
    }
    return out->rc;
}

/* K236 W2: a NEXT request can wait at the member (HOST_DELEGATION_PARK_MS). Unmount ends that wait with
 * one request to the same member, on any transport: NEXT with every cursor bit set. */
static pthread_mutex_t parked_mu = PTHREAD_MUTEX_INITIALIZER;
static efs_node_id_t parked[2];
static int unparked;

static int park_at(uint8_t tag, uint32_t anchor, efs_node_id_t nid)
{
    if (tag != EFS_MD_REQ_DELEGATION_NEXT)
        return 1;
    pthread_mutex_lock(&parked_mu);
    int go = !unparked || !nid;
    if (go)
        parked[anchor & 1] = nid;
    pthread_mutex_unlock(&parked_mu);
    return go;
}

void efs_client_delegation_unpark(const struct efs_opid *id)
{
    for (uint32_t anchor = 1; anchor <= 2; anchor++) {
        pthread_mutex_lock(&parked_mu);
        unparked = 1;
        efs_node_id_t nid = parked[anchor & 1];
        pthread_mutex_unlock(&parked_mu);
        struct efs_conn *conn = nid ? efs_client_conn_get(nid) : NULL;
        if (!conn)
            continue; /* nothing waits there, or the member is gone: its wait ends by itself within the bound */
        uint8_t p[1 + EFS_MD_DELEGATION_QUERY_LEN], type = 0;
        uint32_t len = 0;
        void *reply = NULL;
        p[0] = efs_raft_shard_group(anchor);
        p[1] = EFS_MD_REQ_DELEGATION_NEXT;
        memcpy(p + 2, id->client_uuid, 16);
        efs_store_be32(p + 18, id->session_epoch);
        efs_store_be64(p + 22, id->seq);
        efs_store_be64(p + 30, UINT64_MAX);
        efs_store_be64(p + 38, UINT64_MAX);
        if (rpc_mkfs_exchange(nid, conn, p, sizeof(p), &type, &reply, &len))
            efs_client_conn_drop(nid, conn);
        else
            efs_client_conn_release(nid, conn);
        free(reply);
    }
}

static int delegation_query(uint32_t shard, uint8_t tag, efs_ino_t ino, uint64_t gen,
                            const struct efs_opid *id, struct efs_msg_raft_mkfs_reply *out, int *unparked)
{
    if (unparked)
        *unparked = 0; /* K387: 1 when a poll that could have parked was asked without */
    /* Only these reads can cut a silent peer and repeat the same request.
     * In particular, the revoke ladder's BEGIN must keep its raw exchange:
     * a late BEGIN after FINISH could fence the next incarnation. */
    if (tag != EFS_MD_REQ_DELEGATION && tag != EFS_MD_REQ_DELEGATION_NEXT &&
        tag != EFS_MD_REQ_DELEGATION_ATTRS)
        return EFS_ERR_INVAL;
    uint8_t p[1 + EFS_MD_DELEGATION_QUERY_LEN];
    p[0] = efs_raft_shard_group(shard);
    p[1] = tag;
    memcpy(p + 2, id->client_uuid, 16);
    efs_store_be32(p + 18, id->session_epoch);
    efs_store_be64(p + 22, id->seq);
    efs_store_be64(p + 30, ino);
    efs_store_be64(p + 38, gen);
    efs_node_id_t target = 0, skip = 0, named_by = 0;
    memset(out, 0, sizeof(*out));
    out->leader_hint = -1;
    out->rc = EFS_ERR_BUSY;
    for (unsigned attempt = 0; attempt < 8; attempt++) {
        if (efs_client_rpc_past_deadline())
            return out->rc = EFS_ERR_BUSY;
        efs_node_id_t nid = target;
        struct efs_conn *conn = target ? efs_client_conn_get(target) :
                                        raft_voter_conn_skip(shard, &nid, skip);
        if (!conn) {
            if (!target)
                return out->rc = EFS_ERR_NET;
            rpc_retry_peer(shard, target, &target, &skip, 1);
            skip = named_by;
            out->rc = EFS_ERR_NOT_PRIMARY;
        } else {
            uint8_t type = 0;
            uint32_t len = 0;
            void *reply = NULL;
            if (!park_at(tag, shard, nid)) { /* unmounting: the watcher asks no more */
                efs_client_conn_release(nid, conn);
                return out->rc = EFS_ERR_BUSY;
            }
            /* K387: the member parks a poll that asks from the start (no file, gen 0). Where that would leave this
             * mount's callers no place at the member, ask from (0, 1): the same events, answered at once. */
            int from_start = tag == EFS_MD_REQ_DELEGATION_NEXT && !ino && !gen;
            int parks = from_start && efs_client_conn_park_take(nid);
            efs_store_be64(p + 38, from_start && !parks ? 1 : gen);
            int lost = rpc_mkfs_exchange(nid, conn, p, sizeof(p), &type, &reply, &len);
            if (parks)
                efs_client_conn_park_give(nid);
            (void)park_at(tag, shard, 0);
            if (lost) {
                free(reply);
                efs_client_conn_drop(nid, conn);
                out->rc = EFS_ERR_NET;
                rpc_retry_peer(shard, nid, &target, &skip, 1);
            } else {
                efs_client_conn_release(nid, conn);
                if (type != EFS_MSG_RAFT_MKFS_REPLY || len != sizeof(*out)) {
                    free(reply);
                    return out->rc = EFS_ERR_PROTO;
                }
                memcpy(out, reply, sizeof(*out));
                free(reply);
                if (unparked)
                    *unparked = from_start && !parks;
                if (out->rc == EFS_ERR_UNFORMED) { /* K289 */
                    out->rc = EFS_ERR_NOT_PRIMARY;
                    out->leader_hint = -1;
                }
                /* K387: a follower answers this read itself and names the leader. Note it, or the watcher keeps
                 * asking a member that handed its leadership away (one at its connection cap). */
                int lead = out->leader_hint;
                if (out->rc == EFS_OK && lead >= 0 && lead < EFS_RAFT_MAX_PEERS && (efs_node_id_t)(lead + 1) != nid &&
                    (raft_group_voters(efs_raft_shard_group(shard),
                                       (int)__atomic_load_n(&g_client.node_count, __ATOMIC_ACQUIRE)) & (1u << lead)))
                    rpc_note_leader(efs_raft_shard_group(shard), (efs_node_id_t)(lead + 1));
                if (out->rc != EFS_ERR_NOT_PRIMARY)
                    return out->rc;
                if (out->leader_hint < -1 || out->leader_hint >= EFS_MAX_NODES)
                    return out->rc = EFS_ERR_PROTO;
                rpc_retry_peer(shard, nid, &target, &skip, 0);
                named_by = nid;
                target = out->leader_hint >= 0 && (efs_node_id_t)(out->leader_hint + 1) != nid ?
                             (efs_node_id_t)(out->leader_hint + 1) : 0;
                if (target)
                    skip = 0;
                /* K232: a refusal that names another member is followed at once, as session_command_reply and the
                 * inode loop do; the third on is paced, so two members naming each other cannot spin. */
                if (target && attempt < 3)
                    continue;
            }
        }
        if (rpc_writer_retry_pause(attempt) != EFS_OK)
            return out->rc;
    }
    return out->rc;
}

/* K558: a member answers the view BUSY while it cannot read a current one. For the REPORT's replay, whose BUSY
 * becomes fsync()'s errno: ask again, paced, until the earliest bound this thread already has. With none, ask once. */
int efs_client_delegation_view_retry(efs_ino_t ino, uint64_t gen, const struct efs_opid *id,
                                     struct efs_delegation_view *v)
{
    uint64_t previous = efs_client_rpc_deadline_ms(), end = previous;
    uint64_t bound[] = {efs_wait_scope_end_ms(), efs_request_end_ms()};
    for (unsigned i = 0; i < 2; i++)
        if (bound[i] && (!end || bound[i] < end))
            end = bound[i];
    int rc = efs_client_delegation_view(ino, gen, id, v);
    if (rc != EFS_ERR_BUSY || !end)
        return rc;
    efs_client_rpc_set_deadline_ms(end); /* the pause ends at it, and refuses a killed caller */
    for (unsigned attempt = 0; rc == EFS_ERR_BUSY && rpc_writer_retry_pause(attempt) == EFS_OK; attempt++)
        rc = efs_client_delegation_view(ino, gen, id, v);
    efs_client_rpc_set_deadline_ms(previous);
    return rc;
}

int efs_client_delegation_view(efs_ino_t ino, uint64_t gen, const struct efs_opid *id,
                               struct efs_delegation_view *v)
{
    struct efs_msg_raft_mkfs_reply r;
    int rc = delegation_query(efs_kv_inode_shard(ino), EFS_MD_REQ_DELEGATION, ino, gen, id, &r, NULL);
    if (rc != EFS_OK)
        return rc;
    if ((r.salt & 63) > EFS_DELEG_PAUSED ||
        ((r.salt & 64) && ((r.salt & 63) != EFS_DELEG_RECALL || (r.salt & (1u << 9)))) ||
        (r.salt >> 32) > INT32_MAX)
        return EFS_ERR_PROTO;
    *v = (struct efs_delegation_view){.revision=r.index, .grant=r.term, .phase=r.salt & 63, .reclaimed=!!(r.salt & 64), .has_quota_attrs=!!(r.salt & 128),
        .published=(r.salt >> 12) & UINT64_C(0xfffff),
        .owner=(r.salt >> 8) & 1, .barrier=(r.salt >> 9) & 1,
        .owner_fenced=(r.salt >> 10) & 1, .barrier_fenced=(r.salt >> 11) & 1, .error=-(int)(r.salt >> 32)};
    if (v->owner && v->owner_fenced)
        efs_client_session_fence(EFS_ERR_FENCED); /* D92: this mount is the fenced holder */
    return EFS_OK;
}

int efs_client_delegation_next(uint32_t anchor, const struct efs_opid *id,
                               efs_ino_t *ino, uint64_t *gen, int *unparked)
{
    struct efs_msg_raft_mkfs_reply r;
#if EFS_FAULTS
    if (rpc_fault_cut("EFS_FAULT_CLIENT_POLL_CUT_FILE"))
        return EFS_ERR_NET;
#endif
    int rc = delegation_query(anchor, EFS_MD_REQ_DELEGATION_NEXT, *ino, *gen, id, &r, unparked);
#if EFS_FAULTS
    if (rpc_fault_cut("EFS_FAULT_CLIENT_POLL_CUT_FILE"))
        return EFS_ERR_NET; /* a poll already parked when the cut began */
#endif
    if (rc == EFS_OK) {
        *ino = r.index;
        *gen = r.salt;
    }
    return rc;
}

int efs_client_delegation_read_attrs(efs_ino_t ino, uint64_t gen, const struct efs_opid *id,
                                     struct efs_inode *row)
{
    struct efs_msg_raft_mkfs_reply r;
    int rc = delegation_query(efs_kv_inode_shard(ino), EFS_MD_REQ_DELEGATION_ATTRS, ino, gen, id, &r, NULL);
    if (rc != EFS_OK)
        return rc;
    if (r.salt >= 1000000000u)
        return EFS_ERR_PROTO;
    row->size = r.index;
    row->mtime = r.term;
    row->mtime_nsec = (uint32_t)r.salt;
    return EFS_OK;
}

static int delegation_submit(efs_ino_t ino, uint64_t gen, const struct efs_opid *id,
                             unsigned action, uint64_t expected, uint64_t detail,
                             uint64_t mtime, uint32_t nsec)
{
    uint8_t p[1 + EFS_MD_DELEGATE_LEN];
    struct efs_msg_raft_mkfs_reply r;
    p[0] = efs_raft_shard_group(efs_kv_inode_shard(ino));
    p[1] = EFS_MD_CMD_SESSION;
    p[2] = EFS_MD_SESS_DELEGATE;
    memcpy(p + 3, id->client_uuid, 16);
    efs_store_be32(p + 19, id->session_epoch);
    efs_store_be64(p + 23, id->seq);
    efs_store_be64(p + 31, ino);
    efs_store_be64(p + 39, gen);
    p[47] = (uint8_t)action;
    efs_store_be64(p + 48, expected);
    efs_store_be64(p + 56, detail);
    efs_store_be64(p + 64, mtime);
    efs_store_be32(p + 72, nsec);
    int rc = session_revoke_submit(NULL, p, sizeof(p), &r);
    /* K446: the server judges the sender's own session on every delegate command (efs_session_accept), so FENCED
     * here is this mount's fence. Every refused setattr-family call and every refused put passes this return. */
    if (rc == EFS_ERR_FENCED)
        efs_client_session_fence(rc);
    return rc;
}

int efs_client_delegation_apply(efs_ino_t ino, uint64_t gen, const struct efs_opid *id,
                                unsigned action, uint64_t expected, uint64_t detail)
{
    return delegation_submit(ino, gen, id, action, expected, detail, 0, 0);
}

int efs_client_delegation_report_quota(efs_ino_t ino, uint64_t gen, const struct efs_opid *id,
                                       uint64_t expected, const struct efs_inode *row)
{
    return delegation_submit(ino, gen, id, EFS_DELEG_QUOTA_ATTRS, expected, row->size,
                             row->mtime, row->mtime_nsec);
}

/* K444 (D64: the wait itself is unchanged): the session end waits on the members with no bound. It says what it waits for
 * once when the wait starts and once on each change of the reason; no timer line. Workers run in parallel: the reason is
 * swapped atomically, so a change is said once. */
static int g_session_ending;
static int g_end_wait_reason;

static int session_revoke_submit_noted(void *ctx,const uint8_t *payload,uint32_t plen,
                                       struct efs_msg_raft_mkfs_reply *out)
{
    int rc=session_revoke_submit(ctx,payload,plen,out);
    if (!__atomic_load_n(&g_session_ending,__ATOMIC_ACQUIRE))
        return rc;
    int now=rc==EFS_OK?0:rc==EFS_ERR_NOT_PRIMARY||rc==EFS_ERR_NO_QUORUM||rc==EFS_ERR_UNFORMED?1:
            rc==EFS_ERR_NET?2:rc==EFS_ERR_BUSY?3:0;
    if (rc!=EFS_OK && !now)
        return rc; /* a verdict, not a wait */
    if (__atomic_exchange_n(&g_end_wait_reason,now,__ATOMIC_ACQ_REL)==now)
        return rc;
    static const char *const what[]={NULL,"a metadata leader (none elected)","a metadata leader (no member answered)",
                                     "a metadata leader (busy: rebuilding or not yet elected)"};
    if (now)
        fprintf(stderr,"efs-fuse: unmount: session end waiting for %s (rc=%d)\n",what[now],rc);
    else
        fprintf(stderr,"efs-fuse: unmount: session end: the members answered\n");
    return rc;
}

/* Revoke progress for the stop tooling: the fence stage, then cleanup. */
static void session_revoke_progress(void *ctx,const char *stage,uint32_t done,uint32_t total)
{
    (void)ctx;
    efs_client_stop_phase("revoking",(strcmp(stage,"cleanup")?0u:(uint64_t)total)+done,
                          2ull*total);
}

static char g_session_end_reason[320];

const char *efs_client_session_end_reason(void)
{
    return g_session_end_reason;
}


/* K150: the receipt windows a session leaves on every shard it touched are collected once the client
 * has nothing in flight: the contiguous ack of each seq space is then the next seq minus one, because
 * every seq below it is finished or abandoned and will never be retried. The collector is its own
 * thread (never the open-retry worker, whose other duties must not wait on an election). It sleeps
 * until opid_end reports an idle edge (the seq space of the identity that ended is empty, so a blocking
 * lock wait never holds the op space back), waits for 100 ms without another edge,
 * and runs one sweep when an ack moved past the last answered sweep. A sweep the servers answered
 * (skipped shards included, or refused at apply level) sets done to that ack, so the next one waits for
 * the ack to move again. Only a transport failure repeats on a timer: 5 s doubling to 60 s, bounded and
 * reset by the next answered sweep. Nothing here can lose a receipt the client may still need: the
 * server only deletes windows whose replies are at or below the ack, and answers any later replay of
 * such a seq STALE. */
static pthread_mutex_t col_mu = PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t col_cv = PTHREAD_COND_INITIALIZER; /* re-made on CLOCK_MONOTONIC at start */
static pthread_t col_thread;
static int col_started, col_stop, col_wake;
#define COLLECT_RETRY_MIN_MS 5000u
#define COLLECT_RETRY_MAX_MS 60000u
#define COLLECT_QUIET_MS 100u

/* opid_mu is not held; the seq space of the identity that just ended is empty. */
static void collect_idle_edge(void)
{
    pthread_mutex_lock(&col_mu);
    col_wake = 1;
    pthread_cond_signal(&col_cv);
    pthread_mutex_unlock(&col_mu);
}

static uint64_t collect_mono_ms(void)
{
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC,&t);
    return (uint64_t)t.tv_sec*1000+(uint64_t)t.tv_nsec/1000000;
}

/* One sweep of the acks at this instant. Returns 0 when nothing is due or the servers answered, 1 for a
 * transport failure that a timer may repeat. */
static int collect_once(uint64_t *done_op,uint64_t *done_wait)
{
    uint8_t uuid[EFS_OPID_UUID_LEN];
    uint64_t ack_op=0,ack_wait=0,low_op=0,low_wait=0;
    uint32_t epoch;
    if (!__atomic_load_n(&g_client.session_started,__ATOMIC_ACQUIRE) || efs_client_session_fenced())
        return 0;
    pthread_mutex_lock(&opid_mu);
    if (!g_client.opid_next) {
        pthread_mutex_unlock(&opid_mu);
        return 0;
    }
    for (unsigned i=0;i<EFS_OPID_INFLIGHT;i++) {
        if (g_client.opid_inflight[i] && (!low_op || g_client.opid_inflight[i]<low_op)) low_op=g_client.opid_inflight[i];
        if (g_client.wait_inflight[i] && (!low_wait || g_client.wait_inflight[i]<low_wait)) low_wait=g_client.wait_inflight[i];
    }
    if (!low_op) ack_op=g_client.opid_next-1;
    if (!low_wait && g_client.wait_next) ack_wait=g_client.wait_next-1;
    epoch=g_client.opid_epoch;
    memcpy(uuid,g_client.opid_uuid,sizeof(uuid));
    pthread_mutex_unlock(&opid_mu);
    if (ack_op<=*done_op) ack_op=0;
    if (ack_wait<=*done_wait) ack_wait=0;
    if (!ack_op && !ack_wait)
        return 0;
    uint64_t saved=efs_client_rpc_deadline_ms();
    efs_client_rpc_set_deadline_ms(collect_mono_ms()+5000);
    const struct efs_session_rpc rpc={NULL,session_revoke_submit,0,NULL};
    struct efs_session_collect_result res;
    uint64_t t0=collect_mono_ms();
    int rc=efs_session_collect_sweep(&rpc,uuid,epoch,ack_op,ack_wait,&res);
    efs_client_rpc_set_deadline_ms(saved);
    if (getenv("EFS_OPEN_RETRY_STATS"))
        fprintf(stderr,"efs-fuse: receipt collect rc=%d ms=%llu ack_op=%llu ack_wait=%llu touched=%u skipped=%u commands=%u\n",
                rc,(unsigned long long)(collect_mono_ms()-t0),(unsigned long long)ack_op,
                (unsigned long long)ack_wait,rc==EFS_OK?res.ntouch:0,rc==EFS_OK?res.skipped:0,rc==EFS_OK?res.commands:0);
    if (efs_session_rc_transient(rc))
        return 1;
    if (rc!=EFS_OK) {
        static int logged;
        if (!__atomic_exchange_n(&logged,1,__ATOMIC_RELAXED))
            fprintf(stderr,"efs-fuse: receipt collect refused rc=%d; retried only when the ack moves\n",rc);
    }
    if (ack_op) *done_op=ack_op;
    if (ack_wait) *done_wait=ack_wait;
    return 0;
}

/* Retry delay after a transport failure: doubles, never past the maximum. */
static uint64_t collect_next_delay(uint64_t delay)
{
    return delay*2>COLLECT_RETRY_MAX_MS?COLLECT_RETRY_MAX_MS:delay*2;
}

static void *collect_worker(void *unused)
{
    uint64_t done_op=0,done_wait=0,retry_at=0,delay=COLLECT_RETRY_MIN_MS;
    (void)unused;
    pthread_mutex_lock(&col_mu);
    while (!col_stop) {
        if (!col_wake && !retry_at) {
            pthread_cond_wait(&col_cv,&col_mu);
            continue;
        }
        /* Debounce: an edge inside the quiet window restarts it. A pending retry waits for its own
         * time; an edge never shortens it. */
        uint64_t due=retry_at?retry_at:collect_mono_ms()+COLLECT_QUIET_MS;
        col_wake=0;
        while (!col_stop) {
            uint64_t now=collect_mono_ms();
            if (col_wake) {
                col_wake=0;
                if (!retry_at) due=now+COLLECT_QUIET_MS;
            }
            if (now>=due)
                break;
            struct timespec until;
            clock_gettime(CLOCK_MONOTONIC,&until);
            until.tv_nsec+=(long)((due-now)%1000)*1000000;
            until.tv_sec+=(time_t)((due-now)/1000)+until.tv_nsec/1000000000;
            until.tv_nsec%=1000000000;
            pthread_cond_timedwait(&col_cv,&col_mu,&until);
        }
        if (col_stop)
            break;
        pthread_mutex_unlock(&col_mu);
        if (collect_once(&done_op,&done_wait)) {
            retry_at=collect_mono_ms()+delay;
            delay=collect_next_delay(delay);
        } else {
            retry_at=0;
            delay=COLLECT_RETRY_MIN_MS;
        }
        pthread_mutex_lock(&col_mu);
    }
    pthread_mutex_unlock(&col_mu);
    return NULL;
}

void efs_client_receipt_collector_start(void)
{
    pthread_condattr_t ca;
    int cond_rc=pthread_condattr_init(&ca);
    if (!cond_rc) {
        /* A monotonic deadline on a realtime condition variable would be read as already past: fail closed. */
        cond_rc=pthread_condattr_setclock(&ca,CLOCK_MONOTONIC);
        if (!cond_rc)
            cond_rc=pthread_cond_init(&col_cv,&ca);
        pthread_condattr_destroy(&ca);
    }
    if (cond_rc) {
        fprintf(stderr,"efs-fuse: receipt collector unavailable (clock %d); receipt windows stay until fenced\n",cond_rc);
        return;
    }
    pthread_mutex_lock(&col_mu);
    col_stop=0;
    col_wake=0;
    pthread_mutex_unlock(&col_mu);
    if (pthread_create(&col_thread,NULL,collect_worker,NULL)==0)
        col_started=1;
    else
        fprintf(stderr,"efs-fuse: receipt collector unavailable; receipt windows stay until fenced\n");
}

void efs_client_receipt_collector_stop(void)
{
    if (!col_started)
        return;
    pthread_mutex_lock(&col_mu);
    col_stop=1;
    pthread_cond_signal(&col_cv);
    pthread_mutex_unlock(&col_mu);
    pthread_join(col_thread,NULL);
    col_started=0;
}

/* D31: a clean unmount revokes its own session after its last settle, so
 * the bodies it abandoned (and the tickets it could not settle) become
 * collectable without an operator: the group leaders drain its streams
 * into the orphan ledger and collect them. The barrier is the operator's
 * (efs_session_revoke); a failure leaves it resumable by `efs-mgmt
 * raft-session fence`. Always (D42): there is no keep-open mode. Per-shard
 * steps run on EFS_CLIENT_REVOKE_PARALLEL pool connections at once: one
 * step per shard at a time took 11 s for 765 touched shards (A11). */
#define EFS_CLIENT_REVOKE_PARALLEL 16u
int efs_client_session_end(void)
{
    /* K372 ruling: the fence latch is set by any one shard's FENCED reply, which does not prove every touched shard was
     * fenced. The revoke runs even when latched; only a session that never started has nothing to revoke. */
    if (!__atomic_load_n(&g_client.session_started,__ATOMIC_ACQUIRE))
        return EFS_OK;
    struct efs_opid id;
    int rc=efs_client_publication_id(1,&id);
    if (rc!=EFS_OK) {
        snprintf(g_session_end_reason,sizeof(g_session_end_reason),
                 "revoke rc=%d phase=identity",rc);
        return rc;
    }
    uint64_t saved=efs_client_rpc_deadline_ms();
    efs_client_rpc_set_deadline_ms(0);
    const struct efs_session_rpc rpc={NULL,session_revoke_submit_noted,EFS_CLIENT_REVOKE_PARALLEL,
                                      session_revoke_progress};
    struct efs_session_revoke_result res;
    __atomic_store_n(&g_session_ending,1,__ATOMIC_RELEASE);
    rc=efs_session_revoke(&rpc,id.client_uuid,&res);
    __atomic_store_n(&g_session_ending,0,__ATOMIC_RELEASE);
    efs_client_rpc_set_deadline_ms(saved);
    /* Latch: nothing may run under the revoked epoch from here on. */
    __atomic_store_n(&g_client.session_fenced,1,__ATOMIC_RELEASE);
    efs_buf_pressure_progress();
    /* K42: a cleanup stop names its shard and the server's reason. */
    char stop[128]="";
    if (rc!=EFS_OK && !strcmp(res.phase,"cleanup"))
        snprintf(stop,sizeof(stop)," shard=%u reason=%s%s%s refused=%u unfinished=%u",res.shard,res.reason,
                 *res.waited?" waited=":"",res.waited,res.refused,res.unfinished);
    if (rc!=EFS_OK) efs_session_revoke_report(stderr,"efs: ",id.client_uuid,&res);
    fprintf(stderr,"efs: session revoked at unmount: epoch=%u touched=%u rc=%d "
            "ms=%llu fence_ms=%llu cleanup_ms=%llu cleaned=%u probe_failed=%u%s%s%s\n",
            id.session_epoch,res.ntouch,rc,(unsigned long long)res.total_ms,
            (unsigned long long)res.fence_ms,(unsigned long long)res.cleanup_ms,
            res.cleaned,res.probe_failed,
            rc==EFS_OK?"":" phase=",rc==EFS_OK?"":res.phase,stop);
    efs_degraded_totals_report(stderr);
    fprintf(stderr, "efs: requests of %d s or more at unmount: %llu\n", EFS_WAIT_B_MS / 1000,
            (unsigned long long)efs_request_long_count());
    if (rc!=EFS_OK)
        snprintf(g_session_end_reason,sizeof(g_session_end_reason),
                 "revoke rc=%d phase=%s shard=%u touched=%u%s%s%s%s",rc,res.phase,res.shard,
                 res.ntouch,*stop?" reason=":"",*stop?res.reason:"",
                 *stop&&*res.waited?" waited=":"",*stop?res.waited:"");
    if (rc!=EFS_OK) {
        /* K372 ruling (a): an unclean unmount names the fence the operator must run (the L41 drain's wording). */
        char hex[2*EFS_OPID_UUID_LEN+1];
        for (unsigned i=0;i<EFS_OPID_UUID_LEN;i++)
            snprintf(hex+2*i,3,"%02x",id.client_uuid[i]);
        size_t at=strlen(g_session_end_reason);
        snprintf(g_session_end_reason+at,sizeof(g_session_end_reason)-at,
                 "; the name may appear until the operator fences: efs-mgmt raft-session NODE:PORT fence %s (NODE:PORT: any live member)",hex);
        /* K453 (K442's invariant): the mount log names the session and the command once; before, only the stop record had it. */
        fprintf(stderr,"efs-fuse: unmount: session end gave up: %s\n",g_session_end_reason);
    }
    return rc;
}
