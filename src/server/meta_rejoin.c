/* Rejoin uses the persisted peers in either server mode. */
#include "server_internal.h"
#include <stdio.h>
#include <string.h>

int server_rejoin_cluster(struct efsd_server *s)
{
    EFS_NODE_TABLE(nodes);
    if (!nodes)
        return -1;
    pthread_mutex_lock(&s->lock);
    uint32_t node_count = s->node_count;
    memcpy(nodes, s->nodes, sizeof(*nodes) * EFS_MAX_NODES);
    pthread_mutex_unlock(&s->lock);

    if (node_count <= 1)
        return -1;

    for (uint32_t i = 0; i < node_count; i++) {
        if (!__atomic_load_n(&s->running, __ATOMIC_ACQUIRE)) return -1;
        if (nodes[i].id == s->id)
            continue;
        printf("Trying to rejoin via persisted peer %s:%u (node %u)...\n",
               nodes[i].addr, nodes[i].port, nodes[i].id);
        if (server_join_cluster(s, nodes[i].addr, nodes[i].port) == 0) {
            printf("Rejoined cluster via %s:%u\n", nodes[i].addr, nodes[i].port);
            return 0;
        }
        printf("Failed to rejoin via %s:%u\n", nodes[i].addr, nodes[i].port);
    }
    /* sync: startup, before the reporter exists */
    fprintf(stderr, "Could not rejoin any of the %u persisted peer(s)\n", node_count - 1);
    return -1;
}
