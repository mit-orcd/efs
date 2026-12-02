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
        }
        efs_client_stage_evict_ino(fh);
    }
    pthread_mutex_unlock(edge);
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

static off_t inode_seek_data_hole(const struct efs_inode *ino, off_t off, int whence)
{
    if (off < 0)
        return -EINVAL;
    if ((uint64_t)off >= ino->size) {
        if (whence == SEEK_HOLE)
            return (off_t)ino->size;
        return -ENXIO;
    }
    uint32_t cs = fuse_chunk_size();
    if (cs == 0)
        return (whence == SEEK_HOLE) ? (off_t)ino->size : -ENXIO;
    uint32_t nci = (uint32_t)((ino->size + (uint64_t)cs - 1) / cs);
    uint32_t start_ci = (uint32_t)((uint64_t)off / cs);

    efs_client_lock_dir(ino->ino);
    pthread_mutex_lock(&g_client.idx_mu);
    if (whence == SEEK_DATA) {
        for (uint32_t ci = start_ci; ci < nci; ci++) {
            if (file_chunk_present(ino->ino, ci)) {
                off_t data = (off_t)((uint64_t)ci * cs);
                if (data < off)
                    data = off;
                pthread_mutex_unlock(&g_client.idx_mu);
                efs_client_unlock_dir(ino->ino);
                return data;
            }
        }
        pthread_mutex_unlock(&g_client.idx_mu);
        efs_client_unlock_dir(ino->ino);
        return -ENXIO;
    }
    for (uint32_t ci = start_ci; ci < nci; ci++) {
        if (!file_chunk_present(ino->ino, ci)) {
            off_t hole = (off_t)((uint64_t)ci * cs);
            if (hole < off)
                hole = off;
            pthread_mutex_unlock(&g_client.idx_mu);
            efs_client_unlock_dir(ino->ino);
            return hole;
        }
    }
    pthread_mutex_unlock(&g_client.idx_mu);
    efs_client_unlock_dir(ino->ino);
    return (off_t)ino->size;
}

/* Each reply describes the holes in just this group. Stop at the first
 * matching chunk without relying on mappings left by earlier reads. */
static off_t seek_shared_extent(const struct efs_inode *row, off_t off, int whence)
{
    uint32_t cs = fuse_chunk_size();
    if (off < 0)
        return -EINVAL;
    if (!cs || (uint64_t)off >= row->size)
        return whence == SEEK_HOLE ? (off_t)row->size : -ENXIO;
    uint64_t end = (row->size - 1) / cs + 1;
    for (uint64_t ci = (uint64_t)off / cs; ci < end;) {
        uint64_t next = ci + EFS_CHUNK_GROUP_SIZE;
        if (next > end)
            next = end;
        if (next > UINT32_MAX)
            return -EOVERFLOW;
        uint8_t absent[(EFS_CHUNK_GROUP_SIZE + 7) / 8] = {0};
        int rc = efs_client_pull_chunks_range_absent(row->ino, ci, next, absent);
        if (rc != EFS_OK)
            return efs_rc_to_errno(rc);
        for (uint32_t bit = 0; bit < next - ci; bit++) {
            int hole = (absent[bit / 8] >> (bit % 8)) & 1;
            if (hole == (whence == SEEK_HOLE)) {
                off_t pos = (off_t)((ci + bit) * cs);
                return pos < off ? off : pos;
            }
        }
        ci = next;
    }
    return whence == SEEK_HOLE ? (off_t)row->size : -ENXIO;
}

off_t efs_fuse_lseek_ino(fuse_ino_t ino, off_t off, int whence,
                                struct fuse_file_info *fi)
{
    efs_ino_t inum = efs_file_ino(fi, (efs_ino_t)ino);
    struct efs_inode row;
    if (whence != SEEK_DATA && whence != SEEK_HOLE)
        return -EINVAL;
    struct efs_delegation_use use = {0};
    int rc = efs_delegation_enter(fi, &use);
    if (rc != EFS_OK)
        return efs_rc_to_errno(rc);
    off_t result;
    if (use.shared) {
        rc = efs_client_rpc_getattr(g_client.export_id, inum, &row);
        result = rc == EFS_OK ? seek_shared_extent(&row, off, whence) : efs_rc_to_errno(rc);
    } else {
        efs_client_lock_dir(inum);
        pthread_mutex_lock(&g_client.idx_mu);
        rc = efs_export_get_inode(&g_client.export, inum, &row);
        pthread_mutex_unlock(&g_client.idx_mu);
        efs_client_unlock_dir(inum);
        result = rc == EFS_OK ? inode_seek_data_hole(&row, off, whence) : efs_rc_to_errno(rc);
    }
    efs_delegation_leave(&use);
    return result;
}
