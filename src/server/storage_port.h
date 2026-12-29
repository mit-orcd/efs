#ifndef EFS_STORAGE_PORT_H
#define EFS_STORAGE_PORT_H

/* Link boundary at the four server callers. Types still belong to the
 * common server declarations. The full implementation is unchanged. */
#include "server_internal.h"

#include <stdio.h>

#define EFS_NODES_MAGIC "EFSN"
#define EFS_NODES_VERSION 2 /* K33: struct efs_node carries the store token */

#ifndef EFS_BENCH_BUILD
static inline void nodes_path_at(struct efsd_server *s, uint32_t root_idx,
                          char *path, size_t path_len)
{
    if (s->member_mode == EFS_MEMBER_MODE_METADATA)
        snprintf(path, path_len, "%s/mdraft/cluster_nodes.bin", s->meta_storage);
    else
        snprintf(path, path_len, "%s/meta/cluster_nodes.bin", s->storage_paths[root_idx]);
}
#endif

/* Directory creation shared by the peer table and fragment writers. */
void make_dir_for_file_hint(const char *path, int force);
void make_dir_for_file(const char *path);

/* store.c */
uint64_t server_compute_local_usage(struct efsd_server *s);
int server_compute_roots_usage(struct efsd_server *s, uint64_t *usage);
struct efs_export *server_export_acquire_locked(struct efsd_server *s, efs_export_id_t id);
struct efs_export *server_export_acquire_or_create_locked(struct efsd_server *s, efs_export_id_t id);
void server_export_put(struct efsd_server *s, struct efs_export *ex);
void server_put_sync_abandon(void);
int server_put_sync_commit(struct efsd_server *s, uint32_t *roots);
uint32_t server_put_sync_history(struct efs_data_commit_history *out);
int server_put_sync_init(struct efsd_server *s);
uint64_t server_put_sync_position(struct efsd_server *s, uint8_t root);
int server_put_sync_serving(void);
int server_put_sync_settled(void);
void server_put_sync_stats(struct efsd_server *s, struct efs_msg_sync_stats_reply *out);
int server_put_sync_stop(struct efsd_server *s);
int server_storage_direct_io_check(const char *dir, char *why, size_t why_len);
void server_usage_flush_dirty(struct efsd_server *s);
void server_usage_save(struct efsd_server *s);

/* store_nvme.c */
void efs_store_nvme_bind(struct efs_store *st, struct efs_nvme_store *ctx, struct efsd_server *s, struct efs_export *ex);

/* put_fence.c */
int server_put_session_begin(struct efsd_server *s, const uint8_t uuid[16], uint32_t epoch, struct efs_put_storage_guard *guard);
void server_put_session_end(struct efs_put_storage_guard *guard);
int server_put_session_fence(struct efsd_server *s, const uint8_t uuid[16], uint32_t floor);

/* put_upload.c */
int server_data_prove(struct efsd_server *s, const uint8_t *body, uint32_t bytes, uint32_t *verdicts, uint32_t *count);
int server_degraded_mark_decode(const uint8_t *q, struct efs_meta_degraded *d);
void server_degraded_mark_encode(uint8_t *q, const struct efs_meta_degraded *d);
int server_put_upload(struct efsd_server *s, const uint8_t *body, uint32_t bytes, uint8_t *path_used);
int server_rebuild_put(struct efsd_server *s, const uint8_t *body, uint32_t bytes, uint8_t *path_used);
int server_rebuild_put_parts(struct efsd_server *s, const uint8_t *body, const uint8_t *data, uint32_t len, uint8_t *path_used);

/* put_orphan.c */
int server_put_orphan_delete(struct efsd_server *s, const uint8_t *body, uint32_t bytes, struct efs_msg_put_orphan_delete_reply *reply);

/* packer.c */
void server_pack_crash_point(const char *point);
void server_packer_compact_request(const struct efs_msg_pack_compact *req, struct efs_msg_pack_compact_reply *out);
int server_packer_start(struct efsd_server *s);
void server_packer_stop(void);

/* reclaim.c */
void server_reclaim_status(struct efsd_server *s, struct efs_reclaim_status *out);
int server_full_answer(struct efsd_server *s, int rc, struct efs_put_full *full);
int server_reclaim_accept(struct efsd_server *s, const struct efs_reclaim_item *items, uint32_t n, int32_t *rc);
int server_reclaim_init(struct efsd_server *s);
void server_reclaim_shutdown(struct efsd_server *s);

/* segment_store.c */
void server_segment_audit(struct efsd_server *s, const uint8_t *req, uint32_t bytes, uint8_t **reply, uint32_t *reply_len);
int server_segment_get(struct efsd_server *s, const uint8_t *req, uint32_t bytes, uint8_t **reply, uint32_t *reply_len);
int server_segment_put(struct efsd_server *s, const uint8_t *body, uint32_t bytes);

/* segment_rebuild.c */
int server_segment_degraded_now(uint8_t group, uint64_t *total, uint64_t *lost);
void server_segment_rebuild_pass(struct efsd_server *s, uint8_t group);
void server_segment_rebuild_reset(uint8_t group);
int server_test_rebuild_sample_held(void);

/* recovery.c */
void server_recovery_kick(void);
int server_recovery_start(struct efsd_server *s);
void server_recovery_stats(struct efs_recovery_stats *out);
void server_recovery_stop(void);

/* writer.c */
int server_writer_pool_start(struct efsd_server *s);
void server_writer_pool_stop(struct efsd_server *s);

#endif
