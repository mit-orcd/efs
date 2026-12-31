#include "delegation.h"
#include "attr_wait.h"
#include "ll_run.h"
#include "getattr.h"
#include "release.h"
#include "support.h"
#include "efs/delegation.h"
#include "append.h"
#include "open.h"
#include "../delegation_wait.h"

/* The table pins each FileID while it has local descriptions, an RPC or
 * an outstanding grant. No table lock or lease-edge stripe spans an RPC.
 * transition serializes callback/grant replies for this FileID only. */
struct efs_file_delegation {
    struct efs_file_delegation *next, *work_next;
    efs_ino_t ino;
    uint64_t gen;
    unsigned references, handles, admitted;
    unsigned shared_write, cached_writes; /* K236: write() calls in the mount, see efs_delegation_write_begin */
    uint64_t grant, callback_pass, exclusive_revision;
    uint64_t flush_cookie; /* sole description, invalidated under mu */
    struct efs_unknown_report failed_flush;
    struct open_drain_wait *open_drains; /* local opens awaiting this grant, under mu */
    int exclusive, blocked, retain, scheduled, closed_unknown;
    /* K285/K287 (D98): this mount's last drain was refused for room, so its rights and bytes are all still here and
     * it serves reads from them. Written under transition and mu, by answer() and set_mode(); it stays set while a
     * retry runs. */
    int refused;
    int mirror_due; /* D83: rights from the create's open step; the other group has not been told yet (file_grant) */
    unsigned uses, lost; /* data operations since the last loss or refusal; how many of those, each doubles the next wait */
    int asking; /* a data operation of this mount is asking for cache rights (OPEN_CACHE) */
    int own_loss; /* 1: this mount's own change or close is ending its rights; 2: they ended, so it asks again */
    uint64_t own_grant; /* the grant own_loss is about: another one lost later was not this mount's doing */
    pthread_mutex_t transition;
    uint64_t releases; /* of transition, under mu: what a parked open() that found it held waits for */
    unsigned releasing; /* under mu: close()s of the last handle still giving exclusive rights back (K301) */
    uint64_t release_moved; /* under mu: when such a close() began, or its drain last moved */
    struct efs_cv changed;
};

#define DELEG_BUCKETS 257u
static struct efs_file_delegation *files[DELEG_BUCKETS];
static pthread_mutex_t mu = PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t work = PTHREAD_COND_INITIALIZER;
static pthread_t watchers[3]; /* one per metadata group, and the barrier cleaner */
static unsigned watching;
static int started, stopping;
static pthread_cond_t attr_ready;
static pthread_t attr_thread;
static unsigned attr_handoffs;
static pthread_cond_t open_ready;
static pthread_t open_thread;
static unsigned open_handoffs;
static int open_started;
static __thread struct open_call *opening_call;
static int try_open_attach(struct efs_file_delegation *f, int read_only);
static int attr_started;
/* K301, under mu, by inode bucket: counts what a parked lookup or stat may be waiting for. A shared bucket costs an
 * extra look; a counter of the file's own would keep its record alive for as long as the call is parked. */
static uint64_t attr_wakes[DELEG_BUCKETS];
/* under mu, by inode bucket: SURRENDERs sent. A file's record can be gone by the time a create attaches. */
static uint64_t surrenders[DELEG_BUCKETS];
static unsigned live;
static uint64_t sequence;

/* A blocked local flush must not stop the mount from seeing recalls for
 * other files. NEXT is level-triggered and cursor-based, so a full queue
 * can leave an event on the authority for the next pass. */
#define RECALL_WORKERS 4
static pthread_t drain_threads[RECALL_WORKERS];
static unsigned drain_workers, queued;
static pthread_cond_t drain_ready = PTHREAD_COND_INITIALIZER;
static struct efs_file_delegation *drain_head, **drain_tail = &drain_head;
/* Allocate before the first send so an uncertain BEGIN can always be
 * disarmed, including a metadata-only mount with no open descriptions. */
struct barrier_cleanup {
    struct barrier_cleanup *next;
    struct efs_opid id;
    efs_ino_t ino;
    uint64_t generation, sent_revision, until;
    int issued;
    int deferred; /* K301: the read waited for this mount's own close() and has asked nothing since */
};
static struct barrier_cleanup *cleanups, **cleanup_tail = &cleanups;

/* A foreground end keeps the budget that admitted this operation. If
 * a close or a recall acknowledgement wins the revision compare, read
 * again with the same barrier id. The collector does one step per turn. */
static int cancel_barrier(const struct barrier_cleanup *c, uint64_t until)
{
    uint64_t previous = efs_client_rpc_deadline_ms();
    if (until && previous && previous < until)
        until = previous;
    if (until)
        efs_client_rpc_set_deadline_ms(until);
    int rc;
    do {
        if (until && efs_wait_now_ms() >= until) {
            rc = EFS_ERR_NO_QUORUM;
            break;
        }
        struct efs_delegation_view v;
        rc = efs_client_delegation_view(c->ino, c->generation, &c->id, &v);
        if (rc != EFS_OK || (!v.barrier && v.revision != c->sent_revision))
            break;
        rc = efs_client_delegation_apply(c->ino, c->generation, &c->id,
                                         EFS_DELEG_BARRIER_CANCEL, v.revision, 0);
    } while (until && rc == EFS_ERR_STALE);
    if (until)
        efs_client_rpc_set_deadline_ms(previous);
    return rc;
}

static void cleanup_add(struct barrier_cleanup *c)
{
    pthread_mutex_lock(&mu);
    c->next = NULL;
    *cleanup_tail = c;
    cleanup_tail = &c->next;
    pthread_cond_broadcast(&work);
    pthread_mutex_unlock(&mu);
}

static int identity(struct efs_opid *id);

/* The grant a publication of the file goes under. D83: rights taken at the create are published under only after
 * both groups know them (the members answer the rights query when they do); a worker asks right after the open, and
 * the first flush asks here if that has not ended. Without an answer the publication goes out as it is and the
 * member refuses it: nothing is stored under rights one group does not know. */
static int identity(struct efs_opid *id)
{
    return efs_client_publication_id(__atomic_add_fetch(&sequence, 1, __ATOMIC_RELAXED), id);
}

static struct efs_file_delegation *file_get(efs_ino_t ino, uint64_t gen)
{
    struct efs_file_delegation **list = &files[ino % DELEG_BUCKETS];
    pthread_mutex_lock(&mu);
    struct efs_file_delegation *f = *list;
    while (f && (f->ino != ino || f->gen != gen))
        f = f->next;
    if (!f) {
        f = calloc(1, sizeof(*f));
        if (f) {
            f->ino = ino;
            f->gen = gen;
            pthread_mutex_init(&f->transition, NULL);
            efs_cv_init(&f->changed);
            f->next = *list;
            *list = f;
            live++;
            pthread_cond_broadcast(&work);
        }
    }
    if (f)
        f->references++;
    pthread_mutex_unlock(&mu);
    return f;
}

static void file_put(struct efs_file_delegation *f)
{
    pthread_mutex_lock(&mu);
    if (--f->references || f->retain) {
        pthread_mutex_unlock(&mu);
        return;
    }
    struct efs_file_delegation **at = &files[f->ino % DELEG_BUCKETS];
    while (*at != f)
        at = &(*at)->next;
    *at = f->next;
    live--;
    pthread_mutex_unlock(&mu);
#if EFS_FAULTS
    efs_ino_t ino = f->ino;
    uint64_t gen = f->gen;
#endif
    pthread_mutex_destroy(&f->transition);
    free(f);
#if EFS_FAULTS
    if (efs_dcache_trace_on())
        fprintf(stderr, "reclaim: freed local delegation ino=%llu gen=%llu\n",
                (unsigned long long)ino, (unsigned long long)gen);
#endif
}

/* mu held: cache rights were lost or refused; ask again only after twice as
 * much use. */
static void rearm(struct efs_file_delegation *f)
{
    f->uses = 0;
    if (f->lost < 10)
        f->lost++;
}

static void set_mode(struct efs_file_delegation *f, int exclusive, int blocked, int retain)
{
    pthread_mutex_lock(&mu);
    if (!exclusive || blocked || !retain)
        f->flush_cookie = 0;
    if (!exclusive && !retain && f->retain) {
        if (f->own_loss && f->grant == f->own_grant) {
            f->own_loss = 2; /* not a loss: the next data operation asks */
        } else {
            f->own_loss = 0;
            rearm(f);
        }
    }
    if (!exclusive && !retain)
        f->grant = 0;
    f->exclusive = exclusive;
    f->blocked = blocked;
    f->retain = retain;
    f->refused = 0;
    efs_cv_broadcast(&f->changed);
    pthread_mutex_unlock(&mu);
}

/* Only this thread's drain of this exact file may publish progress.
 * Coalesce updates to avoid a consensus operation per completed chunk. */
struct recall_progress {
    struct efs_file_delegation *file;
    const struct efs_opid *id;
    uint64_t revision, last_ms;
    struct efs_wait *wait;
    int notify_peer;
};
static __thread struct recall_progress *draining;

/* The explicit stop path passes CLOSE_ALL. Only final description RELEASE may
 * retain an unresolved FLUSH and leave a later real recall to drain it. */
enum { CLOSE_DESCRIPTION = 2, CLOSE_ALL = 3 };

/* mu held: a close gives the rights back only while the mount does not have the file open again. At unmount
 * (CLOSE_ALL) a description whose RELEASE the kernel skipped does not count. */
static int still_closing(const struct efs_file_delegation *f, int closing)
{
    return closing != CLOSE_ALL && f->handles ? 0 : closing;
}

struct open_drain_wait {
    struct open_drain_wait *next;
    uint64_t grant;
    int error;
    int read_only; /* K284/K285: a plain O_RDONLY open, which a flush refused for room does not refuse */
};

/* mu held. Each waiting OPEN retains its first drain failure even if a
 * later retry or grant succeeds before the event worker handles its reply. */
static inline void unlink_open_drain(struct efs_file_delegation *f, struct open_drain_wait *d)
{
    if (d->grant) {
        struct open_drain_wait **at = &f->open_drains;
        while (*at != d)
            at = &(*at)->next;
        *at = d->next;
        d->grant = 0;
    }
}

/* Bound a blocking lock or RPC to the budget left by its caller. Restore
 * the outer deadline between steps so a later, genuine publication can
 * renew the no-progress clock. */
static uint64_t recall_deadline(struct efs_wait *w)
{
    uint64_t previous = efs_client_rpc_deadline_ms();
    efs_client_rpc_set_deadline_ms(efs_wait_until(w, NULL));
    return previous;
}

static void note_recall_progress(efs_ino_t ino)
{
    struct recall_progress *p = draining;
    if (!p || p->file->ino != ino)
        return;
    uint64_t now = efs_wait_now_ms();
    efs_wait_moved(p->wait, now);
    pthread_mutex_lock(&mu);
    p->file->release_moved = now;
    pthread_mutex_unlock(&mu);
    if (!p->notify_peer || now - p->last_ms < EFS_IO_TIMEOUT_MS / 4)
        return;
    p->last_ms = now;
    uint64_t previous = recall_deadline(p->wait);
    if (efs_client_delegation_apply(ino, p->file->gen, p->id, EFS_DELEG_PROGRESS,
                                    p->revision, p->revision + 1) == EFS_OK)
        p->revision++;
    efs_client_rpc_set_deadline_ms(previous);
}

static int recall_apply(struct efs_file_delegation *f, const struct efs_opid *id,
                        unsigned action, uint64_t revision, struct efs_wait *w)
{
    uint64_t previous = recall_deadline(w);
    int rc = efs_client_delegation_apply(f->ino, f->gen, id, action, revision, 0);
    efs_client_rpc_set_deadline_ms(previous);
    return rc;
}

static int recall_view(struct efs_file_delegation *f, const struct efs_opid *id,
                       struct efs_delegation_view *v, struct efs_wait *w)
{
    uint64_t previous = recall_deadline(w);
    int rc = efs_client_delegation_view(f->ino, f->gen, id, v);
    efs_client_rpc_set_deadline_ms(previous);
    return rc;
}

