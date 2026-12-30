/* Shared heartbeat. Both modes have metadata expiry. Only the full
 * server has a fragment reclaim journal to sample. */
#include "server_internal.h"
#include "storage_port.h"
#include <string.h>
#include <time.h>

void server_gc_status(struct efsd_server *s, struct efs_msg_gc_status_reply *out)
{
    memset(out, 0, sizeof(*out));
    out->version = 6;
    out->node_id = s->id;
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    uint64_t now = (uint64_t)ts.tv_sec * 1000000 + ts.tv_nsec / 1000;
#define GC_LOAD(f) __atomic_load_n(&s->gc_##f, __ATOMIC_RELAXED)
/* A concurrent update can be newer than this snapshot's clock sample. */
#define GC_AGE(t) ((t) ? (now >= (t) ? (now - (t)) / 1000 : 0) : UINT64_MAX)
    out->stage = GC_LOAD(stage);
    out->group = GC_LOAD(group);
    out->sampled_mask = GC_LOAD(sampled_mask);
    out->passes = GC_LOAD(passes);
    uint64_t start = GC_LOAD(pass_start_us), done = GC_LOAD(last_pass_us),
             del = GC_LOAD(last_delete_us);
    out->pass_elapsed_ms = start ? GC_AGE(start) : 0;
    out->last_pass_age_ms = GC_AGE(done);
    out->last_delete_age_ms = GC_AGE(del);
    out->removed_fragments = GC_LOAD(removed_fragments);
    out->removed_file_bytes = GC_LOAD(removed_file_bytes);
    out->removed_payload_bytes = GC_LOAD(removed_payload_bytes);
    out->delete_errors = GC_LOAD(delete_errors);
    out->mismatches = GC_LOAD(mismatches);
    out->sweep_errors = GC_LOAD(sweep_errors);
    out->reap_errors = GC_LOAD(reap_errors);
    out->ack_errors = GC_LOAD(ack_errors);
    out->scan_errors = GC_LOAD(scan_errors);
    out->missing_exports = GC_LOAD(missing_exports);
    for (unsigned i = 0; i < 2; i++) {
        int64_t live = server_raft_host_ledger_count(i, 0);
        out->pending[i] = live >= 0 ? (uint64_t)live : __atomic_load_n(&s->gc_pending[i], __ATOMIC_RELAXED);
        out->orphan_seen[i] = __atomic_load_n(&s->gc_orphan_seen[i], __ATOMIC_RELAXED);
        out->reap_seen[i] = __atomic_load_n(&s->gc_reap_seen[i], __ATOMIC_RELAXED);
        out->trunc_pending[i] = __atomic_load_n(&s->gc_trunc_seen[i], __ATOMIC_RELAXED);
        out->reap_capped[i] = __atomic_load_n(&s->gc_reap_capped[i], __ATOMIC_RELAXED);
        out->first_reap[i] = __atomic_load_n(&s->gc_first_reap[i], __ATOMIC_RELAXED);
        uint64_t first = __atomic_load_n(&s->gc_first_seen_us[i], __ATOMIC_RELAXED);
        out->first_seen_age_ms[i] = GC_AGE(first);
    }
    out->trunc_unswept = __atomic_load_n(&s->gc_trunc_unswept, __ATOMIC_RELAXED);
    for (unsigned i = 0; i < EFS_GC_IO_CLASSES; i++) {
#define GC_IO_LOAD(f) out->io[i].f = __atomic_load_n(&s->gc_io[i].f, __ATOMIC_RELAXED)
        GC_IO_LOAD(ops); GC_IO_LOAD(bytes); GC_IO_LOAD(errors); GC_IO_LOAD(us_sum);
#undef GC_IO_LOAD
    }
    pthread_mutex_lock(&s->lock);
    out->exports = s->export_count;
    struct efs_node *local = server_local_node(s);
    out->data_usage_bytes = local ? local->used : UINT64_MAX;
    pthread_mutex_unlock(&s->lock);
#undef GC_AGE
#undef GC_LOAD
    server_raft_host_expiry_status(&out->expiry);
    server_reclaim_status(s, &out->reclaim);
}
