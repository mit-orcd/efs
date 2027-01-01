#ifndef EFS_CLIENT_PUT_WINDOW_H
#define EFS_CLIENT_PUT_WINDOW_H

#include "efs/common.h"

/* put_window.c: the PUT window, a per-inode, per-chunk count of PUTs that
 * marked a dcache slot clean but have not yet recorded the chunk in a dirty
 * set.
 *
 * Owner: put_window.c alone. The list of open windows (each with its inode,
 *   its chunk, its opening order and a watch of the opener's wait record), the all-inode
 *   total, the mutex and the condition variable are private to it; callers use
 *   only the operations below and never read the state.
 * Lock: one private mutex, put_win_mu, a leaf: under it only progress.c's own
 *   lock is taken and no RPC is made, and no operation returns holding it. The
 *   operations take no other lock, so a caller may hold any lock when it
 *   calls them. Today's callers (write.c): put_win_open runs with
 *   dcache_io_mu and then dcache_mu held (that order, the same as every
 *   other pair of the two); put_win_close runs with neither held (after
 *   a PUT in flush_pipe_drain and flush_pipe_add, and on the failure
 *   returns of dcache_steal_dirty_budgeted and of the base fetch in
 *   dcache_flush_slot_inner_budgeted) or with both held (in
 *   dcache_flush_slot_inner_budgeted, the re-lock after the PUT and the
 *   retired-inode branch of the base fetch). put_win_wait is called
 *   with no cache lock held, and a waiter must hold none that a flusher
 *   needs to reach its close (dcache_io_mu, dcache_mu). put_win_busy runs
 *   with no cache lock held (report_idle_ask) and, in
 *   dcache_flush_slot_inner_budgeted, with both.
 *   The total is also read atomically without the mutex (the reader fast
 *   path).
 * Guarantees:
 *   put_win_open     counts one window for the inode's chunk ci, any number
 *                    of inodes and chunks, carrying the snapshot sequence seq
 *                    its PUT sends.
 *   put_win_marked   the PUT of snapshot seq returned OK (dcache_put_now): a
 *                    record it made (write.c, dcache_put_now_budgeted) is
 *                    marked for the REPORT, which follows the record with no
 *                    RPC between (shard mutex, then g_bp_mu, g_ledger.mu,
 *                    g_settle.mu, dirty_mu: none held across an RPC).
 *   put_win_quota   the owner returned QUOTA after placement ended.
 *                    Notify waiters for this snapshot only.
 *   put_win_wait_marked  until quota or no unmarked window of ci carries seq. A window
 *                    of another snapshot neither holds nor renews it. No bound
 *                    of its own: a scope's, else the thread's RPC deadline.
 *                    EFS_ERR_NOMEM: no window was opened. After EFS_OK the
 *                    caller owes exactly one put_win_close for it, on every
 *                    exit of the flusher, after the put-record or after the
 *                    re-dirty on failure, in the same wait scope (or none
 *                    for both).
 *   put_win_close    ends one window of the inode's chunk ci opened in the
 *                    caller's wait scope and wakes every waiter. A close that matches no
 *                    open window does nothing.
 *   put_win_busy     1 while a window of the inode is open, any chunk,
 *                    whoever opened it.
 *                    Takes only put_win_mu, so it may be called under any
 *                    lock.
 *   put_win_wait     (every chunk of the inode) returns 0 when no window of
 *                    the inode is open, 1 after
 *                    it waited and they closed, EFS_ERR_IO when the wait
 *                    itself fails, EFS_ERR_BUSY when one is still open at its
 *                    bound. Without a wait scope the bound is the earlier of
 *                    max_ms and the caller's RPC deadline. In one, max_ms is
 *                    not used: it gives up EFS_WAIT_B_MS after the later of
 *                    its start, the close of a window that was open at entry
 *                    and the progress of such a window's opener, or at the
 *                    thread deadline or the scope's end. A window opened later
 *                    keeps it waiting and does not renew it. A window opened
 *                    without a scope renews it only by closing.
 *   readers          (K473, read.c) wait per chunk, only for a chunk the dcache cannot serve, and only for the
 *                    windows opened up to the mark taken with that miss (put_win_wait_ci_mark), at most 8 s. A later
 *                    window carries bytes written after the read began. A failed PUT re-dirties its bytes before
 *                    its window closes, so the reader's second look finds them. A window keeps the body in its
 *                    dcache entry, so a hit needs no wait.
 *
 * The window does not tell you what bounds the PUT itself (its deadline,
 * retries, quorum and completion): that is docs/how-it-works/put-lifecycle.md. */

