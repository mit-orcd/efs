/* efs-fuse: open references, lease acquire and retry, open and read. */
#include "delegation.h"
#include "fuse_internal.h"
#include "open.h"
#include "open_retry_wait.h"
#include "lookup.h"
#include "support.h"
#include "find_res.h"
#include "writeback.h"
#include "namespace.h"
#include "release.h"
#include "append.h"
#include "efs/lock.h"
#include "../commands/source.h"
#include "../progress.h"
#include "../rw_span.h"
#include "efs/busy_pace.h"

static __thread struct efs_open_intr *t_intr; /* K228: the F_SETLKW this thread serves, if a signal may end it */

struct efs_open_wait {
    struct efs_client_wait_request request;
    int busy; /* owner RPC is outside the edge stripe; while set, request.op/owner/start/end/export_id are never written (they are set
                  * by open_wait_start under the stripe before busy is published), so the stripe holder may read them; the in-flight
                  * thread writes only complete/result/attempted/slot/q.ack, which nobody else reads until busy is clear */
    uint64_t sequence; /* published under g_open_mu, never read busy request state */
    int held,release_after,pending,scheduled;
    struct efs_open_wait *next;
};

struct efs_open_ref {
    efs_ino_t ino;
    uint64_t n;
    uint32_t append_burst;
    uint64_t append_burst_ms;
    uint64_t append_handoff_ms;
    uint64_t append_last_ms; /* last counted append write */
    uint32_t append_inflight; /* O_APPEND writes between write_begin and write_end */
    uint64_t apass; /* last idle pass that took this row */
    struct efs_watch *append_pub; /* the running publication's, on its stack; NULL none */
    int leased; /* first open took HOLD; last close must release it */
    int close_pending; /* retain ownership until release is confirmed */
    /* K625: the row's latest open() in mount-wide order, and the one the last store attempt saw (0 none). Not a
     * per-row count: a row removed and made again would repeat it. */
    uint64_t opened, tried;
    int tried_rc;
    int created_grant; /* D83: the create's open step granted the cache rights; taken by the attach that follows */
    uint64_t created_seen; /* efs_delegation_surrenders() from before that step */
    uint64_t lease_generation;
    uint64_t retry_order; /* published under g_open_mu; edge is stripe-owned */
    uint64_t retry_turn; /* fair retry visits, protected by g_open_mu */
    int urgent; /* one priority visit for a newly owed flock release; the worker's selection consumes it; g_open_mu */
    struct efs_client_lease_request edge; /* immutable OPEN or CLOSE identity */
    struct efs_client_lease_request adoption; /* clear pending before CLOSE */
    struct efs_open_wait *waits; /* edge stripe owns requests and list */
    unsigned wait_count,wait_pending; /* table-published ledgers vs scheduled work */
    struct efs_open_ref *next, *prev; /* every row, for retry scans */
    struct efs_open_ref *hnext; /* inode hash chain */
    struct efs_open_ref *anext, *aprev; /* append-active list (g_open_mu) */
    int alisted;
};

/* Per-ino open-description count. The sequenced server lease is an edge
 * trigger: acquired at this client's first open of the ino, released at the
 * last close (one lease per (session, inode)). The kernel never relays a
 * flock UNLOCK on close, so the last-close lease edge is also what drops
 * the inode's server-side locks. */
static pthread_mutex_t g_open_mu = PTHREAD_MUTEX_INITIALIZER;
static struct efs_open_ref *g_open_refs;
static unsigned g_open_wait_nodes; /* g_open_mu; cap is existing 16-position window */

/* At most one row per inode. Rows retained for an unconfirmed last close
 * stay until the CLOSE edge is proven, so the table can hold far more rows
 * than open files; every per-inode lookup (getattr, open, release and the
 * cache evictor's per-inode pin test) goes through the hash, never a walk
 * of the table under g_open_mu (Oct 16 xorinox: 20,308 rows, ~80% of
 * efs-fuse CPU in list walks). All helpers run with g_open_mu held. */
#define OPEN_REF_BUCKETS 4096u
#define OPEN_DRAIN_PER_PASS 4096u
static struct efs_open_ref *g_open_hash[OPEN_REF_BUCKETS];
/* Rows that may hold unpublished append bytes (append_burst > 0), so the idle
 * publication pass visits only those, never the whole table. Linked when a
 * burst starts, unlinked lazily when it reads empty or with the row. */
static struct efs_open_ref *g_append_head, *g_append_tail;

static void append_list_unlink(struct efs_open_ref *r)
{
    if (!r->alisted)
        return;
    if (r->aprev) r->aprev->anext = r->anext; else g_append_head = r->anext;
    if (r->anext) r->anext->aprev = r->aprev; else g_append_tail = r->aprev;
    r->anext = r->aprev = NULL;
    r->alisted = 0;
}

static uint32_t open_ref_bucket(efs_ino_t ino)
{
    return (uint32_t)(((uint64_t)ino * 0x9E3779B97F4A7C15ULL) >> 52) &
           (OPEN_REF_BUCKETS - 1);
}

static struct efs_open_ref *open_ref_find(efs_ino_t ino)
{
    for (struct efs_open_ref *r = g_open_hash[open_ref_bucket(ino)]; r; r = r->hnext)
        if (r->ino == ino)
            return r;
    return NULL;
}

static void open_ref_link(struct efs_open_ref *r)
{
    uint32_t b = open_ref_bucket(r->ino);
    r->prev = NULL;
    r->next = g_open_refs;
    if (g_open_refs)
        g_open_refs->prev = r;
    g_open_refs = r;
    r->hnext = g_open_hash[b];
    g_open_hash[b] = r;
}

static void open_ref_unlink(struct efs_open_ref *r)
{
    struct efs_open_ref **pp = &g_open_hash[open_ref_bucket(r->ino)];
    append_list_unlink(r);
    if (r->prev)
        r->prev->next = r->next;
    else if (g_open_refs == r)
        g_open_refs = r->next;
    if (r->next)
        r->next->prev = r->prev;
    while (*pp && *pp != r)
        pp = &(*pp)->hnext;
    if (*pp)
        *pp = r->hnext;
    r->next = r->prev = r->hnext = NULL;
}

#define OPEN_EDGE_SHARDS 64
static pthread_mutex_t g_open_edge_mu[OPEN_EDGE_SHARDS];
static pthread_once_t g_open_edge_once = PTHREAD_ONCE_INIT;
static void open_edge_init(void)
{
    for (unsigned i = 0; i < OPEN_EDGE_SHARDS; ++i)
        pthread_mutex_init(&g_open_edge_mu[i], NULL);
}
pthread_mutex_t *open_edge_mu(efs_ino_t ino)
{
    pthread_once(&g_open_edge_once, open_edge_init);
    return &g_open_edge_mu[efs_ino_lock_slot(ino, OPEN_EDGE_SHARDS)];
}

/* Returns 1 when this is the first open (caller must acquire the HOLD). */
static int efs_open_note(efs_ino_t ino)
{
    struct efs_open_ref *r;
    int first = EFS_ERR_NOMEM;

    pthread_mutex_lock(&g_open_mu);
    r = open_ref_find(ino);
    if (!r) {
        r = calloc(1, sizeof(*r));
        if (r) {
            r->ino = ino;
            open_ref_link(r);
        }
    }
    if (r) {
        first = (r->n == 0);
        r->n++;
        static uint64_t order; /* g_open_mu */
        r->opened = ++order;
    }
    pthread_mutex_unlock(&g_open_mu);
    return first;
}

/* Size of the regular file a read-only open is acquiring (0 otherwise). */
static __thread uint64_t t_open_read_size;

static void efs_open_set_leased(efs_ino_t ino)
{
    struct efs_open_ref *r;

    pthread_mutex_lock(&g_open_mu);
    if ((r = open_ref_find(ino)))
        r->leased = 1;
    pthread_mutex_unlock(&g_open_mu);
}

/* Returns 1 when this was the last close. *leased is 1 when that close
 * must release the HOLD taken on the first open. */
static uint64_t efs_open_retry_order(struct efs_open_ref *r)
{
    uint64_t order = UINT64_MAX;
    if (!r->wait_pending) r->urgent = 0; /* nothing left to resend: no first visit owed */
    if (r->edge.active && !r->edge.complete && r->edge.q.id.seq)
        order = r->edge.q.id.seq;
    if (r->adoption.active && !r->adoption.complete &&
        r->adoption.q.id.seq && r->adoption.q.id.seq < order)
        order = r->adoption.q.id.seq;
    for(struct efs_open_wait *w=r->waits;w;w=w->next)
        if(w->scheduled) {
            if(w->sequence<order)order=w->sequence;
        }
    return order;
}

/* Stripe plus table mutex publish list/scheduling fields. Busy request bodies
 * belong to the foreground RPC until its release-store clears busy. */
static void open_wait_schedule(struct efs_open_ref *r,struct efs_open_wait *w,int on)
{
    pthread_mutex_lock(&g_open_mu);
    if(on!=w->scheduled) {if(on)r->wait_pending++;else r->wait_pending--;}
    w->scheduled=on;
    if(!w->pending)w->sequence=UINT64_MAX;
    r->retry_order=efs_open_retry_order(r);
    pthread_mutex_unlock(&g_open_mu);
}

/* Marks the ledger's lock as owed a release. Returns 1 when it was not owed before. */
static int open_release_owed(struct efs_open_ref *r,struct efs_open_wait *w)
{
    (void)r;
    if(w->release_after)return 0;
    w->release_after=1;
    return 1;
}

/* A release newly owed that the barrier could not prove at once earns the retry worker's next visit, once: a release
 * that keeps failing then waits its fair turn, it never keeps the row first (K21). */
static void open_release_arm(struct efs_open_ref *r)
{
    pthread_mutex_lock(&g_open_mu);
    if(r->wait_pending)r->urgent=1;
    pthread_mutex_unlock(&g_open_mu);
}

static void open_wait_remove(struct efs_open_ref *r,struct efs_open_wait **link)
{
    struct efs_open_wait *w=*link;
    pthread_mutex_lock(&g_open_mu);
    *link=w->next;r->wait_count--;
    if(w->pending)g_open_wait_nodes--;
    if(w->scheduled)r->wait_pending--;
    r->retry_order=efs_open_retry_order(r);
    pthread_mutex_unlock(&g_open_mu);
    efs_client_opid_notify();
    free(w);
}

/* Reserve request capacity before any send. A held FLOCK ledger is reused:
 * its preallocated node guarantees CLOSE can retain an unissued UNLOCK even
 * when all EFS_OPID_REPLY_CACHE request positions are occupied. Held ledgers are bounded by the
 * existing 32 lock owners per inode; no ACK slot or server limit grows. */
