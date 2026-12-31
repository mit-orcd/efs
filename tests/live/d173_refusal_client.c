/* D173: a data request to a metadata-only member is answered MODE_REFUSED and the connection stays usable
 * (handler.c skips the request and reads the next one). Usage: d173_refusal_client PORT */
#include "../../src/client/client_internal.h"
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

int main(int argc, char **argv)
{
    assert(argc == 2);
    efs_declare_admin(); /* K398: a harness names no cluster */
    g_client.export_id = 1;
    g_client.node_count = 1;
    g_client.nodes[0].id = 1;
    strcpy(g_client.nodes[0].addr, "127.0.0.1");
    g_client.nodes[0].port = (uint16_t)atoi(argv[1]);
    efs_client_conn_init();
    struct efs_conn *c = efs_client_conn_get(1);
    assert(c);

    uint8_t type = 0;
    void *payload = NULL;
    uint32_t len = 0;
    assert(efs_conn_send_msg(c, EFS_MSG_DATA_COMMIT, NULL, 0) == 0);
    assert(efs_conn_recv_msg(c, &type, &payload, &len) == 0);
    assert(type == EFS_MSG_MODE_REFUSED);
    assert(efs_mode_refusal_decode(type, payload, len, EFS_MSG_DATA_COMMIT) == EFS_ERR_METADATA_ONLY);
    free(payload);
    payload = NULL;

    assert(efs_conn_send_msg(c, EFS_MSG_LIST_NODES, NULL, 0) == 0);
    assert(efs_conn_recv_msg(c, &type, &payload, &len) == 0);
    assert(type == EFS_MSG_LIST_NODES_REPLY);
    free(payload);
    efs_client_conn_release(1, c);
    puts("MODE_REFUSED, then the same connection answers PASS");
    return 0;
}
