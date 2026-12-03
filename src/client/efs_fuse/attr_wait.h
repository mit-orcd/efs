#ifndef EFS_FUSE_ATTR_WAIT_H
#define EFS_FUSE_ATTR_WAIT_H

#include "fuse_internal.h"

struct pending_attr;

/* Only ordinary LOOKUP and GETATTR can be restarted at their original
 * entry point. Mutations never install this read-only continuation. */
struct attr_call {
    fuse_req_t req;
    fuse_ino_t ino;
    const char *name;
    struct pending_attr *pending;
};

/* A regular OPEN/CREATE that acquired its lease may only continue the
 * same admission. Never replay the namespace operation. */
struct pending_open;
struct open_call {
    fuse_req_t req;
    struct pending_open *pending;
};
void efs_open_call_begin(struct open_call *);
int efs_open_call_parked(struct open_call *, fuse_ino_t, const char *,
                         struct fuse_file_info *, const struct efs_inode *);
void ll_finish_open(fuse_req_t, fuse_ino_t, struct fuse_file_info *, int);
void ll_finish_create(fuse_req_t, struct fuse_file_info *, const struct efs_inode *, int);
void efs_stop_open_pending(int holding);

void efs_attr_call_begin(struct attr_call *call);
int efs_attr_call_parked(struct attr_call *call);
#endif