static int open_wait_start(struct efs_open_ref *r,struct efs_open_wait **owned,
                            efs_export_id_t export_id,uint64_t generation,
                            uint32_t op,uint64_t owner,uint64_t start,uint64_t end,int busy,
                            const struct efs_lock_order *order)
{
    struct efs_open_wait *w=*owned;
    if(!w && !(op&EFS_FLOCK_FCNTL)) {
        unsigned count=0;
        for(struct efs_open_wait *p=r->waits;p;p=p->next)
            if(!(p->request.op&EFS_FLOCK_FCNTL))count++;
        if(count>=EFS_LOCK_CAP)return EFS_ERR_NOLCK;
    }
    pthread_mutex_lock(&g_open_mu);
    /* K520: an unlock is never refused a place: only the waiters it would free could give one back. */
    if(g_open_wait_nodes>=EFS_OPID_REPLY_CACHE && !(op&EFS_FLOCK_UN)) {
        pthread_mutex_unlock(&g_open_mu);return EFS_ERR_BUSY;
    }
    g_open_wait_nodes++;pthread_mutex_unlock(&g_open_mu);
    struct efs_client_wait_request next={0};
    int rc=efs_client_wait_begin(&next,export_id,r->ino,generation,op,owner,start,end);
    if(rc==EFS_OK && order)next.order=*order;
    if(rc==EFS_OK && !w) {
        w=calloc(1,sizeof(*w));
        if(!w){(void)efs_client_wait_cancel(&next,NULL,NULL);rc=EFS_ERR_NOMEM;}
    }
    if(rc!=EFS_OK) {
        pthread_mutex_lock(&g_open_mu);g_open_wait_nodes--;pthread_mutex_unlock(&g_open_mu);efs_client_opid_notify();
        return rc;
    }
    int fresh=*owned==NULL;
    if(!fresh) {
        rc=efs_client_wait_reset(&w->request);
        if(rc!=EFS_OK) {
            (void)efs_client_wait_cancel(&next,NULL,NULL);
            pthread_mutex_lock(&g_open_mu);g_open_wait_nodes--;pthread_mutex_unlock(&g_open_mu);efs_client_opid_notify();
            return rc;
        }
    }
    w->request=next;w->pending=1;w->busy=busy;
    pthread_mutex_lock(&g_open_mu);
    w->sequence=next.q.id.seq;
    if(fresh){w->next=r->waits;r->waits=w;r->wait_count++;}
    if(!w->scheduled){w->scheduled=1;r->wait_pending++;}
    r->retry_order=efs_open_retry_order(r);
    pthread_mutex_unlock(&g_open_mu);
    *owned=w;return EFS_OK;
}

/* Resolve before conflicting work or CLOSE. A known FLOCK grant retains an
 * idle ownership ledger, not an ACK position. Only explicit UNLOCK/RELEASE
 * or last CLOSE converts that ledger to a retained release obligation. */
static int open_wait_barrier(struct efs_open_ref *r,uint64_t owner,uint32_t op,
                              uint64_t start,uint64_t end,int all)
{
    int busy=0;
    for(struct efs_open_wait **pp=&r->waits;*pp;) {
        struct efs_open_wait *w=*pp;
        struct efs_client_wait_request *q=&w->request;
        if(!all && (q->owner!=owner || ((q->op^op)&EFS_FLOCK_FCNTL) ||
                    q->start>=end || start>=q->end)) {pp=&w->next;continue;}
        if(all && r->close_pending && !(q->op&EFS_FLOCK_FCNTL)) {
            open_release_owed(r,w);open_wait_schedule(r,w,1);
        }
        if(__atomic_load_n(&w->busy,__ATOMIC_ACQUIRE)) {
            /* K228: a request of a live descriptor in flight (a process waiting in F_SETLKW) is no reason to refuse the
             * sweep of an open() or of a close that is not the last: only a pending last close has to wait for it. */
            busy|=!all || r->close_pending;pp=&w->next;continue;
        }
        for(;;) {
            q=&w->request;
            if(!q->complete) {
                int rc=q->op&EFS_FLOCK_WAIT?
                    efs_client_wait_cancel(q,efs_client_wait_submit_rpc,NULL):
                    efs_client_wait_resume(q,efs_client_wait_submit_rpc,NULL);
                if(!q->complete)return rc==EFS_OK?EFS_ERR_BUSY:rc;
            }
            if(w->pending) {
                if(q->op&EFS_FLOCK_UN) {
                    /* STALE and NOT_FOUND: nothing is held. A fence or an unregistered session is not proof: the server
                     * keeps locks by session epoch, so the refusal stays this ledger's answer. */
                    if(q->result!=EFS_OK && q->result!=EFS_ERR_STALE &&
                       q->result!=EFS_ERR_NOT_FOUND)return q->result;
                    w->held=0;
                } else if(!(q->op&EFS_FLOCK_FCNTL) && q->result==EFS_OK)w->held=1;
                pthread_mutex_lock(&g_open_mu);
                w->pending=0;g_open_wait_nodes--;w->sequence=UINT64_MAX;
                r->retry_order=efs_open_retry_order(r);
                pthread_mutex_unlock(&g_open_mu);
                efs_client_opid_notify();
            }
            if(w->release_after && w->held) {
                uint64_t generation=q->generation,who=q->owner;
                efs_export_id_t ex=q->export_id;
                int rc=open_wait_start(r,&w,ex,generation,EFS_FLOCK_UN,who,0,UINT64_MAX,0,NULL);
                if(rc!=EFS_OK)return rc;
                continue;
            }
            if(!w->held) {open_wait_remove(r,pp);break;}
            open_wait_schedule(r,w,0);
            pp=&w->next;break;
        }
    }
    return busy?EFS_ERR_BUSY:EFS_OK;
}

/* RELEASE always consults the description's recorded owner, even if the
 * kernel did not mark a failed FLOCK as held. No allocation is needed here. */
int efs_open_flock_release_locked(efs_ino_t ino,uint64_t owner)
{
    pthread_mutex_lock(&g_open_mu);struct efs_open_ref *r=open_ref_find(ino);
    pthread_mutex_unlock(&g_open_mu);
    if(!r)return EFS_OK;
    int fresh=0;
    for(struct efs_open_wait *w=r->waits;w;w=w->next)
        if(!(w->request.op&EFS_FLOCK_FCNTL) && w->request.owner==owner) {
            fresh|=open_release_owed(r,w);open_wait_schedule(r,w,1);
        }
    int rc=open_wait_barrier(r,owner,0,0,UINT64_MAX,0);
    if(fresh && rc!=EFS_OK)open_release_arm(r);
    return rc;
}

/* flock(LOCK_UN) of a live description (the stripe is held). Nothing is owed for a request of this owner that is in
 * flight (a blocking LOCK_EX of another thread of the same description): its outcome is not known, and an unlock owed
 * across it would release the lock the application is then granted (K162). With nothing held the unlock is a no-op,
 * as on Linux: answered OK. With something held and the request in flight it is refused (BUSY) and owes nothing. */
static int open_flock_unlock_locked(efs_ino_t ino,uint64_t owner)
{
    pthread_mutex_lock(&g_open_mu);struct efs_open_ref *r=open_ref_find(ino);
    pthread_mutex_unlock(&g_open_mu);
    if(!r)return EFS_OK;
    int fresh=0,owed=0,flight_held=0,flight=0;
    for(struct efs_open_wait *w=r->waits;w;w=w->next) {
        if((w->request.op&EFS_FLOCK_FCNTL) || w->request.owner!=owner)continue;
        if(__atomic_load_n(&w->busy,__ATOMIC_ACQUIRE)) {flight=1;flight_held|=w->held;continue;}
        fresh|=open_release_owed(r,w);open_wait_schedule(r,w,1);owed=1;
    }
    if(flight && !owed)return flight_held?EFS_ERR_BUSY:EFS_OK;
    int rc=open_wait_barrier(r,owner,0,0,UINT64_MAX,0);
    if(fresh && rc!=EFS_OK)open_release_arm(r);
    return rc;
}

/* K146: a flock release that failed at close is still pending on this row while its lock is held on the server.
 * Another description's acquire here must not be decided before that release is proven: send those releases
 * again now. BUSY waits (the caller retries); any other failure leaves the server's answer to decide. Stripe held. */
static int open_flock_release_drain(struct efs_open_ref *r,uint64_t owner)
{
    for(struct efs_open_wait *w=r->waits;w;) {
        if((w->request.op&EFS_FLOCK_FCNTL) || !w->release_after || w->request.owner==owner) {w=w->next;continue;}
        /* the barrier only touches this owner's ledgers: the next other owner's one survives it */
        struct efs_open_wait *nx=w->next;
        while(nx && nx->request.owner==w->request.owner)nx=nx->next;
        uint64_t who=w->request.owner; /* the barrier may free w */
        int rc=open_wait_barrier(r,who,0,0,UINT64_MAX,0);
        /* BUSY is not now: the acquire waits (efs_fuse_flock_ino). A release the server refuses for good is the
         * owner's and the worker's business: the server's own answer decides this acquire, it never blocks it. */
        if(rc==EFS_ERR_BUSY) {
            /* a resend of the release still going: wait for it. A record of that owner in flight in another thread
             * is that thread's call, not a release: the acquire answers at once. */
            int flight=0;
            for(struct efs_open_wait *v=r->waits;v;v=v->next)
                if(v->request.owner==who && __atomic_load_n(&v->busy,__ATOMIC_ACQUIRE))flight=1;
            if(!flight)efs_client_busy_retry_note();
            return rc;
        }
        w=nx;
    }
    return EFS_OK;
}

/* Returns with the stripe released. Caller has already recorded this
 * description's FLOCK owner while holding this same stripe. */
static int open_lock_call_locked(efs_export_id_t export_id,efs_ino_t ino,uint32_t op,
                                  uint64_t owner,uint64_t start,uint64_t end,
                                  const struct efs_lock_order *order,
                                  struct efs_msg_inode_reply *out,pthread_mutex_t *edge)
{
    if(!start && !end)end=UINT64_MAX;
    if(out)memset(out,0,sizeof(*out));
    pthread_mutex_lock(&g_open_mu);struct efs_open_ref *r=open_ref_find(ino);
    pthread_mutex_unlock(&g_open_mu);
    if(!r || !r->n || !r->leased || r->close_pending) {
        pthread_mutex_unlock(edge);return EFS_ERR_STALE;
    }
    if(!(op&EFS_FLOCK_FCNTL) && (op&EFS_FLOCK_UN)) {
        int rc=open_flock_unlock_locked(ino,owner);
        pthread_mutex_unlock(edge);return rc;
    }
    int rc=(op&EFS_FLOCK_FCNTL)?EFS_OK:open_flock_release_drain(r,owner);
    if(rc==EFS_OK)rc=open_wait_barrier(r,owner,op,start,end,0);
    if(rc!=EFS_OK){pthread_mutex_unlock(edge);return rc;}
    if((op&EFS_FLOCK_FCNTL) && !(op&EFS_FLOCK_WAIT)) {
        /* K226: no ledger is kept for it, so the stripe is not needed across the RPC: with silent members a release
         * held it for the whole 30 s and every other open() of an inode on it waited. */
        pthread_mutex_unlock(edge);
        return efs_client_rpc_flock_ordered(export_id,ino,op,owner,start,end,order,out);
    }
    struct efs_open_wait *w=NULL;
    if(!(op&EFS_FLOCK_FCNTL)) {
        for(struct efs_open_wait *p=r->waits;p;p=p->next)
            if(!(p->request.op&EFS_FLOCK_FCNTL) && p->request.owner==owner){w=p;break;}
    }
    rc=open_wait_start(r,&w,export_id,r->lease_generation,op,owner,start,end,1,order);
    if(rc!=EFS_OK){pthread_mutex_unlock(edge);return rc;}
    int waiting=!!(op&EFS_FLOCK_WAIT);
    if(waiting)pthread_mutex_unlock(edge);
    struct efs_open_intr *in=waiting?t_intr:NULL;
    int stop=0;
    if(in) { /* K228: from here a signal can cancel this request at its member */
        pthread_mutex_lock(&in->mu);in->snap=w->request;in->have=1;stop=in->fired;pthread_mutex_unlock(&in->mu);
    }
    if(stop)rc=efs_client_wait_cancel(&w->request,efs_client_wait_submit_rpc,NULL); /* never sent: ends at once */
    else rc=efs_client_wait_resume(&w->request,efs_client_wait_submit_rpc,NULL);
    if(!w->request.complete && ((op&EFS_FLOCK_WAIT) || !w->request.attempted))
        rc=efs_client_wait_cancel(&w->request,efs_client_wait_submit_rpc,NULL);
    if(in){pthread_mutex_lock(&in->mu);in->have=0;pthread_mutex_unlock(&in->mu);}
    /* Publish without waiting for a stripe after deadline. The row owns w;
     * no access to w, r or a file-handle pointer follows the release-store. */
    rc=w->request.complete?w->request.result:EFS_ERR_NET;
    __atomic_store_n(&w->busy,0,__ATOMIC_RELEASE);
    efs_client_opid_notify(); /* a retry that saw this ledger busy is waiting for exactly this */
    if(!waiting)pthread_mutex_unlock(edge);
    return rc;
}