static int quiesce(struct efs_file_delegation *f, struct efs_wait *w)
{
    pthread_mutex_lock(&mu);
    f->flush_cookie = 0;
    f->blocked = 1;
    unsigned previous = f->admitted;
    int rc = EFS_OK;
    while (f->admitted && rc == EFS_OK) {
        if (f->admitted < previous) {
            pthread_mutex_unlock(&mu);
            note_recall_progress(f->ino);
            pthread_mutex_lock(&mu);
            if (!f->admitted)
                break;
        }
        previous = f->admitted;
        rc = efs_wait_cond(w, &f->changed, &mu, NULL, 0);
    }
    pthread_mutex_unlock(&mu);
    return rc;
}

/* The caller owns transition. An uncertain surrender leaves admission
 * closed. A fresh read of the durable state resolves that uncertainty. */
static int answer(struct efs_file_delegation *f, const struct efs_opid *id,
                  const struct efs_delegation_view *v, int closing, int *waiting, struct efs_wait *w)
{
    int recall = v->phase == EFS_DELEG_RECALL || v->phase == EFS_DELEG_PAUSING;
    struct recall_progress p = {f, id, v->revision, efs_wait_now_ms(), w, recall};
    draining = &p;
    efs_client_recall_progress = note_recall_progress;
    int rc = quiesce(f, w);
    const char *step = rc == EFS_OK ? "flush" : "quiesce";
    if (rc == EFS_OK) {
        struct efs_unknown_report removed = {0};
        if (v->reclaimed && v->phase == EFS_DELEG_RECALL && v->owner && !v->owner_fenced) {
            pthread_mutex_lock(&mu);
            if (!f->handles && !f->admitted && f->closed_unknown &&
                f->failed_flush.grant == v->grant && f->failed_flush.ino == f->ino &&
                f->failed_flush.generation == f->gen && f->failed_flush.session.session_epoch == id->session_epoch &&
                !memcmp(f->failed_flush.session.client_uuid, id->client_uuid, EFS_OPID_UUID_LEN))
                removed = f->failed_flush;
            pthread_mutex_unlock(&mu);
        }
        const struct efs_unknown_report *previous = efs_reclaimed_report;
        efs_reclaimed_report = removed.ino ? &removed : NULL;
        rc = efs_append_flush_report("delegation", f->ino);
        efs_reclaimed_report = previous;
    }
    efs_client_recall_progress = NULL;
    draining = NULL;
    pthread_mutex_lock(&mu);
    /* Only a holder of the rights may read its cache unasked: a drain of an offer not yet acknowledged does not set it. */
    f->refused = rc == EFS_ERR_QUOTA && f->exclusive;
    pthread_mutex_unlock(&mu);
    if (rc != EFS_OK) {
        fprintf(stderr, "delegation-error ino=%llu step=%s rc=%d\n",
                (unsigned long long)f->ino, step, rc);
        pthread_mutex_lock(&mu);
        /* A read-only open does not fail for room: its next look finds f->refused. */
        for (struct open_drain_wait *d = f->open_drains; d; d = d->next)
            if (d->grant == v->grant && !d->error && !(f->refused && d->read_only))
                d->error = rc;
        pthread_mutex_unlock(&mu);
        uint64_t previous = recall_deadline(w);
        if (recall && rc == EFS_ERR_QUOTA) {
            /* Failure cannot surrender a grant. Admission is still closed.
             * Capture exactly the size and mtime a local stat would see.
             * A name lookup can then authorize unlink without a data PUT. */
            struct efs_inode row;
            int attr_rc = efs_client_stat_refresh(f->ino, &row);
            if (attr_rc == EFS_OK && row.generation == f->gen) {
                (void)efs_client_delegation_report_quota(f->ino, f->gen, id, p.revision, &row);
                efs_client_rpc_set_deadline_ms(previous);
                return rc;
            }
        }
        if (recall)
            (void)efs_client_delegation_apply(f->ino, f->gen, id, EFS_DELEG_FLUSH_FAILED,
                                              p.revision, (uint64_t)-rc);
        efs_client_rpc_set_deadline_ms(previous);
        return rc;
    }
    efs_client_map_opened(f->ino);
    pthread_mutex_lock(&mu);
    closing = still_closing(f, closing) | !f->handles;
    if (!closing && (v->phase == EFS_DELEG_EXCLUSIVE || v->phase == EFS_DELEG_PAUSED)) {
        pthread_mutex_unlock(&mu); /* opened again during the drain: nothing is given back */
        *waiting = 2; /* read the state again: that opens admission */
        return EFS_OK;
    }
    /* Pin the file across a lost ACK reply. A future recall still has a
     * local gate to drain even if the originating open has returned error. */
    f->retain = 1;
    pthread_mutex_unlock(&mu);
    unsigned action = v->phase == EFS_DELEG_OFFER && !closing ?
                      EFS_DELEG_GRANT_ACK : EFS_DELEG_SURRENDER;
    /* The close gives them back and no peer asked: not a loss. */
    int mark = (v->phase == EFS_DELEG_EXCLUSIVE || v->phase == EFS_DELEG_OFFER) && action == EFS_DELEG_SURRENDER;
    int before = 0;
    if (mark) {
        pthread_mutex_lock(&mu);
        before = f->own_loss;
        f->own_loss = 1;
        f->own_grant = f->grant;
        pthread_mutex_unlock(&mu);
    }
    /* Only a completed drain permits an ambiguous command reply to be
     * resolved from durable state. A failed flush returns to its caller. */
    if (action == EFS_DELEG_SURRENDER) {
        pthread_mutex_lock(&mu);
        surrenders[f->ino % DELEG_BUCKETS]++; /* before the send: an attach that saw the old count runs before this drain */
        pthread_mutex_unlock(&mu);
    }
#if EFS_FAULTS
    /* p4: a drain that has stored everything and not yet given the rights back. */
    if (action == EFS_DELEG_SURRENDER)
        (void)efs_fault_delegation_hold("surrender", f->ino);
#endif
    rc = recall_apply(f, id, action, p.revision, w);
    if (mark && rc == EFS_ERR_STALE) { /* refused: the state moved first, perhaps by a peer's recall */
        /* K488: or this SURRENDER applied and was asked again. A recall leaves the mount the owner until it
         * surrenders, so a view that no longer names it shows its own hand-back: the mark stays.
         * shortcut: a fence or reclaim also drops the owner and is then not counted; the session is lost anyway. */
        struct efs_delegation_view after;
        if (recall_view(f, id, &after, w) != EFS_OK || after.owner) {
            pthread_mutex_lock(&mu);
            f->own_loss = before;
            pthread_mutex_unlock(&mu);
        }
    }
#if EFS_FAULTS
    if (rc == EFS_OK) {
        rc = efs_fault_delegation_hold(action == EFS_DELEG_GRANT_ACK ?
                                      "grant-reply" : "surrender-reply", f->ino);
        if (rc == EFS_ERR_IO)
            rc = EFS_ERR_NET;
    }
#endif
    if (rc != EFS_OK)
        fprintf(stderr, "delegation-error ino=%llu step=%s rc=%d\n",
                (unsigned long long)f->ino, action == EFS_DELEG_SURRENDER ? "surrender" : "grant-ack", rc);
    *waiting = rc == EFS_OK ? 2 : 1;
    return rc;
}

/* ReadIndex may temporarily lose the leader with an otherwise healthy
 * majority. Re-observe the same durable transition within the caller's
 * existing no-progress scope. Stored flush errors are always terminal. */
static int election_in_progress(int rc)
{
    return rc == EFS_ERR_NOT_PRIMARY || rc == EFS_ERR_NO_QUORUM ||
           rc == EFS_ERR_NET || rc == EFS_ERR_BUSY;
}

/* A PAUSED barrier with grant zero has no cache owner. Its mutation is
 * guarded at commit, while peers can continue ordinary write-through I/O.
 * A nonzero grant still names an owner quiesced through that operation. */
static int uncached_view(const struct efs_delegation_view *v)
{
    return v->phase == EFS_DELEG_SHARED || (v->phase == EFS_DELEG_PAUSED && !v->grant);
}

/* An open takes no cache rights of its own: a file written or read once gains
 * nothing from them and each grant costs seven commits. The third data
 * operation asks, with opening = OPEN_CACHE. */
enum { OPEN_CACHE = 2, CACHE_AFTER_USES = 3 };

static int observe(struct efs_file_delegation *f, const struct efs_opid *id,
                   int opening, int closing, int *waiting, struct efs_wait *w, struct recall_wait *seen, struct open_drain_wait *deferred)
{
    struct efs_delegation_view v;
    *waiting = 0;
#if EFS_FAULTS
    /* Keeps the other group unaware of a create's grant until a test lets the worker go. */
    if (__atomic_load_n(&f->mirror_due, __ATOMIC_RELAXED))
        (void)efs_fault_delegation_hold("created-view", f->ino);
#endif
    int rc = recall_view(f, id, &v, w);
    if (rc != EFS_OK) {
        *waiting = election_in_progress(rc);
        return rc;
    }
    if (efs_dcache_trace_on())
        fprintf(stderr, "delegation observe ino=%llu rev=%llu phase=%d owner=%d open=%d close=%d\n",
                (unsigned long long)f->ino, (unsigned long long)v.revision, v.phase, v.owner, opening, closing);
    recall_wait_observe(w, seen, f->ino, f->gen, v.grant, v.phase, v.published);
    if (closing) {
        pthread_mutex_lock(&mu);
        closing = still_closing(f, closing);
        pthread_mutex_unlock(&mu);
    }
    if (opening && (v.owner_fenced || v.barrier_fenced)) {
        *waiting = 1;
        return recall_apply(f, id, v.owner_fenced ? EFS_DELEG_RECOVER_OWNER : EFS_DELEG_RECOVER_BARRIER,
                            v.revision, w);
    }
    if (closing == CLOSE_DESCRIPTION) {
        pthread_mutex_lock(&mu);
        const struct efs_unknown_report *failed = &f->failed_flush;
        int retain_failed = f->flush_cookie && !f->handles && !f->admitted &&
            f->exclusive && !f->blocked && f->retain && v.owner && !v.owner_fenced &&
            v.revision == f->exclusive_revision && !v.barrier && !v.error && v.phase == EFS_DELEG_EXCLUSIVE &&
            failed->ino == f->ino && failed->generation == f->gen &&
            failed->grant && failed->grant == f->grant && failed->grant == v.grant &&
            failed->session.session_epoch == id->session_epoch &&
            !memcmp(failed->session.client_uuid, id->client_uuid, sizeof(id->client_uuid)) &&
            failed->publication.seq == efs_client_last_report_sequence();
        f->closed_unknown = retain_failed;
        struct efs_report_pubid publication = failed->publication;
        f->flush_cookie = 0;
        pthread_mutex_unlock(&mu);
        if (retain_failed && efs_dcache_trace_on())
            fprintf(stderr, "release retains unknown FLUSH ino=%llu grant=%llu pub=%llx:%llu\n",
                    (unsigned long long)f->ino, (unsigned long long)v.grant,
                    (unsigned long long)publication.mint_ns, (unsigned long long)publication.seq);
        if (retain_failed)
            return EFS_ERR_IO;
    }
    /* K285: the owner's own read-only open beside its refused flush attaches and reads the mount's bytes. */
    if (deferred && deferred->read_only && v.owner && f->refused)
        return EFS_OK;
    if (v.owner && (v.phase == EFS_DELEG_OFFER || v.phase == EFS_DELEG_RECALL ||
                    v.phase == EFS_DELEG_PAUSING || (closing && (v.phase == EFS_DELEG_EXCLUSIVE || v.phase == EFS_DELEG_PAUSED)))) {
        if (deferred) {
            if (!v.grant)
                return EFS_ERR_PROTO;
            pthread_mutex_lock(&mu);
            if (!deferred->grant) {
                deferred->next = f->open_drains;
                f->open_drains = deferred;
            }
            deferred->grant = v.grant;
            pthread_mutex_unlock(&mu);
            *waiting = 3; /* the per-file callback must drain this local owner */
            return EFS_OK;
        }
        return answer(f, id, &v, closing, waiting, w);
    }
    if (v.phase == EFS_DELEG_EXCLUSIVE && v.owner) {
        pthread_mutex_lock(&mu);
        if (f->exclusive_revision != v.revision)
            f->flush_cookie = 0;
        f->exclusive_revision = v.revision;
        f->grant = v.grant;
        f->mirror_due = 0; /* the members answer a rights query only when both groups know the rights */
        pthread_mutex_unlock(&mu);
        set_mode(f, 1, 0, 1);
        return EFS_OK;
    }
    if (uncached_view(&v) || (closing && !v.owner)) {
        set_mode(f, 0, 0, 0);
        /* This mount's open row was applied before the view was read, and
         * GRANT_ACK rechecks the rows at its apply: no other mount can become
         * exclusive past this open, and write-through is already allowed. */
        if (opening != OPEN_CACHE)
            return EFS_OK;
        /* An election can interrupt ACCESS or its following read. Both
         * outcomes require another authoritative view under this open's
         * existing wait budget, even if ACCESS committed before disconnect. */
        *waiting = 1;
        rc = recall_apply(f, id, EFS_DELEG_ACCESS, v.revision, w);
        if (rc != EFS_OK)
            return rc;
#if EFS_FAULTS
        /* Discard a confirmed ACCESS reply at the client to reproduce an
         * ambiguous exchange without changing the server's durable state. */
        rc = efs_fault_delegation_hold("access-reply", f->ino);
        if (rc != EFS_OK)
            return rc == EFS_ERR_IO ? EFS_ERR_NET : rc;
#endif
        struct efs_delegation_view after;
        rc = recall_view(f, id, &after, w);
        if (rc == EFS_OK)
            *waiting = uncached_view(&after) ? 0 :
                       after.owner && after.phase == EFS_DELEG_OFFER ? 2 : 1; /* ours: answer it now */
        return rc;
    }
    set_mode(f, 0, v.owner, v.owner);
    /* K284: the owner's flush was refused for room and it keeps its bytes. A read-only open is not refused for
     * that: it reads what is stored, as POSIX allows for bytes not yet stored. Writers and every other stored
     * error stay refused (a write beside the owner's retained image has no order, K236). */
    if (v.error == EFS_ERR_QUOTA && v.has_quota_attrs && deferred && deferred->read_only)
        return EFS_OK;
    if (v.error)
        return v.error;
    *waiting = !!opening;
    if (opening && (v.phase == EFS_DELEG_OFFER || v.phase == EFS_DELEG_EXCLUSIVE))
        return recall_apply(f, id, EFS_DELEG_ACCESS, v.revision, w);
    return EFS_OK;
}

