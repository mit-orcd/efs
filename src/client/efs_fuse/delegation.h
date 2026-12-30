#ifndef EFS_FUSE_DELEGATION_H
#define EFS_FUSE_DELEGATION_H

#include "efs/opid.h"
#include "efs/metadata.h"

struct fuse_file_info;
struct efs_wait_scope;

struct efs_file_delegation;
struct efs_delegation_use {
    /* One reference from successful admission through leave, including
     * the interval after a FUSE reply allows the description to close. */
    struct efs_file_delegation *file;
    int shared;
    int owned; /* K668: admitted under the exclusive right: not blocked, not refused, both groups know the right */
    int writing; /* between efs_delegation_write_begin and _end */
    int reading; /* set before enter by a call that stores nothing: a flush refused for room does not refuse it */
};

/* created: the create's open step gave this mount the cache rights (D83): no request is sent, unless a SURRENDER
 * was sent since `seen`, the efs_delegation_surrenders() taken before that step. */
uint64_t efs_delegation_surrenders(efs_ino_t ino);
int efs_delegation_attach(efs_ino_t ino, uint64_t gen, struct fuse_file_info *, int created, uint64_t seen);
uint64_t efs_delegation_shared_write_begin(struct fuse_file_info *);
int efs_delegation_shared_write_failed(struct fuse_file_info *, struct efs_wait_scope *);
uint64_t efs_delegation_flush_begin(struct fuse_file_info *);
void efs_delegation_flush_unknown(struct fuse_file_info *, uint64_t);
int efs_delegation_detach(struct fuse_file_info *);
void efs_delegation_abandon(efs_ino_t ino, uint64_t gen);
void efs_delegation_more_coming(struct fuse_file_info *);
int efs_delegation_enter(struct fuse_file_info *, struct efs_delegation_use *);
void efs_delegation_leave(struct efs_delegation_use *);
int efs_delegation_write_begin(struct efs_delegation_use *);
void efs_delegation_write_end(struct efs_delegation_use *);
struct efs_metadata_barrier {
    efs_ino_t ino;
    uint64_t generation;
    struct efs_opid id;
    struct barrier_cleanup *cleanup;
    struct efs_delegation_use local;
    int allow_shared_observation, observing_shared;
    uint64_t shared_revision;
    int has_quota_attrs;
    uint64_t quota_size, quota_mtime;
    uint32_t quota_nsec;
};

/* Only dirty data-dependent attributes come from the quiesced owner.
 * Name, identity, DAC, nlink and all other fields remain from metadata. */
static inline void efs_metadata_read_attrs(const struct efs_metadata_barrier *b, struct efs_inode *row)
{
    if (b->has_quota_attrs) {
        row->size = b->quota_size;
        row->mtime = b->quota_mtime;
        row->mtime_nsec = b->quota_nsec;
    }
}

/* The server proved no mount held cache rights when it read this row, and this mount holds none: the row stands
 * without a barrier of its own. */
int efs_metadata_proved(const struct efs_inode *);
int efs_metadata_begin(struct efs_metadata_barrier *, const struct efs_inode *, int reading);
/* The kernel has interrupted the request this thread serves. */
int efs_metadata_interrupted(void);
int efs_metadata_local(struct efs_metadata_barrier *, const struct efs_inode *);
int efs_metadata_end(struct efs_metadata_barrier *);
void efs_delegation_stop_callbacks(void);
int efs_delegation_surrender_all(void);
#endif