void efs_open_intr_init(struct efs_open_intr *in){memset(in,0,sizeof(*in));pthread_mutex_init(&in->mu,NULL);}
void efs_open_intr_set(struct efs_open_intr *in){t_intr=in;}
int efs_open_intr_fired(struct efs_open_intr *in)
{
    pthread_mutex_lock(&in->mu);int fired=in->fired;pthread_mutex_unlock(&in->mu);
    return fired;
}
void efs_open_intr_fire(struct efs_open_intr *in)
{
    struct efs_client_wait_request snap;
    pthread_mutex_lock(&in->mu);
    in->fired=1;int send=in->have;
    if(send)snap=in->snap;
    pthread_mutex_unlock(&in->mu);
    if(send)(void)efs_client_wait_interrupt(&snap);
}

int efs_open_lock_call(efs_export_id_t export_id,efs_ino_t ino,uint32_t op,
                        uint64_t owner,uint64_t start,uint64_t end,
                        const struct efs_lock_order *order,struct efs_msg_inode_reply *out)
{
    pthread_mutex_t *edge=open_edge_mu(ino);int rc=wb_lock_budget(edge);
    if(rc!=EFS_OK)return rc;
    return open_lock_call_locked(export_id,ino,op,owner,start,end,order,out,edge);
}

int efs_open_flock_call(efs_ino_t ino,uint32_t op,uint64_t owner,struct efs_file_handle *h)
{
    if(!h || h->ino!=ino)return EFS_ERR_INVAL;
    pthread_mutex_t *edge=open_edge_mu(ino);int rc=wb_lock_budget(edge);
    if(rc!=EFS_OK)return rc;
    if(h->flock_owner_known && h->flock_owner!=owner) {
        pthread_mutex_unlock(edge);return EFS_ERR_STALE;
    }
    h->flock_owner=owner;h->flock_owner_known=1;
    return open_lock_call_locked(g_client.export_id,ino,op,owner,0,UINT64_MAX,NULL,NULL,edge);
}

int efs_close_note(efs_ino_t ino, int *leased)
{
    struct efs_open_ref *r;
    int last = 0, unleased = 0;

    if (leased)
        *leased = 0;
    pthread_mutex_lock(&g_open_mu);
    if ((r = open_ref_find(ino))) {
        if (r->n > 0)
            r->n--;
        if (r->n == 0) {
            if (leased)
                *leased = r->leased;
            unleased = !r->leased;
            if (r->leased || r->wait_count) {
                r->close_pending = 1;
                r->retry_order = efs_open_retry_order(r);
                r->retry_turn = 0;
            } else {
                open_ref_unlink(r);
                free(r);
            }
            last = 1;
        }
    }
    pthread_mutex_unlock(&g_open_mu);
    /* K188: the caller still holds the inode's stripe. A leased file's entry goes where its CLOSE begins (K625). */
    if (last && unleased)
        efs_client_append_closed(ino);
    return last;
}

#if EFS_FAULTS
/* K625 test hooks: while the named file exists the thread waits: a releaser after its last store attempt (no
 * stripe), an open() that has sampled the file's error history. */
static void fault_give_back_hold(const char *env, const char *tag, efs_ino_t ino, int rc)
{
    const char *hold = getenv(env);
    if (hold && !access(hold, F_OK)) {
        fprintf(stderr, "%s ino=%llu rc=%d\n", tag, (unsigned long long)ino, rc);
        while (!access(hold, F_OK))
            usleep(10000);
    }
}
#endif

/* K625/D256. The last store attempt runs before the releaser takes the edge stripe (64 stripes serve all files); what
 * it answered is kept on the row with the number of opens it saw. */
static __thread efs_ino_t t_give_back_releaser, t_give_back_held;

void efs_open_give_back_try(efs_ino_t ino)
{
    t_give_back_releaser = ino;
    t_give_back_held = 0;
    if (!efs_client_append_granted(ino))
        return;
    pthread_mutex_lock(&g_open_mu);
    struct efs_open_ref *r = open_ref_find(ino);
    /* a completed OPEN request stays in the row until the release resets it */
    int due = r && !r->n && r->close_pending && r->leased && (!r->edge.active || (r->edge.complete && (r->edge.flags & EFS_LEASE_EDGE_OPEN)));
    uint64_t opened = due ? r->opened : 0;
    pthread_mutex_unlock(&g_open_mu);
    if (!due)
        return;
    int rc = efs_append_flush_report("release", ino);
#if EFS_FAULTS
    fault_give_back_hold("EFS_FAULT_GIVE_BACK_HOLD_FILE", "test-give-back-hold", ino, rc);
#endif
    pthread_mutex_lock(&g_open_mu);
    if ((r = open_ref_find(ino))) {
        r->tried = opened;
        r->tried_rc = rc;
    }
    pthread_mutex_unlock(&g_open_mu);
}

void efs_open_give_back_done(void)
{
    t_give_back_releaser = 0;
    t_give_back_held = 0;
}

/* Under the edge stripe. 1: drop from *from (the append stripe and the publication slot are held); 0: a plain CLOSE, the bytes
 * stay as before; -1: not now, the retained release goes again. */
static int give_back_due(efs_ino_t ino, int *slot, uint64_t *from)
{
    /* Not a releaser: an open() is finishing the CLOSE, and the bytes stay with the mount that reopens. */
    if (!efs_client_append_granted(ino) || t_give_back_releaser != ino)
        return 0;
    pthread_mutex_lock(&g_open_mu);
    struct efs_open_ref *r = open_ref_find(ino);
    int fresh = r && r->tried && r->tried == r->opened, rc = fresh ? r->tried_rc : EFS_OK; /* no open() since the attempt */
    pthread_mutex_unlock(&g_open_mu);
    if (fresh && rc == EFS_OK)
        return 0;
    if (fresh && rc == EFS_ERR_QUOTA) {
        if ((*slot = efs_client_give_back_claim(ino)) >= 0) {
            /* Never wait here: a flush holds the stripe while it waits for the slot just claimed. */
            if (append_lock_try(ino, "flush", 0) == EFS_OK) {
                int due = efs_client_give_back_reject(ino, from);
                if (due > 0)
                    return 1;
                append_unlock(ino);
                efs_client_give_back_unclaim(*slot);
                if (!due)
                    return 0;
                t_give_back_held = ino;
                return -1;
            }
            efs_client_give_back_unclaim(*slot);
        }
    } else if (fresh && rc != EFS_ERR_BUSY && rc != EFS_ERR_AGAIN) {
        efs_client_give_back_kept(ino, "flush", rc);
        return 0;
    }
    t_give_back_held = ino;
    return -1;
}

/* Caller holds the inode edge stripe. A failed reply retains the old
 * ownership, preventing a fresh OPEN from racing its delayed release. */
static int efs_open_release_pending_run(efs_ino_t ino)
{
    /* W143: read once, per-op path. Any thread may be first: the static is
     * read and set atomically and the function uses its local copy (TSan). */
    static int env_opid_trace_s = -1;
    int env_opid_trace = __atomic_load_n(&env_opid_trace_s, __ATOMIC_ACQUIRE);
    if (env_opid_trace < 0) {
        env_opid_trace = getenv("EFS_OPID_TRACE") != NULL;
        __atomic_store_n(&env_opid_trace_s, env_opid_trace, __ATOMIC_RELEASE);
    }
    struct efs_open_ref *owner = NULL;
    pthread_mutex_lock(&g_open_mu);
    owner = open_ref_find(ino);
    pthread_mutex_unlock(&g_open_mu);
    if(!owner)return EFS_OK;
    int wait_rc=open_wait_barrier(owner,0,0,0,0,1);
    if(wait_rc!=EFS_OK)return wait_rc;
    if(!owner->close_pending)return EFS_OK;
    /* The stripe keeps this row stable. Resolve a possibly committed OPEN
     * before creating its compensating CLOSE; never replace unknown identity. */
    if (owner->adoption.active) {
        int adoption_rc=efs_client_lease_resume(&owner->adoption,0);
        if (!owner->adoption.complete)
            return adoption_rc==EFS_OK?EFS_ERR_BUSY:adoption_rc;
        if (adoption_rc!=EFS_OK && !owner->adoption.revoked) {
            if (owner->adoption.flags!=(EFS_LEASE_EDGE_OPEN|EFS_LEASE_EDGE_CLEAR_PENDING)) return adoption_rc;
            /* A later probe may prove the combined OPEN was refused. It
             * acquired no normal ownership, but still owns CREATE's pending
             * token. Allocate pending-only cleanup before replacing that
             * completed negative identity; admission failure keeps its body. */
            owner->leased=0;
            struct efs_client_lease_request clear={0};
            int rc=efs_client_lease_begin(&clear,ino,owner->lease_generation,
                EFS_LEASE_EDGE_CLEAR_PENDING,owner->adoption.pending_token);
            if (rc!=EFS_OK) return rc;
            if (env_opid_trace)
                fprintf(stderr,"opid-create-adopt: rejected seq=%llu ino=%llu rc=%d terminal=1\n",
                    (unsigned long long)owner->adoption.q.id.seq,(unsigned long long)ino,adoption_rc);
            (void)efs_client_lease_reset(&owner->adoption);
            owner->adoption=clear;
            adoption_rc=efs_client_lease_resume(&owner->adoption,0);
            if ((adoption_rc!=EFS_OK && !owner->adoption.revoked) || !owner->adoption.complete)
                return adoption_rc==EFS_OK?EFS_ERR_BUSY:adoption_rc;
        }
        (void)efs_client_lease_reset(&owner->adoption);
    }
    struct efs_client_lease_request *request = &owner->edge;
    int rc;
    if (request->flags & EFS_LEASE_EDGE_OPEN) {
        rc = efs_client_lease_resume(request, 0);
        if (!request->complete) return rc == EFS_OK ? EFS_ERR_BUSY : rc;
        if (rc == EFS_OK) {
            (void)efs_client_lease_reset(request);
        } else {
            /* A stored negative OPEN acquired nothing; completed global
             * revocation proves any old ownership is no longer active. */
            (void)efs_client_lease_reset(request);
            owner->leased = 0;
        }
    }
    /* K191: the close step must not run before the file's owed abandon is
     * answered; the row keeps its lease until then. */
    if (owner->leased && append_abandon_owed(ino))
        return EFS_ERR_BUSY;
    if (!request->active && owner->leased && owner->lease_generation) {
        int slot = -1;
        uint64_t from = 0;
        int full = give_back_due(ino, &slot, &from);
        if (full < 0)
            return EFS_ERR_BUSY;
        rc = efs_client_lease_begin(request, ino, owner->lease_generation,
                                     EFS_LEASE_EDGE_CLOSE, 0);
        /* Attempt, identity, drop, send: nothing is dropped that no CLOSE will answer for. The request is not sent
         * yet, so its flags may still be set. */
        if (rc == EFS_OK && full && efs_client_give_back_drop(ino, from)) {
            request->flags |= EFS_LEASE_EDGE_GIVE_BACK;
            efs_client_append_closed(ino); /* K188: nothing may claim an end that was just given back */
        }
        if (full) {
            append_unlock(ino);
            efs_client_give_back_unclaim(slot);
        }
        if (rc != EFS_OK) return rc;
    }
    if (request->active) {
        rc = efs_client_lease_resume(request, 0);
        if ((rc != EFS_OK && !request->revoked) || !request->complete)
            return rc == EFS_OK ? EFS_ERR_BUSY : rc;
        (void)efs_client_lease_reset(request);
    }
    pthread_mutex_lock(&g_open_mu);
    struct efs_open_ref *done = open_ref_find(ino);
    if (done && !done->n && done->close_pending && !done->wait_count) {
        /* K188: the row goes, nothing is owed any more. K625: not when an open() finishes the CLOSE of an unstored
         * append: the row it makes next needs the entry for its own last close. */
        if (t_give_back_releaser == ino || !efs_client_append_granted(ino))
            efs_client_append_closed(ino);
        open_ref_unlink(done);
        free(done);
    }
    pthread_mutex_unlock(&g_open_mu);
    return EFS_OK;
}

