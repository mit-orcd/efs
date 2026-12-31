/* efs-fuse: write admission, store, buf, fsync and flush. */
#include "delegation.h"
#include "fuse_internal.h"
#include "write.h"
#include "support.h"
#include "open.h"
#include "writeback.h"
#include "append.h"
#include "namespace.h"
#include "../put_full.h"
#include "../rw_span.h"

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
        /* K570: only this existence check may stop at the first hit. */
        extern efs_ino_t efs_dcache_pressure_scan(efs_ino_t after, int any);
        if (!efs_buf_should_drain() || fuse_pressure_kick() || !efs_dcache_pressure_scan(0, 1))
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
                                off_t offset, efs_ino_t ino);
static int efs_fuse_write_buf_store(struct fuse_bufvec *buf, size_t size,
                                    off_t offset, efs_ino_t ino);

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
        /* K273: a write past an unpublished append of this mount publishes it first */
        int rc = efs_client_append_ahead(ino, offset + size) ? EFS_ERR_AGAIN
                 : efs_client_unit_begin(ino, offset, size, writer);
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
        append_unlock(ino);
        rc = (int)size;
    }
    efs_client_append_stage_free(stage);
    return rc;
}

static int efs_fuse_write_admitted_run_inner(const char *path, const char *buf, size_t size,
                          off_t offset, struct fuse_file_info *fi);

/* K262: 1 the span is registered, 0 none is needed, <0 the errno of the wait for a holding read(). An O_APPEND
 * call does not know its offset yet, so it spans the whole file. The span begins before the unit does: a write
 * waiting here holds nothing a REPORT waits for. */
static int fuse_write_span_begin(struct efs_rw_span *span, efs_ino_t ino, off_t offset, size_t size, int append)
{
    uint32_t cs = fuse_chunk_size();
    if (!ino || !cs || !size || offset < 0 || virt_kind(ino))
        return 0;
    int rc = efs_rw_write_begin(span, ino, append ? 0 : (uint32_t)((uint64_t)offset / cs),
                                append ? UINT32_MAX : (uint32_t)(((uint64_t)offset + size - 1) / cs));
    return rc == EFS_OK ? 1 : -EIO; /* never EAGAIN to a blocking write() (K172); D64: no progress is EIO */
}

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
    struct efs_rw_span span;
    int spanned = fuse_write_span_begin(&span, ino, offset, size, append);
    int rc = spanned < 0 ? spanned : efs_fuse_write_admitted_run_inner(path, buf, size, offset, fi);
    if (spanned > 0)
        efs_rw_write_end(&span);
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
    rc = efs_fuse_write_store(path, buf, size, offset, ino);
    efs_client_unit_end(ino, (uint64_t)offset, size, &writer);
    return rc;
}

/* The request's bytes into the dcache or the writeback pool, as one piece. Only the ordinary write callback
 * comes here, and libfuse prefers write_buf: main.c selects this callback for the mounted U1 fault test alone
 * (EFS_FAULT_U1_PATCH_REFUSE). A request that spans chunks can fail here with some of them cached; the
 * production callback, efs_fuse_write_buf_store, reports the stored prefix instead (D53). O_APPEND never
 * comes here: fuse_append_prepared takes it. */
