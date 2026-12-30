#ifndef EFS_FUSE_GETATTR_H
#define EFS_FUSE_GETATTR_H

#include "fuse_internal.h"

/* getattr.c: GETATTR and READDIR collection.
 *
 * Owns
 *   struct efs_dirh    one directory open: fi->fh of OPENDIR (dirh_new),
 *                      filled page by page as READDIR reaches its end
 *                      (dirh_fill), freed at RELEASEDIR (dirh_free). One
 *                      FUSE request at a time touches it; no lock.
 *
 * Failure behaviour
 *   efs_fuse_getattr_ino, efs_fuse_access_ino and dirh_fill return a
 *   negative errno; an authority or availability failure keeps its own
 *   errno (EBUSY, EAGAIN, ESTALE, EIO), never ENOENT (I9). A listing page no
 *   member serves within the request's end is EIO, not EBUSY. A failed
 *   dirh_fill keeps the entries and the server position it had, so the next
 *   READDIR continues there. */

struct readdir_ent {
    char name[EFS_MAX_NAME];
    struct stat st;
};

struct readdir_collect_arg {
    struct readdir_ent *ents;
    size_t count;
    size_t cap;
    size_t *name_index; /* Entry index plus one; zero is an empty bucket. */
    size_t name_index_cap;
};

/* Per-opendir listing. fi->fh is this pointer (files carry an open-description handle).
 * col only grows until offset 0 is read again, so an entry's index (its cookie) stays. */
struct efs_dirh {
    efs_ino_t ino;
    struct readdir_collect_arg col;
    uint32_t next_src;               /* server position: the next page starts after */
    char next_name[EFS_MAX_NAME];    /* (next_src, next_name) */
    int done;                        /* the server said there is no next page */
    fuse_ino_t parent_ino;
    mode_t self_mode;
    mode_t parent_mode;
    int listed;
};

uint64_t fuse_now_us(void);
struct efs_metadata_barrier;
int efs_fuse_getattr_paused(const struct efs_metadata_barrier *, struct stat *);
int efs_fuse_getattr_ino(fuse_ino_t ino, struct stat *stbuf,
                                struct fuse_file_info *fi);
struct efs_dirh *dirh_new(efs_ino_t ino);
void dirh_free(struct efs_dirh *dh);
int dirh_fill(struct efs_dirh *dh, fuse_ino_t ino, size_t want);
void dirh_rewind(struct efs_dirh *dh);
int efs_fuse_access_ino(fuse_ino_t ino, int mask);

#endif
