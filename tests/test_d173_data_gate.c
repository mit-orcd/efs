#include "../src/server/metadata_only.h"
#include <assert.h>
#include <string.h>

int main(void)
{
    assert(metadata_only_rpc_refused(EFS_MSG_REPORT_CHUNKS, NULL, 0));
    assert(metadata_only_rpc_refused(EFS_MSG_REBUILD_PUT, NULL, 0));
    assert(!metadata_only_rpc_refused(EFS_MSG_INODE_CREATE, NULL, 0));
    struct efs_msg_inode_setattr setattr = { .mask = EFS_SETATTR_SIZE };
    assert(metadata_only_rpc_refused(EFS_MSG_INODE_SETATTR, &setattr, sizeof(setattr)));
    setattr.mask = EFS_SETATTR_MODE;
    assert(!metadata_only_rpc_refused(EFS_MSG_INODE_SETATTR, &setattr, sizeof(setattr)));

    uint8_t cmd[] = { EFS_MD_CMD_REPORT_PUBLISH };
    assert(metadata_only_command_refused(cmd, sizeof(cmd)));
    cmd[0] = EFS_MD_CMD_CREATE;
    assert(!metadata_only_command_refused(cmd, sizeof(cmd)));
    const uint8_t append[] = { EFS_MD_CMD_APPEND_ATOMIC };
    assert(metadata_only_rpc_refused(EFS_MSG_RAFT_MKFS,
                                    (const uint8_t[]){0, append[0]}, 2));
    uint8_t prepare[29] = { [0] = EFS_MD_CMD_PREPARE, [1] = EFS_TXN_EXCL,
                            [18] = 1, [24] = 3, [27] = EFS_KV_KIND_CHUNK };
    assert(metadata_only_command_refused(prepare, sizeof(prepare)));
    prepare[27] = EFS_KV_KIND_TRUNC_REQ;
    assert(metadata_only_command_refused(prepare, sizeof(prepare)));
    cmd[0] = EFS_MD_CMD_UTIMENS; /* a directory's atime; it updates only lane rows that exist */
    assert(!metadata_only_command_refused(cmd, sizeof(cmd)));
    const uint8_t close_next[] = { EFS_MD_REQ_CLOSE_APPEND_NEXT };
    assert(metadata_only_command_refused(close_next, sizeof(close_next)));
    assert(metadata_only_rpc_refused(EFS_MSG_INODE_APPEND_HOLDERS, NULL, 0));
    uint8_t rpc[1 + sizeof(prepare)] = {0};
    assert(EFS_KV_KIND_LANE == 5 && EFS_KV_KIND_DIR_LANE == 70);
    assert(metadata_only_kind_refused(EFS_KV_KIND_LANE)); /* import callback */
    assert(!metadata_only_kind_refused(EFS_KV_KIND_DIR_LANE));
    prepare[27] = EFS_KV_KIND_LANE; /* a file's write lane */
    assert(metadata_only_command_refused(prepare, sizeof(prepare)));
    memcpy(rpc + 1, prepare, sizeof(prepare));
    assert(metadata_only_rpc_refused(EFS_MSG_RAFT_MKFS, rpc, sizeof(rpc)));
    prepare[27] = EFS_KV_KIND_DIR_LANE; /* a spread directory's dentry lane */
    assert(!metadata_only_command_refused(prepare, sizeof(prepare)));
    prepare[27] = EFS_KV_KIND_DENTRY;
    assert(!metadata_only_command_refused(prepare, sizeof(prepare)));
}
