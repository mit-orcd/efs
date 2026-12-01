#ifndef EFS_FUSE_WRITE_H
#define EFS_FUSE_WRITE_H

#include "fuse_internal.h"

/* write.c: WRITE admission, the store and buffer paths, FSYNC and FLUSH.
 *
 * Owns no state. Admission reserves worst-case chunk capacity before any
 * byte is accepted; under capacity pressure it drains bounded cohorts
 * (fuse_pressure_flush, append.h) and retries within the caller's
 * deadline, yielding between sixteen-selection passes. A caller without
 * a deadline retains the eight-wait fallback. Accepted bytes go to the write-back pool
 * (efs_wb_enqueue_owned, writeback.h) or the append path.
 *
 * Failure behaviour (negative errno to the FUSE reply)
 *   -EAGAIN   admission still BUSY at the deadline, or the request arrived
 *             past it; nothing was accepted. For nonappend, a later store
 *             gate refusal returns the exact accepted prefix as a short count.
 *   -ENOSPC   quota; -ENOMEM capacity; -EFBIG / -EINVAL an invalid extent.
 *   -EIO      a failed PUT, a stalled inode, or a retained write-back
 *             error: FSYNC and FLUSH drain this inode (efs_wb_sync_ino)
 *             and then consult efs_file_sync_error (support.h), which
 *             folds the per-description error and the stalled check of
 *             ../write.c. */

int efs_fuse_write(fuse_ino_t ino, const char *buf, size_t size,
                          off_t offset, struct fuse_file_info *fi);
int efs_fuse_write_buf(fuse_ino_t ino, struct fuse_bufvec *buf,
                              off_t offset, struct fuse_file_info *fi);
int efs_fuse_fsync_ino(fuse_ino_t ino, int isdatasync,
                              struct fuse_file_info *fi);
int efs_fuse_flush_ino(fuse_ino_t ino, struct fuse_file_info *fi);
/* K171: the FLUSH of a SIGKILLed process's exit. Before the reply: WAITS (serve
 * it with efs_fuse_flush_ino), JOINED (answer 0, another thread's flush covers
 * it) or a slot >= 0 (answer 0, then efs_fuse_flush_behind(slot)). */
#define FUSE_FLUSH_WAITS (-1)
#define FUSE_FLUSH_JOINED (-2)
int efs_fuse_flush_early(fuse_ino_t ino, struct fuse_file_info *fi, int tid);
void efs_fuse_flush_behind(int slot);
/* 1 while ino has a flush behind an early reply (K171): its bytes are not yet published. open.c holds the
 * release of that file's flock and lease CLOSE until it ends, so no other mount is let in before them. */
int efs_fuse_flush_behind_ino(efs_ino_t ino);
/* The mount's worker limit, before the session loop: below 4 every FLUSH waits. */
void efs_fuse_flush_workers(unsigned workers);

#endif