/* K249: one flush of fsync()/close() while it runs, on its caller's stack (efs_dcache_flush_ino). Its fields are
 * put_window.c's, under put_win_mu, while the record is linked (put_win_flush_begin to put_win_flush_end).
 *   the set      the chunks dirty or in a window when the flush began (put_win_flush_add/_add_windows), and, while
 *                capturing, every chunk whose PUT fails (put_win_failed); a chunk leaves it at put_win_flush_done.
 *                Membership is O(1): open addressing over the chunk number, load at most one half.
 *   the failed   chunks of the set whose PUT failed since they were last popped (put_win_failed, put_win_flush_again),
 *                each at most once; popped by put_win_flush_next.
 *   nomem        a table or list that could not grow: put_win_flush_captured and put_win_flush_next then return
 *                EFS_ERR_NOMEM (the flush fails closed).
 * put_win_failed is called at every failure exit of a flusher, before its window closes, with the chunk dirty again or
 * its shard mutex held until it is; it takes put_win_mu only, so it may be called under any lock. */
struct put_win_flush {
    struct put_win_flush *next;
    efs_ino_t ino;
    int capturing;
    int nomem;
    uint32_t *key;
    uint8_t *flag;
    uint32_t cap, used;
    uint32_t *failed, nfailed, capfailed;
};
void put_win_flush_begin(struct put_win_flush *r, efs_ino_t ino);
void put_win_flush_add(struct put_win_flush *r, uint32_t ci);
void put_win_flush_add_windows(struct put_win_flush *r);
int put_win_flush_captured(struct put_win_flush *r);
void put_win_flush_end(struct put_win_flush *r);
/* 1 and *ci: a chunk of the set that failed; 0 none; EFS_ERR_NOMEM. */
int put_win_flush_next(struct put_win_flush *r, uint32_t *ci);
void put_win_flush_again(struct put_win_flush *r, uint32_t ci);
void put_win_flush_done(struct put_win_flush *r, uint32_t ci);
void put_win_failed(efs_ino_t ino, uint32_t ci);
/* The windows of chunk ci open at the call, or opened up to a put_win_mark(); 0 none, 1 waited, EFS_ERR_BUSY at the
 * bound (as put_win_wait). */
int put_win_wait_ci_open(efs_ino_t ino, uint32_t ci, unsigned max_ms);
uint64_t put_win_mark(void);
int put_win_wait_ci_mark(efs_ino_t ino, uint32_t ci, uint64_t mark, unsigned max_ms);
/* 1 when a window of (ino, ci) was opened after a put_win_mark(), closed or not; may say 1 for another chunk. */
int put_win_opened_since(efs_ino_t ino, uint32_t ci, uint64_t mark);
/* 1 while a window of ino is open for a chunk in [ci0, ci_last]; never waits. */
int put_win_open_in(efs_ino_t ino, uint32_t ci0, uint32_t ci_last);
int put_win_wait_ci(efs_ino_t ino, uint32_t ci, unsigned max_ms);
/* The PUT of snapshot seq returned OK (dcache_put_now, after its record and mark). */
void put_win_marked(efs_ino_t ino, uint32_t ci, uint64_t seq);
/* With final=0, only ask whether a flush owns or awaits this snapshot.
 * With final=1, the owner returned QUOTA: record it and wake waiters. */
int put_win_quota(efs_ino_t ino, uint32_t ci, uint64_t seq, int final);
/* Until this snapshot closes, is marked or reports QUOTA. Returns 0 for no
 * window, 1 after waiting, EFS_ERR_QUOTA on refusal or the wait error. */
int put_win_wait_marked(efs_ino_t ino, uint32_t ci, uint64_t seq);
extern int put_win_test_nomem; /* test seam: the record's next allocation fails */

/* K171 rule B (D80): a thread that flushes for close() or fsync() takes its own copies. put_win_own_scope sets that for
 * the calling thread and returns what it was; every window the thread opens meanwhile is "owned", and the upload of an
 * owned snapshot is dropped only for a newer one already in the export table (write.c), not for a newer one only taken. */
int put_win_own_scope(int on);
void put_win_own_restore(void *was);
int put_win_owning(void);
int put_win_is_owned(efs_ino_t ino, uint32_t ci, uint64_t seq);
/* The chunks of a captured flush set, unordered; the caller frees *out. Count, or EFS_ERR_NOMEM. */
int put_win_flush_keys(struct put_win_flush *r, uint32_t **out);

int put_win_open(efs_ino_t ino, uint32_t ci, uint64_t seq);
void put_win_close(efs_ino_t ino, uint32_t ci);
int put_win_busy(efs_ino_t ino);
int put_win_wait(efs_ino_t ino, unsigned max_ms);

#endif
