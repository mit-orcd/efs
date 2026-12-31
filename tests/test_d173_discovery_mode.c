#include "efs/protocol.h"
#include <assert.h>

int main(void)
{
    struct efs_msg_list_nodes_reply reply = { .node_count = 3 };

    reply.mode = EFS_LIST_NODES_MODE_FULL;
    assert(efs_list_nodes_mode_check(&reply) == EFS_OK);
    reply.mode = EFS_LIST_NODES_MODE_METADATA;
    assert(efs_list_nodes_mode_check(&reply) == EFS_ERR_METADATA_ONLY);
    reply.mode = UINT32_MAX;
    assert(efs_list_nodes_mode_check(&reply) == EFS_ERR_PROTO);
    assert(reply.node_count == 3);
}