/* mu held. */
static void wake_attrs(efs_ino_t ino)
{
    attr_wakes[ino % DELEG_BUCKETS]++;
    if (attr_started && !stopping) /* the condition is destroyed after stop */
        pthread_cond_signal(&attr_ready);
}

static void transition_release(struct efs_file_delegation *f)
{
    pthread_mutex_unlock(&f->transition);
    pthread_mutex_lock(&mu);
    f->releases++;
    if (open_started && !stopping) /* the condition is destroyed after stop */
        pthread_cond_signal(&open_ready);
    wake_attrs(f->ino); /* K301: the state a parked lookup or stat waits on may have moved */
    pthread_mutex_unlock(&mu);
}

static int reconcile(struct efs_file_delegation *f, int opening, int closing)
{
    struct efs_opid id;
    int rc = identity(&id);
    if (rc != EFS_OK) {
        fprintf(stderr, "delegation-error ino=%llu step=identity rc=%d\n", (unsigned long long)f->ino, rc);
        return rc;
    }
    struct efs_wait_scope scope;
    efs_wait_scope_enter(&scope, efs_client_rpc_deadline_ms());
    struct efs_wait w;
    efs_wait_begin(&w);
    struct recall_wait seen = {0};
    int terminal = 0;
    const char *step;
    for (;;) {
        int waiting;
        step = "transition";
        uint64_t previous = recall_deadline(&w);
        rc = wb_lock_budget(&f->transition);
        efs_client_rpc_set_deadline_ms(previous);
        if (rc != EFS_OK)
            break;
        step = "observe";
        rc = observe(f, &id, opening, closing, &waiting, &w, &seen, NULL);
        transition_release(f);
        if (rc == EFS_OK && !waiting)
            break;
        if (rc == EFS_OK && opening == OPEN_CACHE)
            opening = 1; /* asked once: a peer's barrier may drop the offer, the caller goes on without it */
        if (rc != EFS_OK && !(waiting && (rc == EFS_ERR_STALE || election_in_progress(rc)))) {
            terminal = 1;
            break;
        }
        if (rc == EFS_OK && waiting == 2)
            continue;
        step = "recall-wait";
        pthread_mutex_lock(&mu);
        rc = efs_wait_cond(&w, &f->changed, &mu, NULL, efs_wait_now_ms() + 20);
        pthread_mutex_unlock(&mu);
        if (rc != EFS_OK)
            break;
    }
    efs_wait_operation_moved(w.seen_ms); /* a recall's progress is the caller's too */
    efs_wait_end(&w, NULL);
    efs_wait_scope_leave(&scope);
    if (!terminal && rc == EFS_ERR_BUSY)
        rc = EFS_ERR_NO_QUORUM;
    if (rc != EFS_OK)
        fprintf(stderr, "delegation-error ino=%llu step=%s rc=%d\n", (unsigned long long)f->ino, step, rc);
    return rc;
}

static void *drain_callbacks(void *unused)
{
    (void)unused;
    for (;;) {
        pthread_mutex_lock(&mu);
        while (!stopping && !drain_head)
            pthread_cond_wait(&drain_ready, &mu);
        struct efs_file_delegation *f = drain_head;
        if (!f) {
            pthread_mutex_unlock(&mu);
            return NULL;
        }
        drain_head = f->work_next;
        if (!drain_head)
            drain_tail = &drain_head;
        queued--;
        int closing = !f->handles;
        int stop = stopping;
        pthread_mutex_unlock(&mu);
        int answered = !stop && reconcile(f, 0, closing) == EFS_OK;
        pthread_mutex_lock(&mu);
        f->callback_pass++;
        f->scheduled = 0;
        if (answered)
            pthread_cond_broadcast(&work); /* the watcher asks for the next event now: its 50 ms pause is the retry
                                            * of an event that could not be answered, and another mount's stat() of
                                            * the next file waited it out (51 ms per file of a listing) */
        if (open_started)
            pthread_cond_signal(&open_ready);
        pthread_mutex_unlock(&mu);
        file_put(f);
    }
}

/* Transfer the caller's file reference only when the event is queued. */
static int schedule_callback(struct efs_file_delegation *f)
{
    pthread_mutex_lock(&mu);
    int accept = !stopping && !f->scheduled && queued < RECALL_WORKERS * 4;
    if (accept) {
        f->scheduled = 1;
        f->work_next = NULL;
        *drain_tail = f;
        drain_tail = &f->work_next;
        queued++;
        pthread_cond_signal(&drain_ready);
    }
    pthread_mutex_unlock(&mu);
    return accept;
}

/* The 50 ms pause between two looks; a stop or new work ends it. */
static void pause_work(int ms)
{
    struct timespec until;
    clock_gettime(CLOCK_REALTIME, &until);
    until.tv_nsec += ms * 1000000L;
    if (until.tv_nsec >= 1000000000) { until.tv_sec++; until.tv_nsec -= 1000000000; }
    pthread_mutex_lock(&mu);
    if (!stopping)
        pthread_cond_timedwait(&work, &mu, &until);
    pthread_mutex_unlock(&mu);
}

/* Barrier cancels that failed are retried here every 50 ms, apart from the watchers: a watcher waits at a
 * member and the `work` condition cannot reach it there. */
static void *cleaner(void *ignored)
{
    (void)ignored;
    for (;;) {
        pthread_mutex_lock(&mu);
        while (!stopping && !cleanups)
            pthread_cond_wait(&work, &mu);
        struct barrier_cleanup *c = stopping ? NULL : cleanups;
        if (c) {
            cleanups = c->next;
            if (!cleanups)
                cleanup_tail = &cleanups;
        }
        pthread_mutex_unlock(&mu);
        if (!c)
            return NULL;
        if (cancel_barrier(c, 0) == EFS_OK) {
            if (efs_dcache_trace_on())
                fprintf(stderr, "delegation cancel complete ino=%llu gen=%llu seq=%llu\n",
                        (unsigned long long)c->ino, (unsigned long long)c->generation,
                        (unsigned long long)c->id.seq);
            efs_buf_metadata_free(c, sizeof(*c));
            continue;
        }
        cleanup_add(c);
        pause_work(50);
    }
}

/* D92: a shard of this group on which the mount holds rights, +1; 0 none. A fence leaves its floor there, so the
 * member can refuse the recall poll of a fenced holder that does nothing else.
 * K675: a mount that can be reached is stopped within 1 s, usually at once. A first right taken while the poll is
 * parked with seq 0 is seen at the next poll (HOST_DELEGATION_PARK_MS, 0.9 s park) or at the 1 s proof age. */
static uint64_t held_shard(uint8_t group)
{
    uint64_t found = 0;
    pthread_mutex_lock(&mu);
    for (unsigned b = 0; b < DELEG_BUCKETS && !found; b++)
        for (struct efs_file_delegation *f = files[b]; f && !found; f = f->next)
            if (f->exclusive && efs_raft_shard_group(efs_kv_inode_shard(f->ino)) == group)
                found = (uint64_t)efs_kv_inode_shard(f->ino) + 1;
    pthread_mutex_unlock(&mu);
    return found;
}

/* One watcher per metadata group (K236 W2). With nothing outstanding its request waits at the member until
 * an event for this mount is written (at most 0.9 s, then it asks again), so an idle mount sends about one
 * request per second and group in place of twenty. While an event is outstanding it is looked at again
 * every 50 ms as before: that is the retry of a recall this mount could not answer yet. */
static void *callbacks(void *group)
{
    unsigned g = (unsigned)(uintptr_t)group;
    struct efs_opid id;
    if (identity(&id) != EFS_OK)
        return NULL;
    efs_ino_t cursor = 0;
    uint64_t gen = 0;
    for (;;) {
        pthread_mutex_lock(&mu);
        while (!stopping && !live)
            pthread_cond_wait(&work, &mu);
        int done = stopping;
        pthread_mutex_unlock(&mu);
        if (done)
            break;
        int found = 0;
        uint64_t asked = efs_wait_now_ms();
        id.seq = held_shard(efs_raft_shard_group(g + 1));
        int unparked = 0;
        int rc = efs_client_delegation_next(g + 1, &id, &cursor, &gen, &unparked);
        if (rc == EFS_ERR_FENCED)
            efs_client_session_fence(rc);
        if (rc == EFS_OK && cursor) {
            struct efs_file_delegation *f = file_get(cursor, gen);
            if (f && schedule_callback(f))
                found = 1;
            else if (f)
                file_put(f);
        } else if (rc != EFS_OK)
            cursor = gen = 0;
        /* K387: the conn was given back, so callers get it now; ten polls a second and group until it may park */
        if (!found && unparked)
            pause_work(100);
        else if (!found && efs_wait_now_ms() - asked < 50) /* the member did not wait: an event is outstanding, or an error */
            pause_work(50);
    }
    return NULL;
}