/* The caller's inode stripe protects request bodies; the table mutex
 * publishes only their scheduling key. A new CLOSE may acquire an identity
 * after close_note. Publish it before returning an ambiguous reply, so a
 * newer unallocated CLOSE cannot starve the identity holding admission. */
int efs_open_release_pending(efs_ino_t ino)
{
    int rc = efs_open_release_pending_run(ino);
    pthread_mutex_lock(&g_open_mu);
    struct efs_open_ref *r = open_ref_find(ino);
    if (r && r->close_pending)
        r->retry_order = efs_open_retry_order(r);
    pthread_mutex_unlock(&g_open_mu);
    return rc;
}

/* A retained last close whose CLOSE edge could not take an identity
 * position (none allocated yet). Caller holds the inode stripe. */
int efs_open_close_unadmitted(efs_ino_t ino)
{
    pthread_mutex_lock(&g_open_mu);
    struct efs_open_ref *r = open_ref_find(ino);
    int waiting = r && !r->n && r->close_pending && r->leased && !r->edge.active && t_give_back_held != ino;
    pthread_mutex_unlock(&g_open_mu);
    return waiting && !append_abandon_owed(ino); /* K191: that wait is not for a position */
}

int wb_lock_budget(pthread_mutex_t *mu)
{
    if (!efs_client_rpc_deadline_ms())
        return pthread_mutex_lock(mu) == 0 ? EFS_OK : EFS_ERR_IO;
    for (;;) {
        if (efs_client_rpc_past_deadline())
            return EFS_ERR_BUSY;
        int rc = pthread_mutex_trylock(mu);
        if (!rc)
            return EFS_OK;
        if (rc != EBUSY)
            return EFS_ERR_IO;
        usleep(1000);
    }
}

/* K21: a row with a pending flock release goes first (the lock of a closed descriptor is held on the server until it is
 * sent), then rows with an identified release, then the least recently visited, then the oldest identity. */
static int open_retry_better(const struct efs_open_ref *r, const struct efs_open_ref *s)
{
    if (!s) return 1;
    if (r->urgent != s->urgent) return r->urgent;
    int ri = r->retry_order != UINT64_MAX, si = s->retry_order != UINT64_MAX;
    if (ri != si) return ri;
    if (r->retry_turn != s->retry_turn) return r->retry_turn < s->retry_turn;
    return r->retry_order < s->retry_order;
}

/* One retained release per iteration, with no RPC under the table mutex. */
static int efs_open_drain_pending(void)
{
    static uint64_t counter; /* protected by g_open_mu */
    efs_ino_t ino = 0;
    struct efs_open_ref *selected = NULL;
    int owed = append_abandon_owed(0);
    pthread_mutex_lock(&g_open_mu);
    for (struct efs_open_ref *r = g_open_refs; r; r = r->next)
        if ((r->wait_pending ||
             (r->close_pending && !(owed && append_abandon_owed(r->ino)))) &&
            open_retry_better(r, selected)) /* K191: an owed CLOSE has no turn */
            selected = r;
    if (selected) ino = selected->ino;
    if (selected) {
        if (counter == UINT64_MAX) {
            for (struct efs_open_ref *r = g_open_refs; r; r = r->next)
                r->retry_turn = 0;
            counter = 0;
        }
        /* Give every retained identity a turn even when an older CLOSE has
         * an unresolved or negative verdict. Never discard that old owner. */
        selected->retry_turn = ++counter;
        selected->urgent = 0;
    }
    pthread_mutex_unlock(&g_open_mu);
    if (!ino) return EFS_OK;
    efs_open_give_back_try(ino);
    pthread_mutex_t *edge = open_edge_mu(ino);
    int rc = wb_lock_budget(edge);
    if (rc != EFS_OK) {
        efs_open_give_back_done();
        return rc;
    }
    rc = efs_open_release_pending(ino);
    efs_open_give_back_done();
    pthread_mutex_lock(&g_open_mu);struct efs_open_ref *waiting=open_ref_find(ino);
    int wait_pending=waiting && waiting->wait_pending;
    pthread_mutex_unlock(&g_open_mu);
    pthread_mutex_unlock(edge);
    if(rc==EFS_ERR_BUSY && wait_pending)return EFS_ERR_AGAIN;
    if (rc == EFS_ERR_BUSY) {
        /* Selection prioritizes every already-identified release. If this
         * row still has no identity, another queue/foreground owner holds
         * the receipt window. Do not scan it 4096 more times under opid_mu;
         * return the pass to CREATE proof, outside the inode stripe. */
        int unadmitted = 0;
        pthread_mutex_lock(&g_open_mu);
        for (struct efs_open_ref *r = g_open_refs; r; r = r->next)
            if (r->ino == ino) {
                unadmitted = r->close_pending && r->retry_order == UINT64_MAX;
                break;
            }
        pthread_mutex_unlock(&g_open_mu);
        if (unadmitted)
            return EFS_ERR_AGAIN;
    }
    return rc == EFS_OK ? EFS_ERR_BUSY : rc;
}

/* Every returned regular descriptor, including CREATE, owns a server lease.
 * The edge stripe prevents a second open returning before proven OPEN,
 * and prevents a delayed last-close release deleting a new lease. */

/* BUSY without durable result proof owns the same OPEN edge. Wait within the
 * caller's single budget rather than return a transient contention as EBUSY
 * or replace an ambiguous identity. A completed rejection remains audible. */
static int efs_open_lease_resume_wait(struct efs_client_lease_request *request)
{
    int rc=EFS_ERR_BUSY;
    while(!efs_client_rpc_past_deadline()) {
        rc=efs_client_lease_resume(request,0);
        if(request->complete || rc!=EFS_ERR_BUSY)break;
        usleep(1000);
    }
    if(!request->complete && efs_client_rpc_past_deadline())rc=EFS_ERR_BUSY;
    return rc;
}

/* Every returned regular descriptor, including CREATE, owns a server lease.
 * The edge stripe prevents a second open returning before proven OPEN,
 * and prevents a delayed last-close release deleting a new lease. */
static int efs_open_acquire_fileid_run(efs_ino_t ino, uint64_t create_generation,
                                      uint64_t pending_token, int *handed_off,
                                      int *admission_busy)
{
    *admission_busy=0;
    pthread_mutex_t *edge = open_edge_mu(ino);
    int lock_rc=wb_lock_budget(edge);
    if(lock_rc!=EFS_OK)return lock_rc;
    int rc = efs_open_release_pending(ino);
    if (rc != EFS_OK) {
        /* Pending release may have deferred local receipt admission. Retry
         * outside the stripe so its oldest owner can make progress too. */
        *admission_busy = rc == EFS_ERR_BUSY;
        pthread_mutex_unlock(edge);
        return rc;
    }
    int first = efs_open_note(ino);
    rc = first < 0 ? first : EFS_OK;
    if (first > 0) {
        uint64_t generation = create_generation;
        int sent = 0; /* a create's open step went out */
        uint32_t count = 1;
        /* A completed retained CREATE supplies authoritative FileID. Other
         * opens fetch it; cached attrs must not invent a generation. The
         * guarded OPEN validates that FileID across truncate/recovery. */
        if (!generation) {
            /* The FileID reply carries chunk 0's record: keep it as the
             * read's mapping. Asking for a 64-chunk window here moved
             * sequential readers' refresh-ahead into every open (98 KB
             * replies, 64 chunk rows read under the metadata leader's KV
             * lock per open; Oct 16 Intel profile). */
            struct efs_chunk_rec *recs = malloc(sizeof(*recs));
            uint64_t pulled = efs_client_map_clock(), seq = efs_client_seq_next();
            count = 1;
            rc = efs_client_rpc_getchunks_fileid(g_client.export_id, ino, 0, 0,
                                               recs, &count, &generation);
            if (rc == EFS_OK && recs && count)
                efs_client_map_install(ino, recs, count, pulled, seq);
            free(recs);
            if (rc == EFS_OK && t_open_read_size)
                efs_client_prefetch_open(ino, t_open_read_size);
        }
        if (rc == EFS_OK && !generation) rc = EFS_ERR_PROTO;
        struct efs_open_ref *owner = NULL;
        pthread_mutex_lock(&g_open_mu);
        owner = open_ref_find(ino);
        pthread_mutex_unlock(&g_open_mu);
        if (rc == EFS_OK) {
            /* First CREATE adoption can establish normal ownership and clear
             * its pending token in one existing atomic lease edge. Keep that
             * exact edge in adoption so failure cleanup resolves it before
             * CLOSE. No other opener can pass the stripe before its verdict. */
            struct efs_client_lease_request *request = pending_token ?
                &owner->adoption : &owner->edge;
            unsigned flags = EFS_LEASE_EDGE_OPEN |
                (pending_token ? EFS_LEASE_EDGE_CLEAR_PENDING : 0);
            uint64_t seen = efs_delegation_surrenders(ino);
            rc = efs_client_lease_begin(request, ino, generation, flags, pending_token);
            if(rc==EFS_ERR_BUSY && !request->active)*admission_busy=1;
            if (rc == EFS_OK) {
                if (pending_token) *handed_off = 1;
                sent = !!pending_token;
                owner->lease_generation = generation;
                efs_open_set_leased(ino);
                rc = efs_open_lease_resume_wait(request);
                if (rc == EFS_OK && !request->complete) rc = EFS_ERR_BUSY;
                /* OPEN has confirmed this exact FileID. The first PUT can
                 * reuse it instead of fetching the same generation again. */
                if (rc == EFS_OK)
                    efs_client_put_fileid_note(ino, generation);
                if (rc == EFS_OK && pending_token) {
                    pthread_mutex_lock(&g_open_mu);
                    owner->created_grant = request->granted;
                    owner->created_seen = seen;
                    pthread_mutex_unlock(&g_open_mu);
                    (void)efs_client_lease_reset(request);
                }
            }
        }
        if (rc != EFS_OK) {
            (void)efs_close_note(ino, NULL);
            (void)efs_open_release_pending(ino);
            /* D83: the step may be applied with its reply lost: the members may have given this mount the rights */
            if (sent)
                efs_delegation_abandon(ino, generation);
        }
    }
    pthread_mutex_unlock(edge);
    return rc;
}

