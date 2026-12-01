/* efs-fuse: write admission, store, buf, fsync and flush. */
#include "fuse_internal.h"
#include "write.h"
#include "support.h"
#include "open.h"
#include "writeback.h"
#include "append.h"
#include "namespace.h"
#include "../put_full.h"

/* Reserve worst-case chunk capacity before any append range is accepted.
 * Capacity pressure drains bounded PUT/REPORT cohorts, never future writes
 * through the full fsync path. Cycle the same inode when its publication
 * unit needs several cohorts, with sixteen selections per paced pass.
 * Failure retains owned bytes and rejects this request before acceptance. */
static int fuse_validate_write_extent(off_t offset, size_t size)
{
    if (offset < 0)
        return -EINVAL;
    if (size > INT_MAX)
        return -EFBIG;
    uint32_t cs = fuse_chunk_size();
    if (!efs_chunk_size_valid(cs))
        return -EIO;
    return efs_write_extent_valid((uint64_t)offset, size, cs) == EFS_OK ? 0 : -EFBIG;
}

/* Failure-only attribution; no payload/path data and no admission changes. */
static int fuse_write_admission_error(const char *entry, const char *stage,
                                     int rc, size_t size, off_t offset,
                                     struct fuse_file_info *fi)
{
    /* K176: a full store fails every write(); its verdict has its own lines. */
    if (rc != -ENOSPC)
        fprintf(stderr, "write-admission-fail entry=%s stage=%s ino=%llu "
                "size=%llu offset=%lld flags=%u rc=%d now_ms=%llu deadline_ms=%llu\n",
                entry, stage, (unsigned long long)efs_file_ino(fi, 0),
                (unsigned long long)size, (long long)offset,
                fi ? (unsigned)fi->flags : 0, rc,
                (unsigned long long)stats_now_ms(),
                (unsigned long long)efs_client_rpc_deadline_ms());
    return rc;
}