/* Called with mu held. A partial worker pool still consumes durable events. */
static int start_callbacks(void)
{
    if (!started && !stopping) {
        while (drain_workers < RECALL_WORKERS &&
               !pthread_create(&drain_threads[drain_workers], NULL, drain_callbacks, NULL))
            drain_workers++;
        static void *(*const entry[3])(void *) = {callbacks, callbacks, cleaner};
        while (drain_workers && watching < 3 &&
               !pthread_create(&watchers[watching], NULL, entry[watching], (void *)(uintptr_t)watching))
            watching++;
        started = watching == 3;
    }
    return started && !stopping;
}

/* The grant a publication of this file is sent under. D83: nothing is published under a create's grant before both
 * metadata groups know it (a rights query makes the members tell the other group). An election or a lost reply is
 * asked again inside one no-progress budget (D64): with the grant handed out unasked the members answer the
 * publication "busy" until this mount's worker has asked, and a new file's first fsync() waits for that worker. */
static int file_grant(efs_ino_t ino, uint64_t gen, uint64_t *out)
{
    uint64_t grant = 0;
    struct efs_file_delegation *due = NULL;
    pthread_mutex_lock(&mu);
    for (struct efs_file_delegation *f = files[ino % DELEG_BUCKETS]; f; f = f->next) {
        if (f->ino == ino && f->gen == gen) {
            grant = f->grant;
            if (f->mirror_due) {
                due = f;
                f->references++;
            }
            break;
        }
    }
    pthread_mutex_unlock(&mu);
    *out = grant;
    if (!due)
        return EFS_OK;
    struct efs_opid id;
    struct efs_delegation_view v;
    struct efs_wait_scope scope;
    struct efs_wait w;
    efs_wait_scope_enter(&scope, efs_client_rpc_deadline_ms());
    efs_wait_begin(&w);
    int rc = identity(&id);
    while (rc == EFS_OK) {
#if EFS_FAULTS
        rc = efs_fault_delegation_hold("grant-view", ino) == EFS_ERR_IO ? EFS_ERR_NET : recall_view(due, &id, &v, &w);
#else
        rc = recall_view(due, &id, &v, &w);
#endif
        if (!election_in_progress(rc))
            break;
        pthread_mutex_lock(&mu);
        rc = efs_wait_cond(&w, &due->changed, &mu, NULL, efs_wait_now_ms() + 20);
        pthread_mutex_unlock(&mu);
    }
    /* K397 (D64): a budget with nothing moved ends the call, not just this wait. */
    if (rc != EFS_OK && efs_wait_over(&w))
        efs_wait_operation_stalled(&w);
    efs_wait_end(&w, NULL);
    efs_wait_scope_leave(&scope);
    pthread_mutex_lock(&mu);
    if (rc == EFS_OK)
        due->mirror_due = 0;
    pthread_mutex_unlock(&mu);
    file_put(due);
    /* K397: a grant the other group may not know is never used; its publication would be refused for good.
     * NOT_FOUND stays, so the bytes of a removed file are let go; anything else is EIO to the program. */
    return rc == EFS_OK || rc == EFS_ERR_NOT_FOUND ? rc : EFS_ERR_BUSY;
}

uint64_t efs_delegation_surrenders(efs_ino_t ino)
{
    pthread_mutex_lock(&mu);
    uint64_t n = surrenders[ino % DELEG_BUCKETS];
    pthread_mutex_unlock(&mu);
    return n;
}

int efs_delegation_attach(efs_ino_t ino, uint64_t gen, struct fuse_file_info *fi, int created, uint64_t seen)
{
    struct efs_file_handle *h = efs_file_handle(fi);
    if (!h || !gen)
        return EFS_ERR_INVAL;
    struct efs_file_delegation *f = file_get(ino, gen);
    if (!f)
        return EFS_ERR_NOMEM;
    pthread_mutex_lock(&mu);
    __atomic_store_n(&g_client.delegation_grant, file_grant, __ATOMIC_RELEASE);
    int ok = start_callbacks();
    f->flush_cookie = 0;
    f->closed_unknown = 0;
    f->handles++;
    pthread_mutex_unlock(&mu);
    int rc = EFS_ERR_IO;
#if EFS_FAULTS
    /* p4: keeps the create between its reply and this attach until a test lets it go. */
    if (ok && created)
        (void)efs_fault_delegation_hold("created-attach", ino);
#endif
    int drains = ok && created; /* the create's grant is taken with no drain of this file running */
    /* A drain can hold the file: wait no longer than this open() may, and ask as any open if it does not let go. */
    if (drains && wb_lock_budget(&f->transition) != EFS_OK)
        drains = created = 0;
    if (drains) {
        /* A recall may have taken the create's rights already (another mount stat()ed the name): then ask, as any
         * open. A bucket neighbour's SURRENDER costs one rights query. */
        created = seen == efs_delegation_surrenders(ino);
        if (!created)
            transition_release(f);
    }
    if (ok && created) {
        /* D83: the open step's reply is the grant (revision 1). A worker tells the other group now; open() does not
         * wait for it, since nothing is published under the grant before file_grant has seen it done. */
        pthread_mutex_lock(&mu);
        f->exclusive_revision = f->grant = 1;
        f->mirror_due = 1;
        f->references++;
        pthread_mutex_unlock(&mu);
        set_mode(f, 1, 0, 1);
        transition_release(f);
        if (!schedule_callback(f))
            file_put(f);
        rc = EFS_OK;
    } else if (ok)
        rc = opening_call ? try_open_attach(f, !created && (fi->flags & (O_ACCMODE | O_TRUNC)) == O_RDONLY) :
                            reconcile(f, 1, 0);
    if (rc == EFS_OK) {
        h->delegation = f;
        return EFS_OK;
    }
    pthread_mutex_lock(&mu);
    int last = !--f->handles;
    pthread_mutex_unlock(&mu);
    if (last)
        (void)reconcile(f, 0, 1);
    file_put(f);
    return rc;
}

/* D83: a create's open step may have given this mount the rights while no descriptor will hold them (the reply was
 * lost, or the open failed after it). A worker reads the rights and gives them back. If it cannot reach the members,
 * the file stays listed here, so the watcher still answers another mount's request and unmount gives the rights back. */
void efs_delegation_abandon(efs_ino_t ino, uint64_t gen)
{
    struct efs_file_delegation *f = gen ? file_get(ino, gen) : NULL;
    if (!f)
        return; /* shortcut: without memory the rights stay until unmount of a mount that has no record of them (D78's error for others), upgrade if seen */
    pthread_mutex_lock(&mu);
    int ok = start_callbacks();
    f->retain = 1;
    pthread_mutex_unlock(&mu);
    if (!ok || !schedule_callback(f))
        file_put(f);
}

uint64_t efs_delegation_flush_begin(struct fuse_file_info *fi)
{
    struct efs_file_handle *h = efs_file_handle(fi);
    if (!h || !h->delegation)
        return 0;
    struct efs_file_delegation *f = h->delegation;
    pthread_mutex_lock(&mu);
    uint64_t cookie = 0;
    if (f->handles == 1 && f->exclusive && f->retain && f->grant &&
        !f->blocked && !f->admitted)
        cookie = __atomic_add_fetch(&sequence, 1, __ATOMIC_RELAXED);
    f->flush_cookie = cookie;
    f->failed_flush.ino = 0;
    pthread_mutex_unlock(&mu);
    return cookie;
}

void efs_delegation_flush_unknown(struct fuse_file_info *fi, uint64_t cookie)
{
    if (!cookie || !efs_last_unknown_report.ino)
        return;
    struct efs_file_delegation *f = efs_file_handle(fi)->delegation;
    pthread_mutex_lock(&mu);
    if (f->flush_cookie == cookie && f->ino == efs_last_unknown_report.ino &&
        f->gen == efs_last_unknown_report.generation && f->grant == efs_last_unknown_report.grant)
        f->failed_flush = efs_last_unknown_report;
    pthread_mutex_unlock(&mu);
}

int efs_delegation_detach(struct fuse_file_info *fi)
{
    struct efs_file_handle *h = efs_file_handle(fi);
    if (!h || !h->delegation)
        return EFS_OK;
    struct efs_file_delegation *f = h->delegation;
    h->delegation = NULL;
    pthread_mutex_lock(&mu);
    int surrender = !--f->handles;
    int exclusive = surrender && f->exclusive; /* shared rights never hold a read up */
    if (exclusive) {
        f->releasing++;
        f->release_moved = efs_wait_now_ms();
    }
    pthread_mutex_unlock(&mu);
#if EFS_FAULTS
    if (surrender) /* an open() can arrive between a RELEASE and its handling */
        (void)efs_fault_delegation_hold("release", f->ino);
#endif
    int rc = surrender ? reconcile(f, 0, CLOSE_DESCRIPTION) : EFS_OK;
    if (exclusive) {
        pthread_mutex_lock(&mu);
        f->releasing--;
        efs_cv_broadcast(&f->changed);
        wake_attrs(f->ino); /* given back or not: a waiting read goes on */
        pthread_mutex_unlock(&mu);
    }
    file_put(f);
    return rc;
}

/* A write of a chunk or more: its file is worth cache rights, and a piece of a
 * longer write published alone would store the chunk it cuts twice. The
 * admission that follows asks first. Smaller writes wait for the third use. */
void efs_delegation_more_coming(struct fuse_file_info *fi)
{
    struct efs_file_handle *h = efs_file_handle(fi);
    if (!h || !h->delegation)
        return;
    struct efs_file_delegation *f = h->delegation;
    pthread_mutex_lock(&mu);
    if (!f->exclusive && !f->lost && f->uses < CACHE_AFTER_USES)
        f->uses = CACHE_AFTER_USES - 1;
    pthread_mutex_unlock(&mu);
}

/* The next wait starts where this one last saw progress. */
static void wait_again(struct efs_wait *w)
{
    efs_wait_operation_stalled(w);
    efs_wait_end(w, NULL);
    efs_wait_begin(w);
}

/* K287: a read of a file whose drain was refused for room. Counted under transition, so a later drain that succeeds
 * waits for this read before it gives the rights back. 0: another drain moved the state first. */
static int admit_refused_reader(struct efs_file_delegation *f)
{
    if (wb_lock_budget(&f->transition) != EFS_OK)
        return 0;
    pthread_mutex_lock(&mu);
    int admit = f->refused;
    if (admit) {
        f->references++;
        f->admitted++;
    }
    pthread_mutex_unlock(&mu);
    transition_release(f);
    return admit;
}