/* Budget includes serialization, FileID lookup, the retained OPEN and any
 * compensating cleanup. Never extend an inherited deadline. */
static int efs_open_acquire_fileid_mode(efs_ino_t ino, uint64_t create_generation,
                                       uint64_t pending_token, int *handed_off)
{
    uint64_t previous=efs_client_rpc_deadline_ms();
    uint64_t deadline=stats_now_ms()+30000;
    if(previous && previous<deadline)deadline=previous;
    efs_client_rpc_set_deadline_ms(deadline);
    int rc=EFS_ERR_BUSY;
    while(!efs_client_rpc_past_deadline()) {
        int admission_busy=0;
        rc=efs_open_acquire_fileid_run(ino,create_generation,pending_token,
                                     handed_off,&admission_busy);
        /* Failed local admission allocates no identity; a retained release
         * keeps its exact identity. Both must retry outside the stripe so
         * an older owner on a colliding inode can finish and free capacity. */
        if(rc!=EFS_ERR_BUSY || !admission_busy)break;
        efs_client_opid_wait(1);
    }
    efs_client_rpc_set_deadline_ms(previous);
    return rc;
}

int efs_open_attach_delegation(efs_ino_t ino, struct fuse_file_info *fi)
{
    pthread_mutex_t *edge = open_edge_mu(ino);
    int rc = wb_lock_budget(edge);
    if (rc != EFS_OK)
        return rc;
    pthread_mutex_lock(&g_open_mu);
    struct efs_open_ref *owner = open_ref_find(ino);
    uint64_t generation = owner && owner->leased ? owner->lease_generation : 0;
    int granted = owner && owner->leased && owner->created_grant;
    uint64_t seen = granted ? owner->created_seen : 0;
    if (owner)
        owner->created_grant = 0;
    pthread_mutex_unlock(&g_open_mu);
    pthread_mutex_unlock(edge);
    return efs_delegation_attach(ino, generation, fi, granted, seen);
}

int efs_open_acquire_fileid(efs_ino_t ino, uint64_t create_generation)
{
    int handed_off = 0;
    return efs_open_acquire_fileid_mode(ino, create_generation, 0, &handed_off);
}

static int efs_open_acquire(efs_ino_t ino)
{
    return efs_open_acquire_fileid(ino, 0);
}

/* CLEAR_PENDING shares the inode stripe with OPEN/CLOSE. A descriptor is
 * returned only after exact adoption proof; rejection retains this request
 * for the last-close compensation path. */
static int efs_open_adopt(efs_ino_t ino,uint64_t generation,uint64_t token,
                          int *handed_off)
{
    *handed_off=0;
    pthread_mutex_t *stripe=open_edge_mu(ino);
    int rc=EFS_ERR_BUSY;
    while(!efs_client_rpc_past_deadline()) {
        int lock_rc=wb_lock_budget(stripe);
        if(lock_rc!=EFS_OK)return lock_rc;
        struct efs_open_ref *owner=NULL;
        pthread_mutex_lock(&g_open_mu);
        owner=open_ref_find(ino);
        pthread_mutex_unlock(&g_open_mu);
        rc=EFS_ERR_STALE;
        int terminal=0;
        if(owner && owner->n && owner->leased && owner->lease_generation==generation) {
            struct efs_client_lease_request *adoption=&owner->adoption;
            if(!adoption->active)
                rc=efs_client_lease_begin(adoption,ino,generation,
                                          EFS_LEASE_EDGE_CLEAR_PENDING,token);
            else if(adoption->ino==ino && adoption->generation==generation &&
                    adoption->pending_token==token &&
                    adoption->flags==EFS_LEASE_EDGE_CLEAR_PENDING)
                rc=EFS_OK;
            if(rc==EFS_OK) {
                *handed_off=1;
                rc=efs_client_lease_resume(adoption,0);
                terminal=adoption->complete;
                if(rc==EFS_OK && terminal)
                    (void)efs_client_lease_reset(adoption);
                else if(rc==EFS_OK)rc=EFS_ERR_BUSY;
            }
        }
        pthread_mutex_unlock(stripe);
        /* Retry only unallocated admission or this exact unknown adoption.
         * A known rejection is final. Waiting never holds the inode stripe. */
        if(rc!=EFS_ERR_BUSY || terminal)break;
        usleep(1000);
    }
    return rc;
}

int efs_open_acquire_created(efs_ino_t ino, uint64_t generation,
                                    uint64_t token, int *handed_off)
{
    *handed_off = 0;
    if (!generation || !token) return EFS_ERR_INVAL;
    uint64_t previous = efs_client_rpc_deadline_ms();
    uint64_t deadline = stats_now_ms() + 30000;
    if (previous && previous < deadline) deadline = previous;
    efs_client_rpc_set_deadline_ms(deadline);
    int rc = efs_open_acquire_fileid_mode(ino, generation, token, handed_off);
    /* Another descriptor already owns the normal lease. Preserve it and
     * clear only this CREATE token using the existing retained adoption. */
    if (rc == EFS_OK && !*handed_off) {
        rc = efs_open_adopt(ino, generation, token, handed_off);
        if (rc != EFS_OK) {
            struct fuse_file_info fi = {0};
            (void)efs_fuse_release_ino(ino, &fi);
        }
    }
    efs_client_rpc_set_deadline_ms(previous);
    return rc;
}

#define EFS_PENDING_CREATES_MAX 128u
#define EFS_PENDING_CREATE_BOUND_MS 30000u /* the ordinary create bound: each drain attempt, and unmount's drain */
static pthread_mutex_t g_pending_create_mu=PTHREAD_MUTEX_INITIALIZER;
static struct efs_pending_create *g_pending_creates;
static unsigned g_pending_create_count;
static int g_pending_full; /* the table-full log state: one line into and one out of full */
static pthread_cond_t g_pending_create_slot; /* a slot was freed */
static pthread_once_t g_pending_create_once=PTHREAD_ONCE_INIT;
static void pending_create_slot_init(void)
{
    pthread_condattr_t attr;
    int rc=pthread_condattr_init(&attr);
#ifndef __APPLE__ /* unit tests only: no condition clock there */
    if(!rc)rc=pthread_condattr_setclock(&attr,CLOCK_MONOTONIC);
#endif
    if(!rc)rc=pthread_cond_init(&g_pending_create_slot,&attr);
    if(rc)abort();
    pthread_condattr_destroy(&attr);
}
/* The oldest queued identity's age (queued identities only: in-flight ones are off the list). Lock held. */
static uint64_t pending_oldest_age_locked(uint64_t now)
{
    uint64_t oldest=now;
    for(struct efs_pending_create *e=g_pending_creates;e;e=e->next)
        if(e->born_ms<oldest)oldest=e->born_ms;
    return now-oldest;
}
/* Waits for a slot until deadline (stats_now_ms clock). EFS_OK with *out; EFS_ERR_IO while the table is full at the
 * deadline (K372 ruling: a new create answers EIO, not BUSY, only while full; no identity is dropped for it);
 * EFS_ERR_NOMEM. */
int efs_pending_create_alloc(uint64_t deadline,struct efs_pending_create **out)
{
    *out=NULL;
    struct efs_pending_create *entry=calloc(1,sizeof(*entry));
    if(!entry)return EFS_ERR_NOMEM;
    pthread_once(&g_pending_create_once,pending_create_slot_init);
    pthread_mutex_lock(&g_pending_create_mu);
    while(g_pending_create_count==EFS_PENDING_CREATES_MAX) {
        uint64_t now=stats_now_ms();
        if(now>=deadline)break;
#ifdef __APPLE__
        uint64_t at=deadline-now;
#else
        uint64_t at=deadline;
#endif
        struct timespec ts={(time_t)(at/1000u),(long)(at%1000u)*1000000L};
#ifdef __APPLE__
        pthread_cond_timedwait_relative_np(&g_pending_create_slot,&g_pending_create_mu,&ts);
#else
        pthread_cond_timedwait(&g_pending_create_slot,&g_pending_create_mu,&ts);
#endif
    }
    int rc=g_pending_create_count==EFS_PENDING_CREATES_MAX?EFS_ERR_IO:EFS_OK;
    if(rc==EFS_OK){
        entry->born_ms=stats_now_ms();
        g_pending_create_count++;*out=entry;
        if(g_pending_create_count==EFS_PENDING_CREATES_MAX && !g_pending_full) {
            g_pending_full=1;
            fprintf(stderr,"k372: pending-create table full: count=%u oldest queued identity age_ms=%llu (new creates answer EIO until a slot frees)\n",
                g_pending_create_count,(unsigned long long)pending_oldest_age_locked(stats_now_ms()));
        }
    }
    pthread_mutex_unlock(&g_pending_create_mu);
    if(rc!=EFS_OK)free(entry);
    return rc;
}
void efs_pending_create_free(struct efs_pending_create *entry)
{
    pthread_mutex_lock(&g_pending_create_mu);g_pending_create_count--;
    if(g_pending_full && g_pending_create_count<EFS_PENDING_CREATES_MAX) {
        g_pending_full=0;
        fprintf(stderr,"k372: pending-create table no longer full: count=%u oldest queued identity age_ms=%llu\n",
            g_pending_create_count,(unsigned long long)pending_oldest_age_locked(stats_now_ms()));
    }
    pthread_cond_broadcast(&g_pending_create_slot);
    pthread_mutex_unlock(&g_pending_create_mu);free(entry);
}
/* Set by efs_pending_create_finish once the session is fenced: an identity queued after it is dropped here, never left on the list. */
static int g_pending_create_closed;
void efs_pending_create_queue(struct efs_pending_create *entry)
{
    entry->next=NULL;
    pthread_mutex_lock(&g_pending_create_mu);
    if(g_pending_create_closed) {
        pthread_mutex_unlock(&g_pending_create_mu);
        fprintf(stderr,"k372: queued identity dropped at unmount: parent=%llu seq=%llu (the session revoke fences the members; the outcome is not probed)\n",
            (unsigned long long)entry->request.wire.create.parent,(unsigned long long)entry->request.wire.q.id.seq);
        efs_client_create_drop(&entry->request);
        efs_pending_create_free(entry);
        return;
    }
    struct efs_pending_create **tail=&g_pending_creates;
    while(*tail)tail=&(*tail)->next;
    *tail=entry;
    pthread_mutex_unlock(&g_pending_create_mu);
}
/* Resolve a CREATE no descriptor owns, then clear only its exact pending token.
 * Never unlink a name after an ambiguous result: other clients may have moved it.
 * EFS_OK: nothing is owed and the entry is freed; otherwise it stays the caller's. */