static int fuse_write_admit_run(size_t size, struct efs_buf_pressure_waiter *waiter)
{
    uint64_t cs = fuse_chunk_size();
    uint64_t unit = cs < EFS_CHUNK_SIZE ? EFS_CHUNK_SIZE : cs;
    uint64_t chunks, bytes;
    efs_ino_t after = 0;
    /* K171: the files whose drain ended EFS_ERR_IO. Such a file gets one more drain, only in a pass that found no other
     * file to free. If that one works the file is an ordinary one again; a second EFS_ERR_IO, whenever it comes, and
     * this admission sends no further REPORT of it (its fsync(), its close() or the re-ask after another REPORT does).
     * With the set full it drains no further file. */
    enum { LOST_MAX = 64 };
    _Static_assert(LOST_MAX <= 64, "one bit per file in back and dead");
    efs_ino_t lost[LOST_MAX];
    uint64_t back = 0, dead = 0; /* bit i, of lost[i]: a later drain of it worked; it failed twice */
    unsigned nlost = 0;
    int admission;
    if (efs_client_rpc_past_deadline())
        return -EAGAIN;
    if (!size)
        return 0;
    if (!cs || size > UINT32_MAX)
        return -EFBIG;
    chunks = (size + cs - 1) / cs + 2;
    if (chunks > UINT64_MAX / (4 * unit))
        return -EFBIG;
    bytes = chunks * 4 * unit;
    admission = efs_buf_reserve_request(bytes, chunks * EFS_DCACHE_ENTRY_BUDGET);
    int early_drain = admission == 0;
    if (admission == 0 &&
        (!efs_buf_should_drain() || fuse_pressure_kick()))
        return 0;
    if (admission == 0) {
        efs_buf_unreserve();
        admission = EFS_ERR_BUSY;
    }
    if (admission != EFS_ERR_BUSY)
        return -ENOMEM;
    uint64_t live, reserved, backing, limit, meta, meta_reserved, meta_limit;
    /* K176: the store is full for good and another write() asks it. One that has
     * no buffer room is answered here, before any log or cache work; one whose
     * reservation succeeded goes on and is not logged. */
    int remembered = efs_client_put_full_ask(0);
    if (remembered && !early_drain)
        return efs_client_session_fenced() ? -EIO : -ENOSPC;
    if (!remembered) {
        efs_buf_budget_stats(&live, &reserved, &backing, &limit);
        efs_buf_metadata_stats(&meta, &meta_reserved, &meta_limit);
        fprintf(stderr, "dcache-pressure live=%llu reserved=%llu backing=%llu "
                "limit=%llu request=%llu metadata=%llu metadata_reserved=%llu "
                "metadata_limit=%llu metadata_request=%llu failed=%s\n", (unsigned long long)live,
                (unsigned long long)reserved, (unsigned long long)backing,
                (unsigned long long)limit, (unsigned long long)bytes,
                (unsigned long long)meta, (unsigned long long)meta_reserved,
                (unsigned long long)meta_limit,
                (unsigned long long)(chunks * EFS_DCACHE_ENTRY_BUDGET),
                early_drain ? "high-water" :
                meta + meta_reserved + chunks * EFS_DCACHE_ENTRY_BUDGET > meta_limit
                    ? "metadata" : "body");
    }
    efs_rdcache_trim();
    efs_dcache_trim_metadata();
    admission = efs_buf_reserve_request(bytes, chunks * EFS_DCACHE_ENTRY_BUDGET);
    /* K176: the store is full for good. One write() per resend interval runs the
     * drain below and so asks the members; the others are told at once. */
    if (admission == EFS_ERR_BUSY && efs_client_put_full_ask(1))
        return efs_client_session_fenced() ? -EIO : -ENOSPC;
    if (admission == 0) {
        if (!efs_buf_should_drain() || fuse_pressure_kick() || !efs_dcache_pressure_ino(0))
            return 0;
        efs_buf_unreserve();
        admission = EFS_ERR_BUSY;
    }
    if (admission != EFS_ERR_BUSY)
        return -ENOMEM;
    /* The fallback is one absolute 800 ms bound; notifications never renew it. */
    uint64_t wait_deadline = efs_client_rpc_deadline_ms();
    /* With neither a caller deadline nor a wait scope: the former eight waits of
     * 100 ms, as one bound. In a scope the wait ends by lack of movement. */
    enum { NO_DEADLINE_WAIT_MS = 8 * 100 };
    if (!wait_deadline && !efs_wait_current())
        wait_deadline = stats_now_ms() + NO_DEADLINE_WAIT_MS;
    unsigned waits = 0, selections = 0, contended = 0, drained = 0;
    int unknown = 0; /* since the last drain that worked, a file with no known outcome was met */
    /* Only a write that must wait registers: the common write takes no pool lock here. */
    efs_buf_pressure_begin(waiter);
    efs_buf_pressure_need(bytes, chunks * EFS_DCACHE_ENTRY_BUDGET);
    for (;;) {
        efs_buf_pressure_reset();
        /* A fenced session fails mutations with EIO; a fence wakes this wait. */
        if (efs_client_session_fenced()) return -EIO;
        /* Recheck after arming, including a release before this pass. */
        if (wait_deadline && stats_now_ms() >= wait_deadline) goto pressure_exhausted;
        /* Trim AFTER arming: a body still pinned by an earlier scan is freed here, and
         * its last unpin (a progress event) is either seen by this scan or latched. */
        efs_rdcache_trim();
        efs_dcache_trim_metadata();
        int recheck = early_drain; /* reserve once more before sleeping */
        if (!early_drain) {
            admission = efs_buf_reserve_request(bytes, chunks * EFS_DCACHE_ENTRY_BUDGET);
            if (!admission) return 0;
            if (admission != EFS_ERR_BUSY) return -ENOMEM;
        }
        early_drain = 0;
        efs_ino_t first_held = 0;
        const unsigned before = drained + contended;
        int second = 0; /* this pass met every candidate and none else to free: a file that failed once may go again */
        /* Finite drain work per pass; no cache/append mutex held here.
         * This is a pressure drain, not D27's whole-call recovery protocol. */
        for (int i = 0; i < 16; i++) {
            /* K171: a drain can take B: no further one for a writer whose own wait is over. */
            if (efs_client_rpc_past_deadline() || efs_buf_pressure_overdue())
                goto pressure_exhausted;
            efs_ino_t ino = efs_dcache_pressure_ino(after);
            int rc;
            if (!ino && after) {
                after = 0;
                ino = efs_dcache_pressure_ino(0);
            }
            if (!ino)
                break;
            /* Back at the first skipped file: the pass met every candidate. Wait, or with only failed ones in the way,
             * go round once more for them. */
            if (first_held && ino == first_held) {
                if (second || drained + contended != before)
                    break;
                second = 1;
                first_held = 0;
            }
            after = ino;
            unsigned l = 0;
            while (l < nlost && lost[l] != ino)
                l++;
            if (l < nlost ? (dead >> l & 1) || (!(back >> l & 1) && !second) : nlost == LOST_MAX) {
                unknown = 1;
                if (!first_held) first_held = ino;
                continue;
            }
            selections++;
            uint64_t done = efs_dcache_puts_done();
            efs_buf_pressure_scratch_arm();
            efs_buf_drain_enter();
            rc = fuse_pressure_flush(ino);
            efs_buf_drain_leave();
            /* Only this flush's exact allocation outcome authorizes a wait;
             * unrelated refusals and true malloc failures remain ENOMEM.
             * Keep the publication/foreign-event/one-idle-retry wake policy. */
            if (rc == EFS_ERR_DRAIN_BUDGET) {
                efs_buf_pressure_scratch(efs_dcache_puts_done() != done);
                break;
            }
            if (rc == FUSE_PRESSURE_CONTENDED) {
                contended++;
                if (!first_held) first_held = ino;
                continue;
            }
            /* In a scope a drain's BUSY is no verdict on this write: it waits,
             * after the one more pass a drain that published nothing gets. */
            if (rc == EFS_ERR_BUSY && efs_wait_current()) {
                efs_buf_pressure_scratch(efs_dcache_puts_done() != done);
                break;
            }
            /* Any EFS_ERR_IO from a drain (a REPORT with no known outcome among them) is not this
             * write()'s error: the file may be another one, its records stay dirty and it keeps the
             * verdict. Try the next file; the write fails with it only if it ends without room. */
            if (rc == EFS_ERR_IO) {
                if (l == nlost) {
                    lost[nlost++] = ino;
                    /* Its one retry pass guards own-thread room. */
                    efs_buf_pressure_scratch(efs_dcache_puts_done() != done);
                } else {
                    /* Here that call could take an earlier latch back; the reserve below the loop sees this
                     * drain's room. */
                    dead |= UINT64_C(1) << l;
                    recheck = 1;
                }
                unknown = 1;
                if (!first_held) first_held = ino;
                continue;
            }
            /* K171: an exchange cut because this writer's own wait is over is that wait's refusal. */
            if (rc == EFS_ERR_NET && !efs_client_rpc_past_deadline() && efs_buf_pressure_overdue())
                goto pressure_exhausted;
            if (rc != EFS_OK)
                return rc == EFS_ERR_QUOTA ? -ENOSPC :
                       rc == EFS_ERR_NOMEM ? -ENOMEM :
                       rc == EFS_ERR_BUSY ? -EAGAIN :
                       /* K176: NET once the time is out is an exchange this call's deadline cut.
                        * -ETIMEDOUT tells fuse_write_admit so, and nobody else. */
                       rc == EFS_ERR_NET && efs_client_rpc_past_deadline() ? -ETIMEDOUT : -EIO;
            drained++;
            unknown = 0;
            first_held = 0; /* progress: a later return to it is not a full cycle */
            second = 0;     /* and a file was freed: no other one that failed goes again in this pass */
            if (l < nlost)
                back |= UINT64_C(1) << l;
            /* Releasing old work never authorizes a late acceptance. */
            if (efs_client_rpc_past_deadline())
                goto pressure_exhausted;
            efs_rdcache_trim();
            efs_dcache_trim_metadata();
            admission = efs_buf_reserve_request(bytes,
                                                chunks * EFS_DCACHE_ENTRY_BUDGET);
            if (admission == 0)
                return 0;
            if (admission != EFS_ERR_BUSY)
                return -ENOMEM;
        }
        /* An early-drain pass skipped its reserve: room may have appeared since the check at
         * entry (another thread drained the candidate), and the reset above cleared what that
         * latched. Reserve once, armed, before sleeping. Success returns 0 even if the drain hint
         * is still set, as the entry path does. Likewise after a second EFS_ERR_IO: nothing latched its room. */
        if (recheck) {
            admission = efs_buf_reserve_request(bytes, chunks * EFS_DCACHE_ENTRY_BUDGET);
            if (!admission) return 0;
            if (admission != EFS_ERR_BUSY) return -ENOMEM;
        }
        efs_client_put_full_asked(); /* a waiting writer is not asking */
        int wait_rc = efs_buf_pressure_wait(wait_deadline);
        waits++;
        if (wait_rc == EFS_ERR_BUSY ||
            (wait_deadline && stats_now_ms() >= wait_deadline))
            goto pressure_exhausted;
        if (wait_rc != EFS_OK) return -EIO;
        /* The next pass re-arms, checks the fence, trims and reserves, in that order. */
    }
pressure_exhausted:
    /* Failure-only attribution: a completed cohort is not proof that
     * capacity was freed, and a skipped stripe is not a storage failure. */
    efs_buf_budget_stats(&live, &reserved, &backing, &limit);
    fprintf(stderr, "write-pressure-exhausted selections=%u contended=%u "
            "cohorts=%u waits=%u last_ino=%llu live=%llu reserved=%llu "
            "now_ms=%llu deadline_ms=%llu\n", selections, contended,
            drained, waits, (unsigned long long)after,
            (unsigned long long)live, (unsigned long long)reserved,
            (unsigned long long)stats_now_ms(),
            (unsigned long long)efs_client_rpc_deadline_ms());
    return unknown ? -EIO : -EAGAIN;
}

