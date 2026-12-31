/* efs-fuse: release, control drain, destroy, rename, lseek. */
#include "delegation.h"
#include "fuse_internal.h"
#include "release.h"
#include "plock_init.h"
#include "support.h"
#include "open.h"
#include "writeback.h"

int efs_fuse_release_ino(fuse_ino_t ino, struct fuse_file_info *fi)
{
    efs_ino_t fh = efs_file_ino(fi, (efs_ino_t)ino);
    if (virt_kind(fh)) { efs_file_close(fi); return 0; }
    int leased = 0;
    int lock_rc = EFS_OK;
    efs_client_note_meta_change(0);
    if (!fh) { efs_file_close(fi); return 0; }
    efs_fuse_plock_release_desc(ino, fi); /* K235: open file description locks go with the description */
    int deleg_rc = efs_delegation_detach(fi);
    pthread_mutex_t *edge = open_edge_mu(fh);
    pthread_mutex_lock(edge);
    /* Keep the recorded owner even when a failed FLOCK left the kernel's
     * release flag unset. The row-owned ledger survives freeing this handle;
     * another description's lock is never selected. */
    struct efs_file_handle *description=efs_file_handle(fi);
    if (fi && (fi->flock_release || (description && description->flock_owner_known))) {
        uint64_t owner=description && description->flock_owner_known?
            description->flock_owner:g_client.flock_token^fi->lock_owner;
        lock_rc = efs_open_flock_release_locked(fh,owner);
        if (lock_rc != EFS_OK)
            efs_fuse_log_err("release-flock", lock_rc, fh, 0, 0, NULL);
    }
    efs_file_close(fi);
    if (efs_close_note(fh, &leased)) {
        if (leased) {
            pthread_mutex_unlock(edge);
            efs_open_give_back_try(fh); /* K625: not under the stripe; a reopen meanwhile clears close_pending */
            pthread_mutex_lock(edge);
            int rc = efs_open_release_pending(fh);
            /* Identity admission is a 16-position window shared by every
             * thread; a momentarily full window is not a refusal. Wait for a
             * position like OPEN does, outside the stripe (an older owner on
             * a colliding stripe may need it to finish). Giving up left the
             * release to the background drain, and under a busy open/close
             * stream retained rows grew without bound (Oct 16 xorinox: +40/s,
             * 23,455 rows). A reopen meanwhile clears close_pending. */
            for (unsigned spin = 0; rc == EFS_ERR_BUSY && spin < CLOSE_ADMIT_SPINS &&
                 !efs_client_rpc_past_deadline() && efs_open_close_unadmitted(fh); spin++) {
                pthread_mutex_unlock(edge);
                efs_client_opid_wait(1);
                pthread_mutex_lock(edge);
                rc = efs_open_release_pending(fh);
            }
            efs_open_give_back_done();
        }
        efs_client_stage_evict_ino(fh);
    }
    pthread_mutex_unlock(edge);
    if (deleg_rc != EFS_OK || lock_rc != EFS_OK)
        fprintf(stderr, "delegation-error ino=%llu step=%s rc=%d\n", (unsigned long long)fh,
                deleg_rc != EFS_OK ? "release-detach" : "release-flock",
                deleg_rc != EFS_OK ? deleg_rc : lock_rc);
    return efs_rc_to_errno(deleg_rc != EFS_OK ? deleg_rc : lock_rc);
}

/* Runs before unmount with mutations quiesced. Timeout of the control
 * request does not cancel or free an accepted background job. */