int efs_delegation_enter(struct fuse_file_info *fi, struct efs_delegation_use *use)
{
    struct efs_file_handle *h = efs_file_handle(fi);
    if (!h || !h->delegation)
        return EFS_OK;
    struct efs_file_delegation *f = h->delegation;
    pthread_mutex_lock(&mu);
    int rc = EFS_OK, cached = 0; /* cached: admitted by admit_refused_reader, already counted */
    int ask = !f->exclusive && !f->blocked && (f->own_loss == 2 ||
              (f->uses < (unsigned)CACHE_AFTER_USES << f->lost &&
               ++f->uses == (unsigned)CACHE_AFTER_USES << f->lost));
    if (ask || f->blocked) {
        /* One no-progress budget (D64) for the request, the wait it can
         * leave behind and, through the caller's scope, the operation. */
        struct efs_wait_scope scope;
        struct efs_wait w, whole;
        efs_wait_begin(&whole);
        efs_wait_scope_enter(&scope, efs_client_rpc_deadline_ms());
        efs_wait_begin(&w);
        for (;;) {
            if (ask) {
                f->own_loss = 0;
                f->asking++;
                pthread_mutex_unlock(&mu);
                /* Refused or failed: the operation goes on write-through. */
                (void)reconcile(f, OPEN_CACHE, 0);
                pthread_mutex_lock(&mu);
                f->asking--;
                efs_cv_broadcast(&f->changed);
                wait_again(&w);
                if (!f->exclusive) {
                    rearm(f);
                    if (efs_wait_until(&w, NULL) <= efs_wait_now_ms())
                        rc = EFS_ERR_NO_QUORUM; /* the budget went into the request: a read has no scope to pass it on */
                }
            }
            /* A competing open can cancel an unacknowledged offer while the
             * receiver is paused. Re-read the replicated state on a missed edge. */
            while (rc == EFS_OK && f->blocked) {
                int refused = use->reading && f->refused;
                pthread_mutex_unlock(&mu);
                /* K287: a read does not retry the refused flush itself; the recall's callbacks do. */
                if (refused && (cached = admit_refused_reader(f))) {
                    pthread_mutex_lock(&mu);
                    break;
                }
                wait_again(&w);
                rc = reconcile(f, 0, 0);
                wait_again(&w);
                if (rc == EFS_ERR_QUOTA && use->reading)
                    rc = EFS_OK; /* the next turn admits it, or finds the state moved */
                pthread_mutex_lock(&mu);
                if (rc == EFS_OK && f->blocked && !(use->reading && f->refused)) {
                    rc = efs_wait_cond(&w, &f->changed, &mu, NULL, efs_wait_now_ms() + 20);
                    if (rc == EFS_ERR_BUSY)
                        rc = EFS_ERR_NO_QUORUM; /* EIO, as reconcile and a metadata wait */
                }
            }
            /* The wait can be what learns that this mount's own change ended its rights: ask in this operation. */
            if (cached || rc != EFS_OK || f->own_loss != 2 || f->exclusive)
                break;
            ask = 1;
        }
        efs_wait_end(&w, NULL);
        efs_wait_scope_leave(&scope);
        efs_wait_operation_stalled(&whole);
        efs_wait_end(&whole, NULL);
    }
    if (rc == EFS_OK) {
        f->flush_cookie = 0;
        f->closed_unknown = 0;
        /* A FUSE reply can admit RELEASE before this operation leaves.
         * Keep its FileID alive independently of the open description. */
        if (!cached) {
            f->references++;
            f->admitted++;
        }
        use->file = f;
        use->shared = !cached && !f->exclusive;
        use->owned = !cached && f->exclusive && !f->blocked && !f->refused && !f->mirror_due;
    }
    pthread_mutex_unlock(&mu);
    if (rc == EFS_OK && !use->shared && (rc = efs_client_session_usable(EFS_IO_TIMEOUT_MS)) != EFS_OK)
        efs_delegation_leave(use);
    return rc;
}

void efs_delegation_leave(struct efs_delegation_use *use)
{
    struct efs_file_delegation *f = use->file;
    if (!f)
        return;
    use->file = NULL;
    pthread_mutex_lock(&mu);
    f->admitted--;
    /* quiesce closes admission under mu before waiting on this count. */
    if (f->blocked)
        efs_cv_broadcast(&f->changed);
    pthread_mutex_unlock(&mu);
    file_put(f);
}

/* K236 (D53): a shared-mode write() of a file runs alone among the mount's writes of that file, from its entry
 * flush to its publication or discard; cached writes run beside each other. Asynchronous direct I/O with
 * FUSE_ASYNC_DIO put two at once in the mount: they shared a chunk and a REPORT, and the failing one's discard took
 * the bytes of one that had returned its count. The mount no longer asks for it (K388, D129), and every route
 * test_k236_cross_mount --concurrent-shared-writes measures (io_submit(), pwrite() of a thread or process) is now
 * held by the kernel, so no second write() is known to reach this wait; it stays for K400, which restores the flag.
 * A cached write is kept out too: the file can turn exclusive while a shared write that entered before is running.
 * The wait ends without progress as every wait of the operation does (D64). */
int efs_delegation_write_begin(struct efs_delegation_use *use)
{
    struct efs_file_delegation *f = use->file;
    if (!f)
        return EFS_OK;
    struct efs_wait w;
    efs_wait_begin(&w);
    int rc = EFS_OK;
    pthread_mutex_lock(&mu);
    while (rc == EFS_OK && (f->shared_write || (use->shared && f->cached_writes)))
        rc = efs_wait_cond(&w, &f->changed, &mu, NULL, 0);
    if (rc == EFS_OK) {
        if (use->shared)
            f->shared_write = 1;
        else
            f->cached_writes++;
        use->writing = 1;
    }
    pthread_mutex_unlock(&mu);
    efs_wait_end(&w, NULL);
    return rc == EFS_OK ? EFS_OK : EFS_ERR_NO_QUORUM; /* EIO, as a metadata wait */
}

void efs_delegation_write_end(struct efs_delegation_use *use)
{
    struct efs_file_delegation *f = use->file;
    if (!f || !use->writing)
        return;
    use->writing = 0;
    pthread_mutex_lock(&mu);
    if (use->shared)
        f->shared_write = 0;
    else
        f->cached_writes--;
    efs_cv_broadcast(&f->changed);
    pthread_mutex_unlock(&mu);
}

static void stop_callbacks(void)
{
    pthread_mutex_lock(&mu);
    stopping = 1;
    int join_attrs = attr_started;
    int join_opens = open_started;
    if (join_opens)
        pthread_cond_broadcast(&open_ready);
    if (join_attrs)
        pthread_cond_broadcast(&attr_ready);
    pthread_cond_broadcast(&work);
    pthread_cond_broadcast(&drain_ready);
    pthread_mutex_unlock(&mu);
    if (join_opens)
        pthread_join(open_thread, NULL);
    if (join_attrs) {
        pthread_join(attr_thread, NULL);
        pthread_cond_destroy(&attr_ready);
    }
    struct efs_opid id;
    if (watching && identity(&id) == EFS_OK)
        efs_client_delegation_unpark(&id);
    for (unsigned i = 0; i < watching; ++i)
        pthread_join(watchers[i], NULL);
    for (unsigned i = 0; i < drain_workers; ++i)
        pthread_join(drain_threads[i], NULL);
    if (join_opens)
        pthread_cond_destroy(&open_ready);
}

/* FUSE_DESTROY may arrive inside the request loop. The normal loop-exit
 * path also needs all asynchronous replies joined before closing the fd. */
void efs_delegation_stop_callbacks(void)
{
    static pthread_once_t stop_once = PTHREAD_ONCE_INIT;
    pthread_once(&stop_once, stop_callbacks);
}

/* The FUSE session has stopped accepting callbacks and its data drain
 * completed. Some kernels can skip RELEASE during teardown. Enumerate
 * the retained file objects once while the session can still surrender. */
int efs_delegation_surrender_all(void)
{
    pthread_mutex_lock(&mu);
    unsigned n = 0;
    struct efs_file_delegation **held = live ? calloc(live, sizeof(*held)) : NULL;
    if (live && !held) {
        pthread_mutex_unlock(&mu);
        return EFS_ERR_NOMEM;
    }
    for (unsigned b = 0; b < DELEG_BUCKETS; ++b)
        for (struct efs_file_delegation *f = files[b]; f; f = f->next) {
            f->references++;
            held[n++] = f;
        }
    struct barrier_cleanup *c = cleanups;
    cleanups = NULL;
    cleanup_tail = &cleanups;
    pthread_mutex_unlock(&mu);
    int result = EFS_OK;
    while (c) {
        struct barrier_cleanup *next = c->next;
        int rc = cancel_barrier(c, 0);
        if (rc != EFS_OK && result == EFS_OK)
            result = rc;
        efs_buf_metadata_free(c, sizeof(*c));
        c = next;
    }
    for (unsigned i = 0; i < n; ++i) {
        int rc = reconcile(held[i], 0, CLOSE_ALL);
        if (rc != EFS_OK && result == EFS_OK)
            result = rc;
        file_put(held[i]);
    }
    free(held);
    return result;
}

/* WAIT requires a later authoritative view, including after an ambiguous
 * command. RECHECK follows a confirmed BEGIN and can run immediately. */
enum { METADATA_WAIT = 1, METADATA_RECHECK = 2, METADATA_LOCAL = 3, METADATA_AFRESH = 4 };

/* A read may skip the barrier. Besides an uncached file, this mount's own
 * unacknowledged OFFER: it carries shared publication rights only, so no mount
 * holds unpublished data. A barrier here would end the offer this mount just
 * asked for (the kernel's GETATTR beside the asking read) and nothing asks again. */
static int observable_view(const struct efs_delegation_view *v)
{
    return uncached_view(v) || (v->phase == EFS_DELEG_OFFER && v->owner && !v->barrier);
}

/* 1: this mount is asking for cache rights on the file right now; 2: it holds
 * them locally already (the ask ended after this barrier began); 0: neither. */
static int ask_in_flight(efs_ino_t ino, uint64_t gen)
{
    int asking = 0;
    pthread_mutex_lock(&mu);
    for (struct efs_file_delegation *f = files[ino % DELEG_BUCKETS]; f; f = f->next)
        if (f->ino == ino && f->gen == gen)
            asking = f->asking ? 1 : f->exclusive && !f->blocked ? 2 : 0;
    pthread_mutex_unlock(&mu);
    return asking;
}

/* This mount's last close() of the file is still giving its rights back. Its progress is the waiter's. */
static int own_release(efs_ino_t ino, uint64_t gen, struct efs_wait *w)
{
    int releasing = 0;
    pthread_mutex_lock(&mu);
    for (struct efs_file_delegation *f = files[ino % DELEG_BUCKETS]; f; f = f->next)
        if (f->ino == ino && f->gen == gen && f->releasing && !f->handles) {
            efs_wait_moved(w, f->release_moved);
            releasing = 1;
        }
    pthread_mutex_unlock(&mu);
    return releasing;
}

static int metadata_step(struct efs_metadata_barrier *b, int reading, struct recall_wait *seen,
                         struct efs_wait *w, uint64_t *last)
{
    /* K301: a barrier sent while this mount is giving the rights back costs three commits and ends nothing sooner.
     * The read waits for the close() instead and then starts over: one fresh lookup or stat answers it. */
    if (reading && !b->cleanup->issued) {
        if (own_release(b->ino, b->generation, w)) {
            b->cleanup->deferred = 1;
            return METADATA_WAIT;
        }
        if (b->cleanup->deferred)
            return METADATA_AFRESH;
    }
    struct efs_delegation_view v;
    int rc = efs_client_delegation_view(b->ino, b->generation, &b->id, &v);
    if (election_in_progress(rc))
        return METADATA_WAIT;
    if (rc != EFS_OK)
        return rc;
    if (efs_dcache_trace_on() && *last != v.revision)
        fprintf(stderr, "delegation metadata ino=%llu rev=%llu phase=%d barrier=%d owner=%d\n",
                (unsigned long long)b->ino, (unsigned long long)v.revision, v.phase, v.barrier, v.owner);
    /* A read bracketed by the same persistent shared revision has
     * no overlapping cache grant. Validate after the metadata RPC.
     * Mutations always hold a barrier through their commit. */
    if (reading && b->allow_shared_observation && !b->cleanup->issued &&
        observable_view(&v)) {
        b->shared_revision = v.revision;
        b->observing_shared = 1;
        return rc;
    }
    if (v.barrier && v.phase == EFS_DELEG_PAUSED)
        return rc;
    if (reading && v.barrier && v.has_quota_attrs && v.phase == EFS_DELEG_PAUSING) {
        /* K286 (D98): the row's size and mtime cover bytes only the owner has. Another mount is told what is
         * stored, which is what its read() returns. */
        if (!v.owner)
            return rc;
        struct efs_inode attrs;
        rc = efs_client_delegation_read_attrs(b->ino, b->generation, &b->id, &attrs);
        if (rc == EFS_ERR_STALE || election_in_progress(rc))
            return METADATA_WAIT;
        if (rc == EFS_OK) {
            b->has_quota_attrs = 1;
            b->quota_size = attrs.size;
            b->quota_mtime = attrs.mtime;
            b->quota_nsec = attrs.mtime_nsec;
        }
        return rc;
    }
    /* K288: a change cannot begin while the recall that the owner's refused flush holds open is pending: say so
     * at once, in place of waiting out the caller's bound and answering EIO. A fenced owner is recovered below. */
    if (v.error && (v.barrier || (!reading && v.has_quota_attrs && !v.owner_fenced)))
        return v.error;
    /* Our own grant, acknowledged by a data operation still asking (it marks
     * the file exclusive next) or already marked exclusive here. A barrier
     * would recall the grant it just got; read the local file instead
     * (METADATA_LOCAL waits for the ask). */
    if (reading && v.owner && v.phase == EFS_DELEG_EXCLUSIVE && !v.barrier &&
        !b->cleanup->issued && ask_in_flight(b->ino, b->generation))
        return METADATA_LOCAL;
    recall_wait_observe(w, seen, b->ino, b->generation, v.grant, v.phase, v.published);
    *last = v.revision;
    if (v.owner_fenced || v.barrier_fenced) {
        rc = efs_client_delegation_apply(b->ino, b->generation, &b->id, v.owner_fenced ?
            EFS_DELEG_RECOVER_OWNER : EFS_DELEG_RECOVER_BARRIER, v.revision, 0);
        if (rc != EFS_OK && !election_in_progress(rc) && rc != EFS_ERR_STALE)
            return rc;
    } else if (!v.barrier && v.phase != EFS_DELEG_PAUSING &&
               v.phase != EFS_DELEG_PAUSED && (v.phase != EFS_DELEG_RECALL ||
               (reading && v.has_quota_attrs))) {
        /* A competing barrier or an outstanding recall already excludes
         * BEGIN at this revision. Wait on the same operation budget. */
        b->cleanup->issued = 1;
        b->cleanup->sent_revision = v.revision;
        rc = efs_client_delegation_apply(b->ino, b->generation, &b->id,
                                         EFS_DELEG_BARRIER_BEGIN, v.revision, !!reading);
        if (rc == EFS_OK)
            return METADATA_RECHECK;
        if (rc != EFS_ERR_STALE && !election_in_progress(rc))
            return rc;
    }
    return METADATA_WAIT;
}