/* K176's rule for a write() out of time or room: the store is full for good, or it
 * refused after `refused`, the mark the call took when it began. A fenced session
 * keeps its errno. */
static int fuse_write_full(uint64_t refused)
{
    return !efs_client_session_fenced() &&
        (efs_client_put_cluster_full() || efs_client_put_full_since(refused));
}

/* Stack registration is removed on every return, including cancellation. */
static int fuse_write_admit(size_t size, uint64_t refused)
{
    struct efs_buf_pressure_waiter waiter = { 0 };
    int rc;
    pthread_cleanup_push(efs_buf_pressure_end, &waiter);
    rc = fuse_write_admit_run(size, &waiter);
    efs_client_put_full_asked();
    if (!rc && efs_client_rpc_past_deadline()) {
        efs_buf_unreserve();
        rc = -EAGAIN;
    }
    int cut = rc == -ETIMEDOUT;
    if (cut)
        rc = -EIO;
    /* K176: no room because nothing can be stored is ENOSPC, for a call that ran
     * out of time or room: EAGAIN, or an exchange its own deadline cut. Any other
     * EIO keeps its name. */
    if ((rc == -EAGAIN || cut) && fuse_write_full(refused))
        rc = -ENOSPC;
    pthread_cleanup_pop(1);
    return rc;
}

static int efs_fuse_write_store(const char *path, const char *buf, size_t size,
                                off_t offset, efs_ino_t ino, int append);
static int efs_fuse_write_buf_store(struct fuse_bufvec *buf, size_t size,
                                    off_t offset, efs_ino_t ino, int append);

/* A write pass that a REPORT's unit gate refused: neither a byte count nor an
 * errno. The caller releases its credits, waits and runs the pass again. */
#define FUSE_UNIT_GATED INT_MIN

/* W77: one FUSE write request is one atomic publication unit. When joining
 * the units it overlaps would exceed EFS_PUB_UNIT_MAX chunks, publish this
 * file's pending units first. O_APPEND does not come here. */
static int fuse_unit_begin(efs_ino_t ino, uint64_t offset, size_t size,
                           struct efs_unit_writer *writer)
{
    for (unsigned round = 0; ; round++) {
        int rc = efs_client_unit_begin(ino, offset, size, writer);
        if (rc == EFS_ERR_BUSY)
            return FUSE_UNIT_GATED;
        if (rc != EFS_ERR_AGAIN)
            return rc == EFS_OK ? 0 : fuse_stat_errno(rc);
        if (round == 8)
            return -EBUSY;
        rc = efs_append_flush_report("unit", ino);
        /* BUSY (out of time, or still refused) and AGAIN (no cache room by the
         * deadline, K170) consumed nothing: EAGAIN. */
        if (rc != EFS_OK)
            return rc == EFS_ERR_BUSY || rc == EFS_ERR_AGAIN ? -EAGAIN : fuse_stat_errno(rc);
    }
}

/* All fallible copying, allocation and unit draining precedes reservation.
 * A successful reserve transfers the already-owned bytes without another
 * store admission, allocation, GET, queue wait or synchronous REPORT. */
static int fuse_append_prepared(efs_ino_t ino, const void *bytes, size_t size)
{
    struct efs_append_stage *stage = NULL;
    int rc = efs_client_append_stage_alloc(ino, size, &stage);
    if (rc != EFS_OK) return fuse_stat_errno(rc);
    rc = append_publish_burst(ino);
    if (rc == EFS_OK) rc = append_lock(ino, "append");
    if (rc != EFS_OK) {
        efs_client_append_stage_free(stage);
        return rc == EFS_ERR_BUSY || rc == EFS_ERR_AGAIN ? -EAGAIN : fuse_stat_errno(rc);
    }
    off_t offset = 0;
    rc = append_reserve_offset(ino, size, &offset, stage);
    if (rc == 0) {
        efs_client_append_stage_commit(stage, (uint64_t)offset, bytes);
        efs_client_stage_unpin(ino);
        efs_buf_pressure_unlock(append_mu(ino));
        rc = (int)size;
    }
    efs_client_append_stage_free(stage);
    return rc;
}

static int efs_fuse_write_admitted_run_inner(const char *path, const char *buf, size_t size,
                          off_t offset, struct fuse_file_info *fi);

/* K129: an O_APPEND write is in flight on the descriptor's row from here to
 * its return, so the idle publication never runs under a write that holds a
 * reservation open and waits (efs_open_append_write_begin, open.h). */
static int efs_fuse_write_admitted_run(const char *path, const char *buf, size_t size,
                          off_t offset, struct fuse_file_info *fi)
{
    efs_ino_t ino = efs_file_ino(fi, 0);
    int append = ino && fi && (fi->flags & O_APPEND);
    if (append)
        efs_open_append_write_begin(ino);
    int rc = efs_fuse_write_admitted_run_inner(path, buf, size, offset, fi);
    if (append)
        efs_open_append_write_end(ino, stats_now_ms());
    return rc;
}

