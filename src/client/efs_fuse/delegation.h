#ifndef EFS_FUSE_DELEGATION_H
#define EFS_FUSE_DELEGATION_H

#include "efs/opid.h"
#include "efs/metadata.h"

struct fuse_file_info;

struct efs_file_delegation;
struct efs_delegation_use {
    struct efs_file_delegation *file;
    int shared;
};

int efs_delegation_attach(efs_ino_t ino, uint64_t gen, struct fuse_file_info *);
int efs_delegation_detach(struct fuse_file_info *);
int efs_delegation_enter(struct fuse_file_info *, struct efs_delegation_use *);
void efs_delegation_leave(struct efs_delegation_use *);
struct efs_metadata_barrier {
    efs_ino_t ino;
    uint64_t generation;
    struct efs_opid id;
    struct barrier_cleanup *cleanup;
    struct efs_delegation_use local;
};

int efs_metadata_begin(struct efs_metadata_barrier *, const struct efs_inode *, int reading);
int efs_metadata_end(struct efs_metadata_barrier *);
void efs_delegation_stop_callbacks(void);
int efs_delegation_surrender_all(void);
#endif
