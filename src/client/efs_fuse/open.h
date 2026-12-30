#ifndef EFS_FUSE_OPEN_H
#define EFS_FUSE_OPEN_H

#include "fuse_internal.h"

/* open.c: the open-reference table, lease acquire and retry, OPEN and READ.
 *
 * Owner: open.c alone. The table (one struct efs_open_ref row per inode,
 *   a hash and a list, the row counts and flags, the retry keys and the
 *   append burst fields) and its mutex are private to it; callers use only
 *   the operations below and never lock the table or read a row.
 * Lock: one private table mutex, never held across an RPC and never held
 *   when an operation below returns. Each operation takes it once. The
 *   inode edge stripe (open_edge_mu, OPEN_EDGE_SHARDS) is public: it
 *   serializes one inode's lease edge (first OPEN, last RELEASE, the retry
 *   pass) and may be held across the lease RPC; a caller that holds both
 *   takes the stripe first. Operations that prove an edge
 *   (efs_open_acquire_*, efs_close_note, efs_open_release_pending, efs_open_close_unadmitted, efs_open_flock_release_locked)
 *   are called with the inode's stripe held; the table operations
 *   (efs_client_ino_is_open, efs_open_retained, the
 *   efs_open_append_* three) need no lock of the caller.
 * Lifetime: a row is created by the first open of an inode and freed once
 *   its last close is confirmed. A last close whose CLOSE edge could not be
 *   confirmed leaves the row retained (count 0, close pending) until the
 *   retry thread (efs_open_retry_start at FUSE_INIT, efs_open_retry_stop at
 *   destroy, one bounded pass per 100 ms), the next RELEASE or the next
 *   OPEN of that inode proves the edge (the OPEN waits for an unanswered
 *   CLOSE within its deadline and fails with the edge's error otherwise,
 *   then opens afresh). A retained row counts as open: the
 *   inode stays pinned in the cache evictor and GETATTR keeps its open-fd
 *   path until the CLOSE is proven. A CREATE no descriptor owns holds a
 *   struct efs_pending_create (128 per client) until its cleanup is proven:
 *   mknod's settles it before replying (efs_pending_create_settle); an
 *   abandoned CREATE, or one still owed then, is queued and drained by the
 *   retry pass oldest first, one per pass.
 *
 * Operations and their answers
 *   efs_open_acquire_fileid(ino, gen)   take this descriptor's open: the
 *       first open of the inode takes the HOLD lease and fetches the
 *       FileID when gen is 0. EFS_ERR_BUSY: the identity window or the
 *       owner's admission is full, or the caller's deadline passed; the
 *       row is retained and the caller may retry on its own budget.
 *       Any other EFS_ERR_* is the lease RPC's error (the open fails with
 *       efs_rc_to_errno of it) or EFS_ERR_NOMEM when no row could be made.
 *   efs_open_acquire_created(ino, gen, token, *handed_off)
 *       the CREATE variant: adopts the pending token into the lease edge;
 *       handed_off says the token was consumed. EFS_ERR_INVAL without
 *       gen or token; otherwise as above.
 *   efs_close_note(ino, *leased)   drop one open; 1 when it was the last
 *       (then *leased says the HOLD must be released and the row is kept
 *       pending that CLOSE), 0 otherwise and for an unknown inode.
 *   efs_open_release_pending(ino)   prove the retained CLOSE (or the
 *       adoption before it) and free the row: EFS_OK when nothing is
 *       pending or the row is gone; EFS_ERR_BUSY while the edge has no
 *       answer yet (the row stays retained, its retry key is published);
 *       any other EFS_ERR_* is the lease RPC's.
 *   efs_open_close_unadmitted(ino)   1 while the retained CLOSE has no
 *       identity position yet (a full window, worth a short wait), else 0.
 *   efs_open_retry_pass(deadline)   one bounded background pass: starts the
 *       sender of owed append abandons if one is owed (K191), then retained
 *       releases oldest first, then pending CREATEs, within the caller's
 *       deadline. EFS_OK when nothing is retained or pending, EFS_ERR_BUSY
 *       when something is (also when the deadline is already past), any
 *       other EFS_ERR_* from the last edge proven.
 *   efs_pending_create_alloc(deadline, &entry)   take one of the 128
 *       slots, waiting for a free one until deadline (ms, monotonic).
 *       EFS_ERR_BUSY when none was freed in time, EFS_ERR_NOMEM.
 *   efs_pending_create_settle(entry, deadline)   clear a finished CREATE's
 *       pending token on the caller's budget (the earlier of deadline and
 *       the caller's RPC deadline), retrying EFS_ERR_BUSY, EFS_ERR_NET and
 *       EFS_ERR_NOT_PRIMARY. Takes the entry: it is freed when nothing is
 *       owed, queued otherwise.
 *   efs_client_ino_is_open(ino)   1 while a row exists for ino, retained
 *       rows included (client_internal.h; the evictor's pin test).
 *   efs_open_retained()   rows waiting for a confirmed last close (count
 *       0, close pending), plus scheduled retained lock requests and release obligations; 0 when none. Walks the table under its mutex:
 *       for the stop path and diagnostics, not per operation.
 *   efs_open_append_handoff(ino, *publishing)   append.c's publication
 *       gate: the row's handoff time (0 when none or no row) and whether
 *       a publication is running.
 *   efs_open_append_published_wait(ino, w)   K171: wait while a publication
 *       runs on the row, ending B after the later of w's begin and its
 *       record's last progress, or at the thread deadline (EFS_ERR_BUSY).
 *       The caller begins w and may keep it over several publications.
 *   pub, below: a zeroed struct efs_watch on the publisher's stack, naming
 *       one publication from the call that starts it to the call that ends
 *       it, which the publisher makes inside the same wait scope, always
 *       (also when the row is gone; a row that is no longer this
 *       publication's is left alone).
 *   efs_open_append_burst_note(ino, now, pub)   count one append write on
 *       the row: 1 when this write must publish first (32 writes or one
 *       second since efs_open_append_burst_begin; the row is marked
 *       publishing and its burst emptied), 0 otherwise, also when a
 *       publication is already running or the inode has no row.
 *   efs_open_append_burst_begin(ino, now)   K143: the first successful
 *       reserve of a burst starts its age clock, so time spent queued for
 *       the file is not charged to the turn.
 *   efs_open_append_burst_published(ino, rc, done_ms, pub)   end that
 *       publication: on EFS_OK the age clock is cleared (the next reserve
 *       starts it) and a
 *       100 ms handoff window opens for a competing client; on failure
 *       the burst is left full so the next write publishes again.
 *   efs_open_append_write_begin(ino) / efs_open_append_write_end(ino, now)
 *       bracket one O_APPEND write (efs_fuse_write*_admitted_run); a row with
 *       a write in flight is never idle, and the end stamps the row.
 *   efs_open_append_idle_take(now, pass, *ino)   idle publication (K129):
 *       1 and the inode of a row whose LAST counted write is at least one
 *       second old (now > stamp, so a write after `now` never counts as
 *       idle) with unpublished writes, not being published and not yet
 *       taken in `pass`; the row is rotated behind the others, not marked.
 *       Visits only the append-active list, never the table.
 *   efs_open_append_idle_begin(ino, now, pub)   with the stripe held: 1 when the
 *       row is still idle as of `now`; it is then marked publishing and its
 *       burst emptied (later writes, also during the publication, are a new
 *       burst).
 *   efs_open_append_idle_done(ino, rc, left, done_ms, pub)   end that
 *       publication: EFS_OK opens the handoff window; left (bytes still
 *       unpublished) or rc != EFS_OK re-arms the row for one bound later
 *       (a failure also makes the next write publish first).
 *   wb_lock_budget(mu)   lock mu within the caller's RPC deadline:
 *       EFS_ERR_BUSY past it, EFS_ERR_IO on a lock error.
 *   efs_fuse_open_ino and efs_fuse_read_ino return a negative errno:
 *   EAGAIN when a virtual result was evicted between ensure and pin,
 *   ESTALE when it no longer matches the opened version, EIO for a failed
 *   read. */