static int efs_fuse_write_admitted_run_inner(const char *path, const char *buf, size_t size,
                          off_t offset, struct fuse_file_info *fi)
{
    (void)path;
    efs_ino_t ino = efs_file_ino(fi, 0);
    if (!ino)
        return -ENOENT;
    if (virt_kind(ino) == 2)
        return -EISDIR;
    if (virt_kind(ino))
        return -EACCES;

    int rc = 0;
    if (size == 0)
        return 0;
    if (fuse_odirect_unaligned(fi, offset, size))
        return -EINVAL;
    int append = fi && (fi->flags & O_APPEND);
    if (append) return fuse_append_prepared(ino, buf, size);
    struct efs_unit_writer writer = {0};
    rc = fuse_unit_begin(ino, (uint64_t)offset, size, &writer);
    if (rc != 0)
        return rc;
    rc = efs_fuse_write_store(path, buf, size, offset, ino, append);
    efs_client_unit_end(ino, (uint64_t)offset, size, &writer);
    return rc;
}

/* The request's bytes into the dcache or the writeback pool. With O_APPEND
 * the caller holds append_mu and the stage pin; every path releases them. */
static int efs_fuse_write_store(const char *path, const char *buf, size_t size,
                                off_t offset, efs_ino_t ino, int append)
{
    int rc;
    int patch_rc = (append ? efs_dcache_try_patch_sparse
                : efs_dcache_try_patch)(ino, (uint64_t)offset, (uint32_t)size,
                                        (const uint8_t *)buf);
    if (!append && patch_rc == -EAGAIN)
        return -EAGAIN;
    if (patch_rc == 0) {
        efs_dcache_maybe_reclaim();
        if (append) {
            /* Keep the range in dcache. Adjacent O_APPEND patches coalesce
             * (one range). A per-write GET+PUT raced the peer and the last
             * full-chunk PUT dropped their records. Close flushes+reports.
             * dcache now pins the ino, so the reservation pin can drop. */
            efs_client_stage_unpin(ino);
            efs_buf_pressure_unlock(append_mu(ino));
        }
        return (int)size;
    }
    size_t copy_cap = 0;
    char *copy = bounce_alloc(size, &copy_cap);
    if (!copy) {
        if (append) {
            efs_client_stage_unpin(ino);
            efs_buf_pressure_unlock(append_mu(ino));
        }
        return -ENOMEM;
    }
    memcpy(copy, buf, size);
    rc = efs_wb_enqueue_owned(ino, (uint64_t)offset, size, copy, NULL,
                              copy_cap);
    if (append) {
        if (rc == 0)
            (void)efs_wb_sync_ino(ino);
        /* Success marked the ino dirty inside the PUT. A failed PUT
         * leaves the open fd pin holding the reflected size. */
        efs_client_stage_unpin(ino);
        efs_buf_pressure_unlock(append_mu(ino));
    }
    if (rc == EFS_ERR_QUOTA) {
        efs_fuse_log_err("write", rc, ino, (uint64_t)offset, size, path);
        return -ENOSPC;
    }
    if (rc != 0) {
        efs_fuse_log_err("write", rc, ino, (uint64_t)offset, size, path);
        return fuse_stat_errno(rc);
    }
    return (int)size;
}

static int efs_fuse_write_admitted(const char *path,const char *buf,size_t size,off_t offset,struct fuse_file_info *fi)
{
    return efs_fuse_write_admitted_run(path,buf,size,offset,fi);
}

/* After a pass a unit gate refused, which holds nothing now: 0 to run it
 * again, or the write's errno. w stays begun across the passes of one write. */
static int fuse_unit_gate_wait(const char *entry, size_t size, off_t offset,
                               struct fuse_file_info *fi, struct efs_wait *w,
                               uint64_t refused)
{
    if (efs_client_unit_gate_wait(efs_file_ino(fi, 0), (uint64_t)offset, size, w) != EFS_OK)
        return fuse_write_admission_error(entry, "unit-gate",
                fuse_write_full(refused) ? -ENOSPC : -EAGAIN, size, offset, fi);
    return 0;
}

static int efs_fuse_write_pass(const char *path, const char *buf, size_t size,
                          off_t offset, struct fuse_file_info *fi, uint64_t refused)
{
    int extent = fuse_validate_write_extent(offset, size);
    if (extent)
        return extent;
    if (!fi || !fi->fh || virt_kind(efs_file_ino(fi, 0)) || !size ||
        fuse_odirect_unaligned(fi, offset, size))
        return efs_fuse_write_admitted(path, buf, size, offset, fi);
    if (efs_wb_inode_stalled(efs_file_ino(fi, 0)))
        return -EIO;
    uint64_t cs = fuse_chunk_size();
    int admission = efs_client_report_admit(2 * (size / cs + 2) + 1);
    if (admission != EFS_OK)
        return fuse_write_admission_error("write", "report",
                fuse_stat_errno(admission), size, offset, fi);
    int rc = fuse_write_admit(size, refused);
    if (rc) {
        efs_client_report_unreserve();
        return fuse_write_admission_error("write", "buffer",
                rc, size, offset, fi);
    }
    rc = efs_fuse_write_admitted(path, buf, size, offset, fi);
    efs_buf_unreserve();
    efs_client_report_unreserve();
    return rc;
}

static int efs_fuse_write_run(const char *path, const char *buf, size_t size,
                          off_t offset, struct fuse_file_info *fi)
{
    struct efs_wait gated = {0};
    uint64_t refused = efs_client_put_refused(); /* K176: this call begins, all passes */
    int rc;
    do
        rc = efs_fuse_write_pass(path, buf, size, offset, fi, refused);
    while (rc == FUSE_UNIT_GATED &&
           !(rc = fuse_unit_gate_wait("write", size, offset, fi, &gated, refused)));
    efs_client_unit_gate_end(&gated);
    return rc;
}

static int fuse_fsync_run(fuse_ino_t ino, int isdatasync,
                          struct fuse_file_info *fi, const char *caller);

/* Kernel follow-up fsync behavior is not the write callback's contract.
 * Finish publication before acknowledging an explicitly synchronous write,
 * after write admission credits are released and within its inherited budget. */
static int efs_fuse_sync_write_result(int written, struct fuse_file_info *fi)
{
    if (written <= 0 || !fi || !(fi->flags & (O_SYNC | O_DSYNC)))
        return written;
    int datasync = (fi->flags & O_SYNC) != O_SYNC;
    int rc = fuse_fsync_run(0, datasync, fi, "o_sync");
    if (efs_dcache_trace_on())
        fprintf(stderr, "sync-write ino=%llu bytes=%d datasync=%d rc=%d\n",
                (unsigned long long)efs_file_ino(fi, 0), written, datasync, rc);
    return rc ? rc : written;
}

/* D64: EAGAIN is the answer of a write() on an O_NONBLOCK descriptor alone. A
 * blocking one that got no room and no progress is EIO. The inner sites keep
 * -EAGAIN: K176's ENOSPC and quota mappings read it. */
