/* Metadata-only daemon. Reject file requests before dispatch. */
#include "storage_port.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

/* There is no fragment journal. Expiry still comes from the Raft host. */
void server_reclaim_status(struct efsd_server *s, struct efs_reclaim_status *out)
{
    (void)s;
    memset(out, 0, sizeof(*out));
}

static _Noreturn void unexpected_storage(const char *name)
{
    fprintf(stderr, "efsd-meta: unexpected file storage call %s\n", name);
    abort();
}

uint64_t server_compute_local_usage(struct efsd_server *s)
{
    (void)s;
    unexpected_storage(__func__);
}

int server_compute_roots_usage(struct efsd_server *s, uint64_t *usage)
{
    (void)s;
    (void)usage;
    unexpected_storage(__func__);
}

struct efs_export *server_export_acquire_locked(struct efsd_server *s, efs_export_id_t id)
{
    (void)s;
    (void)id;
    unexpected_storage(__func__);
}

struct efs_export *server_export_acquire_or_create_locked(struct efsd_server *s, efs_export_id_t id)
{
    (void)s;
    (void)id;
    unexpected_storage(__func__);
}

void server_export_put(struct efsd_server *s, struct efs_export *ex)
{
    (void)s;
    (void)ex;
    unexpected_storage(__func__);
}

void server_put_sync_abandon(void)
{
}

int server_put_sync_commit(struct efsd_server *s, uint32_t *roots)
{
    (void)s;
    (void)roots;
    unexpected_storage(__func__);
}

uint32_t server_put_sync_history(struct efs_data_commit_history *out)
{
    (void)out;
    unexpected_storage(__func__);
}

int server_put_sync_init(struct efsd_server *s)
{
    (void)s;
    unexpected_storage(__func__);
}

uint64_t server_put_sync_position(struct efsd_server *s, uint8_t root)
{
    (void)s;
    (void)root;
    unexpected_storage(__func__);
}

int server_put_sync_serving(void)
{
    unexpected_storage(__func__);
}

int server_put_sync_settled(void)
{
    unexpected_storage(__func__);
}

void server_put_sync_stats(struct efsd_server *s, struct efs_msg_sync_stats_reply *out)
{
    (void)s;
    (void)out;
    unexpected_storage(__func__);
}

int server_put_sync_stop(struct efsd_server *s)
{
    (void)s;
    return EFS_OK;
}

int server_storage_direct_io_check(const char *dir, char *why, size_t why_len)
{
    (void)dir;
    (void)why;
    (void)why_len;
    unexpected_storage(__func__);
}

void server_usage_flush_dirty(struct efsd_server *s)
{
    (void)s;
}

void server_usage_save(struct efsd_server *s)
{
    (void)s;
    unexpected_storage(__func__);
}

void efs_store_nvme_bind(struct efs_store *st, struct efs_nvme_store *ctx, struct efsd_server *s, struct efs_export *ex)
{
    (void)st;
    (void)ctx;
    (void)s;
    (void)ex;
    unexpected_storage(__func__);
}

int server_put_session_begin(struct efsd_server *s, const uint8_t uuid[16], uint32_t epoch, struct efs_put_storage_guard *guard)
{
    (void)s;
    (void)uuid;
    (void)epoch;
    (void)guard;
    unexpected_storage(__func__);
}

void server_put_session_end(struct efs_put_storage_guard *guard)
{
    (void)guard;
    unexpected_storage(__func__);
}

int server_put_session_fence(struct efsd_server *s, const uint8_t uuid[16], uint32_t floor)
{
    if (s && s->member_mode == EFS_MEMBER_MODE_METADATA)
        return uuid && floor ? EFS_OK : EFS_ERR_INVAL;
    unexpected_storage(__func__);
}

int server_data_prove(struct efsd_server *s, const uint8_t *body, uint32_t bytes, uint32_t *verdicts, uint32_t *count)
{
    (void)s;
    (void)body;
    (void)bytes;
    (void)verdicts;
    (void)count;
    unexpected_storage(__func__);
}

int server_degraded_mark_decode(const uint8_t *q, struct efs_meta_degraded *d)
{
    (void)q;
    (void)d;
    unexpected_storage(__func__);
}

