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
    const struct fuse_file_info *fi;
    struct pending_attr *pending;
};

void efs_attr_call_begin(struct attr_call *call);
int efs_attr_call_parked(struct attr_call *call);
#endif