static int fuse_write_errno(int rc, const struct fuse_file_info *fi)
{
    return rc == -EAGAIN && !(fi && (fi->flags & O_NONBLOCK)) ? -EIO : rc;
}

/* K171: a signal pending on the thread, from its /proc status file. */
static int status_sigkill_pending(FILE *status)
{
    char line[256];
    while (fgets(line, sizeof(line), status))
        if (!strncmp(line, "SigPnd:", 7))
            return (int)(strtoull(line + 7, NULL, 16) >> (SIGKILL - 1) & 1);
    return 0;
}

/* Thread tid, blocked in the request being served. An unreadable file says no:
 * the call stays as it was. */
static int sigkill_pending(int tid)
{
    char path[32];
    snprintf(path, sizeof(path), "/proc/%d/status", tid);
    FILE *status = fopen(path, "re");
    if (!status)
        return 0;
    int pending = status_sigkill_pending(status);
    fclose(status);
    return pending;
}

/* libfuse calls this once for an interrupted request, under that request's lock.
 * Only a pending SIGKILL ends the call's waits: an ordinary signal must not turn
 * a write into an error. The kernel sends no second interrupt for a SIGKILL
 * that follows a handled signal, so from here on every look reads again. */
static void fuse_call_interrupted(fuse_req_t req, void *rec)
{
    efs_wait_cancel_ask(rec, sigkill_pending, (int)fuse_req_ctx(req)->pid);
    efs_progress_cancelled(rec);
}

/* Inside the call's wait scope, no lock held: the callback may run here. */
static void fuse_interrupt_watch(void)
{
    if (t_req)
        fuse_req_interrupt_func(t_req, fuse_call_interrupted, efs_wait_record());
}

/* Before that scope is left: unregistering waits out a running callback. */
static int fuse_interrupt_end(int rc)
{
    if (t_req)
        fuse_req_interrupt_func(t_req, NULL, NULL);
    return rc < 0 && efs_wait_cancelled() ? -EINTR : rc;
}

/* A write() by a non-root caller clears set-user-ID and set-group-ID before a byte is
 * accepted, inside the call's wait scope and interrupt watch. "Not now" is EAGAIN
 * here, for fuse_write_errno: the namespace calls also answer EBUSY. */
static int fuse_write_remove_privileges(fuse_ino_t ino, struct fuse_file_info *fi,
                                        size_t size, off_t offset)
{
    int rc = fuse_kill_write_privileges(ino, fi, size, offset);
    return rc == -EBUSY ? -EAGAIN : rc;
}

int efs_fuse_write(fuse_ino_t ino, const char *buf, size_t size,
                          off_t offset, struct fuse_file_info *fi)
{
    uint64_t previous = efs_client_rpc_deadline_ms();
    /* K171: no total of its own: waits of this thread and its jobs end by lack of
     * progress; a caller's deadline is still the scope's end. */
    struct efs_wait_scope scope;
    efs_wait_scope_enter(&scope, previous);
    fuse_interrupt_watch();
    int rc = efs_client_rpc_past_deadline() ?
        fuse_write_admission_error("write", "entry-deadline", -EAGAIN, size, offset, fi) :
        fuse_write_remove_privileges(ino, fi, size, offset);
    if (rc == 0)
        rc = efs_fuse_write_run(NULL, buf, size, offset, fi);
    rc = fuse_write_errno(efs_fuse_sync_write_result(rc, fi), fi);
    rc = fuse_interrupt_end(rc);
    efs_wait_scope_leave(&scope);
    return rc;
}

/* write_buf: copy the FUSE receive buffer. Small writes still try an
 * in-place dcache patch; large writes go to the writeback pool. */
static int efs_fuse_write_buf_admitted_run_inner(const char *path, struct fuse_bufvec *buf,
                              off_t offset, struct fuse_file_info *fi);

/* K129: an O_APPEND write is in flight on the descriptor's row from here to
 * its return, so the idle publication never runs under a write that holds a
 * reservation open and waits (efs_open_append_write_begin, open.h). */
static int efs_fuse_write_buf_admitted_run(const char *path, struct fuse_bufvec *buf,
                              off_t offset, struct fuse_file_info *fi)
{
    efs_ino_t ino = efs_file_ino(fi, 0);
    int append = ino && fi && (fi->flags & O_APPEND);
    if (append)
        efs_open_append_write_begin(ino);
    int rc = efs_fuse_write_buf_admitted_run_inner(path, buf, offset, fi);
    if (append)
        efs_open_append_write_end(ino, stats_now_ms());
    return rc;
}

static int efs_fuse_write_buf_admitted_run_inner(const char *path, struct fuse_bufvec *buf,
                              off_t offset, struct fuse_file_info *fi)
{
    (void)path;
    efs_ino_t ino = efs_file_ino(fi, 0);
    if (!ino)
        return -ENOENT;
    if (virt_kind(ino) == 2)
        return -EISDIR;
    if (virt_kind(ino))
        return -EACCES;

    int rc = 0;
    size_t size = fuse_buf_size(buf);
    if (size == 0)
        return 0;
    if (fuse_odirect_unaligned(fi, offset, size))
        return -EINVAL;

    int append = fi && (fi->flags & O_APPEND);
    if (append) {
        size_t cap = 0;
        char *copy = bounce_alloc(size, &cap);
        if (!copy) return -ENOMEM;
        struct fuse_bufvec dst = FUSE_BUFVEC_INIT(size);
        dst.buf[0].mem = copy;
        ssize_t copied = fuse_buf_copy(&dst, buf, FUSE_BUF_NO_SPLICE);
        if (copied <= 0 || (size_t)copied > size) {
            bounce_release(copy, cap);
            return copied < 0 ? (int)copied : -EIO;
        }
        rc = fuse_append_prepared(ino, copy, (size_t)copied);
        bounce_release(copy, cap);
        return rc;
    }
    struct efs_unit_writer writer = {0};
    rc = fuse_unit_begin(ino, (uint64_t)offset, size, &writer);
    if (rc != 0)
        return rc;
    rc = efs_fuse_write_buf_store(buf, size, offset, ino, append);
    efs_client_unit_end(ino, (uint64_t)offset, size, &writer);
    return rc;
}

/* write_buf's bytes into the dcache or the writeback pool; O_APPEND state
 * as for efs_fuse_write_store. */