int efs_control_drain(uint64_t deadline, int force)
{
    if (force) {
        (void)efs_dcache_pending_records("explicit-stop-force-discard");
        struct efs_report_pressure pressure;
        efs_client_report_pressure_stats(&pressure);
        fprintf(stderr, "force-discard REPORT pending=%llu inflight=%llu cause=explicit-stop-force-discard\n",
                (unsigned long long)pressure.pending_records,
                (unsigned long long)pressure.inflight_records);
        fflush(stderr);
        return 0;
    }
    uint64_t previous = efs_client_rpc_deadline_ms();
    efs_client_rpc_set_deadline_ms(deadline);
    int result = -1;
    /* K102: the last pass's values, so a refusal names every condition the
     * loop tests (a nonzero return code or counter is what refused it). */
    unsigned passes = 0;
    int ownership_rc = EFS_OK, data_rc = EFS_OK, report_rc = EFS_OK;
    uint64_t dcache_pending = 0;
    struct efs_report_pressure pressure = {0};
    while (stats_now_ms() < deadline) {
        if (efs_wb_pending(0)) {
            usleep(10000);
            continue;
        }
        efs_buf_drain_enter();
        uint64_t ownership_deadline = stats_now_ms() + 1000;
        if (deadline < ownership_deadline)
            ownership_deadline = deadline;
        ownership_rc = efs_open_retry_pass(ownership_deadline);
        data_rc = efs_dcache_drain_pending();
        report_rc = efs_client_report_dirty(1);
        efs_buf_drain_leave();
        efs_client_report_pressure_stats(&pressure);
        dcache_pending = efs_dcache_pending_records(NULL);
        passes++;
        if (data_rc == EFS_OK && report_rc == EFS_OK && ownership_rc == EFS_OK &&
            !pressure.pending_records && !pressure.reserved_records &&
            !pressure.inflight_records && !dcache_pending) {
            result = 0;
            break;
        }
        /* K176: QUOTA is a verdict, as at unmount (K90): no later pass differs. */
        if (data_rc == EFS_ERR_QUOTA)
            break;
        usleep(10000);
    }
    if (result)
        fprintf(stderr, "stop-refused: unresolved writes or lease releases remain; mount retained "
                "(retained-releases=%u wb-pending=%d passes=%u ownership-rc=%d data-rc=%d "
                "report-rc=%d report-pending=%llu report-reserved=%llu report-inflight=%llu "
                "dcache-pending=%llu record-lock-releases-owed=%u)\n", efs_open_retained(), efs_wb_pending(0), passes,
                ownership_rc, data_rc, report_rc,
                (unsigned long long)pressure.pending_records,
                (unsigned long long)pressure.reserved_records,
                (unsigned long long)pressure.inflight_records,
                (unsigned long long)dcache_pending, efs_fuse_plock_owed_count());
    efs_client_rpc_set_deadline_ms(previous);
    return result;
}


int efs_fuse_rename_at(fuse_ino_t parent, const char *name,
                              fuse_ino_t newparent, const char *newname,
                              unsigned int flags, efs_ino_t *out_src)
{
    struct efs_inode src, src_parent, dst_parent;
    int rc;
    /* Legacy rename has no atomic flags contract. Never silently turn an
     * exchange, no-replace or whiteout request into a destructive rename. */
    if (flags != 0)
        return -EOPNOTSUPP;
    if (virt_kind(parent) || virt_kind(newparent))
        return -EACCES;
    rc = efs_client_stat_refresh((efs_ino_t)parent, &src_parent);
    if (rc != EFS_OK)
        return fuse_stat_errno(rc);
    int wx = check_dir_wx(&src_parent);
    if (wx != 0)
        return wx;
    rc = efs_client_rpc_lookup(g_client.export_id, (efs_ino_t)parent, name, &src);
    if (rc != EFS_OK)
        return fuse_stat_errno(rc);
    rc = check_sticky(&src_parent, &src);
    if (rc != 0)
        return rc;
    rc = efs_client_stat_refresh((efs_ino_t)newparent, &dst_parent);
    if (rc != EFS_OK)
        return fuse_stat_errno(rc);
    wx = check_dir_wx(&dst_parent);
    if (wx != 0)
        return wx;
    rc = check_sticky_name(&dst_parent, newname, 1);
    if (rc != 0)
        return rc;
    rc = efs_client_rename_at(src.ino, src_parent.ino, name,
                              dst_parent.ino, newname);
    if (rc != 0)
        return efs_rc_to_errno(rc);
    if (out_src)
        *out_src = src.ino;
    return 0;
}

#ifndef SEEK_DATA
#define SEEK_DATA 3
#endif
#ifndef SEEK_HOLE
#define SEEK_HOLE 4
#endif