void server_degraded_mark_encode(uint8_t *q, const struct efs_meta_degraded *d)
{
    (void)q;
    (void)d;
    unexpected_storage(__func__);
}

int server_put_upload(struct efsd_server *s, const uint8_t *body, uint32_t bytes, uint8_t *path_used)
{
    (void)s;
    (void)body;
    (void)bytes;
    (void)path_used;
    unexpected_storage(__func__);
}

int server_rebuild_put(struct efsd_server *s, const uint8_t *body, uint32_t bytes, uint8_t *path_used)
{
    (void)s;
    (void)body;
    (void)bytes;
    (void)path_used;
    unexpected_storage(__func__);
}

int server_rebuild_put_parts(struct efsd_server *s, const uint8_t *body, const uint8_t *data, uint32_t len, uint8_t *path_used)
{
    (void)s;
    (void)body;
    (void)data;
    (void)len;
    (void)path_used;
    unexpected_storage(__func__);
}

int server_put_orphan_delete(struct efsd_server *s, const uint8_t *body, uint32_t bytes, struct efs_msg_put_orphan_delete_reply *reply)
{
    (void)s;
    (void)body;
    (void)bytes;
    (void)reply;
    unexpected_storage(__func__);
}

void server_pack_crash_point(const char *point)
{
    (void)point;
}

void server_packer_compact_request(const struct efs_msg_pack_compact *req, struct efs_msg_pack_compact_reply *out)
{
    (void)req;
    (void)out;
    unexpected_storage(__func__);
}

int server_packer_start(struct efsd_server *s)
{
    (void)s;
    unexpected_storage(__func__);
}

void server_packer_stop(void)
{
}

int server_full_answer(struct efsd_server *s, int rc, struct efs_put_full *full)
{
    (void)s;
    (void)rc;
    (void)full;
    unexpected_storage(__func__);
}

int server_reclaim_accept(struct efsd_server *s, const struct efs_reclaim_item *items, uint32_t n, int32_t *rc)
{
    (void)s;
    (void)items;
    (void)n;
    (void)rc;
    unexpected_storage(__func__);
}

int server_reclaim_init(struct efsd_server *s)
{
    (void)s;
    unexpected_storage(__func__);
}

void server_reclaim_shutdown(struct efsd_server *s)
{
    (void)s;
}

void server_segment_audit(struct efsd_server *s, const uint8_t *req, uint32_t bytes, uint8_t **reply, uint32_t *reply_len)
{
    (void)s;
    (void)req;
    (void)bytes;
    (void)reply;
    (void)reply_len;
    unexpected_storage(__func__);
}

int server_segment_get(struct efsd_server *s, const uint8_t *req, uint32_t bytes, uint8_t **reply, uint32_t *reply_len)
{
    (void)s;
    (void)req;
    (void)bytes;
    (void)reply;
    (void)reply_len;
    unexpected_storage(__func__);
}

int server_segment_put(struct efsd_server *s, const uint8_t *body, uint32_t bytes)
{
    (void)s;
    (void)body;
    (void)bytes;
    unexpected_storage(__func__);
}

int server_segment_degraded_now(uint8_t group, uint64_t *total, uint64_t *lost)
{
    (void)group;
    (void)total;
    (void)lost;
    unexpected_storage(__func__);
}

void server_segment_rebuild_pass(struct efsd_server *s, uint8_t group)
{
    (void)s;
    (void)group;
    unexpected_storage(__func__);
}

void server_segment_rebuild_reset(uint8_t group)
{
    (void)group;
    unexpected_storage(__func__);
}

int server_test_rebuild_sample_held(void)
{
    unexpected_storage(__func__);
}

void server_recovery_kick(void)
{
    unexpected_storage(__func__);
}

int server_recovery_start(struct efsd_server *s)
{
    (void)s;
    unexpected_storage(__func__);
}

void server_recovery_stats(struct efs_recovery_stats *out)
{
    (void)out;
    unexpected_storage(__func__);
}

void server_recovery_stop(void)
{
}

int server_writer_pool_start(struct efsd_server *s)
{
    (void)s;
    unexpected_storage(__func__);
}

void server_writer_pool_stop(struct efsd_server *s)
{
    (void)s;
}