static int efs_fuse_write_buf_store(struct fuse_bufvec *buf, size_t size,
                                    off_t offset, efs_ino_t ino, int append)
{
    int rc = 0;

    /* W15.3: walk the write in chunk-sized pieces. Each whole chunk is
     * one fuse_buf_copy into a pool buffer the dcache owns (libfuse
     * 3.10.2 reclaims the request buffer at reply, so the slot cannot
     * keep that pointer). fuse_bufvec advances buf->idx/off, so the
     * next piece continues in the request. A partial head or tail is
     * a bounce of its own length. A failed whole-chunk store falls
     * back to the bounce path for the rest of the request; the caller
     * sees a short accepted prefix for nonappend only when a later gate refuses
     * the next piece. No fallback may retry bytes after that refusal. */
    {
        uint32_t cs = fuse_chunk_size();
        uint64_t pos = (uint64_t)offset;
        size_t left = size;
        int failed = 0, gate_refused = 0;

        if (!cs) {
            if (append)
                efs_buf_pressure_unlock(append_mu(ino));
            return -EIO;
        }
        while (left && !failed) {
            uint32_t into = (uint32_t)(pos % cs);
            uint32_t room = cs - into;
            uint32_t n = left < room ? (uint32_t)left : room;

            if (into == 0 && n == cs) {
                uint8_t *chunk = efs_buf_alloc(cs);
                struct fuse_bufvec dst = FUSE_BUFVEC_INIT(n);

                if (!chunk) {
                    failed = 1;
                    rc = -ENOMEM;
                    break;
                }
                dst.buf[0].mem = chunk;
                if (fuse_buf_copy(&dst, buf, FUSE_BUF_NO_SPLICE) < 0) {
                    efs_buf_free(chunk, cs);
                    failed = 1;
                    rc = -EIO;
                    break;
                }
                int store_rc = efs_dcache_store_full_owned(
                        ino, (uint32_t)(pos / cs), chunk, cs);
                if (!append && store_rc == -EAGAIN) {
                    efs_buf_free(chunk, cs);
                    failed = gate_refused = 1;
                    rc = -EAGAIN;
                    break;
                }
                if (store_rc == 0) {
                    pos += n;
                    left -= n;
                    continue;
                }
                /* Store failed; the buffer is still ours. Patch it,
                 * then bounce whatever the request still holds. */
                int patch_rc = (append ? efs_dcache_try_patch_sparse
                            : efs_dcache_try_patch)(ino, pos, cs, chunk);
                if (patch_rc != 0) {
                    efs_buf_free(chunk, cs);
                    failed = 1;
                    gate_refused = !append && patch_rc == -EAGAIN;
                    rc = gate_refused ? -EAGAIN : -EIO;
                    break;
                }
                efs_buf_free(chunk, cs);
                pos += n;
                left -= n;
                if (left) {
                    size_t cap = 0;
                    char *copy = bounce_alloc(left, &cap);
                    struct fuse_bufvec rest = FUSE_BUFVEC_INIT(left);

                    if (!copy) {
                        failed = 1;
                        rc = -ENOMEM;
                        break;
                    }
                    rest.buf[0].mem = copy;
                    if (fuse_buf_copy(&rest, buf, FUSE_BUF_NO_SPLICE) < 0) {
                        bounce_release(copy, cap);
                        failed = 1;
                        rc = -EIO;
                        break;
                    }
                    patch_rc = (append ? efs_dcache_try_patch_sparse
                                : efs_dcache_try_patch)(ino, pos, (uint32_t)left,
                                                       (const uint8_t *)copy);
                    if (!append && patch_rc == -EAGAIN) {
                        bounce_release(copy, cap);
                        failed = gate_refused = 1;
                        rc = -EAGAIN;
                        break;
                    }
                    if (patch_rc == 0) {
                        bounce_release(copy, cap);
                    } else {
                        rc = efs_wb_enqueue_owned(ino, pos, left, copy, NULL,
                                                  cap);
                        if (rc != 0) {
                            failed = 1;
                            if (rc == EFS_ERR_QUOTA)
                                rc = -ENOSPC;
                            else
                                rc = fuse_stat_errno(rc);
                        }
                    }
                    left = 0;
                }
                continue;
            }

            {
                size_t cap = 0;
                char *copy = bounce_alloc(n, &cap);
                struct fuse_bufvec dst = FUSE_BUFVEC_INIT(n);

                if (!copy) {
                    failed = 1;
                    rc = -ENOMEM;
                    break;
                }
                dst.buf[0].mem = copy;
                if (fuse_buf_copy(&dst, buf, FUSE_BUF_NO_SPLICE) < 0) {
                    bounce_release(copy, cap);
                    failed = 1;
                    rc = -EIO;
                    break;
                }
                int patch_rc = (append ? efs_dcache_try_patch_sparse
                            : efs_dcache_try_patch)(ino, pos, n, (const uint8_t *)copy);
                if (!append && patch_rc == -EAGAIN) {
                    bounce_release(copy, cap);
                    failed = gate_refused = 1;
                    rc = -EAGAIN;
                    break;
                }
                if (patch_rc == 0) {
                    bounce_release(copy, cap);
                } else {
                    rc = efs_wb_enqueue_owned(ino, pos, n, copy, NULL, cap);
                    if (rc != 0) {
                        failed = 1;
                        if (rc == EFS_ERR_QUOTA)
                            rc = -ENOSPC;
                        else
                            rc = fuse_stat_errno(rc);
                        break;
                    }
                }
                pos += n;
                left -= n;
            }
        }
        if (failed) {
            if (append) {
                efs_client_stage_unpin(ino);
                efs_buf_pressure_unlock(append_mu(ino));
            }
            /* Nonappend only: earlier pieces are already accepted. Refusal accepted
             * none of this piece: acknowledge only the exact prior prefix. */
            if (gate_refused && left < size)
                return (int)(size - left);
            /* rc here is a negative POSIX errno, not an EFS verdict. */
            fprintf(stderr, "efs-fuse write_buf: %s (errno=%d) "
                    "ino=%llu off=%llu len=%zu\n", strerror(-rc), -rc,
                    (unsigned long long)ino, (unsigned long long)offset, size);
            return rc;
        }
        efs_dcache_maybe_reclaim();
        if (append) {
            efs_client_stage_unpin(ino);
            efs_buf_pressure_unlock(append_mu(ino));
        }
        return (int)size;
    }
}

static int efs_fuse_write_buf_admitted(const char *path,struct fuse_bufvec *buf,off_t offset,struct fuse_file_info *fi)
{
    return efs_fuse_write_buf_admitted_run(path,buf,offset,fi);
}