/* The FUSE request owns this memory until its reply. The event worker
 * advances one ReadIndex/command step per turn. A silent owner never holds
 * the worker waiting on a condition, or consumes another FUSE worker. */
struct pending_attr {
    struct pending_attr *next;
    fuse_req_t req;
    fuse_ino_t ino;
    char name[EFS_MAX_NAME + 1];
    int lookup;
    struct efs_metadata_barrier barrier;
    struct recall_wait seen;
    uint64_t from, moved, last, absolute, retry_at;
    uint64_t wakes; /* attr_wakes as read before the last step: a change since then makes the call due */
};

static __thread struct attr_call *attr_call;
static __thread struct pending_attr *resuming_attr;
static struct pending_attr *attrs, **attr_tail = &attrs;

void efs_attr_call_begin(struct attr_call *call)
{
    attr_call = call;
}

/* Publish the continuation only after the original callback has unwound
 * its permissions, TLS and lookup memo state. The kernel retains req. */
int efs_attr_call_parked(struct attr_call *call)
{
    attr_call = NULL;
    if (!call->pending)
        return 0;
    pthread_mutex_lock(&mu);
    *attr_tail = call->pending;
    attr_tail = &call->pending->next;
    attr_handoffs--;
    pthread_cond_signal(&attr_ready);
    pthread_mutex_unlock(&mu);
    return 1;
}

static void abandon_attr(struct pending_attr *p)
{
    struct barrier_cleanup *c = p->barrier.cleanup;
    p->barrier.cleanup = NULL;
    if (c && c->issued)
        cleanup_add(c);
    else
        efs_buf_metadata_free(c, sizeof(*c));
}

static void run_attr_step(struct pending_attr *p, int stop)
{
    struct efs_wait_scope scope;
    struct efs_wait w;
    efs_wait_scope_enter(&scope, p->absolute);
    efs_wait_begin(&w);
    w.from_ms = p->from;
    efs_wait_moved(&w, p->moved);
    uint64_t previous = efs_client_rpc_deadline_ms();
    uint64_t until = efs_wait_until(&w, NULL);
    efs_client_rpc_set_deadline_ms(until);
    pthread_mutex_lock(&mu);
    p->wakes = attr_wakes[p->barrier.ino % DELEG_BUCKETS];
    pthread_mutex_unlock(&mu);
    int rc;
    t_req = p->req;
    fuse_kill_watch(); /* K465: a kill during the step ends its RPC waits; an interrupt already sent calls it at once */
    int interrupted = !stop && fuse_req_killed(p->req);
    if (stop || interrupted || efs_wait_now_ms() >= until)
        rc = EFS_ERR_NO_QUORUM;
    else
        rc = metadata_step(&p->barrier, 1, &p->seen, &w, &p->last);
    (void)fuse_interrupt_end(0);
    t_req = NULL;
    p->moved = w.seen_ms;
    efs_client_rpc_set_deadline_ms(previous);
    uint64_t rewalk_until = efs_wait_until(&w, NULL);
    p->barrier.cleanup->until = rewalk_until;
    efs_wait_end(&w, NULL);
    efs_wait_scope_leave(&scope);
    if (rc == METADATA_LOCAL && ask_in_flight(p->barrier.ino, p->barrier.generation) != 2)
        rc = METADATA_WAIT; /* still asking, or the ask failed: look again */
    if (rc == METADATA_LOCAL || rc == METADATA_AFRESH) {
        /* Exclusive here now, or this mount's close() has ended: no barrier was
         * sent. Run the syscall afresh; its entry point reads the local file, or
         * takes the member's word that no rights are out, or parks again. */
        abandon_attr(p);
        efs_client_rpc_set_deadline_ms(rewalk_until);
        if (p->lookup)
            ll_lookup(p->req, p->ino, p->name);
        else
            ll_getattr(p->req, p->ino, NULL);
        efs_client_rpc_set_deadline_ms(previous);
        efs_buf_metadata_free(p, sizeof(*p));
        return;
    }
    if (rc == METADATA_WAIT || rc == METADATA_RECHECK) {
        p->retry_at = efs_wait_now_ms() + (rc == METADATA_WAIT ? 20 : 0);
        pthread_mutex_lock(&mu);
        *attr_tail = p;
        attr_tail = &p->next;
        pthread_mutex_unlock(&mu);
        return;
    }
    if (rc == EFS_OK) {
        /* Revalidate the name, permissions, FileID and attributes at the
         * normal entry point. Only this syscall may consume this barrier. */
        resuming_attr = p;
        efs_client_rpc_set_deadline_ms(rewalk_until);
        if (p->lookup)
            ll_lookup(p->req, p->ino, p->name);
        else
            ll_getattr(p->req, p->ino, NULL);
        efs_client_rpc_set_deadline_ms(previous);
        resuming_attr = NULL;
    } else {
        int err = interrupted ? EINTR : -fuse_stat_errno(rc);
        if (err == EIO) { /* K342: keep the original diagnostic for a failed recall. */
            fprintf(stderr, "reply-eio call=attr-resume ms=%llu\n", (unsigned long long)(efs_wait_now_ms() - p->from));
            fuse_reply_err(p->req, err);
        } else
            ll_reply_err(p->req, err, "attr-resume", efs_wait_now_ms() - p->from);
    }
    /* The name may have been removed or redirected during the recall. */
    abandon_attr(p);
    efs_buf_metadata_free(p, sizeof(*p));
}

static void *attr_events(void *unused)
{
    (void)unused;
    pthread_mutex_lock(&mu);
    for (;;) {
        while (!attrs && (!stopping || attr_handoffs))
            pthread_cond_wait(&attr_ready, &mu);
        if (!attrs)
            break;
        /* The first call that is due, as in open_events. */
        uint64_t now = efs_wait_now_ms(), first = UINT64_MAX;
        struct pending_attr **at = &attrs, *p;
        for (; (p = *at); at = &p->next) {
            if (stopping || p->wakes != attr_wakes[p->barrier.ino % DELEG_BUCKETS] || p->retry_at <= now)
                break;
            if (p->retry_at < first)
                first = p->retry_at;
        }
        if (!p) {
            struct timespec end = {(time_t)(first / 1000), (long)(first % 1000) * 1000000L};
            pthread_cond_timedwait(&attr_ready, &mu, &end);
            continue;
        }
        *at = p->next;
        if (attr_tail == &p->next)
            attr_tail = at;
        p->next = NULL;
        int stop = stopping;
        pthread_mutex_unlock(&mu);
        run_attr_step(p, stop);
        pthread_mutex_lock(&mu);
    }
    pthread_mutex_unlock(&mu);
    return NULL;
}

/* mu held. Use the same monotonic clock as the request budget. */
static int start_events(pthread_cond_t *ready, pthread_t *thread, void *(*entry)(void *))
{
    pthread_condattr_t attr;
    if (pthread_condattr_init(&attr))
        return 0;
    int rc = pthread_condattr_setclock(&attr, CLOCK_MONOTONIC);
    if (!rc)
        rc = pthread_cond_init(ready, &attr);
    pthread_condattr_destroy(&attr);
    if (rc)
        return 0;
    if (!pthread_create(thread, NULL, entry, NULL))
        return 1;
    pthread_cond_destroy(ready);
    return 0;
}

/* OPEN and CREATE retain the exact lease-backed handle acquired by the
 * requesting callback. Only delegation admission is retried. */
struct pending_open {
    struct pending_open *next;
    struct efs_file_delegation *file; /* pinned by the unopened description */
    struct open_drain_wait drain;
    struct efs_opid id;
    struct recall_wait seen;
    uint64_t from, moved, absolute, retry_at, callback_pass;
    int awaiting_callback;
    int busy, interrupted; /* parked on a held transition; the kernel interrupted the request: look for a SIGKILL */
    uint64_t releases;
    unsigned parked, timed_out; /* trace: parks on a held transition, and those no wake ended */
    fuse_req_t req;
    fuse_ino_t ino;
    struct fuse_file_info fi;
    struct efs_inode created;
    char name[EFS_MAX_NAME + 1];
};
static struct pending_open *opens, **open_tail = &opens;

void efs_open_call_begin(struct open_call *call)
{
    opening_call = call;
}

/* mu held. No request is visible here until its originating callback
 * has copied its return values and transferred the stop-gate admission. */
static void queue_open(struct pending_open *p)
{
    *open_tail = p;
    open_tail = &p->next;
    pthread_cond_signal(&open_ready);
}

static void open_interrupted(fuse_req_t req, void *data)
{
    (void)req;
    struct pending_open *p = data;
    pthread_mutex_lock(&mu);
    p->interrupted = 1;
    p->retry_at = 0; /* K472: look once now; a later SIGKILL sends no second interrupt, so it then looks on a timer */
    pthread_cond_signal(&open_ready);
    pthread_mutex_unlock(&mu);
}

int efs_open_call_parked(struct open_call *call, fuse_ino_t ino, const char *name,
                         struct fuse_file_info *fi, const struct efs_inode *created)
{
    struct pending_open *p = call->pending;
    opening_call = NULL;
    if (!p)
        return 0;
    p->req = call->req;
    p->ino = ino;
    p->fi = *fi;
    if (created) {
        p->created = *created;
        snprintf(p->name, sizeof(p->name), "%s", name);
    }
    efs_stop_open_pending(1);
    fuse_req_interrupt_func(p->req, open_interrupted, p); /* an interrupt already sent calls it at once */
    pthread_mutex_lock(&mu);
    open_handoffs--;
    queue_open(p);
    pthread_mutex_unlock(&mu);
    return 1;
}

enum { OPEN_WAIT = 1 };

/* Return OPEN_WAIT only when this step needs another view. A callback does
 * any owner-side drain, so a blocked local flush cannot hold this queue. */
