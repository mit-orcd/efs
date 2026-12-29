/* Peer identities and addresses are shared by both server modes. */
#include "server_internal.h"
#include "storage_port.h"
#include "efs/telemetry.h"
#include <errno.h>
#include <sys/stat.h>
#include <unistd.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

void server_format_storage_paths(const struct efsd_server *s, char *buf, size_t buflen)
{
    if (!buf || buflen == 0)
        return;
    buf[0] = '\0';
    if (!s)
        return;
    uint32_t n = s->storage_path_count ? s->storage_path_count : 1;
    size_t off = 0;
    for (uint32_t i = 0; i < n; i++) {
        const char *p = (s->storage_path_count > 0) ? s->storage_paths[i]
                                                    : s->storage_path;
        if (!p || !*p)
            continue;
        int wrote;
        if (off == 0)
            wrote = snprintf(buf + off, buflen - off, "%s", p);
        else
            wrote = snprintf(buf + off, buflen - off, ",%s", p);
        if (wrote < 0 || (size_t)wrote >= buflen - off)
            break;
        off += (size_t)wrote;
    }
}

struct efs_node *server_local_node(struct efsd_server *s)
{
    if (!s)
        return NULL;
    for (uint32_t i = 0; i < s->node_count; i++) {
        if (s->nodes[i].id == s->id)
            return &s->nodes[i];
    }
    /* Membership table lost this node (corrupt load / race). Re-insert so
     * fragment writes are not rejected with EFS_ERR_INVAL. */
    if (s->id != 0 && s->node_count < EFS_MAX_NODES) {
        struct efs_node *n = &s->nodes[s->node_count++];
        memset(n, 0, sizeof(*n));
        n->id = s->id;
        strncpy(n->addr, s->addr, sizeof(n->addr) - 1);
        n->port = s->port;
        server_format_storage_paths(s, n->storage_path, sizeof(n->storage_path));
        n->quota = s->quota;
        return n;
    }
    return NULL;
}

void server_dedupe_nodes_locked(struct efsd_server *s)
{
    if (!s || s->node_count <= 1)
        return;
    struct efs_node *unique = malloc(sizeof(struct efs_node) * EFS_MAX_NODES);
    if (!unique)
        return;
    memset(unique, 0, sizeof(struct efs_node) * EFS_MAX_NODES);
    uint32_t unique_count = 0;
    for (uint32_t i = 0; i < s->node_count && i < EFS_MAX_NODES; i++) {
        if (s->nodes[i].id == 0)
            continue;
        int seen = 0;
        for (uint32_t j = 0; j < unique_count; j++) {
            if (unique[j].id == s->nodes[i].id) {
                seen = 1;
                break;
            }
        }
        if (!seen)
            unique[unique_count++] = s->nodes[i];
    }
    memcpy(s->nodes, unique, sizeof(s->nodes));
    s->node_count = unique_count;
    free(unique);
}

void server_sync_local_membership(struct efsd_server *s)
{
    if (!s || s->id == 0)
        return;
    pthread_mutex_lock(&s->lock);
    server_dedupe_nodes_locked(s);
    struct efs_node *local = NULL;
    for (uint32_t i = 0; i < s->node_count; i++) {
        if (s->nodes[i].id == s->id) {
            local = &s->nodes[i];
            break;
        }
    }
    if (!local) {
        if (s->node_count >= EFS_MAX_NODES) {
            pthread_mutex_unlock(&s->lock);
            /* sync: startup, before the reporter exists */
            fprintf(stderr, "Cannot insert local node %u: membership full\n",
                    s->id);
            return;
        }
        local = &s->nodes[s->node_count++];
        memset(local, 0, sizeof(*local));
        local->id = s->id;
    }
    strncpy(local->addr, s->addr, sizeof(local->addr) - 1);
    local->addr[sizeof(local->addr) - 1] = '\0';
    local->port = s->port;
    server_format_storage_paths(s, local->storage_path, sizeof(local->storage_path));
    local->quota = s->quota;
    local->token = s->mstore.token;
    /* used left as-is (usage.bin / prior counter). */
    server_dedupe_nodes_locked(s);
    pthread_mutex_unlock(&s->lock);
}

/* mkdir -p, leaf first. `path` is writable and is restored before return.
 * The top-down walk did mkdir("/data1"), mkdir("/data1/06"), ... on every
 * new fragment directory: 9 304 mkdir for 2 360 fragment writes in one
 * 120 s window, 8 176 of them EEXIST (Sep 29, fcstor003). An existing
 * tree now costs one mkdir; only a missing parent recurses. */
static void make_dir_up(char *path)
{
    char *slash;

    if (mkdir(path, 0755) == 0 || errno == EEXIST)
        return;
    if (errno != ENOENT)
        return;
    slash = strrchr(path, '/');
    if (!slash || slash == path)
        return;
    *slash = '\0';
    make_dir_up(path);
    *slash = '/';
    (void)mkdir(path, 0755);
}

static void make_dir(const char *path)
{
    size_t n = strlen(path) + 1;
    char *tmp = malloc(n);
    if (!tmp)
        return;
    memcpy(tmp, path, n);
    make_dir_up(tmp);
    free(tmp);
}