static int efs_fuse_write_buf_pass(const char *path, struct fuse_bufvec *buf,
                              off_t offset, struct fuse_file_info *fi,
                              uint64_t refused)
{
    int extent = fuse_validate_write_extent(offset, fuse_buf_size(buf));
    if (extent)
        return extent;
    size_t size = fuse_buf_size(buf);
    if (!fi || !fi->fh || virt_kind(efs_file_ino(fi, 0)) || !size ||
        fuse_odirect_unaligned(fi, offset, size))
        return efs_fuse_write_buf_admitted(path, buf, offset, fi);
    if (efs_wb_inode_stalled(efs_file_ino(fi, 0)))
        return -EIO;
    uint64_t cs = fuse_chunk_size();
    int admission = efs_client_report_admit(2 * (size / cs + 2) + 1);
    if (admission != EFS_OK)
        return fuse_write_admission_error("write_buf", "report",
                fuse_stat_errno(admission), size, offset, fi);
    int rc = fuse_write_admit(size, refused);
    if (rc) {
        efs_client_report_unreserve();
        return fuse_write_admission_error("write_buf", "buffer",
                rc, size, offset, fi);
    }
    rc = efs_fuse_write_buf_admitted(path, buf, offset, fi);
    efs_buf_unreserve();
    efs_client_report_unreserve();
    return rc;
}

/* A refused pass has consumed none of buf: the gate is tested before the store. */
static int efs_fuse_write_buf_run(const char *path, struct fuse_bufvec *buf,
                              off_t offset, struct fuse_file_info *fi)
{
    struct efs_wait gated = {0};
    size_t size = fuse_buf_size(buf);
    uint64_t refused = efs_client_put_refused(); /* K176: this call begins, all passes */
    int rc;
    do
        rc = efs_fuse_write_buf_pass(path, buf, offset, fi, refused);
    while (rc == FUSE_UNIT_GATED &&
           !(rc = fuse_unit_gate_wait("write_buf", size, offset, fi, &gated, refused)));
    efs_client_unit_gate_end(&gated);
    return rc;
}

int efs_fuse_write_buf(fuse_ino_t ino, struct fuse_bufvec *buf,
                              off_t offset, struct fuse_file_info *fi)
{
    uint64_t previous = efs_client_rpc_deadline_ms();
    /* K171: no total of its own: waits of this thread and its jobs end by lack of
     * progress; a caller's deadline is still the scope's end. */
    struct efs_wait_scope scope;
    efs_wait_scope_enter(&scope, previous);
    fuse_interrupt_watch();
    int rc = efs_client_rpc_past_deadline() ?
        fuse_write_admission_error("write_buf", "entry-deadline", -EAGAIN, buf ? fuse_buf_size(buf) : 0, offset, fi) :
        fuse_write_remove_privileges(ino, fi, buf ? fuse_buf_size(buf) : 0, offset);
    if (rc == 0)
        rc = efs_fuse_write_buf_run(NULL, buf, offset, fi);
    rc = fuse_write_errno(efs_fuse_sync_write_result(rc, fi), fi);
    rc = fuse_interrupt_end(rc);
    efs_wait_scope_leave(&scope);
    return rc;
}

/* fsync() and an O_SYNC write() (caller): a failed flush is EIO, since the
 * bytes were accepted. */
static int fuse_fsync_run(fuse_ino_t ino, int isdatasync,
                          struct fuse_file_info *fi, const char *caller)
{
    uint64_t t0, t1, t2, flush_ms, report_ms;
    int rc;

    (void)isdatasync;
    t0 = stats_now_ms();
    efs_ino_t file = efs_file_ino(fi, (efs_ino_t)ino);
    int was_stalled = efs_wb_inode_stalled(file);
    rc = efs_append_flush_report(caller, file);
    rc = efs_file_sync_error(fi, file, was_stalled, rc);
    /* Published is not durable when servers acknowledge asynchronously.
     * K35 (D42): prove each stripe this client wrote to the file, COMMIT
     * on the nodes holding its fragments only; with one of them away the
     * stripe is marked degraded before success, with two away EIO. */
    if (rc == EFS_OK) {
        /* K171: the caller's deadline stays the end; a plain fsync has none. */
        struct efs_wait_scope scope;
        efs_wait_scope_enter(&scope, efs_client_rpc_deadline_ms());
        rc = efs_client_data_commit(file);
        efs_wait_scope_leave(&scope);
    }
    t1 = stats_now_ms();
    if (rc == EFS_ERR_QUOTA) {
        efs_fuse_log_err("fsync", rc, ino, 0, 0, NULL);
        return -ENOSPC;
    }
    if (rc != 0) {
        efs_fuse_log_err("fsync", rc, ino, 0, 0, NULL);
        return -EIO;
    }
    rc = EFS_OK;
    t2 = stats_now_ms();
    flush_ms = t1 - t0;
    report_ms = t2 - t1;
    if (flush_ms + report_ms >= 100) {
        fprintf(stderr,
                "fsync-split ino=%llu flush_ms=%llu report_ms=%llu rc=%d\n",
                (unsigned long long)ino, (unsigned long long)flush_ms,
                (unsigned long long)report_ms, rc);
    }
    if (rc == EFS_ERR_QUOTA) {
        efs_fuse_log_err("fsync-meta", rc, ino, 0, 0, NULL);
        return -ENOSPC;
    }
    if (rc != 0) {
        efs_fuse_log_err("fsync-meta", rc, ino, 0, 0, NULL);
        return -EIO;
    }
    return 0;
}

int efs_fuse_fsync_ino(fuse_ino_t ino, int isdatasync,
                              struct fuse_file_info *fi)
{
    /* K171: one record for the flush and the proof, so one cancel ends both. */
    struct efs_wait_scope scope;
    efs_wait_scope_enter(&scope, efs_client_rpc_deadline_ms());
    fuse_interrupt_watch();
    int rc = fuse_interrupt_end(fuse_fsync_run(ino, isdatasync, fi, "fsync"));
    efs_wait_scope_leave(&scope);
    return rc;
}

/* K171 (D64): a process killed by SIGKILL does not wait in the FLUSHes of its
 * exit. Nobody can read those close() results, so each is answered first and the
 * same flush runs after the reply. Every other FLUSH waits as before, an
 * explicit close() that a kill lands in included. */
#define FUSE_PF_EXITING 0x4ul /* the kernel's PF_EXITING, field 9 of /proc/<tid>/stat */