static int open_step(struct pending_open *p, struct efs_wait *w)
{
    struct efs_file_delegation *f = p->file;
    if (efs_wait_now_ms() >= efs_wait_until(w, NULL))
        return EFS_ERR_NO_QUORUM;
    p->awaiting_callback = p->busy = 0;
    pthread_mutex_lock(&mu);
    p->releases = f->releases; /* before the try: a release after it is not missed */
    pthread_mutex_unlock(&mu);
    int lock = pthread_mutex_trylock(&f->transition);
    if (lock) {
        if (lock != EBUSY)
            return EFS_ERR_IO;
        p->busy = 1;
        p->parked++;
        return OPEN_WAIT;
    }
    pthread_mutex_lock(&mu);
    int rc = p->drain.error;
    p->callback_pass = f->callback_pass;
    pthread_mutex_unlock(&mu);
    int waiting = 0;
    if (rc == EFS_OK)
        rc = observe(f, &p->id, 1, 0, &waiting, w, &p->seen, &p->drain);
    transition_release(f);
    p->awaiting_callback = waiting == 3;
    if (p->awaiting_callback) {
        struct efs_file_delegation *held = file_get(f->ino, f->gen);
        if (held && !schedule_callback(held))
            file_put(held);
    }
    if (waiting && (rc == EFS_OK || rc == EFS_ERR_STALE || election_in_progress(rc)))
        return OPEN_WAIT;
    return rc;
}

static void finish_pending_open(struct pending_open *p, int status, int interrupted)
{
    fuse_req_interrupt_func(p->req, NULL, NULL); /* waits out a running callback */
    if (p->parked && efs_dcache_trace_on())
        fprintf(stderr, "open-parked ino=%llu parks=%u by-timer=%u\n",
                (unsigned long long)p->file->ino, p->parked, p->timed_out);
    pthread_mutex_lock(&mu);
    if (p->drain.error)
        status = p->drain.error;
    unlink_open_drain(p->file, &p->drain);
    pthread_mutex_unlock(&mu);
    int rc = 0;
    if (status != EFS_OK || interrupted) {
        /* No kernel descriptor exists. Release only this committed open;
         * an interrupted CREATE's namespace effect remains committed. */
        (void)efs_fuse_release_ino(0, &p->fi);
        if (interrupted)
            rc = -EINTR;
        else if (p->created.ino)
            rc = fuse_open_step_errno(status, "delegation", p->ino, p->name);
        else
            rc = open_gone_errno(status, (efs_ino_t)p->ino);
    }
    if (p->name[0]) {
        ll_finish_create(p->req, &p->fi, &p->created, rc);
    } else
        ll_finish_open(p->req, p->ino, &p->fi, rc);
    efs_stop_open_pending(0);
    efs_buf_metadata_free(p, sizeof(*p));
}

static void *open_events(void *unused)
{
    (void)unused;
    pthread_mutex_lock(&mu);
    for (;;) {
        while (!opens && (!stopping || open_handoffs))
            pthread_cond_wait(&open_ready, &mu);
        if (!opens)
            break;
        /* The first open that is due, not only the head: one still waiting must not hold one that was woken. */
        uint64_t now = efs_wait_now_ms(), first = UINT64_MAX;
        struct pending_open **at = &opens, *p;
        int woken = 0;
        for (; (p = *at); at = &p->next) {
            woken = stopping || (p->busy && p->releases != p->file->releases) ||
                    (p->awaiting_callback && p->callback_pass != p->file->callback_pass);
            if (woken || p->retry_at <= now)
                break;
            if (p->retry_at < first)
                first = p->retry_at;
        }
        if (!p) {
            struct timespec end = {(time_t)(first / 1000), (long)(first % 1000) * 1000000L};
            pthread_cond_timedwait(&open_ready, &mu, &end);
            continue;
        }
        p->timed_out += p->busy && !woken;
        *at = p->next;
        if (open_tail == &p->next)
            open_tail = at;
        p->next = NULL;
        int stop = stopping;
        pthread_mutex_unlock(&mu);
        struct efs_wait_scope scope;
        struct efs_wait w;
        efs_wait_scope_enter(&scope, p->absolute);
        efs_wait_begin(&w);
        w.from_ms = p->from;
        efs_wait_moved(&w, p->moved);
        int interrupted = !stop && fuse_req_killed(p->req);
        int rc = stop || interrupted ? EFS_ERR_NO_QUORUM : open_step(p, &w);
        p->moved = w.seen_ms;
        uint64_t end = efs_wait_until(&w, NULL);
        efs_wait_end(&w, NULL);
        efs_wait_scope_leave(&scope);
        if (rc == OPEN_WAIT) {
            pthread_mutex_lock(&mu);
            /* A held transition is woken by its release: only the operation's own end is timed. */
            p->retry_at = p->busy && !p->interrupted ? end : efs_wait_now_ms() + 20;
            if (p->retry_at > end)
                p->retry_at = end;
            queue_open(p);
        } else {
            uint64_t previous = efs_client_rpc_deadline_ms();
            efs_client_rpc_set_deadline_ms(end);
            finish_pending_open(p, rc, interrupted);
            efs_client_rpc_set_deadline_ms(previous);
            pthread_mutex_lock(&mu);
        }
    }
    pthread_mutex_unlock(&mu);
    return NULL;
}

static int try_open_attach(struct efs_file_delegation *f, int read_only)
{
    struct pending_open current = {.file = f, .absolute = efs_client_rpc_deadline_ms(), .drain = {.read_only = read_only}};
    int rc = identity(&current.id);
    if (rc != EFS_OK)
        return rc;
    struct efs_wait_scope scope;
    struct efs_wait w;
    efs_wait_scope_enter(&scope, current.absolute);
    efs_wait_begin(&w);
    rc = open_step(&current, &w);
    current.from = w.from_ms;
    current.moved = w.seen_ms;
    current.absolute = scope.absolute_ms;
    current.retry_at = current.busy ? efs_wait_until(&w, NULL) : 0;
    efs_wait_end(&w, NULL);
    efs_wait_scope_leave(&scope);
    if (rc != OPEN_WAIT)
        return rc;
    struct pending_open *p = efs_buf_metadata_alloc(sizeof(*p));
    pthread_mutex_lock(&mu);
    if (!p) {
        unlink_open_drain(f, &current.drain);
        pthread_mutex_unlock(&mu);
        return current.drain.error ? current.drain.error : EFS_ERR_NOMEM;
    }
    *p = current;
    unlink_open_drain(f, &current.drain);
    if (!stopping && !open_started)
        open_started = start_events(&open_ready, &open_thread, open_events);
    if (stopping || !open_started) {
        pthread_mutex_unlock(&mu);
        efs_buf_metadata_free(p, sizeof(*p));
        return EFS_ERR_IO;
    }
    if (p->drain.grant) {
        p->drain.next = f->open_drains;
        f->open_drains = &p->drain;
    }
    open_handoffs++;
    opening_call->pending = p;
    pthread_mutex_unlock(&mu);
    return EFS_OK;
}

static int park_attr(struct efs_metadata_barrier *b, uint64_t wakes, const struct recall_wait *seen,
                     const struct efs_wait *w, uint64_t last)
{
    /* Parked requests and retained CANCEL obligations share the existing
     * client metadata budget, including its outstanding reservations. */
    struct pending_attr *p = efs_buf_metadata_alloc(sizeof(*p));
    if (!p)
        return EFS_ERR_NOMEM;
    pthread_mutex_lock(&mu);
    if (!stopping && !attr_started)
        attr_started = start_events(&attr_ready, &attr_thread, attr_events);
    if (stopping || !attr_started) {
        pthread_mutex_unlock(&mu);
        efs_buf_metadata_free(p, sizeof(*p));
        return EFS_ERR_IO;
    }
    attr_handoffs++;
    pthread_mutex_unlock(&mu);
    p->wakes = wakes;
    p->req = attr_call->req;
    p->ino = attr_call->ino;
    if (attr_call->name) {
        p->lookup = 1;
        /* Ordinary lookup validated this component before asking for a barrier. */
        snprintf(p->name, sizeof(p->name), "%s", attr_call->name);
    }
    p->barrier = *b;
    *b = (struct efs_metadata_barrier){0};
    p->from = w->from_ms;
    p->moved = w->seen_ms;
    p->seen = *seen;
    p->last = last;
    /* The temporary RPC ceiling on a rewalk bounds its I/O only. A later
     * publication of this same recall can still move its no-progress end. */
    p->absolute = resuming_attr ? resuming_attr->absolute : efs_client_rpc_deadline_ms();
    p->retry_at = efs_wait_now_ms() + 20;
    attr_call->pending = p;
    /* The installed continuation consumes the internal refusal before reply. */
    return EFS_ERR_AGAIN;
}

/* The server showed this row current with no cached writer, and this mount holds no right of its own. */
int efs_metadata_proved(const struct efs_inode *row)
{
    if (!efs_client_row_uncached || resuming_attr || (attr_call && attr_call->pending))
        return 0;
    int held = 0;
    pthread_mutex_lock(&mu);
    for (struct efs_file_delegation *f = files[row->ino % DELEG_BUCKETS]; f; f = f->next)
        if (f->ino == row->ino && f->gen == row->generation)
            held |= f->exclusive;
    pthread_mutex_unlock(&mu);
    return !held;
}

/* One barrier id spans BEGIN, the metadata operation and END. A successful
 * BEGIN reply only establishes the intent. Read PAUSED before proceeding. */
/* D92: a stat() answered from the mount's own rights uses them as read() does. */
static int local_usable(struct efs_metadata_barrier *b)
{
    int rc = efs_client_session_usable(EFS_IO_TIMEOUT_MS);
    if (rc != EFS_OK)
        efs_delegation_leave(&b->local);
    return rc;
}

/* This mount's own exclusive rights on the file, not blocked: take a local reference with no barrier and no
 * RPC (b->local.file set), as a read does. Nothing else can change the file while the reference is held. */
static int local_take(struct efs_metadata_barrier *b, const struct efs_inode *row)
{
    pthread_mutex_lock(&mu);
    for (struct efs_file_delegation *f = files[row->ino % DELEG_BUCKETS]; f; f = f->next) {
        if (f->ino == row->ino && f->gen == row->generation && f->exclusive && !f->blocked) {
            f->flush_cookie = 0;
            f->references++;
            f->admitted++;
            b->local.file = f;
            break;
        }
    }
    pthread_mutex_unlock(&mu);
    return b->local.file != NULL;
}

/* K280: EFS_OK with b->local.file set when the mount holds exclusive rights on this file (end it with
 * efs_metadata_end), EFS_OK without it when it holds none: the caller then takes the ordinary barrier. */
int efs_metadata_local(struct efs_metadata_barrier *b, const struct efs_inode *row)
{
    if (!S_ISREG(row->mode))
        return EFS_OK;
    b->ino = row->ino;
    b->generation = row->generation;
    return local_take(b, row) ? local_usable(b) : EFS_OK;
}

int efs_metadata_interrupted(void)
{
    return t_req && fuse_req_killed(t_req);
}

/* K329: a read admits its session inside a wait scope. Without one the admission gave up after 8 tries and
 * stat() returned EBUSY while a member was only behind. A signal ends it between tries. */
static int admit_reading(uint32_t shard, const struct efs_opid *id)
{
    struct efs_wait_scope scope;
    efs_wait_scope_enter(&scope, efs_client_rpc_deadline_ms());
    efs_client_session_stop = efs_metadata_interrupted;
    int rc = efs_client_session_admit(shard, id);
    efs_client_session_stop = NULL;
    efs_wait_scope_leave(&scope);
    return rc == EFS_ERR_BUSY ? EFS_ERR_NO_QUORUM : rc;
}