static int efs_pending_create_step(struct efs_pending_create *entry)
{
    struct efs_client_create_request *request=&entry->request;
    int rc=EFS_OK;
    if(!request->attempted && !request->complete) {
        (void)efs_client_create_cancel(request);
    } else {
        /* K372 (b): an identity whose wait ended unresolved is only sealed or probed, never submitted again. */
        /* claim 2 (K372): a CREATE that was sent is never sent again; its identity is sealed or probed. */
        if(request->abandon || request->attempted) {
            uint64_t end=efs_client_rpc_deadline_ms();
            if(!end)end=stats_now_ms()+30000; /* K372 fix 4: the ordinary create bound, never a 60 s block */
            rc=efs_client_create_abandon(request,end);
        } else rc=efs_client_create_resume(request,0);
        if(!request->complete)goto pending;
        if(request->result==EFS_OK) {
            pthread_mutex_t *stripe=open_edge_mu(request->inode.ino);
            rc=wb_lock_budget(stripe);
            if(rc!=EFS_OK)goto pending;
            rc=efs_open_release_pending(request->inode.ino);
            if(rc==EFS_OK && !entry->cleanup.active)
                rc=efs_client_lease_begin(&entry->cleanup,request->inode.ino,
                    request->generation,EFS_LEASE_EDGE_CLEAR_PENDING,request->wire.q.id.seq);
            if(rc==EFS_OK)rc=efs_client_lease_resume(&entry->cleanup,0);
            pthread_mutex_unlock(stripe);
            if((rc!=EFS_OK && !entry->cleanup.revoked) || !entry->cleanup.complete)goto pending;
            (void)efs_client_lease_reset(&entry->cleanup);
        }
        (void)efs_client_create_reset(request);
    }
    efs_pending_create_free(entry);return EFS_OK;
pending:
    return rc==EFS_OK?EFS_ERR_BUSY:rc;
}
/* K372 (b) pacing: an unanswered abandon waits the standard busy pace (EFS_BUSY_PACE_MS of its tries), then is sent
 * again; each attempt has the ordinary create bound. One line a minute per identity says it is still unanswered. */
static void efs_pending_abandon_pace(struct efs_pending_create *entry,uint64_t now)
{
    entry->tries++;
    entry->not_before_ms=now+EFS_BUSY_PACE_MS(entry->tries);
    if(now>=entry->log_ms) {
        fprintf(stderr,"k372: abandon still unanswered: parent=%llu seq=%llu tries=%u (the identity stays queued until a seal or the session fence)\n",
            (unsigned long long)entry->request.wire.create.parent,(unsigned long long)entry->request.wire.q.id.seq,entry->tries);
        entry->log_ms=now+60000;
    }
}
static int efs_pending_create_drain(void)
{
    pthread_mutex_lock(&g_pending_create_mu);
    struct efs_pending_create *entry=g_pending_creates;
    if(entry)g_pending_creates=entry->next;
    unsigned count=g_pending_create_count;
    pthread_mutex_unlock(&g_pending_create_mu);
    if(!entry)return count?EFS_ERR_BUSY:EFS_OK;
    uint64_t now=stats_now_ms();
    if(efs_client_session_fenced()) {
        /* The latch is the mount's, set by a FENCED reply from any shard; this identity's shard may not be among
         * them, so a create there can still apply. Dropped with the outcome unknown, as at unmount. */
        fprintf(stderr,"k372: queued identity dropped, session fenced, outcome unknown: parent=%llu seq=%llu (the name may appear)\n",
            (unsigned long long)entry->request.wire.create.parent,(unsigned long long)entry->request.wire.q.id.seq);
        efs_client_create_drop(&entry->request);
        efs_pending_create_free(entry);
        return EFS_ERR_BUSY;
    }
    if(entry->not_before_ms>now) { /* paced: not yet */
        efs_pending_create_queue(entry);
        return EFS_ERR_BUSY;
    }
    /* One attempt per step, inside its own ordinary create bound; the pace starts from the time the attempt ended. */
    int abandon=entry->request.abandon && !entry->request.complete;
    uint64_t previous=efs_client_rpc_deadline_ms();
    if(abandon)efs_client_rpc_set_deadline_ms(stats_now_ms()+EFS_PENDING_CREATE_BOUND_MS);
    int rc=efs_pending_create_step(entry);
    efs_client_rpc_set_deadline_ms(previous);
    if(rc==EFS_OK)return EFS_ERR_BUSY;
    if(abandon && !entry->request.complete)
        efs_pending_abandon_pace(entry,stats_now_ms());
    efs_pending_create_queue(entry);
    return rc;
}
/* The unmount latch belongs to one mount: a retry worker started again in this process takes identities again (K372 fix 7). */
void efs_pending_create_reopen(void)
{
    pthread_mutex_lock(&g_pending_create_mu);
    g_pending_create_closed=0;
    pthread_mutex_unlock(&g_pending_create_mu);
}
/* K372 ruling: unmount drains the queued identities to one ordinary bound. Whatever stays unanswered stays queued for
 * efs_pending_create_finish, which runs after the session revoke. */
static void efs_pending_create_stop_drain(void)
{
    uint64_t previous=efs_client_rpc_deadline_ms();
    uint64_t end=stats_now_ms()+EFS_PENDING_CREATE_BOUND_MS;
    efs_client_rpc_set_deadline_ms(end);
    for(unsigned pass=0;efs_pending_create_drain()!=EFS_OK;pass++)
        if(efs_client_retry_pause(pass)!=EFS_OK)break; /* the bound passed */
    efs_client_rpc_set_deadline_ms(previous);
}
/* Called after the session revoke at unmount. Fenced: no held create can apply on any touched shard, so the identities
 * still queued are dropped with the outcome unknown (the name may appear, L44). Not fenced: they stay queued and the
 * caller reports the unmount unclean. Returns the identities left queued. */
unsigned efs_pending_create_finish(int fenced)
{
    pthread_mutex_lock(&g_pending_create_mu);
    if(!fenced) {
        unsigned left=g_pending_create_count;
        pthread_mutex_unlock(&g_pending_create_mu);
        return left;
    }
    struct efs_pending_create *entry=g_pending_creates;
    g_pending_creates=NULL;
    g_pending_create_closed=1;
    pthread_mutex_unlock(&g_pending_create_mu);
    while(entry) {
        struct efs_pending_create *next=entry->next;
        fprintf(stderr,"k372: queued identity dropped at unmount, session fenced, outcome unknown: parent=%llu seq=%llu (the name may appear)\n",
            (unsigned long long)entry->request.wire.create.parent,(unsigned long long)entry->request.wire.q.id.seq);
        efs_client_create_drop(&entry->request);
        efs_pending_create_free(entry);
        entry=next;
    }
    return 0;
}
/* K192: mknod() opens no descriptor, so nothing adopts its pending token. It is
 * cleared here on the caller's deadline, as open(O_CREAT) adopts its own before
 * returning: a call that settles holds its slot only while it runs. The retry pass
 * frees one slot per 100 ms, so it gets only what is still owed. */
void efs_pending_create_settle(struct efs_pending_create *entry,uint64_t deadline)
{
    uint64_t previous=efs_client_rpc_deadline_ms();
    if(previous && previous<deadline)deadline=previous;
    efs_client_rpc_set_deadline_ms(deadline);
    int rc=EFS_ERR_BUSY;
    while(!efs_client_rpc_past_deadline()) {
        /* A full identity window wakes this when an identity ends; a lost
         * exchange or an election has no local event, so 1 ms bounds the wait. */
        uint64_t sig=efs_client_opid_sig();
        rc=efs_pending_create_step(entry);
        if(rc==EFS_OK || entry->cleanup.complete) /* freed, or a recorded answer a retry cannot change */
            break;
        if(rc!=EFS_ERR_BUSY && rc!=EFS_ERR_NET && rc!=EFS_ERR_NOT_PRIMARY)break;
        efs_client_opid_wait_changed(sig,1);
    }
    efs_client_rpc_set_deadline_ms(previous);
    if(rc!=EFS_OK)efs_pending_create_queue(entry);
}

/* A lost last-close reply must not pin the shared ACK indefinitely until
 * unmount. Retry oldest ownership first, with bounded per-pass RPC time. */
static pthread_t g_open_retry_thread;
static int g_open_retry_running, g_open_retry_started;
/* K440: the worker waits for its next pass on this condition, so a stop ends the wait at once (a 100 ms usleep held
 * efs_open_retry_stop's join, and with it unmount and exit, for up to 100 ms). */
static pthread_mutex_t g_open_retry_mu = PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t g_open_retry_cv;
static pthread_once_t g_open_retry_once = PTHREAD_ONCE_INIT;
static void open_retry_cv_once(void) { efs_open_retry_cv_init(&g_open_retry_cv); }
/* EFS_OPEN_RETRY_STATS=1: the longest pass of the worker (every duty but the sleep), printed at stop. K150
 * review: the receipt collector runs in its own thread, so a group without a leader must not show here. */
static uint64_t g_pass_max_ms, g_pass_n, g_duty_max_ms[3];
/* Both queues share the bounded identity window. A lease admission wait
 * can consume the entire pass while an older abandoned CREATE owns the
 * slot that would unblock it. Reserve half the pass for CREATE proof;
 * neither queue may starve the other or extend the caller's deadline. */
static int (*g_owed_hook)(void);
void efs_open_set_retry_hook(int (*hook)(void)) { g_owed_hook = hook; }

int efs_open_retry_pass(uint64_t deadline)
{
#if EFS_FAULTS
    /* K146 test hook: while the named file exists the retry pass does nothing, so a test decides which path acts */
    const char *hold = getenv("EFS_FAULT_OPEN_RETRY_HOLD_FILE");
    if (hold && !access(hold, F_OK))
        return EFS_OK;
#endif
    /* K191: here, not in the worker's loop, so a controlled stop's passes start
     * a refused sender too, also when the worker itself never started. */
    append_abandon_pass();
    uint64_t previous = efs_client_rpc_deadline_ms();
    if (previous && previous < deadline)
        deadline = previous;
    uint64_t now = stats_now_ms();
    if (deadline <= now)
        return EFS_ERR_BUSY;
    uint64_t share = (deadline - now) / 2;
    if (share > 500)
        share = 500;
    uint64_t split = now + share;
    efs_client_rpc_set_deadline_ms(split);
    /* Drain as many retained releases as the share allows; one per pass
     * (10/s) could never keep up with a stream of failed last closes. */
    int lease_rc = EFS_OK;
    for (unsigned i = 0; i < OPEN_DRAIN_PER_PASS && !efs_client_rpc_past_deadline(); i++) {
        lease_rc = efs_open_drain_pending();
        if (lease_rc == EFS_ERR_AGAIN) {
            lease_rc = EFS_ERR_BUSY; /* retained, but admission is elsewhere */
            break;
        }
        if (lease_rc == EFS_OK)
            break; /* nothing retained */
    }
    efs_client_rpc_set_deadline_ms(deadline);
    int create_rc = efs_pending_create_drain();
    if (g_owed_hook) { /* K226: record-lock releases no member answered; a pending create must not hold them back */
        int owed_rc = g_owed_hook();
        if (create_rc == EFS_OK)
            create_rc = owed_rc;
    }
    efs_client_rpc_set_deadline_ms(previous);
    if (lease_rc == EFS_OK && append_abandon_owed(0))
        lease_rc = EFS_ERR_BUSY; /* K191: a controlled stop is refused */
    return lease_rc != EFS_OK ? lease_rc : create_rc;
}

/* Earliest future idle deadline seen by this worker's current scan. */
static _Thread_local uint64_t g_append_due_ms;