static int efs_fuse_write_store(const char *path, const char *buf, size_t size,
                                off_t offset, efs_ino_t ino)
{
    int rc;
    int patch_rc = efs_dcache_try_patch(ino, (uint64_t)offset, (uint32_t)size, (const uint8_t *)buf);
    /* -EIO, -ENOMEM: refused, nothing of it is queued either. A positive count: the pool gave no record for a later
     * chunk, the ones before it are stored. */
    if (patch_rc == -EAGAIN || patch_rc == -ENOMEM || patch_rc == -EIO || patch_rc > 0)
        return patch_rc;
    if (patch_rc == 0) {
        efs_dcache_maybe_reclaim();
        return (int)size;
    }
    size_t copy_cap = 0;
    char *copy = bounce_alloc(size, &copy_cap);
    if (!copy)
        return -ENOMEM;
    memcpy(copy, buf, size);
    rc = efs_wb_enqueue_owned(ino, (uint64_t)offset, size, copy, NULL, copy_cap);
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
 * after write admission credits are released and within its inherited budget.
 *
 * D93: an O_SYNC or O_DSYNC write() is write() then fsync() and returns what that fsync() returns: -1, never a
 * count for bytes that are not proven stored. The bytes stay in the cache unstored (they overlap earlier unsynced
 * writes and cannot be taken back), so read() shows them and a later fsync()/close() retries them, as on Linux.
 * D86 still discards what the members refused for good. */
static int efs_fuse_sync_write_result(int written, struct fuse_file_info *fi)
{
    if (written <= 0 || !fi || !(fi->flags & (O_SYNC | O_DSYNC)))
        return written;
    int datasync = (fi->flags & O_SYNC) != O_SYNC;
    int rc = fuse_fsync_run(0, datasync, fi, "o_sync");
    if (rc || efs_dcache_trace_on())
        fprintf(stderr, "sync-write ino=%llu bytes=%d datasync=%d rc=%d\n",
                (unsigned long long)efs_file_ino(fi, 0), written, datasync, rc);
    return rc ? rc : written;
}

/* D64: EAGAIN is the answer of a write() on an O_NONBLOCK descriptor alone. A
 * blocking one that got no room and no progress is EIO. The inner sites keep
 * -EAGAIN: K176's ENOSPC and quota mappings read it. */
static int fuse_write_errno(int rc, const struct fuse_file_info *fi)
{
    if (rc == -EBUSY) /* write() has no EBUSY: the refusal of a wait is "not now" */
        rc = -EAGAIN;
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

/* K472: stat() and open() end with EINTR only for a SIGKILL, not for a signal the program handles (SIGCHLD,
 * SIGWINCH), SA_RESTART or not. */
int fuse_req_killed(fuse_req_t req)
{
    return fuse_req_interrupted(req) && sigkill_pending((int)fuse_req_ctx(req)->pid);
}

/* libfuse calls this once for an interrupted request, under that request's lock.
 * Only a pending SIGKILL ends the call's waits: an ordinary signal must not turn
 * a write into an error. The kernel sends no second interrupt for a SIGKILL
 * that follows a handled signal, so from here on every look reads again.
 * The signal is noted for the one wait that others can prolong without end
 * (K208, report_waits_on_epoch). */
static void fuse_call_interrupted(fuse_req_t req, void *rec)
{
    efs_wait_interrupt(rec);
    efs_wait_cancel_ask(rec, sigkill_pending, (int)fuse_req_ctx(req)->pid);
    efs_progress_cancelled(rec);
}

/* chmod(), chown() and utimensat() have no EINTR: their watch does not note the signal, so report_waits_on_epoch,
 * which ends on any noted one, ends only on a SIGKILL there too (K410). */
static void fuse_call_killed(fuse_req_t req, void *rec)
{
    efs_wait_cancel_ask(rec, sigkill_pending, (int)fuse_req_ctx(req)->pid);
    efs_progress_cancelled(rec);
}

/* fuse_interrupt_watch() for them; fuse_interrupt_end() ends it. */
void fuse_kill_watch(void)
{
    if (t_req) {
        fuse_req_interrupt_func(t_req, fuse_call_killed, efs_wait_record());
        efs_wait_killable(1);
    }
}

/* Inside the call's wait scope, no lock held: the callback may run here. */
static void fuse_interrupt_watch(void)
{
    if (t_req) {
        fuse_req_interrupt_func(t_req, fuse_call_interrupted, efs_wait_record());
        efs_wait_killable(1);
    }
}

/* Before that scope is left: unregistering waits out a running callback. */
int fuse_interrupt_end(int rc)
{
    if (t_req) {
        fuse_req_interrupt_func(t_req, NULL, NULL);
        efs_wait_killable(0);
    }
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

static int fills_chunk(size_t size)
{
    uint32_t cs = fuse_chunk_size();
    return cs && size >= cs;
}

/* The parts [*first, *end) a write() of size > 0 bytes at offset >= 0 covers. */
static int write_parts(off_t offset, size_t size, uint32_t cs, uint32_t *first, uint32_t *end)
{
    uint64_t start = (uint64_t)offset;
    if (!cs || start > UINT64_MAX - size || (start + size - 1) / cs >= UINT32_MAX)
        return -EOVERFLOW;
    *first = start / cs;
    *end = (start + size - 1) / cs + 1;
    return 0;
}

/* Exclusive rights read the mark too: fsync() on a record refused for good (D86) sets it in any mode, with a failed
 * upload still out whose end drops the whole part. The shared path asks in shared_write_refresh(). */
static int write_taken_back(efs_ino_t ino, const struct fuse_file_info *fi, off_t offset, size_t size)
{
    uint32_t first, end;
    if (!size || offset < 0 || (fi && (fi->flags & O_APPEND))) /* O_APPEND: efs_client_append_stage_enter */
        return 0;
    int rc = write_parts(offset, size, fuse_chunk_size(), &first, &end);
    if (rc) /* no such part: the store path answers as it did */
        return 0;
    return efs_dcache_taken_back_pending(ino, first, end) ? -EIO : 0;
}

static int shared_write_refresh(efs_ino_t ino, struct fuse_file_info *fi, off_t offset, size_t size,
                                uint64_t *cookie)
{
    /* Only the reservation establishes an append offset. GETATTR here can
     * wait on an undecided or unapplied publication before the reservation
     * gets to check its pin. Append staging refreshes the actual range. */
    if (!size || offset < 0 || (fi && (fi->flags & O_APPEND)))
        return 0;
    uint32_t cs = fuse_chunk_size(), first, end;
    int bad = write_parts(offset, size, cs, &first, &end);
    if (bad)
        return bad;
    /* K236: a failed call's discard takes whole chunks and every REPORT mark of the file. So what an earlier call left
     * unpublished (a failed append keeps its bytes) is published first, or this call stages nothing; and a chunk
     * still held by a failed write's running upload is refused. */
    if (efs_dcache_taken_back_pending(ino, first, end))
        return -EIO;
    int left = efs_append_flush_report("shared-entry", ino); /* a clean file returns at once */
    if (left != EFS_OK)
        return efs_rc_to_errno(left);
    for (uint32_t ci = first; ci < end; ci++) {
        efs_dcache_drop_if_clean(ino, ci);
        efs_rdcache_invalidate(ino, ci);
    }
    if (!offset && size == cs && fi && !(fi->flags & (O_APPEND | O_SYNC | O_DSYNC))) {
        uint8_t absent = 0;
        int rc = efs_client_pull_chunks_range_absent(ino, first, end, &absent);
        if (rc == EFS_OK && absent == 1)
            *cookie = efs_delegation_shared_write_begin(fi);
        return efs_rc_to_errno(rc);
    }
    return efs_rc_to_errno(efs_client_pull_chunks_range(ino, first, end));
}

static int shared_write_publish(efs_ino_t ino, int bytes, uint64_t cookie, int *unknown)
{
    int previous = efs_capture_shared_report;
    efs_capture_shared_report = cookie && (size_t)bytes == fuse_chunk_size();
    efs_last_unknown_report.ino = 0;
    int rc = efs_append_flush_report("shared-write", ino);
    *unknown = rc == EFS_ERR_IO && efs_capture_shared_report && efs_last_unknown_report.cache_seq;
    efs_capture_shared_report = previous;
    return rc == EFS_OK ? bytes : efs_rc_to_errno(rc);
}

/* K236 (D53, D74): the end of a shared-mode write() that staged bytes (rc: the staging's result). It publishes them
 * before it returns. If it returns -1, nothing of the call is published later: what it left in the cache is discarded
 * here, so no later flush sends it, over another mount's later write() or at all. An O_APPEND call also gives its
 * reservation back (append_shared_end), so the other mount's next append lands where this one would have. */
static int shared_write_finish(efs_ino_t ino, struct fuse_file_info *fi, off_t offset, size_t size, int rc,
                               uint64_t cookie, int *unknown)
{
    if (rc > 0)
        rc = shared_write_publish(ino, rc, cookie, unknown);
#if EFS_FAULTS
    if (rc < 0) /* K388: what another call's REPORT can meet, failed and not yet discarded */
        (void)efs_fault_delegation_hold("take-back", ino);
#endif
    uint32_t cs = fuse_chunk_size();
    if (fi && (fi->flags & O_APPEND)) {
        uint64_t off = 0, len = 0;
        if (append_shared_end(rc > 0, &off, &len) && cs && len) {
            struct efs_inode row;
            efs_dcache_take_back(ino, off / cs, (off + len - 1) / cs + 1);
            (void)efs_client_stat_refresh(ino, &row); /* the size the reservation had reflected here */
        }
    } else if (rc < 0 && cs && size && offset >= 0)
        efs_dcache_take_back(ino, (uint64_t)offset / cs, ((uint64_t)offset + size - 1) / cs + 1);
    return rc;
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
    struct efs_delegation_use use = {0};
    if (fills_chunk(size))
        efs_delegation_more_coming(fi);
    /* K392: before this write holds the file: the clearing's metadata barrier waits for every write() that does. */
    int rc = efs_client_rpc_past_deadline() ? 0 :
        fuse_write_remove_privileges(ino, fi, size, offset);
    if (!rc)
        rc = efs_rc_to_errno(efs_delegation_enter(fi, &use));
    if (!rc && efs_client_rpc_past_deadline())
        rc = fuse_write_admission_error("write", "entry-deadline", -EAGAIN, size, offset, fi);
    uint64_t shared_cookie = 0;
    if (rc == 0)
        rc = efs_rc_to_errno(efs_delegation_write_begin(&use));
    if (rc == 0 && use.shared)
        rc = shared_write_refresh(ino, fi, offset, size, &shared_cookie);
    if (rc == 0 && !use.shared)
        rc = write_taken_back(ino, fi, offset, size);
    int staged = rc == 0 && use.shared, listed = staged ? efs_dcache_shared_write_begin(ino) : -1;
    if (staged && listed < 0) /* K236: no cell of the call table came free: nothing is staged */
        staged = 0, rc = -EIO;
    if (staged && fi && (fi->flags & O_APPEND))
        append_shared_begin();
    if (rc == 0)
        rc = efs_fuse_write_run(NULL, buf, size, offset, fi);
    int failed_shared_report = 0;
    if (staged)
        rc = shared_write_finish(ino, fi, offset, size, rc, shared_cookie, &failed_shared_report);
    efs_dcache_shared_write_end(listed);
    efs_delegation_write_end(&use);
    rc = fuse_write_errno(efs_fuse_sync_write_result(rc, fi), fi);
    rc = fuse_interrupt_end(rc);
    if (rc == -EIO && failed_shared_report)
        efs_delegation_flush_unknown(fi, shared_cookie);
    efs_delegation_leave(&use);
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
    struct efs_rw_span span;
    int spanned = fuse_write_span_begin(&span, ino, offset, fuse_buf_size(buf), append);
    int rc = spanned < 0 ? spanned : efs_fuse_write_buf_admitted_run_inner(path, buf, offset, fi);
    if (spanned > 0)
        efs_rw_write_end(&span);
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
    rc = efs_fuse_write_buf_store(buf, size, offset, ino);
    efs_client_unit_end(ino, (uint64_t)offset, size, &writer);
    return rc;
}

/* write_buf's bytes into the dcache or the writeback pool. O_APPEND never comes here
 * (fuse_append_prepared takes it). */
static int efs_fuse_write_buf_store(struct fuse_bufvec *buf, size_t size,
                                    off_t offset, efs_ino_t ino)
{
    int rc = 0;

    /* W15.3: walk the write in pieces of one chunk at most. Each whole chunk is
     * one fuse_buf_copy into a pool buffer the dcache owns (libfuse
     * 3.10.2 reclaims the request buffer at reply, so the slot cannot
     * keep that pointer). fuse_bufvec advances buf->idx/off, so the
     * next piece continues in the request. A partial head or tail is
     * a bounce of its own length. A piece that cannot be stored ends the
     * request: the pieces before it are reported as the count (a short write),
     * and no later piece is tried. */
    uint32_t cs = fuse_chunk_size();
    uint64_t pos = (uint64_t)offset;
    size_t left = size;
    int failed = 0;

    if (!cs)
        return -EIO;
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
            if (store_rc == -EAGAIN) {
                efs_buf_free(chunk, cs);
                failed = 1;
                rc = -EAGAIN;
                break;
            }
            if (store_rc == 0) {
                pos += n;
                left -= n;
                continue;
            }
            /* Store failed; the buffer is still ours. Patch it. */
            int patch_rc = efs_dcache_try_patch(ino, pos, cs, chunk);
            efs_buf_free(chunk, cs);
            if (patch_rc != 0) {
                failed = 1;
                rc = patch_rc == -EAGAIN ? -EAGAIN : -EIO;
                break;
            }
            pos += n;
            left -= n;
            continue;
        }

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
        /* n ends at the chunk's end, so no positive (short) count here: that needs a second chunk. */
        int patch_rc = efs_dcache_try_patch(ino, pos, n, (const uint8_t *)copy);
        if (patch_rc == -EAGAIN || patch_rc == -ENOMEM || patch_rc == -EIO) {
            bounce_release(copy, cap);
            failed = 1;
            rc = patch_rc;
            break;
        }
        if (patch_rc == 0) {
            bounce_release(copy, cap);
        } else {
            rc = efs_wb_enqueue_owned(ino, pos, n, copy, NULL, cap);
            if (rc != 0) {
                failed = 1;
                rc = rc == EFS_ERR_QUOTA ? -ENOSPC : fuse_stat_errno(rc);
                break;
            }
        }
        pos += n;
        left -= n;
    }
    if (failed) {
        /* rc here is a negative POSIX errno, not an EFS verdict. */
        fprintf(stderr, "efs-fuse write_buf: %s (errno=%d) ino=%llu off=%llu len=%zu%s\n",
                strerror(-rc), -rc, (unsigned long long)ino, (unsigned long long)offset, size,
                left < size ? " short write: the stored prefix is the count" : "");
        /* D53: a write() that returns an error has no effect, later either. The pieces before the
         * failing one are in the cache and will be stored, so they are reported: the exact prefix
         * (every piece is one chunk at most, so a refused piece accepted none of its bytes). */
        if (left < size)
            return (int)(size - left);
        return rc;
    }
    efs_dcache_maybe_reclaim();
    return (int)size;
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
    struct efs_delegation_use use = {0};
    if (buf && fills_chunk(fuse_buf_size(buf)))
        efs_delegation_more_coming(fi);
    /* K392: before this write holds the file: the clearing's metadata barrier waits for every write() that does. */
    int rc = efs_client_rpc_past_deadline() ? 0 :
        fuse_write_remove_privileges(ino, fi, buf ? fuse_buf_size(buf) : 0, offset);
#if EFS_FAULTS
    efs_fault_write_hold((efs_ino_t)ino, (uint32_t)(offset >> 20));
#endif
    if (!rc)
        rc = efs_rc_to_errno(efs_delegation_enter(fi, &use));
    if (!rc && efs_client_rpc_past_deadline())
        rc = fuse_write_admission_error("write_buf", "entry-deadline", -EAGAIN, buf ? fuse_buf_size(buf) : 0, offset, fi);
    uint64_t shared_cookie = 0;
    if (rc == 0)
        rc = efs_rc_to_errno(efs_delegation_write_begin(&use));
    if (rc == 0 && use.shared)
        rc = shared_write_refresh(ino, fi, offset, buf ? fuse_buf_size(buf) : 0, &shared_cookie);
    if (rc == 0 && !use.shared)
        rc = write_taken_back(ino, fi, offset, buf ? fuse_buf_size(buf) : 0);
    int staged = rc == 0 && use.shared, listed = staged ? efs_dcache_shared_write_begin(ino) : -1;
    if (staged && listed < 0) /* K236: no cell of the call table came free: nothing is staged */
        staged = 0, rc = -EIO;
    if (staged && fi && (fi->flags & O_APPEND))
        append_shared_begin();
    if (rc == 0)
        rc = efs_fuse_write_buf_run(NULL, buf, offset, fi);
    int failed_shared_report = 0;
    if (staged)
        rc = shared_write_finish(ino, fi, offset, buf ? fuse_buf_size(buf) : 0, rc, shared_cookie,
                                 &failed_shared_report);
    efs_dcache_shared_write_end(listed);
    efs_delegation_write_end(&use);
    rc = fuse_write_errno(efs_fuse_sync_write_result(rc, fi), fi);
    rc = fuse_interrupt_end(rc);
    if (rc == -EIO && failed_shared_report)
        efs_delegation_flush_unknown(fi, shared_cookie);
    efs_delegation_leave(&use);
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
    /* K398: the proof may have come from the old members while the fence arrived. */
    if (rc == EFS_OK && efs_client_other_cluster())
        rc = EFS_ERR_FENCED;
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
    (void)efs_delegation_flush_begin(fi); /* supersedes any earlier close witness */
    int rc = fuse_interrupt_end(fuse_fsync_run(ino, isdatasync, fi, "fsync"));
    efs_wait_scope_leave(&scope);
    return rc;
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
    struct efs_wait_scope probe_scope = {0};
    int prior_io = !was_stalled && efs_delegation_shared_write_failed(fi, &probe_scope);
    uint64_t cookie = efs_delegation_flush_begin(fi);
    efs_last_unknown_report.ino = 0;
    int rc = prior_io ? EFS_ERR_IO : efs_append_flush_report("close", file);
    efs_wait_scope_leave(&probe_scope);
    int report_rc = rc, writeback;
    rc = efs_file_sync_error_detail(fi, file, was_stalled, rc, &writeback);
    if (rc != EFS_OK) {
        if (cookie && report_rc == EFS_ERR_IO && !writeback && !was_stalled)
            efs_delegation_flush_unknown(fi, cookie);
        /* G5: which stage failed: the flush+REPORT (report-loop and
         * report-resolve name it) or a stalled write-back (wb). */
        fprintf(stderr, "flush-meta stage=%s ino=%llu report_rc=%d rc=%d stalled=%d\n",
                report_rc != EFS_OK ? "report" : "writeback", (unsigned long long)file,
                report_rc, rc, was_stalled);
        efs_fuse_log_err("flush-meta", rc, ino, 0, 0, NULL);
        if (rc != EFS_ERR_QUOTA)
            return -EIO; /* a stalled publication fails every descriptor's close() (D27) */
        /* K285: a flush refused for room is the writer's error: its fsync() and close() report it for as long
         * as the flush is refused. A read-only descriptor wrote nothing: close it. */
        struct efs_file_handle *h = efs_file_handle(fi);
        if (!h || !h->read_only)
            return -ENOSPC;
    }
    /* FLUSH also runs when one dup/fork copy is closed. Flock belongs to
     * the open file description; only RELEASE's flock_release flag permits
     * dropping it. Releasing here lets a child close its inherited copy and
     * silently unlock the descriptor its parent still holds. */
    /* K398: a close() already running when the fence came. */
    return efs_client_other_cluster() ? -EIO : 0;
}