/* A bounded scan of owner replies. A scan that needs more windows uses
 * the POSIX-conservative layout (all bytes before EOF are data). */
#define SEEK_LAYOUT_WINDOWS 32
#define SEEK_VIEW_TRIES 4

static off_t inode_seek_data_hole(const struct efs_inode *row, off_t off, int whence)
{
    if (off < 0)
        return -EINVAL;
    if ((uint64_t)off >= row->size)
        return -ENXIO;
    uint32_t cs = fuse_chunk_size();
    if (!cs)
        return -EIO;
    uint64_t end = (row->size - 1) / cs + 1;
    uint64_t cursor = (uint64_t)off / cs;
    int pending = efs_client_ino_has_unpublished_data(row->ino);

    for (unsigned window = 0; cursor < end && window < SEEK_LAYOUT_WINDOWS; ++window) {
        /* The protocol's last group cannot express its exclusive end. */
        uint64_t group_end = (cursor | (EFS_CHUNK_GROUP_SIZE - 1u)) + 1;
        if (group_end > UINT32_MAX)
            break;
        if (efs_client_rpc_past_deadline())
            return -EIO;
        struct efs_chunk_rec records[EFS_GETCHUNKS_MAX];
        uint32_t count = EFS_GETCHUNKS_MAX;
        int rc = efs_client_rpc_getchunks_fileid(g_client.export_id, row->ino,
                                          row->generation, (uint32_t)cursor,
                                          records, &count, NULL);
        if (rc != EFS_OK)
            return -EIO;
        uint64_t next = count == EFS_GETCHUNKS_MAX
                      ? (uint64_t)records[count - 1].chunk_index + 1 : group_end;
        if (next > end)
            next = end;
        uint32_t i = 0;
        for (; cursor < next; ++cursor) {
            uint64_t start = cursor * cs;
            int present = i < count && records[i].chunk_index == cursor;
            if (present)
                ++i;
            else if (pending) {
                uint64_t last = row->size - start < cs ? row->size : start + cs;
                present = efs_client_ino_written_end(row->ino, start, last) > start;
            }
            if (present == (whence == SEEK_DATA))
                return start > (uint64_t)off ? (off_t)start : off;
        }
    }
    if (cursor < end && whence == SEEK_DATA)
        return off;
    return whence == SEEK_HOLE ? (off_t)row->size : -ENXIO;
}

static off_t seek_current_view(fuse_ino_t ino, off_t off, int whence,
                        struct fuse_file_info *fi)
{
    if (off < 0 || (whence != SEEK_DATA && whence != SEEK_HOLE))
        return -EINVAL;
    efs_ino_t inum = efs_file_ino(fi, (efs_ino_t)ino);
    for (unsigned attempt = 0; attempt < SEEK_VIEW_TRIES; ++attempt) {
        struct efs_inode before, after;
        if (efs_client_rpc_past_deadline())
            return -EIO;
        if (efs_client_data_view(inum, &before) != EFS_OK)
            return -EIO;
        off_t result = inode_seek_data_hole(&before, off, whence);
        if (result == -EIO || (uint64_t)off >= before.size)
            return result;
        /* K121 revision covers owner lane publications as well as size.
         * Validate the windows against the same FileID and revision. */
        if (efs_client_rpc_past_deadline() ||
            efs_client_data_view(inum, &after) != EFS_OK)
            return -EIO;
        if (before.generation == after.generation &&
            before.revision && before.revision == after.revision &&
            before.content_epoch == after.content_epoch && before.size == after.size)
            return result;
    }
    return -EIO;
}

/* Keep K236's rights/recall fence around the fresh, revision-checked seek. */
off_t efs_fuse_lseek_ino(fuse_ino_t ino, off_t off, int whence,
                        struct fuse_file_info *fi)
{
    if (off < 0 || (whence != SEEK_DATA && whence != SEEK_HOLE))
        return -EINVAL;
    struct efs_delegation_use use = {.reading = 1};
    int rc = efs_delegation_enter(fi, &use);
    if (rc != EFS_OK)
        return efs_rc_to_errno(rc);
    off_t result = seek_current_view(ino, off, whence, fi);
    efs_delegation_leave(&use);
    return result;
}