static void *efs_open_retry_worker(void *unused)
{
    (void)unused;
    while (__atomic_load_n(&g_open_retry_running,__ATOMIC_ACQUIRE)) {
        uint64_t pass0=stats_now_ms(),d1,d2,d3;
        (void)efs_open_retry_pass(pass0+1000);
        d1=stats_now_ms();
        /* releases up to K159_PINS pins (each may spin CLOSE_ADMIT_SPINS in release.c): bounded, delays the next
         * append_publish_idle of this pass only */
        lookup_pin_expire();
        d2=stats_now_ms();
        g_append_due_ms = 0;
        append_publish_idle();
        d3=stats_now_ms();
        uint64_t pass_ms=d3-pass0;
        g_pass_n++;
        if (pass_ms>g_pass_max_ms) g_pass_max_ms=pass_ms;
        if (d1-pass0>g_duty_max_ms[0]) g_duty_max_ms[0]=d1-pass0;
        if (d2-d1>g_duty_max_ms[1]) g_duty_max_ms[1]=d2-d1;
        if (d3-d2>g_duty_max_ms[2]) g_duty_max_ms[2]=d3-d2;
        /* Do not sleep past an observed idle deadline. A later write moves
         * the deadline and the next scan rechecks the actual idle age. */
        uint64_t delay_ms = 100;
        if (g_append_due_ms && g_append_due_ms <= d3)
            delay_ms = 0;
        else if (g_append_due_ms && g_append_due_ms - d3 < delay_ms)
            delay_ms = g_append_due_ms - d3;
        if (delay_ms)
            efs_open_retry_pause(&g_open_retry_mu, &g_open_retry_cv, delay_ms, &g_open_retry_running);
    }
    return NULL;
}
void efs_open_retry_start(void)
{
    pthread_once(&g_open_retry_once, open_retry_cv_once);
    efs_pending_create_reopen();
    __atomic_store_n(&g_open_retry_running,1,__ATOMIC_RELEASE);
    efs_client_receipt_collector_start();
    if(pthread_create(&g_open_retry_thread,NULL,efs_open_retry_worker,NULL)==0)
        g_open_retry_started=1;
    else {
        __atomic_store_n(&g_open_retry_running,0,__ATOMIC_RELEASE);
        fprintf(stderr,"efs-fuse: lease retry worker unavailable; releases require synchronous retry\n");
    }
}
int efs_open_retry_running(void)
{
    return __atomic_load_n(&g_open_retry_running,__ATOMIC_ACQUIRE);
}
void efs_open_retry_stop(void)
{
    pthread_mutex_lock(&g_open_retry_mu);
    __atomic_store_n(&g_open_retry_running,0,__ATOMIC_RELEASE);
    pthread_cond_broadcast(&g_open_retry_cv);
    pthread_mutex_unlock(&g_open_retry_mu);
    append_abandon_stop();
    efs_client_receipt_collector_stop();
    if(g_open_retry_started){pthread_join(g_open_retry_thread,NULL);g_open_retry_started=0;}
    efs_pending_create_stop_drain();
    if(getenv("EFS_OPEN_RETRY_STATS"))
        fprintf(stderr,"efs-fuse: open-retry worker passes=%llu max_pass_ms=%llu retry_pass=%llu pin_expire=%llu publish_idle=%llu\n",
                (unsigned long long)g_pass_n,(unsigned long long)g_pass_max_ms,(unsigned long long)g_duty_max_ms[0],
                (unsigned long long)g_duty_max_ms[1],(unsigned long long)g_duty_max_ms[2]);
}

/* Client-cache design Part A, pin rule 2: a ghost (nlink=0) row is
 * evictable only once no fd has it open. */
int efs_client_ino_is_open(efs_ino_t ino)
{
    struct efs_open_ref *r;
    int open = 0;

    pthread_mutex_lock(&g_open_mu);
    r = open_ref_find(ino);
    open = r != NULL;
    pthread_mutex_unlock(&g_open_mu);
    return open;
}

unsigned efs_open_retained(void)
{
    unsigned retained = 0;

    pthread_mutex_lock(&g_open_mu);
    for (struct efs_open_ref *r = g_open_refs; r; r = r->next) {
        retained+=r->wait_pending;
        if (!r->n && r->close_pending)retained++;
    }
    pthread_mutex_unlock(&g_open_mu);
    return retained;
}

/* append.c's share of a row: the burst and handoff fields (open.h). */
uint64_t efs_open_append_handoff(efs_ino_t ino, int *publishing)
{
    uint64_t until = 0;

    *publishing = 0;
    pthread_mutex_lock(&g_open_mu);
    struct efs_open_ref *r = open_ref_find(ino);
    if (r) {
        *publishing = r->append_pub != NULL;
        until = r->append_handoff_ms;
    }
    pthread_mutex_unlock(&g_open_mu);
    return until;
}

static struct efs_cv g_append_pub_cv = EFS_CV_INIT; /* a publication ended; g_open_mu */

/* K171: wait for the publication running on ino's row, following its record: B
 * without progress of it ends the wait (a publisher without a scope: B from w's
 * begin), and the thread deadline clips. w is the caller's, begun by it. */
int efs_open_append_published_wait(efs_ino_t ino, struct efs_wait *w)
{
    struct efs_progress publisher;
    int rc = EFS_OK;

    pthread_mutex_lock(&g_open_mu);
    for (;;) {
        efs_progress_set(&publisher, &g_append_pub_cv);
        struct efs_open_ref *r = open_ref_find(ino);
        if (!r || !r->append_pub)
            break;
        if (r->append_pub->rec)
            efs_progress_merge(&publisher, r->append_pub->rec, &g_append_pub_cv);
        rc = efs_wait_cond(w, &g_append_pub_cv, &g_open_mu, &publisher, 0);
        if (rc != EFS_OK)
            break;
    }
    efs_wait_end(w, &publisher);
    pthread_mutex_unlock(&g_open_mu);
    return rc;
}

/* g_open_mu held: r's publication starts; its waiters follow the caller. */
static void append_pub_start(struct efs_open_ref *r, struct efs_watch *pub)
{
    struct efs_progress *rec = efs_wait_record();
    r->append_pub = pub;
    if (rec)
        efs_watch_set(pub, rec, &g_append_pub_cv);
}

/* g_open_mu held: the publisher leaves, with its row or without it (a last
 * close and a new open fit between an idle publication and its end). The row if
 * it is still this publication's. */
static struct efs_open_ref *append_pub_end(efs_ino_t ino, struct efs_watch *pub)
{
    efs_watch_drop(pub);
    efs_cv_broadcast(&g_append_pub_cv);
    struct efs_open_ref *r = open_ref_find(ino);
    if (!r || r->append_pub != pub)
        return NULL;
    r->append_pub = NULL;
    return r;
}

static void append_list_push(struct efs_open_ref *r)
{
    r->anext = NULL;
    r->aprev = g_append_tail;
    if (g_append_tail) g_append_tail->anext = r; else g_append_head = r;
    g_append_tail = r;
    r->alisted = 1;
}

/* Bound unpublished append ownership even for an fd kept open indefinitely.
 * Publishing at most 32 writes (or one second) amortizes PUT/REPORT while
 * keeping reservation completion below the RPC budget and giving a peer
 * an opportunity to acquire the append cursor. Every write is counted and
 * stamped, also while a publication runs: whatever is written after one
 * began is a new burst for a later publication. */
int efs_open_append_burst_note(efs_ino_t ino, uint64_t now,
                               struct efs_watch *pub)
{
    int publish = 0;

    pthread_mutex_lock(&g_open_mu);
    struct efs_open_ref *r = open_ref_find(ino);
    if (r) {
        /* K143: the age clock starts at the first successful reserve of a
         * burst (efs_open_append_burst_begin), not here: a mount queued behind
         * others for the file would spend its second waiting. */
        if (!r->append_pub &&
            (r->append_burst >= 32 ||
             (r->append_burst_ms && now > r->append_burst_ms &&
              now - r->append_burst_ms >= 1000))) {
            publish = 1;
            append_pub_start(r, pub);
            r->append_burst = 0;
            r->append_burst_ms = 0;
        }
        r->append_burst++;
        r->append_last_ms = now;
        if (!r->alisted)
            append_list_push(r);
    }
    pthread_mutex_unlock(&g_open_mu);
    return publish;
}

/* The mount holds the file: its first reserve of a burst has succeeded. */
void efs_open_append_burst_begin(efs_ino_t ino, uint64_t now)
{
    pthread_mutex_lock(&g_open_mu);
    struct efs_open_ref *r = open_ref_find(ino);
    if (r && !r->append_burst_ms)
        r->append_burst_ms = now;
    pthread_mutex_unlock(&g_open_mu);
}

void efs_open_append_write_begin(efs_ino_t ino)
{
    pthread_mutex_lock(&g_open_mu);
    struct efs_open_ref *r = open_ref_find(ino);
    if (r)
        r->append_inflight++;
    pthread_mutex_unlock(&g_open_mu);
}

void efs_open_append_write_end(efs_ino_t ino, uint64_t now)
{
    pthread_mutex_lock(&g_open_mu);
    struct efs_open_ref *r = open_ref_find(ino);
    if (r) {
        if (r->append_inflight)
            r->append_inflight--;
        if (r->append_last_ms < now)
            r->append_last_ms = now;
    }
    pthread_mutex_unlock(&g_open_mu);
}

/* Idle publication (K129). A file is idle when no append write is in flight on
 * it and its last accepted write is a full bound old; a file written more often than that is published by the
 * write path's own bound and is never taken here. */
static int append_row_idle(const struct efs_open_ref *r, uint64_t now)
{
    return r->append_burst && !r->append_inflight && now > r->append_last_ms &&
           now - r->append_last_ms >= 1000;
}

/* The next idle row not yet looked at in pass `pass` (rows are rotated to the
 * list tail, so a row that stays busy cannot starve the others and none is
 * visited twice in a pass). The row is not marked: the caller takes the
 * stripe first, then efs_open_append_idle_begin. Visits only the
 * append-active list, never the table. */
int efs_open_append_idle_take(uint64_t now, uint64_t pass, efs_ino_t *ino)
{
    int found = 0;

    pthread_mutex_lock(&g_open_mu);
    for (struct efs_open_ref *r = g_append_head, *nx; r; r = nx) {
        nx = r->anext;
        if (r->apass == pass)
            break; /* rotated rows: the rest of the list was visited */
        if (!r->append_burst) {
            append_list_unlink(r);
            continue;
        }
        if (r->append_pub || r->append_inflight)
            continue;
        if (!append_row_idle(r, now)) {
            uint64_t due = r->append_last_ms + 1000;
            if (!g_append_due_ms || due < g_append_due_ms)
                g_append_due_ms = due;
            continue;
        }
        r->apass = pass;
        *ino = r->ino;
        append_list_unlink(r);
        append_list_push(r);
        found = 1;
        break;
    }
    pthread_mutex_unlock(&g_open_mu);
    return found;
}

/* With the stripe held: claim the row for publication if it is still idle
 * as of `now` (a write may have landed since the take). The burst is emptied
 * here, so a write after this point is a new burst. */
int efs_open_append_idle_begin(efs_ino_t ino, uint64_t now,
                               struct efs_watch *pub)
{
    int ok = 0;

    pthread_mutex_lock(&g_open_mu);
    struct efs_open_ref *r = open_ref_find(ino);
    if (r && !r->append_pub && append_row_idle(r, now)) {
        append_pub_start(r, pub);
        r->append_burst = 0;
        r->append_burst_ms = 0;
        ok = 1;
    }
    pthread_mutex_unlock(&g_open_mu);
    return ok;
}

/* End an idle publication. EFS_OK: the handoff window opens for a competing
 * client; when `left` (bytes still unpublished, e.g. queued writes) the row
 * stays armed and is looked at again one bound later. rc != EFS_OK: the bytes
 * stay unpublished, the next write publishes first and the idle pass tries
 * again one bound later. */