void make_dir_for_file_hint(const char *path, int force)
{
    /* Skip full mkdir walk when the parent dir matches the last one we
     * successfully created on this thread (sequential chunk PUTs share
     * chunk>>10 dirs). */
    static __thread char last_parent[8192];
    const char *slash = strrchr(path, '/');
    size_t plen = 0;
    if (slash && slash > path)
        plen = (size_t)(slash - path);
    if (!force && plen > 0 && plen < sizeof(last_parent) && last_parent[0] &&
        strncmp(last_parent, path, plen) == 0 && last_parent[plen] == '\0')
        return;

    size_t n = strlen(path) + 1;
    char *tmp = malloc(n);
    if (!tmp)
        return;
    memcpy(tmp, path, n);

    char *last_slash = strrchr(tmp, '/');
    if (last_slash) {
        *last_slash = '\0';
        make_dir(tmp);
        if (plen > 0 && plen < sizeof(last_parent)) {
            memcpy(last_parent, path, plen);
            last_parent[plen] = '\0';
        }
    }
    free(tmp);
}

void make_dir_for_file(const char *path)
{
    make_dir_for_file_hint(path, 0);
}

#define EFS_NODES_MAGIC "EFSN"
#define EFS_NODES_VERSION 2 /* K33: struct efs_node carries the store token */

#ifndef EFS_BENCH_BUILD
static void nodes_path_at(struct efsd_server *s, uint32_t root_idx,
                          char *path, size_t path_len)
{
    if (s->member_mode == EFS_MEMBER_MODE_METADATA)
        snprintf(path, path_len, "%s/mdraft/cluster_nodes.bin", s->meta_storage);
    else
        snprintf(path, path_len, "%s/meta/cluster_nodes.bin", s->storage_paths[root_idx]);
}
#endif

void server_nodes_mark_dirty(struct efsd_server *s)
{
    s->nodes_dirty = 1;
}

void server_nodes_flush_dirty(struct efsd_server *s)
{
    pthread_mutex_lock(&s->lock);
    int dirty = s->nodes_dirty;
    s->nodes_dirty = 0;
    pthread_mutex_unlock(&s->lock);
    if (dirty)
        server_save_nodes(s);
}

void server_save_nodes(struct efsd_server *s)
{
#ifdef EFS_BENCH_BUILD
    (void)s;
    return; /* the store benchmark has no cluster membership */
#else

    /* Snapshot membership under the lock, then do all disk I/O unlocked so a
     * slow fsync never serializes every connection handler behind s->lock. */
    EFS_NODE_TABLE(nodes_snap);
    uint32_t node_count;
    if (!nodes_snap)
        return;
    pthread_mutex_lock(&s->lock);
    node_count = s->node_count;
    if (node_count > EFS_MAX_NODES)
        node_count = EFS_MAX_NODES;
    memcpy(nodes_snap, s->nodes, sizeof(struct efs_node) * node_count);
    pthread_mutex_unlock(&s->lock);

    uint32_t nroots = s->storage_path_count ? s->storage_path_count : 1;
    for (uint32_t ri = 0; ri < nroots; ri++) {
        char path[8192];
        nodes_path_at(s, ri, path, sizeof(path));
        make_dir_for_file(path);

        FILE *f = fopen(path, "wb");
        if (!f) {
            efs_telemetry_log(0, "Could not save cluster nodes to %s: %s\n",
                    path, strerror(errno));
            continue;
        }

        fwrite(EFS_NODES_MAGIC, 4, 1, f);
        uint32_t version = EFS_NODES_VERSION;
        fwrite(&version, sizeof(version), 1, f);
        fwrite(&node_count, sizeof(node_count), 1, f);
        if (node_count > 0)
            fwrite(nodes_snap, sizeof(struct efs_node), node_count, f);

        fflush(f);
        fsync(fileno(f));
        fclose(f);
    }
#endif
}

void server_load_nodes(struct efsd_server *s)
{
#ifdef EFS_BENCH_BUILD
    (void)s;
    return;
#else

    char path[8192];
    uint32_t nroots = s->storage_path_count ? s->storage_path_count : 1;
    FILE *f = NULL;
    for (uint32_t ri = 0; ri < nroots; ri++) {
        nodes_path_at(s, ri, path, sizeof(path));
        f = fopen(path, "rb");
        if (f)
            break;
    }
    if (!f)
        return;

    char magic[4];
    if (fread(magic, 4, 1, f) != 1 || memcmp(magic, EFS_NODES_MAGIC, 4) != 0) {
        fclose(f);
        return;
    }

    uint32_t version;
    uint32_t node_count;
    if (fread(&version, sizeof(version), 1, f) != 1 || version != EFS_NODES_VERSION ||
        fread(&node_count, sizeof(node_count), 1, f) != 1 ||
        node_count == 0 || node_count > EFS_MAX_NODES) {
        fclose(f);
        return;
    }

    EFS_NODE_TABLE(loaded);
    EFS_NODE_TABLE(unique);
    if (!loaded || !unique || fread(loaded, sizeof(struct efs_node), node_count, f) != node_count) {
        fclose(f);
        return;
    }
    fclose(f);

    /* Deduplicate by node id, keeping the first occurrence. */
    uint32_t unique_count = 0;
    for (uint32_t i = 0; i < node_count; i++) {
        int seen = 0;
        for (uint32_t j = 0; j < unique_count; j++) {
            if (unique[j].id == loaded[i].id) {
                seen = 1;
                break;
            }
        }
        if (!seen)
            unique[unique_count++] = loaded[i];
    }

    pthread_mutex_lock(&s->lock);
    memcpy(s->nodes, unique, sizeof(*unique) * EFS_MAX_NODES);
    s->node_count = unique_count;
    server_heartbeat_apply_locked(s);
    pthread_mutex_unlock(&s->lock);

    printf("Loaded %u persisted cluster node(s) from %s\n",
           unique_count, path);
    for (uint32_t i = 0; i < unique_count; i++) {
        printf("  persisted node %u: %s:%u\n",
               unique[i].id, unique[i].addr, unique[i].port);
    }
#endif
}