struct efs_pending_create {
    struct efs_client_create_request request;
    struct efs_client_lease_request cleanup;
    struct efs_pending_create *next;
    /* K372 (b) pacing of an unanswered abandon: the drain skips the identity before not_before_ms. born_ms: when the
     * identity took its slot (the table-full log names the oldest queued one's age). */
    uint64_t not_before_ms, log_ms, born_ms;
    uint32_t tries;
};

/* K226: one more visit the retry worker's pass makes (plock_init.c's owed releases); EFS_OK, or BUSY while owed. */
void efs_open_set_retry_hook(int (*hook)(void));
/* K228: a blocking record-lock request (F_SETLKW) that a signal may end. The thread serving it sets `in` as its own
 * (efs_open_intr_set); efs_open_lock_call publishes the request's identity there while it waits at a member. Any thread
 * may fire it: the member is asked to cancel that request, which answers the blocked SUBMIT with AGAIN (or with the
 * grant, if that came first). A fire before the request is published makes the request end without being sent. */
struct efs_open_intr {
    pthread_mutex_t mu;
    int have, fired;
    struct efs_client_wait_request snap;
};
void efs_open_intr_init(struct efs_open_intr *in);
void efs_open_intr_set(struct efs_open_intr *in); /* this thread's; NULL ends it */
void efs_open_intr_fire(struct efs_open_intr *in);
int efs_open_intr_fired(struct efs_open_intr *in);