void efs_open_append_idle_done(efs_ino_t ino, int rc, int left, uint64_t done_ms,
                               struct efs_watch *pub)
{
    pthread_mutex_lock(&g_open_mu);
    struct efs_open_ref *r = append_pub_end(ino, pub);
    if (r) {
        if (rc != EFS_OK || left) {
            if (rc != EFS_OK)
                r->append_burst = 32;
            else if (!r->append_burst)
                r->append_burst = 1;
            if (r->append_last_ms < done_ms)
                r->append_last_ms = done_ms;
            if (!r->alisted)
                append_list_push(r);
        }
        if (rc == EFS_OK)
            r->append_handoff_ms = done_ms + 100;
    }
    pthread_mutex_unlock(&g_open_mu);
}

void efs_open_append_burst_published(efs_ino_t ino, int rc, uint64_t done_ms,
                                     struct efs_watch *pub)
{
    pthread_mutex_lock(&g_open_mu);
    struct efs_open_ref *r = append_pub_end(ino, pub);
    if (r) {
        /* BUSY backoff caps at 64 ms. Leave a 100 ms admission window
         * after durable publication so a competing client can retry. */
        if (rc == EFS_OK) {
            /* Age measures unpublished ownership, not time spent completing
             * the previous publication. A slow REPORT must not consume the
             * next burst's entire age budget before its first write. */
            r->append_burst_ms = 0;
            r->append_handoff_ms = done_ms + 100;
        } else {
            /* The next write has not been accepted. Retry the outstanding
             * publication before opening a fresh burst after a failed drain. */
            r->append_burst = 32;
        }
    }
    pthread_mutex_unlock(&g_open_mu);
}

/* Part D: kernel page cache is the coherence hole. FOPEN_DIRECT_IO on
 * every regular open (not just O_DIRECT). Application O_DIRECT still
 * requires 4 KiB alignment; FOPEN_DIRECT_IO does not — the kernel
 * sends ordinary unaligned FUSE reads/writes once cache is bypassed.
 * libfuse 3.10.2 fuse_reply_open cannot set FOPEN_PARALLEL_DIRECT_WRITES.
 * Requests ARE 1 MiB here (Oct 1 2026 strace of a 1 MiB dd: read(/dev/fuse)
 * = 1048656, reply writev = 1048592): libfuse 3.10.2 negotiates
 * FUSE_MAX_PAGES with max_write, so a 1 MiB write() is one FUSE request
 * and eight 128 KiB chunks per ll_write_buf. */
void fuse_fi_direct_io(struct fuse_file_info *fi)
{
    if (!fi)
        return;
    fi->direct_io = 1;
    fi->keep_cache = 0;
}

int fuse_odirect_unaligned(const struct fuse_file_info *fi,
                                  off_t offset, size_t size)
{
    return fi && (fi->flags & O_DIRECT) &&
           ((offset & 4095) || (size & 4095));
}

/* OPEN names an inode, not a path. NOT_FOUND here means the inode the kernel
 * resolved was removed after its LOOKUP (a peer renamed over the name): ESTALE
 * makes the VFS walk the caller's own path again (do_filp_open, LOOKUP_REVAL),
 * which returns the new file, or ENOENT if the name is truly gone (K131).
 * Sound only because entry_timeout and attr_timeout are 0 (lookup.c:18-19): the
 * kernel keeps no dentry across opens, so the re-walk is a fresh LOOKUP and
 * cannot hit the same stale nodeid again. */
int open_gone_errno(int rc, efs_ino_t ino)
{
    int e = rc == EFS_ERR_NOT_FOUND ? -ESTALE : fuse_stat_errno(rc);
    if (e == -EBUSY) { /* K470: Linux lists no EBUSY for open(); the wait is used up */
        fuse_open_eio_note(ino, rc);
        e = -EIO;
    }
    return e;
}

static int efs_fuse_open_ino_run(fuse_ino_t ino, struct fuse_file_info *fi)
{
    int vk = virt_kind(ino);
    if (vk == 1 || vk == 2) {
        int access = virtual_access(virt_parent(ino));
        if (access) return access;
    }
    if (vk == 1) {
        if (!feature_enabled(EFS_FEATURE_STATS))
            return -ENOENT;
        if ((fi->flags & O_ACCMODE) != O_RDONLY)
            return -EACCES;
        struct stats_ent snapshot;
        int rc = stats_snapshot(virt_parent(ino), &snapshot);
        if (rc) return rc;
        rc = virtual_file_open(fi, ino, snapshot.text, snapshot.len);
        if (rc) return rc;
        fuse_fi_direct_io(fi);
        return 0;
    }
    if (vk == 3) {
        efs_ino_t dir_ino;
        char term[EFS_MAX_NAME];
        char query_path[EFS_MAX_PATH];
        if (!commands_enabled())
            return -ENOENT;
        if ((fi->flags & O_ACCMODE) != O_RDONLY)
            return -EACCES;
        if (vq_lookup(ino, &dir_ino, term, sizeof(term)) != 0)
            return -ENOENT;
        if (command_script(term)) {
            int access=virtual_access(dir_ino);if (access) return access;
            int rc=virtual_file_open(fi,ino,efs_command_source,sizeof(efs_command_source)-1);
            if (!rc) fuse_fi_direct_io(fi);
            return rc;
        }
        snprintf(query_path,sizeof(query_path),"/%s/%s",EFS_FIND_NAME,term);
        int rc = find_res_open(fi, ino, dir_ino, query_path, term);
        if (rc) return rc;
        fuse_fi_direct_io(fi);
        return 0;
    }
    if (vk == 2 || vk == 4)
        return -EISDIR;

    struct efs_inode row;
    int lrc = efs_client_stat_refresh((efs_ino_t)ino, &row);
    if (lrc != EFS_OK)
        return open_gone_errno(lrc, (efs_ino_t)ino);
    {
        const struct fuse_ctx *ctx = ll_ctx();
        int mask = fuse_open_access_mask(fi ? fi->flags : O_RDONLY);
        if (mask && ctx && check_access(&row, ctx->uid, ctx->gid, mask) != 0)
            return -EACCES;
    }
    if (fi) {
        fi->fh = row.ino;
        fuse_fi_direct_io(fi);
    }
    if (fi && (fi->flags & O_TRUNC) && (fi->flags & O_ACCMODE) != O_RDONLY) {
        if (efs_mode_is_dir(row.mode))
            return -EISDIR;
        int trc = efs_fuse_truncate_ino(row.ino, 0, fi);
        if (trc == -EBUSY)
            trc = -EIO; /* K510: POSIX open() has no EBUSY for this, and no program retries it */
        if (trc != 0)
            return trc == -ENOENT ? -ESTALE : trc; /* inode removed under the truncate: re-walk */
    }
    if (fi && !efs_mode_is_dir(row.mode)) {
        int frc = efs_file_open(fi, row.ino);
        if (frc)
            return frc;
    }
    if (fi && !efs_mode_is_dir(row.mode)) {
        t_open_read_size = (fi->flags & O_ACCMODE) == O_RDONLY && S_ISREG(row.mode) ?
            row.size : 0;
        /* Only this call's fresh authoritative row may supply FileID. A
         * write-only append does not need OPEN's read mapping/prefetch; its
         * partial close still obtains fresh merge-base authority. */
        int reuse = row.generation && S_ISREG(row.mode) &&
                    (fi->flags & O_ACCMODE) == O_WRONLY &&
                    (fi->flags & O_APPEND) && !(fi->flags & O_TRUNC);
#if EFS_FAULTS
        fault_give_back_hold("EFS_FAULT_OPEN_SAMPLED_HOLD_FILE", "test-open-sampled-hold", row.ino, 0);
#endif
        int hrc = reuse ? efs_open_acquire_fileid(row.ino, row.generation) :
                          efs_open_acquire(row.ino);
        t_open_read_size = 0;
        if (hrc != EFS_OK) {
            efs_file_close(fi);
            return open_gone_errno(hrc, row.ino);
        }
        if (S_ISREG(row.mode)) {
            hrc = efs_open_attach_delegation(row.ino, fi);
            if (hrc != EFS_OK) {
                (void)efs_fuse_release_ino(row.ino, fi);
                return open_gone_errno(hrc, row.ino); /* K285: a refused flush's QUOTA is ENOSPC, never EIO */
            }
        }
    }
    return 0;
}

/* OPEN's staged row must survive until the open-reference pin takes over.
 * stat_ino drops its table locks before permission checks and OPEN lease
 * acquisition; without an operation pin the evictor can remove the exact
 * EOF in that gap, and a later buffered write has no row to update. */
int efs_fuse_open_ino(fuse_ino_t ino, struct fuse_file_info *fi)
{
    if (virt_kind(ino))
        return efs_fuse_open_ino_run(ino, fi);
    efs_client_stage_pin((efs_ino_t)ino);
    int rc = efs_fuse_open_ino_run(ino, fi);
    efs_client_stage_unpin((efs_ino_t)ino);
    return rc;
}


/* K473: read() returns no EBUSY: a cancelled or out-of-rounds read (efs_client_read, shared mode) is EIO. */
static int read_errno(int rc)
{
    return rc == EFS_ERR_BUSY ? -EIO : efs_rc_to_errno(rc);
}

int efs_fuse_read_ino(fuse_ino_t ino, char *buf, size_t size, off_t offset,
                             struct fuse_file_info *fi)
{
    int vk = virt_kind(ino);
    if ((vk == 1 || vk == 3) && fi) {
        /* Startup policy revokes new queries, not bytes already owned by an
         * authorized descriptor. No server/index work is needed for this read. */
        struct efs_file_handle *h = efs_file_handle(fi);
        if (!h || !h->snapshot) return -EBADF;
        if (offset < 0) return -EINVAL;
        if ((uint64_t)offset >= h->snapshot_len) return 0;
        size_t n = h->snapshot_len - (size_t)offset;
        if (n > size) n = size;
        memcpy(buf, h->snapshot + offset, n);
        return (int)n;
    }
    if (vk == 1) {
        struct stats_ent e;
        if (!feature_enabled(EFS_FEATURE_STATS))
            return -ENOENT;
        if (stats_snapshot(virt_parent(ino), &e) != 0)
            return -ENOENT;
        if (offset >= e.len)
            return 0;
        size_t avail = (size_t)e.len - (size_t)offset;
        if (avail > size)
            avail = size;
        memcpy(buf, e.text + offset, avail);
        return (int)avail;
    }
    if (vk == 3) {
        efs_ino_t dir_ino;
        char term[EFS_MAX_NAME];
        char query_path[EFS_MAX_PATH];
        if (!commands_enabled())
            return -ENOENT;
        if (vq_lookup(ino, &dir_ino, term, sizeof(term)) != 0)
            return -ENOENT;
        snprintf(query_path,sizeof(query_path),"/%s/%s",EFS_FIND_NAME,term);
        return find_query_read(dir_ino, query_path, term, buf, size, offset);
    }
    if (vk == 2 || vk == 4)
        return -EISDIR;

    efs_ino_t file = efs_file_ino(fi, (efs_ino_t)ino);
    if (fuse_odirect_unaligned(fi, offset, size))
        return -EINVAL;

    size_t got = 0;
    int rc = efs_rw_read(file, fuse_chunk_size(), (uint64_t)offset, size, buf, &got, efs_client_read_open);
    if (rc != 0) {
        efs_fuse_log_err("read", rc, file, (uint64_t)offset, size, NULL);
        return read_errno(rc);
    }
    return (int)got;
}
