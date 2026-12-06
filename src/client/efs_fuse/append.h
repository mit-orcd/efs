#ifndef EFS_FUSE_APPEND_H
#define EFS_FUSE_APPEND_H

#include "fuse_internal.h"

/* append.c: O_APPEND reservation and publication, the pressure flush.
 *
 * Owns
 *   the append lock    one per inode, serializing same-inode append writes
 *                      with close/fsync flush and the REPORT that publishes
 *                      it; another inode never waits for it. A FIFO
 *                      efs_qlock (progress.h) in an entry found through
 *                      APPEND_MU_N buckets: a queued caller follows the
 *                      holder's progress, so every holder runs in a wait
 *                      scope and releases it there, on its own thread.
 *                      append_lock, append_lock_flush and append_lock_try
 *                      take it (the entry is made on first use and holds a
 *                      share per taker); append_unlock releases it and drops
 *                      the share, the last share frees the entry.
 *                      append_lock: EFS_ERR_BUSY past the thread deadline or
 *                      after B without progress. Two at once: a thread that
 *                      holds one inode's lock takes another only with
 *                      append_lock_try (pressure, idle), never by waiting,
 *                      so two holders never wait for each other.
 *   reservation        append_reserve_offset asks the metadata owner for
 *                      the region (never a local end); the burst and
 *                      handoff state of an inode lives in its open row and
 *                      is reached only through efs_open_append_* (open.h).
 *   file hold          K191: one unresolved reservation of a file at a time in
 *                      this mount. A write holds its file from the first send
 *                      until the reservation is answered, proven absent or given
 *                      up; until then no other reservation of the file is sent
 *                      (that write waits, then -EAGAIN).
 *   owed abandons      K191: an abandon that was not answered stays owed, the
 *                      file still held and its identity unended; a worker of its
 *                      own sends it again (a write that waits for the file
 *                      and append_abandon_pass start it again if a start
 *                      failed, append_abandon_stop joins it at destroy). While append_abandon_owed(ino) open.c sends no
 *                      lease CLOSE of that file and refuses a controlled stop.
 *   append_publish_idle  K129: called by the lease retry worker each pass;
 *                      publishes the unpublished bytes of an O_APPEND owner
 *                      that stopped writing (rows whose last write is one second
 *                      old, each once per pass, stripe taken with trylock) so its OPEN
 *                      reservations resolve and other clients can append.
 *   the pressure worker  fuse_pressure_kick starts it, fuse_pressure_stop
 *                      joins it at destroy; it publishes a fixed dirty
 *                      cohort per round and never consumes the foreground
 *                      write-back error (efs_wb_sync, writeback.h).
 *
 * Failure behaviour
 *   append_reserve_offset: the caller holds the stripe; success keeps it,
 *   every failure releases it. EFS_ERR_BUSY when another client still has
 *   OPEN reservations on the inode or the deadline passed. -EAGAIN when
 *   nothing is reserved or sent: no append identity became free by the thread
 *   deadline (within one second without one), or no stage was free by it
 *   (a refused stage counts toward the 400 attempts only without one). The
 *   identity is taken just before the send and the take does not wait; the
 *   wait for one holds neither stripe nor stage and counts no attempt.
 *   efs_append_flush_report and fuse_pressure_flush run under one
 *   deadline that their worker RPCs inherit; they return the EFS_ERR_* of
 *   the first failed PUT or REPORT, EFS_ERR_BUSY on the deadline, and
 *   write.c maps that to the caller's errno.
 *   efs_append_flush_report also waits for cache room (K170); EFS_ERR_AGAIN
 *   when none came by the deadline: EAGAIN from write() where nothing was
 *   accepted and from fallocate(), utimens, truncate and open(O_TRUNC); EIO from
 *   fsync() and close(), for an O_SYNC flush and for a sent reservation. */

int append_lock(efs_ino_t ino, const char *op);
/* append_lock without the deadline check (the caller made it). */
int append_lock_flush(efs_ino_t ino);
/* EFS_ERR_BUSY if held or queued. watch: set the pressure admission watch
 * on the lock first and keep it when refused (efs_buf_pressure_watch). */
int append_lock_try(efs_ino_t ino, const char *op, int watch);
/* Only by the thread that holds ino's lock. */
void append_unlock(efs_ino_t ino);
/* The lock of an inode this thread holds (aborts if none). */
struct efs_qlock *append_mu(efs_ino_t ino);
/* Entries alive: an inode taken, waited for or held (tests). */
uint64_t append_lock_entries(void);
/* caller: a string constant naming the entry in the room-wait trace line. */
int efs_append_flush_report(const char *caller, efs_ino_t ino);
/* Positive result: stripe busy, no PUT/REPORT attempted. Pressure callers
 * may select another inode within their existing bounded walk. */
enum { FUSE_PRESSURE_CONTENDED = 1 };
int fuse_pressure_flush(efs_ino_t ino);
int fuse_pressure_kick(void);
void fuse_pressure_stop(void);
int efs_utimens_flush_dirty(efs_ino_t ino);
off_t append_end_offset(efs_ino_t ino);
int append_reserve_offset(efs_ino_t ino, uint64_t len, off_t *off_out,
                          struct efs_append_stage *stage);
/* K236: a shared-mode O_APPEND write() keeps its reservation's hold until its end; see append.c. */
void append_shared_begin(void);
int append_shared_end(int stored, uint64_t *off, uint64_t *len);
int append_publish_burst(efs_ino_t ino);
void append_publish_idle(void);
int append_abandon_owed(efs_ino_t ino); /* ino 0: of any file */
void append_abandon_pass(void); /* each efs_open_retry_pass: the worker's and a controlled stop's */
void append_abandon_stop(void);

#endif
