/* Link efs-fuse with this file and --wrap for the two entry points.
 * Count logical requests, independent of transport retries. */
#include "../src/client/efs_fuse/lookup.h"

extern __typeof__(efs_fuse_setattr_ino) __real_efs_fuse_setattr_ino;
extern __typeof__(efs_client_rpc_setattr) __real_efs_client_rpc_setattr;

int __wrap_efs_fuse_setattr_ino(fuse_ino_t ino, struct stat *attr, int mask,
                               struct fuse_file_info *fi, struct stat *reply)
{
    fprintf(stderr, "K467 kernel=%x\n", mask);
    return __real_efs_fuse_setattr_ino(ino, attr, mask, fi, reply);
}

int __wrap_efs_client_rpc_setattr(efs_export_id_t ex, efs_ino_t ino,
    uint32_t mask, uint32_t mode, uid_t uid, gid_t gid, uint64_t size,
    uint64_t mt, uint32_t mn, uint64_t at, uint32_t an,
    const uint64_t *expect, struct efs_inode *out)
{
    fprintf(stderr, "K467 member=%x\n", mask);
    return __real_efs_client_rpc_setattr(ex, ino, mask, mode, uid, gid,
                                         size, mt, mn, at, an, expect, out);
}
