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
 *                    of inodes and chunks.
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
 *   efs_dcache_put_win_wait  the reader's wait for the bytes [offset,
 *                    offset + size) in chunks of cs: 0 at once, without the
 *                    mutex, when no window of any inode is open; otherwise
 *                    put_win_wait(ino, 8000) over the windows of the chunks
 *                    those bytes touch only (every chunk when cs or size is
 *                    0). Windows of other chunks neither hold nor renew it.
 *                    No reader has a wait scope.
 *
 * The window does not tell you what bounds the PUT itself (its deadline,
 * retries, quorum and completion): that is docs/how-it-works/put-lifecycle.md. */

int put_win_open(efs_ino_t ino, uint32_t ci);
void put_win_close(efs_ino_t ino, uint32_t ci);
int put_win_busy(efs_ino_t ino);
int put_win_wait(efs_ino_t ino, unsigned max_ms);
/* The only declaration; read.c includes this header. client_internal.h does
 * not, so a test that stubs the name does not clash. */
int efs_dcache_put_win_wait(efs_ino_t ino, uint32_t cs, uint64_t offset,
                            uint64_t size);

#endif