/* Field 9 has PF_EXITING and field 52, exit_code, is the bare signal 9: not an
 * exit status (shifted by 8), a signal that dumps core (0x80 set) or any other
 * signal. The kernel writes exit_code 0 to a reader that may not ptrace the
 * task. Anything not found says no. */
static int stat_killed_exiting(char *line)
{
    char *at = strrchr(line, ')'), *save = NULL; /* the name may hold spaces and ')' */
    if (!at)
        return 0;
    unsigned long flags = 0;
    int field = 3;
    for (char *word = strtok_r(at + 1, " \n", &save); word;
         word = strtok_r(NULL, " \n", &save), field++) {
        if (field == 9)
            flags = strtoul(word, NULL, 10);
        if (field == 52)
            return (flags & FUSE_PF_EXITING) && !strcmp(word, "9");
    }
    return 0;
}

/* tid is the caller of the FLUSH being served: it waits for the reply, so the
 * number cannot pass to another task during this read. 0 is a caller outside the
 * mount daemon's pid namespace. */
static int caller_killed_exiting(int tid)
{
    char path[32], line[2048];
    if (tid <= 0)
        return 0;
    snprintf(path, sizeof(path), "/proc/%d/stat", tid);
    FILE *stat = fopen(path, "re");
    if (!stat)
        return 0;
    size_t n = fread(line, 1, sizeof(line) - 1, stat);
    fclose(stat);
    line[n] = 0;
    return stat_killed_exiting(line);
}

/* A flush behind a reply keeps its FUSE worker, and the kernel sends a dying
 * process's FLUSHes back to back once they are answered: one flush per inode,
 * and at most a quarter of the mount's workers, this many at most (8 of the
 * default 32). Past that a FLUSH waits as before. */
#define FUSE_FLUSH_BEHIND_MAX 8
static pthread_mutex_t g_behind_mu = PTHREAD_MUTEX_INITIALIZER;
static struct {
    efs_ino_t ino; /* 0 free */
    int again;     /* another exit FLUSH arrived: one more pass */
} g_behind[FUSE_FLUSH_BEHIND_MAX]; /* g_behind_mu */
static int g_behind_slots = FUSE_FLUSH_BEHIND_MAX; /* set before the session loop */

void efs_fuse_flush_workers(unsigned workers)
{
    g_behind_slots = workers / 4 < FUSE_FLUSH_BEHIND_MAX ? (int)(workers / 4) : FUSE_FLUSH_BEHIND_MAX;
}

int efs_fuse_flush_early(fuse_ino_t ino, struct fuse_file_info *fi, int tid)
{
    efs_ino_t file = efs_file_ino(fi, (efs_ino_t)ino);
    if (virt_kind(file) || !caller_killed_exiting(tid))
        return FUSE_FLUSH_WAITS;
    int slot = FUSE_FLUSH_WAITS;
    pthread_mutex_lock(&g_behind_mu);
    for (int i = 0; i < FUSE_FLUSH_BEHIND_MAX; i++) {
        if (g_behind[i].ino == file) {
            g_behind[i].again = 1;
            slot = FUSE_FLUSH_JOINED;
            break;
        }
        if (slot == FUSE_FLUSH_WAITS && i < g_behind_slots && !g_behind[i].ino)
            slot = i;
    }
    if (slot >= 0) {
        g_behind[slot].ino = file;
        g_behind[slot].again = 0;
    }
    pthread_mutex_unlock(&g_behind_mu);
    return slot;
}

/* After the reply, and so possibly after RELEASE: the inode number is all it
 * has. A failure is logged; the dirty bytes and the inode's error state stay for
 * the next fsync(), close(), pressure drain or unmount, as after a failed
 * close(). No description's error is taken: its caller never saw one. */
void efs_fuse_flush_behind(int slot)
{
    if (slot < 0)
        return;
    pthread_mutex_lock(&g_behind_mu);
    efs_ino_t file = g_behind[slot].ino;
    for (;;) {
        pthread_mutex_unlock(&g_behind_mu);
        int rc = efs_append_flush_report("close", file);
        if (rc != EFS_OK || efs_wb_inode_stalled(file)) {
            fprintf(stderr, "flush-meta stage=behind ino=%llu report_rc=%d stalled=%d\n",
                    (unsigned long long)file, rc, efs_wb_inode_stalled(file));
            efs_fuse_log_err("flush-behind", rc, file, 0, 0, NULL);
        }
        pthread_mutex_lock(&g_behind_mu);
        if (!g_behind[slot].again)
            break;
        g_behind[slot].again = 0;
    }
    g_behind[slot].ino = 0;
    pthread_mutex_unlock(&g_behind_mu);
}

int efs_fuse_flush_behind_ino(efs_ino_t ino)
{
    int behind = 0;
    pthread_mutex_lock(&g_behind_mu);
    for (int i = 0; i < FUSE_FLUSH_BEHIND_MAX; i++)
        behind |= g_behind[i].ino == ino;
    pthread_mutex_unlock(&g_behind_mu);
    return behind;
}

int efs_fuse_flush_ino(fuse_ino_t ino, struct fuse_file_info *fi)
{
    /* W2: last close is durable+visible. Kick-only left size/chunk-map
     * unpublished so the next O_APPEND used i_size 0 and wiped the
     * prefix (fcntl_setfl_oappend, hardlink_shared_data).
     * The inode's append stripe covers the report too; see
     * efs_append_flush_report.
     * fi->flags is not O_APPEND on this path. */
    efs_ino_t file = efs_file_ino(fi, (efs_ino_t)ino);
    if (virt_kind(file)) return 0;
    int was_stalled = efs_wb_inode_stalled(file);
    int rc = efs_append_flush_report("close", file);
    int report_rc = rc;
    rc = efs_file_sync_error(fi, file, was_stalled, rc);
    if (rc != EFS_OK) {
        /* G5: which stage failed: the flush+REPORT (report-loop and
         * report-resolve name it) or a stalled write-back (wb). */
        fprintf(stderr, "flush-meta stage=%s ino=%llu report_rc=%d rc=%d stalled=%d\n",
                report_rc != EFS_OK ? "report" : "writeback", (unsigned long long)file,
                report_rc, rc, was_stalled);
        efs_fuse_log_err("flush-meta", rc, ino, 0, 0, NULL);
        return rc == EFS_ERR_QUOTA ? -ENOSPC : -EIO;
    }
    /* FLUSH also runs when one dup/fork copy is closed. Flock belongs to
     * the open file description; only RELEASE's flock_release flag permits
     * dropping it. Releasing here lets a child close its inherited copy and
     * silently unlock the descriptor its parent still holds. */
    return 0;
}
