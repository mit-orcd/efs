#ifndef EFS_CLIENT_RW_SPAN_H
#define EFS_CLIENT_RW_SPAN_H

/* K262: read() and write() of one mount are atomic to each other (POSIX XSH 2.9.7). A write() puts its chunks into
 * the cache one at a time and a read() takes them one at a time, so each registers its chunks here. A write that
 * begins while a read of the same chunks is collecting marks it, and the read runs again. A read that keeps losing
 * holds new overlapping writes until it ends. A read inside one chunk registers nothing: a chunk is taken at once. */

#include <stddef.h>
#include <stdint.h>
#include "efs/common.h"
#include "progress.h"

struct efs_rw_span {
    struct efs_rw_span *next;
    efs_ino_t ino;
    uint32_t lo, hi; /* chunk indices, both ends inside */
    uint64_t order;
    int moved, hold; /* a reader's */
    struct efs_progress *rec; /* the owner's, while others may follow it */
    struct efs_watch watch;
};

/* A writer: waits while a holding reader has any of its chunks, then marks every reader of them. EFS_OK, or the
 * wait's error with nothing registered. Every EFS_OK is followed by one efs_rw_write_end, on the same thread. */
int efs_rw_write_begin(struct efs_rw_span *w, efs_ino_t ino, uint32_t lo, uint32_t hi);
void efs_rw_write_end(struct efs_rw_span *w);
/* K459: 1 while a write() of ino holds a span. */
int efs_rw_writing(efs_ino_t ino);

typedef int (*efs_rw_read_fn)(efs_ino_t ino, uint64_t offset, size_t size, char *buf, size_t *got);
/* read(offset, size) such that no write() of this mount is seen in part: its result, EFS_ERR_NO_QUORUM (EIO) when
 * the wait for a writer ends without progress. */
int efs_rw_read(efs_ino_t ino, uint32_t chunk_size, uint64_t offset, size_t size, char *buf, size_t *got,
                efs_rw_read_fn read);

#endif