int efs_metadata_begin(struct efs_metadata_barrier *b, const struct efs_inode *row, int reading)
{
    if (reading && attr_call && attr_call->pending)
        return EFS_ERR_AGAIN;
    if (reading && resuming_attr && resuming_attr->barrier.cleanup) {
        struct efs_metadata_barrier *ready = &resuming_attr->barrier;
        if (ready->ino == row->ino && ready->generation == row->generation &&
            resuming_attr->req == t_req) {
            *b = *ready;
            ready->cleanup = NULL;
            return EFS_OK;
        }
        abandon_attr(resuming_attr);
    }
    if (!S_ISREG(row->mode))
        return EFS_OK;
    b->ino = row->ino;
    b->generation = row->generation;
    if (reading && local_take(b, row))
        return local_usable(b);
    int rc = identity(&b->id);
    if (rc == EFS_OK)
        rc = (reading ? admit_reading : efs_client_session_admit)(efs_kv_inode_shard(b->ino), &b->id);
    if (rc != EFS_OK)
        return rc;
    struct efs_wait_scope scope;
    struct efs_wait w;
    efs_wait_scope_enter(&scope, efs_client_rpc_deadline_ms());
    efs_wait_begin(&w);
    struct recall_wait seen = {0};
    if (reading && resuming_attr) {
        w.from_ms = resuming_attr->from;
        efs_wait_moved(&w, resuming_attr->moved);
        seen = resuming_attr->seen;
    }
    uint64_t last = UINT64_MAX;
    struct efs_file_delegation *f = file_get(b->ino, b->generation);
    if (!f)
        rc = EFS_ERR_NOMEM;
    else if (!reading) { /* a change of this mount's own: the rights it ends are not lost to a peer */
        pthread_mutex_lock(&mu);
        if (f->exclusive) { /* not retain: a peer's recall that this mount has not yet read the end of stays a loss */
            f->own_loss = 1;
            f->own_grant = f->grant;
        }
        pthread_mutex_unlock(&mu);
    }
    b->cleanup = efs_buf_metadata_alloc(sizeof(*b->cleanup));
    if (!b->cleanup)
        rc = EFS_ERR_NOMEM;
    else {
        b->cleanup->ino = b->ino;
        b->cleanup->generation = b->generation;
        b->cleanup->id = b->id;
        pthread_mutex_lock(&mu);
        if (!start_callbacks())
            rc = EFS_ERR_IO;
        pthread_mutex_unlock(&mu);
    }
    while (rc == EFS_OK) {
        pthread_mutex_lock(&mu);
        uint64_t wakes = attr_wakes[b->ino % DELEG_BUCKETS]; /* before the step: a wake during it is not missed */
        pthread_mutex_unlock(&mu);
        uint64_t previous = recall_deadline(&w);
        if (efs_wait_now_ms() >= efs_client_rpc_deadline_ms())
            rc = EFS_ERR_NO_QUORUM;
        else
            rc = metadata_step(b, reading, &seen, &w, &last);
        efs_client_rpc_set_deadline_ms(previous);
        if (rc == METADATA_AFRESH) /* a read that cannot park goes on where it is */
            b->cleanup->deferred = 0;
        if (rc == METADATA_RECHECK || rc == METADATA_AFRESH) {
            rc = EFS_OK;
            continue;
        }
        if (rc == METADATA_LOCAL) {
            pthread_mutex_lock(&mu);
            rc = f->asking ? efs_wait_cond(&w, &f->changed, &mu, NULL, efs_wait_now_ms() + 20) : EFS_OK;
            if (rc == EFS_OK && !f->asking && f->exclusive && !f->blocked) {
                f->flush_cookie = 0;
                f->references++;
                f->admitted++;
                b->local.file = f;
                efs_buf_metadata_free(b->cleanup, sizeof(*b->cleanup));
                b->cleanup = NULL;
            }
            pthread_mutex_unlock(&mu);
            if (rc == EFS_OK && !b->local.file)
                continue; /* still asking, or it ended without a grant: look again */
            if (b->local.file)
                rc = local_usable(b);
            break;
        }
        if (rc != METADATA_WAIT)
            break;
        /* Regular GETATTR uses the inode number alone. Virtual GETATTR
         * may dereference handle-owned snapshot data and stays synchronous. */
        if (reading && attr_call && !attr_call->pending && attr_call->req == t_req &&
            (attr_call->name || !virt_kind(attr_call->ino))) {
            rc = park_attr(b, wakes, &seen, &w, last);
            break;
        }
        pthread_mutex_lock(&mu);
        rc = efs_wait_cond(&w, &f->changed, &mu, NULL, efs_wait_now_ms() + 20);
        pthread_mutex_unlock(&mu);
    }
    if (b->cleanup)
        b->cleanup->until = efs_wait_until(&w, NULL);
    if (f && !reading && rc != EFS_OK) { /* no barrier of ours: a later loss is not our own */
        pthread_mutex_lock(&mu);
        if (f->own_loss == 1)
            f->own_loss = 0;
        pthread_mutex_unlock(&mu);
    }
    if (f)
        file_put(f);
    efs_wait_end(&w, NULL);
    efs_wait_scope_leave(&scope);
#if EFS_FAULTS
    if (!reading && rc == EFS_OK) /* a change held with its barrier taken: tests/test_k236_cross_mount.py */
        (void)efs_fault_delegation_hold("metadata-change", row->ino);
#endif
    return rc == EFS_ERR_BUSY ? EFS_ERR_NO_QUORUM : rc;
}

int efs_metadata_end(struct efs_metadata_barrier *b)
{
    if (b->local.file) {
        efs_delegation_leave(&b->local);
    }
    struct barrier_cleanup *c = b->cleanup;
    if (!c)
        return EFS_OK;
    b->cleanup = NULL;
    if (b->observing_shared) {
        struct efs_delegation_view v;
        efs_buf_metadata_free(c, sizeof(*c));
#if EFS_FAULTS
        int held = efs_fault_delegation_hold("metadata-read", b->ino);
        if (held != EFS_OK)
            return held;
#endif
        int rc = efs_client_delegation_view(b->ino, b->generation, &b->id, &v);
        if (rc != EFS_OK)
            return rc;
        return observable_view(&v) && v.revision == b->shared_revision ?
            EFS_OK : EFS_ERR_STALE;
    }
    int rc = c->issued ? cancel_barrier(c, c->until) : EFS_OK;
    if (rc == EFS_OK) {
        efs_buf_metadata_free(c, sizeof(*c));
        return EFS_OK;
    }
    cleanup_add(c);
    /* K298: the cleaner ends the barrier; its refusal (BUSY mid-election) is not the verdict of the call it wrapped. */
    return rc == EFS_ERR_FENCED ? rc : EFS_OK;
}

/* A shared pwrite to a previously empty first chunk failed, with its
 * immutable REPORT still unknown. Only this description's next implicit
 * FLUSH may echo that failure. No ticket, data or lease is retired here. */
static int shared_authority(const struct efs_file_delegation *f, const struct efs_opid *id,
                            struct efs_delegation_view *view)
{
    return efs_client_delegation_view(f->ino, f->gen, id, view) == EFS_OK &&
           view->revision && view->phase == EFS_DELEG_SHARED && !view->grant &&
           !view->owner && !view->owner_fenced && !view->barrier && !view->barrier_fenced &&
           !view->error && !view->has_quota_attrs && !view->reclaimed;
}

/* Use the ordinary K121 double-collected lane revision. A peer can write
 * and remove its map under SHARED without changing delegation revision.
 * This GETATTR variant leaves the client's cached epoch and victim hints alone. */
static int shared_empty_image(const struct efs_file_delegation *f, struct efs_inode *row)
{
    return !efs_client_rpc_past_deadline() &&
           efs_client_rpc_getattr_permissions(g_client.export_id, f->ino, row) == EFS_OK &&
           row->ino == f->ino && row->generation == f->gen && row->revision &&
           !row->size && !row->alloc_chunks;
}

uint64_t efs_delegation_shared_write_begin(struct fuse_file_info *fi)
{
    struct efs_file_handle *h = efs_file_handle(fi);
    if (!h || !h->delegation)
        return 0;
    struct efs_file_delegation *f = h->delegation;
    pthread_mutex_lock(&mu);
    uint64_t cookie = 0;
    if (f->handles == 1 && f->admitted == 1 && !f->exclusive && !f->blocked && !f->grant)
        cookie = __atomic_add_fetch(&sequence, 1, __ATOMIC_RELAXED);
    f->flush_cookie = cookie;
    f->failed_flush.ino = 0;
    h->shared_cookie = 0;
    pthread_mutex_unlock(&mu);
    struct efs_opid id;
    struct efs_delegation_view view;
    struct efs_inode row;
    if (!cookie)
        return 0;
    struct efs_wait wait;
    efs_wait_begin(&wait);
    uint64_t previous = recall_deadline(&wait);
    int proved = !efs_client_rpc_past_deadline() && identity(&id) == EFS_OK &&
                 shared_authority(f, &id, &view) && shared_empty_image(f, &row) &&
                 !efs_client_rpc_past_deadline();
    efs_client_rpc_set_deadline_ms(previous);
    efs_wait_operation_stalled(&wait);
    efs_wait_end(&wait, NULL);
    if (!proved)
        return 0;
    pthread_mutex_lock(&mu);
    if (f->flush_cookie == cookie) {
        h->shared_cookie = cookie;
        h->shared_revision = view.revision;
        h->shared_inode_revision = row.revision;
        h->shared_epoch = row.content_epoch;
    } else {
        cookie = 0;
    }
    pthread_mutex_unlock(&mu);
    return cookie;
}

int efs_delegation_shared_write_failed(struct fuse_file_info *fi, struct efs_wait_scope *scope)
{
    struct efs_file_handle *h = efs_file_handle(fi);
    if (!h || !h->delegation)
        return 0;
    struct efs_file_delegation *f = h->delegation;
    pthread_mutex_lock(&mu);
    uint64_t cookie = h->shared_cookie, revision = h->shared_revision;
    uint64_t inode_revision = h->shared_inode_revision, epoch = h->shared_epoch;
    h->shared_cookie = 0; /* A second or concurrent FLUSH takes the normal drain. */
    struct efs_unknown_report r = f->failed_flush;
    int candidate = cookie && cookie == f->flush_cookie && !f->admitted && f->handles == 1 &&
                    !f->grant && !f->exclusive && !f->blocked && r.ino == f->ino &&
                    r.generation == f->gen && !r.grant && !r.ci && r.cache_seq &&
                    r.publication.seq == efs_client_last_report_sequence();
    pthread_mutex_unlock(&mu);
    if (!candidate || !efs_client_shared_snapshot_matches(&r))
        return 0;
    struct efs_opid id;
    struct efs_delegation_view view;
    struct efs_inode final_image;
    struct efs_chunk_rec row;
    uint32_t count = 1;
    uint64_t generation = 0;
    /* The ordinary close drain below shares this operation's progress record.
     * The identity reads alone cannot renew its no-progress budget. */
    efs_wait_scope_enter(scope, efs_client_rpc_deadline_ms());
    struct efs_wait wait;
    efs_wait_begin(&wait);
    uint64_t previous = recall_deadline(&wait);
    int proved = !efs_client_rpc_past_deadline() && identity(&id) == EFS_OK &&
                 id.session_epoch == r.session.session_epoch &&
                 !memcmp(id.client_uuid, r.session.client_uuid, EFS_OPID_UUID_LEN) &&
                 shared_authority(f, &id, &view) && view.revision == revision &&
                 !efs_client_rpc_past_deadline() &&
                 efs_client_rpc_getchunks_fileid(g_client.export_id, r.ino, r.generation, 0,
                                                &row, &count, &generation) == EFS_OK &&
                 generation == r.generation && !count && !efs_client_rpc_past_deadline() &&
                 efs_client_put_retry_admitted(r.ino, r.ci, r.object, r.put_sequence) == 1 &&
                 shared_empty_image(f, &final_image) && final_image.revision == inode_revision &&
                 final_image.content_epoch == epoch && !efs_client_rpc_past_deadline() &&
                 efs_client_shared_snapshot_matches(&r);
    efs_client_rpc_set_deadline_ms(previous);
    efs_wait_operation_stalled(&wait);
    efs_wait_end(&wait, NULL);
    if (!proved)
        return 0;
    pthread_mutex_lock(&mu);
    int same = f->flush_cookie == cookie && f->handles == 1 && !f->admitted &&
               !f->grant && !f->exclusive && !f->blocked &&
               r.publication.seq == efs_client_last_report_sequence();
    if (same)
        f->flush_cookie = 0;
    pthread_mutex_unlock(&mu);
    return same;
}