pthread_mutex_t *open_edge_mu(efs_ino_t ino);
int efs_close_note(efs_ino_t ino, int *leased);
/* K625: a releaser tries to store before it takes the edge stripe, and says when it is done. */
void efs_open_give_back_try(efs_ino_t ino);
void efs_open_give_back_done(void);
int efs_open_release_pending(efs_ino_t ino);
int efs_open_close_unadmitted(efs_ino_t ino);
unsigned efs_open_retained(void);
uint64_t efs_open_append_handoff(efs_ino_t ino, int *publishing);
struct efs_wait;
int efs_open_append_published_wait(efs_ino_t ino, struct efs_wait *w);
struct efs_watch;
int efs_open_append_burst_note(efs_ino_t ino, uint64_t now,
                               struct efs_watch *pub);
void efs_open_append_burst_begin(efs_ino_t ino, uint64_t now);
void efs_open_append_burst_published(efs_ino_t ino, int rc, uint64_t done_ms,
                                     struct efs_watch *pub);
void efs_open_append_write_begin(efs_ino_t ino);
void efs_open_append_write_end(efs_ino_t ino, uint64_t now);
int efs_open_append_idle_take(uint64_t now, uint64_t pass, efs_ino_t *ino);
int efs_open_append_idle_begin(efs_ino_t ino, uint64_t now,
                               struct efs_watch *pub);
void efs_open_append_idle_done(efs_ino_t ino, int rc, int left, uint64_t done_ms,
                               struct efs_watch *pub);
int wb_lock_budget(pthread_mutex_t *mu);
/* WAIT registration and completion are edge-serialized with close. Unknown
 * requests remain row-owned for the existing bounded retry/drain path. */
/* F_SETLKW pending nodes use the shared 16-position admission bound. FLOCK
 * descriptions keep a preallocated ownership ledger (existing 32-owner/inode
 * cap) without retaining an ACK slot after proof. Explicit RELEASE can turn
 * that ledger into an unissued release obligation without allocating memory. */
int efs_open_lock_call(efs_export_id_t,efs_ino_t,uint32_t,uint64_t,uint64_t,uint64_t,
                        const struct efs_lock_order *,struct efs_msg_inode_reply *);
/* release.c already owns the edge stripe; never reacquire it here. */
int efs_open_flock_release_locked(efs_ino_t,uint64_t);
int efs_open_flock_call(efs_ino_t,uint32_t,uint64_t,struct efs_file_handle *);
int efs_open_attach_delegation(efs_ino_t ino, struct fuse_file_info *fi);
int efs_open_acquire_fileid(efs_ino_t ino, uint64_t create_generation);
int efs_open_acquire_created(efs_ino_t ino, uint64_t generation,
                                    uint64_t token, int *handed_off);
int efs_pending_create_alloc(uint64_t deadline,struct efs_pending_create **out);
void efs_pending_create_free(struct efs_pending_create *entry);
void efs_pending_create_queue(struct efs_pending_create *entry);
/* Unmount: frees every queued identity without resuming or sealing it (the session revoke fences the members). */
unsigned efs_pending_create_finish(int fenced);
void efs_pending_create_reopen(void);
void efs_pending_create_settle(struct efs_pending_create *entry,uint64_t deadline);
int efs_open_retry_pass(uint64_t deadline);
void efs_open_retry_start(void);
void efs_open_retry_stop(void);
/* 1 while the retry worker runs. K159 arms no pid without it: the pins' only expiry is its pass. */
int efs_open_retry_running(void);
void fuse_fi_direct_io(struct fuse_file_info *fi);
int fuse_odirect_unaligned(const struct fuse_file_info *fi,
                                  off_t offset, size_t size);
int efs_fuse_open_ino(fuse_ino_t ino, struct fuse_file_info *fi);
int efs_fuse_read_ino(fuse_ino_t ino, char *buf, size_t size, off_t offset,
                             struct fuse_file_info *fi);

#endif
