#include "delegation.h"
#include "attr_wait.h"
#include "efs/metrics.h"
#include "efs/condclock.h"
/* efs-fuse: mutation-gated operation wrappers, the operation table, destroy, startup and main. */
#include "fuse_internal.h"
#include "efs/busy_pace.h"
#include "support.h"
#include "find_res.h"
#include "open.h"
#include "writeback.h"
#include "append.h"
#include "release.h"
#include "plock_init.h"
#include "ll_run.h"
#include "lookup.h"
#include "../stop_control.h"
#include "../put_phase.h"
#include <dlfcn.h>
#include <errno.h>
#include <poll.h>
#include <pthread.h>

/* K517: a stopping client's replies go through the one errno mapping too; nothing waited, so ms=0. */
#define fuse_reply_err(req, err) ll_reply_err(req, err, __func__, 0)

#ifdef EFS_TABLE_CHECK
#include <sys/syscall.h>
/* K224: does this thread hold idx_mu? glibc keeps the owner's thread id in the mutex. */
static int idx_mu_held(void)
{
    static __thread int tid;
    if (!tid)
        tid = (int)syscall(SYS_gettid);
    return __atomic_load_n(&g_client.idx_mu.__data.__owner, __ATOMIC_RELAXED) == tid;
}
#endif

/* Canonical absolute mountpoint, set once in main and logged at startup. */
static char g_mountpoint[EFS_MAX_PATH] = "/";

/* Nonzero once a clean unmount failed to flush, report, settle or revoke:
 * efs-fuse then exits 1, never reporting a clean completion (D42). The
 * first reason goes into the stop record. */
static int g_unmount_unclean;
static char g_unclean_reason[384]; /* K453: the session end reason is up to 320 bytes and its tail is the fence command */

static char g_drain_gave_up[256]; /* K190 piece C: why the unmount drain gave up, said after the last REPORT */
static uint64_t g_drain_chunks_left; /* chunks the drain gave up on, never PUT; the shutdown does not put them */

static int g_unclean_other; /* K431: an unclean reason other than the two a force-discard of a fenced session accepts: the unsettled put tickets and the unstored data it names */

static int g_unclean_lost; /* K431: the accepted reasons that name unstored writes */

static void unmount_unclean(const char *reason)
{
    if (reason && (!strncmp(reason, "put settle rc=", 14) || !strcmp(reason, "data not stored at unmount")))
        g_unclean_lost = 1;
    if (!reason || (strncmp(reason, "put settle rc=", 14) && strcmp(reason, "data not stored at unmount")))
        g_unclean_other = 1;
    if (!g_unmount_unclean && reason && *reason)
        snprintf(g_unclean_reason, sizeof(g_unclean_reason), "%s", reason);
    g_unmount_unclean = 1;
}

/* K566: libfuse calls perror() when a read of /dev/fuse fails, in a worker its loop may cancel, and glibc's perror()
 * keeps stderr locked for good when it is cancelled: the unmount then hung before its flush. This one, which libfuse
 * binds to because the program defines it, ends its line first. */
void perror(const char *s)
{
    int err = errno, was;
    pthread_setcancelstate(PTHREAD_CANCEL_DISABLE, &was);
    errno = err;
    fprintf(stderr, "%s%s%m\n", s && *s ? s : "", s && *s ? ": " : "");
    pthread_setcancelstate(was, NULL);
    errno = err;
}

/* K444 (D64: the wait itself is unchanged): what the unmount drain is waiting for, said once when the wait starts and
 * once on each change of the reason; no timer line. 0 = not waiting. */
static int drain_wait_reason(int rc)
{
    switch (rc) {
    case EFS_OK: return 0;
    case EFS_ERR_NOT_PRIMARY: case EFS_ERR_NO_QUORUM: case EFS_ERR_UNFORMED: return 1;
    case EFS_ERR_NET: return 2;
    case EFS_ERR_BUSY: return 3;
    default: return 4;
    }
}

static void drain_wait_say(int *last, int drc, int mrc)
{
    static const char *const what[] = {NULL, "a metadata leader (none elected)", "a metadata leader (no member answered)",
                                       "a metadata leader (busy: rebuilding or not yet elected)", "the members"};
    int now = drain_wait_reason(drc != EFS_OK ? drc : mrc);
    if (now == *last)
        return;
    if (now)
        fprintf(stderr, "efs-fuse: unmount: drain waiting for %s (data rc=%d, metadata rc=%d)\n", what[now], drc, mrc);
    else
        fprintf(stderr, "efs-fuse: unmount: drain: the members answered; draining\n");
    *last = now;
}

#if EFS_FAULTS
/* rdma.c's counters; weak: a partly faulted client links a plain rdma.o, which has none. */
void efs_rdma_fault_sends(uint64_t *held, uint64_t *copied) __attribute__((weak));
#endif
static void efs_fuse_destroy(void *userdata)
{
    (void)userdata;
    efs_delegation_stop_callbacks();
    efs_stop_detach();
    lookup_pin_drop_all();
    efs_client_set_stop_observer(efs_stop_phase);
    efs_stop_phase("flushing", 0, 0);
    fuse_pressure_stop();
    int discarded_on_unmount = 0;
    int wrc = efs_wb_sync();
    if (wrc != EFS_OK) {
        char why[96];
        fprintf(stderr, "efs-fuse: unmount: data flush incomplete (writeback=%d)\n", wrc);
        snprintf(why, sizeof(why), "data flush writeback=%d", wrc);
        unmount_unclean(why);
    }
    /* Counted before the stop: after it the pool says 0 (writeback.h). */
    int wb_left = efs_wb_pending(0);
    efs_wb_stop();
    /* Drain the dirty set before efs_client_shutdown frees the table.
     *
     * One forced report is not enough. efs_client_report_dirty gives up on a
     * shard after 4 attempts (~750 ms total) while its owner answers BUSY,
     * which is exactly what an owner does while it is rebuilding a shard --
     * something every node does briefly after a fresh mkfs, and again
     * whenever a joiner catches up. On give-up the records are merged back
     * into the in-memory table, and shutdown then frees it, so the writes
     * were lost with no error and no log line: files came back after the
     * remount with the correct size and all-zero contents.
     *
     * The BUSY window is short (seconds) and self-healing, so retry until the
     * report succeeds. If it still will not drain, say so -- an unmount that
     * silently discards acknowledged writes is worse than a noisy one.
     *
     * K90: every attempt first PUTs what is still dirty, new partial chunks
     * included: a chunk of a W77 unit whose PUT was refused at fsync or close
     * holds its whole unit, its writers are gone, and nothing else retries
     * it (reclaim flushes skip chunks without a base). If the member has room
     * again the chunk lands and the unit publishes. QUOTA is a decision, not
     * a BUSY window: the chunks are named and given up, what is complete is
     * reported once more, and the stop ends unclean without waiting. */
    {
        /* K190 piece C: the unmount keeps draining while files leave the dirty set and gives up 30 s after the last
         * one did, whatever a REPORT returned: a whole-mount REPORT that skipped files in other REPORTs' hands
         * returns OK too. It waits on the REPORTs' slots, not on a clock. */
        const uint64_t drain_ms = 30000, retry_ms = 200;
        struct efs_drain_wait dw = {0};
        uint64_t data_left = 0;
        int said = 0;
        int drc, mrc;
        for (uint64_t attempt = 1;; attempt++) {
            efs_stop_phase("draining", attempt, 0);
            /* A wait scope, as fsync() has: the attempt ends one no-progress budget after the last record the store
             * acknowledged, not after a fixed 8 s that a slow but healthy store passes (D64). */
            struct efs_wait_scope scope;
            efs_wait_scope_enter(&scope, 0);
            efs_buf_drain_enter();
            drc = efs_dcache_drain_pending();
            efs_buf_drain_leave();
            mrc = drc == EFS_ERR_QUOTA ? EFS_OK : efs_client_note_meta_change(1);
            efs_wait_scope_leave(&scope);
            if (drc == EFS_ERR_QUOTA)
                break;
            if (mrc == EFS_ERR_QUOTA) {
                drc = mrc;
                break;
            }
            /* A fenced session can never publish again (K5/I23): waiting
             * would only delay the unmount. Report the loss once. */
            if (mrc == EFS_ERR_FENCED || efs_client_session_fenced()) {
                fprintf(stderr, "efs-fuse: mount session fenced; the unstored "
                                "writes are discarded\n");
                drc = mrc = EFS_OK;
                break;
            }
            drain_wait_say(&said, drc, mrc);
            data_left = efs_dcache_pending_records(NULL);
            int w = efs_client_drain_wait(&dw, data_left, drc != EFS_OK || mrc != EFS_OK, drain_ms, retry_ms);
            if (w == EFS_OK) {
                drc = mrc = EFS_OK;
                break;
            }
            if (w == EFS_ERR_BUSY) {
                if (drc == EFS_OK && mrc == EFS_OK)
                    mrc = EFS_ERR_BUSY; /* the files, not a call, did not go */
                break;
            }
        }
        if (drc == EFS_ERR_QUOTA) {
            efs_dcache_discard_dirty("unmount-enospc");
            discarded_on_unmount = 1;
            (void)efs_client_note_meta_change(1);
            (void)efs_dcache_pending_records("unmount-enospc");
            fprintf(stderr, "efs-fuse: unmount: ENOSPC: a member is out of space; "
                            "the chunks named by force-discard are gone, and no "
                            "file's size passes the first of them\n");
            unmount_unclean("ENOSPC: refused chunks given up");
        } else if (drc != EFS_OK || mrc != EFS_OK) {
            /* Said once, after the shutdown's own last REPORT (below), with what it left. The stop is unclean only if
             * something is still not stored then. */
            g_drain_chunks_left = drc != EFS_OK ? data_left : 0;
            snprintf(g_drain_gave_up, sizeof(g_drain_gave_up),
                     "no progress for %llu s: data rc=%d (%llu chunks not put), metadata rc=%d (%llu files not published)",
                     (unsigned long long)(drain_ms / 1000), drc, (unsigned long long)data_left, mrc,
                     (unsigned long long)dw.files);
        }
    }
    /* K90 explicitly gave up the named chunks during FUSE destruction.
     * The mount still exits unclean. Surrender each retained FileID only
     * after its ordinary quiesce, remaining publication and pin checks. */
    if ((!g_unmount_unclean || discarded_on_unmount) &&
        !g_drain_gave_up[0] && !efs_client_session_fenced() &&
        efs_delegation_surrender_all() != EFS_OK) {
        /* K431: an idle fenced mount learns of the fence only from this first RPC. Re-read it: a force-discarded
         * fenced session cannot surrender, and that is part of what the operator asked for. */
        int other = g_unclean_other;
        unmount_unclean("file delegation surrender incomplete");
        if (efs_stop_force_discarded() && efs_client_session_fenced())
            g_unclean_other = other;
    }
    find_res_clear();
    efs_open_retry_stop();
    /* Diagnostic only, not unclean: efs_wb_stop finished those jobs (their
     * failures are the sticky error above) and the session revoke in
     * efs_client_shutdown deletes this mount's leases, retained CLOSEs
     * included; its rc decides the stop. Same retained-releases and
     * wb-pending counts as stop-refused, which also prints the return codes
     * and counters that refused. */
    unsigned retained = efs_open_retained();
    if (retained || wb_left)
        fprintf(stderr, "efs-fuse: unmount: left to the stop (retained-releases=%u "
                "wb-pending=%d)\n", retained, wb_left);
    efs_client_view_stop();
    int srv = efs_client_shutdown();
#if EFS_FAULTS
    if (efs_rdma_fault_sends) {
        uint64_t held, copied;
        efs_rdma_fault_sends(&held, &copied);
        fprintf(stderr, "efs-fuse: fault: RDMA fragment sends without copy=%llu copied=%llu\n",
                (unsigned long long)held, (unsigned long long)copied);
    }
#endif
    /* K372 ruling: queued creates are dropped only once the revoke fenced the members; otherwise the unmount is unclean. */
    if (efs_pending_create_finish(srv == EFS_OK))
        unmount_unclean("creates still unsealed at unmount");
    /* One statement of what is lost, and the exit status follows it: files the last REPORT left in the table,
     * metadata it did not publish, chunks the drain never PUT. A gave-up drain whose last REPORT stored the rest is
     * not a loss. */
    uint64_t unstored = efs_client_shutdown_unstored();
    int meta = efs_client_shutdown_meta_unstored();
    if (unstored || meta || g_drain_chunks_left) {
        char what[160] = "";
        size_t at = 0;
        if (unstored)
            at += (size_t)snprintf(what + at, sizeof(what) - at, "%llu files not stored after the last REPORT",
                                   (unsigned long long)unstored);
        if (g_drain_chunks_left)
            at += (size_t)snprintf(what + at, sizeof(what) - at, "%s%llu chunks never put", at ? ", " : "",
                                   (unsigned long long)g_drain_chunks_left);
        if (meta)
            (void)snprintf(what + at, sizeof(what) - at, "%smetadata not published", at ? ", " : "");
        fprintf(stderr, "efs-fuse: UNMOUNT DATA LOSS: %s (%s); the unstored writes are gone, whether or not fsync() or close() "
                "already answered an error for them\n", what,
                g_drain_gave_up[0] ? g_drain_gave_up : "the shutdown REPORT failed");
        unmount_unclean("data not stored at unmount");
    } else if (g_drain_gave_up[0]) {
        fprintf(stderr, "efs-fuse: unmount: the drain gave up (%s); the last REPORT stored what was left\n",
                g_drain_gave_up);
    }
    if (srv != EFS_OK)
        unmount_unclean(efs_client_shutdown_reason());
}
/* Low-level (inode-based) FUSE ops. Timeouts stay 0 (Part C later). */
static void ll_setattr(fuse_req_t req, fuse_ino_t ino, struct stat *attr,
                       int to_set, struct fuse_file_info *fi)
{
    if (!efs_stop_mutation_enter()) {
        /* a stopping client refuses new mutations: ftruncate(), chmod() and utimensat() have EIO, not EBUSY */
        fuse_reply_err(req, EIO);
        return;
    }
    ll_setattr_run(req, ino, attr, to_set, fi);
    efs_stop_mutation_leave();
}

static void ll_mkdir(fuse_req_t req, fuse_ino_t parent, const char *name,
                     mode_t mode)
{
    if (!efs_stop_mutation_enter()) {
        fuse_reply_err(req, EBUSY);
        return;
    }
    ll_mkdir_run(req, parent, name, mode);
    efs_stop_mutation_leave();
}

static void ll_unlink(fuse_req_t req, fuse_ino_t parent, const char *name)
{
    if (!efs_stop_mutation_enter()) {
        fuse_reply_err(req, EBUSY);
        return;
    }
    ll_unlink_run(req, parent, name);
    efs_stop_mutation_leave();
}

static void ll_rmdir(fuse_req_t req, fuse_ino_t parent, const char *name)
{
    if (!efs_stop_mutation_enter()) {
        fuse_reply_err(req, EBUSY);
        return;
    }
    ll_rmdir_run(req, parent, name);
    efs_stop_mutation_leave();
}

static void ll_symlink(fuse_req_t req, const char *link, fuse_ino_t parent,
                       const char *name)
{
    if (!efs_stop_mutation_enter()) {
        fuse_reply_err(req, EBUSY);
        return;
    }
    uint64_t previous=efs_client_rpc_deadline_ms();
    uint64_t deadline=stats_now_ms()+30000;
    if(previous && previous<deadline)deadline=previous;
    efs_client_rpc_set_deadline_ms(deadline);
    ll_symlink_run(req, link, parent, name);
    efs_client_rpc_set_deadline_ms(previous);
    efs_stop_mutation_leave();
}

static void ll_rename(fuse_req_t req, fuse_ino_t parent, const char *name,
                      fuse_ino_t newparent, const char *newname,
                      unsigned int flags)
{
    if (!efs_stop_mutation_enter()) {
        fuse_reply_err(req, EBUSY);
        return;
    }
    ll_rename_run(req, parent, name, newparent, newname, flags);
    efs_stop_mutation_leave();
}

static void ll_link(fuse_req_t req, fuse_ino_t ino, fuse_ino_t newparent,
                    const char *newname)
{
    if (!efs_stop_mutation_enter()) {
        fuse_reply_err(req, EBUSY);
        return;
    }
    ll_link_run(req, ino, newparent, newname);
    efs_stop_mutation_leave();
}

void efs_stop_open_pending(int holding)
{
    efs_stop_pending_open(holding);
}

static void ll_open(fuse_req_t req, fuse_ino_t ino, struct fuse_file_info *fi)
{
    if (!efs_stop_mutation_enter()) {
        fuse_reply_err(req, EBUSY);
        return;
    }
    efs_client_map_opened((efs_ino_t)ino);
    ll_open_run(req, ino, fi);
    efs_stop_mutation_leave();
}

static void ll_write(fuse_req_t req, fuse_ino_t ino, const char *buf,
                     size_t size, off_t off, struct fuse_file_info *fi)
{
    EFS_METRIC_SCOPE(EM_FUSE_WRITE);
    if (!efs_stop_mutation_enter()) {
        /* a stopping client refuses new mutations; write() and close() have no EBUSY, and ENOTCONN is a
         * socket error, not listed for a regular file: EIO */
        fuse_reply_err(req, EIO);
        return;
    }
    ll_write_run(req, ino, buf, size, off, fi);
    efs_stop_mutation_leave();
}

static void ll_write_buf(fuse_req_t req, fuse_ino_t ino, struct fuse_bufvec *bufv,
                         off_t off, struct fuse_file_info *fi)
{
    EFS_METRIC_SCOPE(EM_FUSE_WRITE);
    if (!efs_stop_mutation_enter()) {
        /* a stopping client refuses new mutations; write() and close() have no EBUSY, and ENOTCONN is a
         * socket error, not listed for a regular file: EIO */
        fuse_reply_err(req, EIO);
        return;
    }
    ll_write_buf_run(req, ino, bufv, off, fi);
    efs_stop_mutation_leave();
}

static void ll_flush(fuse_req_t req, fuse_ino_t ino, struct fuse_file_info *fi)
{
    if (!efs_stop_mutation_enter()) {
        /* A stopping client refuses new mutations: close() returns 0 for every descriptor here. FUSE_FLUSH carries no open
         * flags (libfuse _do_flush leaves fi->flags 0), so the access mode cannot be told apart at this point. It is safe:
         * the stop itself drains the unstored bytes first and reports a drain that fails (non-zero exit, UNMOUNT DATA
         * LOSS or the force-discard REPORT line: K431, K234), and a close() after the client has ended is ENOTCONN
         * (tests/test_k441_stop_close.py). */
        fuse_reply_err(req, 0);
        return;
    }
    ll_flush_run(req, ino, fi);
    efs_stop_mutation_leave();
}

static void ll_fsync(fuse_req_t req, fuse_ino_t ino, int datasync,
                     struct fuse_file_info *fi)
{
    EFS_METRIC_SCOPE(EM_FUSE_FSYNC);
    if (!efs_stop_mutation_enter()) {
        /* a stopping client refuses new mutations: fsync() has no EBUSY; EIO is its answer for data that is not stored */
        fuse_reply_err(req, EIO);
        return;
    }
    ll_fsync_run(req, ino, datasync, fi);
    efs_stop_mutation_leave();
}

static void ll_fallocate(fuse_req_t req, fuse_ino_t ino, int mode, off_t offset,
                         off_t length, struct fuse_file_info *fi)
{
    if (!efs_stop_mutation_enter()) {
        /* a stopping client refuses new mutations: posix_fallocate() has no EBUSY; EIO */
        fuse_reply_err(req, EIO);
        return;
    }
    ll_fallocate_run(req, ino, mode, offset, length, fi);
    efs_stop_mutation_leave();
}

static void ll_mknod(fuse_req_t req, fuse_ino_t parent, const char *name,
                     mode_t mode, dev_t rdev)
{
    if (!efs_stop_mutation_enter()) {
        fuse_reply_err(req, EBUSY);
        return;
    }
    ll_mknod_run(req, parent, name, mode, rdev);
    efs_stop_mutation_leave();
}

static void ll_create(fuse_req_t req, fuse_ino_t parent, const char *name,
                      mode_t mode, struct fuse_file_info *fi)
{
    if (!efs_stop_mutation_enter()) {
        fuse_reply_err(req, EBUSY);
        return;
    }
    uint64_t previous=efs_client_rpc_deadline_ms();
    uint64_t deadline=stats_now_ms()+30000;
    if(previous && previous<deadline)deadline=previous;
    efs_client_rpc_set_deadline_ms(deadline);
    ll_create_run(req, parent, name, mode, fi);
    efs_client_rpc_set_deadline_ms(previous);
    efs_stop_mutation_leave();
}

static void ll_setxattr(fuse_req_t req, fuse_ino_t ino, const char *name,
                        const char *value, size_t size, int flags)
{
    if (!efs_stop_mutation_enter()) {
        fuse_reply_err(req, EBUSY);
        return;
    }
    ll_setxattr_run(req, ino, name, value, size, flags);
    efs_stop_mutation_leave();
}

static void ll_removexattr(fuse_req_t req, fuse_ino_t ino, const char *name)
{
    if (!efs_stop_mutation_enter()) {
        fuse_reply_err(req, EBUSY);
        return;
    }
    ll_removexattr_run(req, ino, name);
    efs_stop_mutation_leave();
}

/* K483. libfuse joins workers that are in a callback before its loop
 * returns. Count exactly those callbacks, including reads outside the stop
 * gate. A parked reply handed to another thread no longer holds a worker. */
static unsigned active_callbacks;

#define COUNT_CALL(op, params, args)                                      \
    static void counted_##op params                                       \
    {                                                                     \
        __atomic_add_fetch(&active_callbacks, 1, __ATOMIC_RELAXED);       \
        ll_##op args;                                                     \
        __atomic_sub_fetch(&active_callbacks, 1, __ATOMIC_RELAXED);       \
    }

COUNT_CALL(lookup, (fuse_req_t req, fuse_ino_t parent, const char *name),
           (req, parent, name))
COUNT_CALL(forget, (fuse_req_t req, fuse_ino_t ino, uint64_t nlookup),
           (req, ino, nlookup))
COUNT_CALL(forget_multi, (fuse_req_t req, size_t count, struct fuse_forget_data *forgets),
           (req, count, forgets))
COUNT_CALL(getattr, (fuse_req_t req, fuse_ino_t ino, struct fuse_file_info *fi),
           (req, ino, fi))
COUNT_CALL(setattr, (fuse_req_t req, fuse_ino_t ino, struct stat *attr, int to_set, struct fuse_file_info *fi),
           (req, ino, attr, to_set, fi))
COUNT_CALL(readlink, (fuse_req_t req, fuse_ino_t ino),
           (req, ino))
COUNT_CALL(mknod, (fuse_req_t req, fuse_ino_t parent, const char *name, mode_t mode, dev_t rdev),
           (req, parent, name, mode, rdev))
COUNT_CALL(mkdir, (fuse_req_t req, fuse_ino_t parent, const char *name, mode_t mode),
           (req, parent, name, mode))
COUNT_CALL(unlink, (fuse_req_t req, fuse_ino_t parent, const char *name),
           (req, parent, name))
COUNT_CALL(rmdir, (fuse_req_t req, fuse_ino_t parent, const char *name),
           (req, parent, name))
COUNT_CALL(symlink, (fuse_req_t req, const char *link, fuse_ino_t parent, const char *name),
           (req, link, parent, name))
COUNT_CALL(rename, (fuse_req_t req, fuse_ino_t parent, const char *name, fuse_ino_t newparent, const char *newname, unsigned int flags),
           (req, parent, name, newparent, newname, flags))
COUNT_CALL(link, (fuse_req_t req, fuse_ino_t ino, fuse_ino_t newparent, const char *newname),
           (req, ino, newparent, newname))
COUNT_CALL(open, (fuse_req_t req, fuse_ino_t ino, struct fuse_file_info *fi),
           (req, ino, fi))
COUNT_CALL(read, (fuse_req_t req, fuse_ino_t ino, size_t size, off_t off, struct fuse_file_info *fi),
           (req, ino, size, off, fi))
COUNT_CALL(write, (fuse_req_t req, fuse_ino_t ino, const char *buf, size_t size, off_t off, struct fuse_file_info *fi),
           (req, ino, buf, size, off, fi))
COUNT_CALL(write_buf, (fuse_req_t req, fuse_ino_t ino, struct fuse_bufvec *bufv, off_t off, struct fuse_file_info *fi),
           (req, ino, bufv, off, fi))
COUNT_CALL(flush, (fuse_req_t req, fuse_ino_t ino, struct fuse_file_info *fi),
           (req, ino, fi))
COUNT_CALL(release, (fuse_req_t req, fuse_ino_t ino, struct fuse_file_info *fi),
           (req, ino, fi))
COUNT_CALL(fsync, (fuse_req_t req, fuse_ino_t ino, int datasync, struct fuse_file_info *fi),
           (req, ino, datasync, fi))
COUNT_CALL(fallocate, (fuse_req_t req, fuse_ino_t ino, int mode, off_t offset, off_t length, struct fuse_file_info *fi),
           (req, ino, mode, offset, length, fi))
COUNT_CALL(opendir, (fuse_req_t req, fuse_ino_t ino, struct fuse_file_info *fi),
           (req, ino, fi))
COUNT_CALL(readdir, (fuse_req_t req, fuse_ino_t ino, size_t size, off_t off, struct fuse_file_info *fi),
           (req, ino, size, off, fi))
COUNT_CALL(releasedir, (fuse_req_t req, fuse_ino_t ino, struct fuse_file_info *fi),
           (req, ino, fi))
COUNT_CALL(statfs, (fuse_req_t req, fuse_ino_t ino),
           (req, ino))
COUNT_CALL(access, (fuse_req_t req, fuse_ino_t ino, int mask),
           (req, ino, mask))
COUNT_CALL(create, (fuse_req_t req, fuse_ino_t parent, const char *name, mode_t mode, struct fuse_file_info *fi),
           (req, parent, name, mode, fi))
COUNT_CALL(getlk, (fuse_req_t req, fuse_ino_t ino, struct fuse_file_info *fi, struct flock *lock),
           (req, ino, fi, lock))
COUNT_CALL(setlk, (fuse_req_t req, fuse_ino_t ino, struct fuse_file_info *fi, struct flock *lock, int sleep),
           (req, ino, fi, lock, sleep))
COUNT_CALL(flock, (fuse_req_t req, fuse_ino_t ino, struct fuse_file_info *fi, int op),
           (req, ino, fi, op))
COUNT_CALL(lseek, (fuse_req_t req, fuse_ino_t ino, off_t off, int whence, struct fuse_file_info *fi),
           (req, ino, off, whence, fi))
COUNT_CALL(setxattr, (fuse_req_t req, fuse_ino_t ino, const char *name, const char *value, size_t size, int flags),
           (req, ino, name, value, size, flags))
COUNT_CALL(getxattr, (fuse_req_t req, fuse_ino_t ino, const char *name, size_t size),
           (req, ino, name, size))
COUNT_CALL(listxattr, (fuse_req_t req, fuse_ino_t ino, size_t size),
           (req, ino, size))
COUNT_CALL(removexattr, (fuse_req_t req, fuse_ino_t ino, const char *name),
           (req, ino, name))
#undef COUNT_CALL

struct loop_watch {
    struct fuse_session *session;
    pthread_mutex_t mu;
    pthread_cond_t cv;
    int done;
};

/* Observe libfuse's exit flag without replacing its signal handlers. The
 * condition wakes the observer on normal return, even on an idle mount. */
static void *watch_loop_exit(void *arg)
{
    struct loop_watch *w = arg;
    pthread_mutex_lock(&w->mu);
    while (!w->done) {
        if (fuse_session_exited(w->session)) {
            unsigned calls = __atomic_load_n(&active_callbacks, __ATOMIC_RELAXED);
            if (calls) {
                pthread_mutex_unlock(&w->mu);
                fprintf(stderr, "efs-fuse: unmount: waiting for %u active FUSE call%s\n",
                        calls, calls == 1 ? "" : "s");
                return NULL;
            }
        }
        struct timespec until;
        efs_cond_deadline_us(&until, 20000);
        int rc = pthread_cond_timedwait(&w->cv, &w->mu, &until);
        if (rc && rc != ETIMEDOUT)
            break;
    }
    pthread_mutex_unlock(&w->mu);
    return NULL;
}

static const struct fuse_lowlevel_ops efs_ll_ops = {
    .init = efs_fuse_init,
    .destroy = efs_fuse_destroy,
    .lookup = counted_lookup,
    .forget = counted_forget,
    .forget_multi = counted_forget_multi,
    .getattr = counted_getattr,
    .setattr = counted_setattr,
    .readlink = counted_readlink,
    .mknod = counted_mknod,
    .mkdir = counted_mkdir,
    .unlink = counted_unlink,
    .rmdir = counted_rmdir,
    .symlink = counted_symlink,
    .rename = counted_rename,
    .link = counted_link,
    .open = counted_open,
    .read = counted_read,
    .write = counted_write,
    .write_buf = counted_write_buf,
    .flush = counted_flush,
    .release = counted_release,
    .fsync = counted_fsync,
    .fallocate = counted_fallocate,
    .opendir = counted_opendir,
    .readdir = counted_readdir,
    .releasedir = counted_releasedir,
    .statfs = counted_statfs,
    .access = counted_access,
    .create = counted_create,
    .getlk = counted_getlk,
    .setlk = counted_setlk,
    .flock = counted_flock,
    .lseek = counted_lseek,
    .setxattr = counted_setxattr,
    .getxattr = counted_getxattr,
    .listxattr = counted_listxattr,
    .removexattr = counted_removexattr,
};

static int parse_addr(const char *str, char *host, size_t host_len, uint16_t *port)
{
    return efs_parse_host_port(str, host, host_len, port);
}

/* Pin the client to the HCA's NUMA node: CPU affinity for every thread
 * created after this call (sched_setaffinity on the main thread is
 * inherited) and MPOL_PREFERRED for the heap, so the write/read paths'
 * buffer pool, rdcache and RDMA pool live beside the HCA.
 *
 * Why (Oct 1 2026, fstor007, 2 sockets / 8 nodes, HCA on node 2): a 20 GiB
 * 1 MiB dd wrote 21.2 s unpinned and 18.0 s pinned (1.0 → 1.2 GB/s; the
 * FUSE thread's fuse_buf_copy into a cold remote-node pool buffer was
 * 0.3 ms/MiB), and the cold read went 10.4 s → 6.2 s (2.1 → 3.5 GB/s). On a
 * single-node host (fcstor) sysfs reports node -1 or 0 and this is a
 * no-op. EFS_NUMA_NODE=none disables it; =N forces node N. */
#ifndef MPOL_PREFERRED
#define MPOL_PREFERRED 1
#endif
static void numa_pin_startup(const char *host, uint16_t port)
{
    const char *env = getenv("EFS_NUMA_NODE");
    int node = -1;
    char hca[64] = "env";
    if (env && (strcmp(env, "none") == 0 || strcmp(env, "-1") == 0))
        return;
    if (env && *env && strcmp(env, "auto") != 0)
        node = atoi(env);
    else
        node = efs_rdma_numa_node_for_host(host, port, hca, sizeof(hca));
    if (node >= 0)
        efs_setting_u64("EFS_NUMA_NODE", (unsigned)node);
    if (node < 0)
        return;
    char path[128], buf[4096];
    snprintf(path, sizeof(path), "/sys/devices/system/node/node%d/cpulist",
             node);
    FILE *f = fopen(path, "r");
    if (!f || !fgets(buf, sizeof(buf), f)) {
        if (f)
            fclose(f);
        return;
    }
    fclose(f);
    cpu_set_t set;
    CPU_ZERO(&set);
    int ncpu = 0;
    for (char *p = buf; *p && *p != '\n';) {
        char *end;
        long a = strtol(p, &end, 10), b = a;
        if (end == p)
            break;
        if (*end == '-')
            b = strtol(end + 1, &end, 10);
        for (long c = a; c <= b && c < CPU_SETSIZE; c++) {
            CPU_SET((int)c, &set);
            ncpu++;
        }
        p = (*end == ',') ? end + 1 : end;
    }
    if (ncpu == 0 || sched_setaffinity(0, sizeof(set), &set) != 0)
        return;
    unsigned long mask[2] = {0, 0};
    if (node < 128)
        mask[node / 64] |= 1UL << (node % 64);
    long mrc = syscall(SYS_set_mempolicy, MPOL_PREFERRED, mask, 128);
    fprintf(stderr, "efs: numa pin node=%d cpus=%d (hca %s) mempolicy=%s\n",
            node, ncpu, hca, mrc == 0 ? "preferred" : strerror(errno));
}

static pid_t g_perf_pid = -1;
static int g_perf_want;           /* --perf given; start after the fork */
static char g_perf_path[512];

/* --strace: `strace -f -tt -T -o <path> -p <pid>` on the daemon. ptrace
 * stops every syscall of every thread, so this is for one client and a
 * wall question (where did an fsync's 8 s go), never for a bandwidth
 * number. Needs kernel.yama.ptrace_scope=0 (runtime on the test hosts).
 * EFS_STRACE_EXPR narrows it, e.g. "trace=fsync,writev,recvfrom,futex"
 * (passed as -e). */
static pid_t g_strace_pid = -1;
static int g_strace_want;         /* --strace given; start after the fork */
static char g_strace_path[512];

/* SIGTERM makes perf finalize perf.data and strace detach; wait up to
 * ~5 s, then SIGKILL. */
static void stop_recorder(pid_t *pidp)
{
    efs_stop_recorder(pidp);
}

static void stop_perf_recorder(void)
{
    stop_recorder(&g_strace_pid);
    stop_recorder(&g_perf_pid);
}

/* Custom fuse_main replacement with explicit active and idle worker limits. */
/* libfuse >= 3.12 exposes an active-worker limit; the old API only
 * bounded idle workers and could create more while callbacks blocked. */
static struct fuse_loop_config *efs_fuse_worker_config(const struct fuse_cmdline_opts *opts)
{
    struct fuse_loop_config *config = fuse_loop_cfg_create();
    if (!config)
        return NULL;
    unsigned max_threads = opts->max_threads ? opts->max_threads : 128;
    unsigned idle_threads = opts->max_idle_threads ? opts->max_idle_threads : 8;
    if (idle_threads > max_threads)
        idle_threads = max_threads;
    fuse_loop_cfg_set_clone_fd(config, opts->clone_fd);
    fuse_loop_cfg_set_max_threads(config, max_threads);
    fuse_loop_cfg_set_idle_threads(config, idle_threads);
    fprintf(stderr, "efs-fuse: workers max=%u idle=%u\n",
            max_threads, idle_threads);

    return config;
}

static int efs_fuse_main_mt(int argc, char *argv[], const char **nodes, uint32_t node_count);

/* Members that did not answer protocol_check; the Raft root poll skips them. */
static uint8_t g_boot_silent[EFS_MAX_NODES];

/* K414: one start-up bound for the whole mount, 35 s from the start of efs_fuse_main_mt (before the fork).
 * The background parent waits this long for the child's readiness byte; the child's protocol check, its
 * RAFT_STATUS poll and each declaration all end by the same deadline. Devel bounded the poll by about 50 x N x 30 s
 * and the parent by 30 s, so the two disagreed; this single 35 s bound replaces both. */
#define EFS_BOOT_BOUND_MS 35000
/* K484: every retry against a member at its connection limit stops this long before the bound, so that the mount's
 * own message is printed before the background parent kills the child. */
#define EFS_BOOT_MARGIN_MS 1000
static long long g_boot_deadline_ms;

/* Mount bootstrap. The Raft+KV host does not serve GET_META (there is no
 * serialized table), so a fetch path cannot work. The client already has the shard->group->voter mapping compiled in
 * (kv_key.h / raft.h), so all it needs from the cluster is confirmation that
 * the Raft export exists (kv_has_root) plus a local shell export to route by.
 * Poll RAFT_STATUS on the discovered nodes until one reports kv_has_root. */
/* W125: refuse to mount a cluster whose daemons do not accept this
 * client's protocol declaration, instead of mounting and then failing
 * every read. A node that refuses is incompatible; one that does not
 * answer within 3 s is counted as down. At least one node must accept
 * and none may refuse.
 * K484: a dial closed or reset before a reply byte is a member at its
 * connection limit or restarting, not one that is down: while no member has
 * accepted and one closed like that, all are asked again at the dial pause. */
static long long boot_now_ms(void);

#define EFS_BOOT_DECLARE_MS 3000 /* protocol_check's full declaration bound per node */

static int protocol_check(void)
{
    uint32_t accepted, refused, newer;
    const struct efs_node *full;
    for (unsigned attempt = 0;; attempt++) {
        accepted = refused = newer = 0;
        full = NULL;
        memset(g_boot_silent, 0, sizeof(g_boot_silent));
        for (uint32_t i = 0; i < g_client.node_count; i++) {
            if (g_boot_deadline_ms - boot_now_ms() <= 0)
                break;
            int fd = efs_connect_tcp(g_client.nodes[i].addr, g_client.nodes[i].port);
            if (fd < 0)
                continue;
            /* K414: a node gets EFS_BOOT_DECLARE_MS, but never past the boot deadline. */
            long long left = g_boot_deadline_ms - boot_now_ms();
            int t = (int)(left < EFS_BOOT_DECLARE_MS ? left : EFS_BOOT_DECLARE_MS);
            if (t < 1)
                t = 1;
            efs_set_recv_timeout(fd, t);
            efs_set_send_timeout(fd, t);
            int rc = efs_fd_declare(fd);
            /* K449: only a full-bound try marks: still connected and nothing sent after all of
             * EFS_BOOT_DECLARE_MS. A closed or reset socket is not marked (K387). */
            int closed = rc == EFS_ERR_NET && efs_fd_closed_unanswered(fd);
            char byte;
            int mute = !closed && rc == EFS_ERR_NET && t == EFS_BOOT_DECLARE_MS &&
                       recv(fd, &byte, 1, MSG_PEEK | MSG_DONTWAIT) < 0 && (errno == EAGAIN || errno == EWOULDBLOCK);
            close(fd);
            if (rc == EFS_OK) {
                accepted++;
            } else if (rc != EFS_ERR_NET) {
                refused++;
                newer += efs_declare_refused_version() > EFS_PROTOCOL_VERSION;
                fprintf(stderr, "node %s:%u refused protocol %u (rc=%d)\n", g_client.nodes[i].addr,
                        g_client.nodes[i].port, EFS_PROTOCOL_VERSION, rc);
            } else if (closed) {
                full = &g_client.nodes[i]; /* not silent: the Raft root poll asks it again */
            } else {
                g_boot_silent[i] = 1;
                if (mute)
                    efs_client_node_mark_mute(g_client.nodes[i].id);
                fprintf(stderr, "node %s:%u did not answer the protocol %u declaration "
                        "(older daemon or down)\n", g_client.nodes[i].addr,
                        g_client.nodes[i].port, EFS_PROTOCOL_VERSION);
            }
        }
        if (accepted || refused || !full ||
            g_boot_deadline_ms - boot_now_ms() <= EFS_BOOT_MARGIN_MS + EFS_BUSY_PACE_MS(attempt))
            break;
        usleep(EFS_BUSY_PACE_MS(attempt) * 1000);
    }
    if (refused) {
        fprintf(stderr, "Cluster does not support client protocol %u: upgrade %s\n", EFS_PROTOCOL_VERSION,
                newer ? "this client" : "the daemons before this client");
        return EFS_ERR_PROTO;
    }
    if (accepted)
        return EFS_OK;
    if (full) {
        fprintf(stderr, "efs-fuse: node %u (%s:%u) is at its connection limit or restarting: it closed every "
                "connection before answering. Try the mount again later.\n", full->id, full->addr, full->port);
        return EFS_ERR_BUSY;
    }
    fprintf(stderr, "efs-fuse: no node answered the protocol check: down or unreachable\n");
    return EFS_ERR_NET;
}

static long long boot_now_ms(void)
{
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return (long long)t.tv_sec * 1000 + t.tv_nsec / 1000000;
}

static int raft_bootstrap_metadata(void)
{
    /* K414: every non-silent member has at most one RAFT_STATUS outstanding. A member that answers "not ready" or
     * fails is re-asked on the next 100 ms tick; a member that does not answer keeps its socket in the poll set and
     * is not re-asked. The whole loop ends at g_boot_deadline_ms (EFS_BOOT_BOUND_MS, 35 s from the start of the
     * mount); a declaration gets only the time that remains, so a member that accepts TCP and never answers cannot
     * hold a tick past that bound. A silent member (protocol_check) is never asked. */
    int fd_of[EFS_MAX_NODES];
    for (uint32_t i = 0; i < EFS_MAX_NODES; i++)
        fd_of[i] = -1;
    long long next_ask = 0;
    for (;;) {
        long long now = boot_now_ms();
        if (now >= g_boot_deadline_ms)
            break;
        if (now < next_ask) {
            long long wait = next_ask - now;
            if (wait > g_boot_deadline_ms - now)
                wait = g_boot_deadline_ms - now;
            usleep((useconds_t)wait * 1000);
        }
        next_ask = boot_now_ms() + 100;
        for (uint32_t i = 0; i < g_client.node_count; i++) {
            if (g_boot_silent[i] || fd_of[i] >= 0)
                continue;
            long long left = g_boot_deadline_ms - boot_now_ms();
            if (left <= 0)
                break;
            int fd = efs_connect_tcp(g_client.nodes[i].addr, g_client.nodes[i].port);
            if (fd < 0)
                continue;
            left = g_boot_deadline_ms - boot_now_ms();   /* the connect may have taken part of it */
            if (left <= 0) {
                close(fd);
                break;
            }
            efs_set_recv_timeout(fd, (int)left);
            efs_set_send_timeout(fd, (int)left);
            if (efs_fd_declare(fd) != EFS_OK ||                       /* W133: declared first */
                efs_send_msg(fd, EFS_MSG_RAFT_STATUS, NULL, 0) != 0) {
                close(fd);
                continue;
            }
            fd_of[i] = fd;
        }
        struct pollfd pf[EFS_MAX_NODES];
        uint32_t idx[EFS_MAX_NODES];
        uint32_t nf = 0;
        for (uint32_t i = 0; i < g_client.node_count; i++) {
            if (fd_of[i] < 0)
                continue;
            pf[nf].fd = fd_of[i];
            pf[nf].events = POLLIN;
            pf[nf].revents = 0;
            idx[nf++] = i;
        }
        long long left = g_boot_deadline_ms - boot_now_ms();
        if (left <= 0)
            break;
        if (nf) {
            int n = poll(pf, nf, (int)(left < 100 ? left : 100));
            if (n < 0 && errno != EINTR)
                break;
            for (uint32_t k = 0; n > 0 && k < nf; k++) {
                if (!pf[k].revents)
                    continue;
                uint32_t i = idx[k];
                uint8_t type = 0;
                void *payload = NULL;
                uint32_t plen = 0;
                int rx = efs_recv_msg(fd_of[i], &type, &payload, &plen);
                int found = 0;
                if (rx == 0 && type == EFS_MSG_RAFT_STATUS_REPLY &&
                    plen >= sizeof(struct efs_msg_raft_status_reply)) {
                    struct efs_msg_raft_status_reply *r = payload;
                    found = r->rc == EFS_OK && r->kv_has_root;
                }
                free(payload);
                if (found) {
                    for (uint32_t j = 0; j < g_client.node_count; j++)
                        if (fd_of[j] >= 0)
                            close(fd_of[j]);
                    goto ready;
                }
                /* not ready, closed or errored: re-asked on the next tick */
                close(fd_of[i]);
                fd_of[i] = -1;
            }
        } else {
            long long wait = g_boot_deadline_ms - boot_now_ms();   /* no member to wait for yet: tick */
            if (wait > 100)
                wait = 100;
            if (wait > 0)
                usleep((useconds_t)wait * 1000);
        }
    }
    for (uint32_t i = 0; i < EFS_MAX_NODES; i++)
        if (fd_of[i] >= 0)
            close(fd_of[i]);
    fprintf(stderr,
            "efs-fuse: no node reports a Raft export "
            "(raft-status kv_has_root=0). Run 'efs-mgmt raft-mkfs' first.\n");
    return EFS_ERR_NOT_FOUND;

ready:
    efs_client_table_lock();
    pthread_mutex_lock(&g_client.idx_mu);
    /* main() already ran efs_export_init on this struct; re-initialising
     * without freeing would orphan the whole first table (it memsets the
     * struct, so every init-time allocation leaks). */
    efs_export_free(&g_client.export);
    efs_export_init(&g_client.export, g_client.export_id, g_client.export_name);
    g_client.export.root.shard_bits = EFS_KV_SHARD_BITS;
    g_client.export.root.shard_count = 1u << EFS_KV_SHARD_BITS;
    g_client.export.chunk_size = EFS_DEFAULT_CHUNK_SIZE;
    pthread_mutex_unlock(&g_client.idx_mu);
    efs_client_table_unlock();
    fprintf(stderr,
            "meta: raft host mounted export '%s' "
            "(bits=%u, no GET_META table)\n",
            g_client.export_name, EFS_KV_SHARD_BITS);
    return EFS_OK;
}

/* Only the serving process may open transport devices or make bootstrap
 * connections. In particular, rxe rejects a verbs descriptor opened before
 * fork/setsid even when no completion poller has started yet (K197). */
/* Mount-only discovery rejects a positively identified metadata-only member. */
int efs_client_discover_mount_nodes(struct efs_client *c, const char *host, uint16_t port);

static int efs_fuse_bootstrap_body(const char **nodes, uint32_t node_count);

/* K414: discovery, the protocol check and the metadata loop all end at g_boot_deadline_ms. Discovery's LIST_NODES
 * reply wait is EFS_IO_TIMEOUT_MS (30 s) per bootstrap address otherwise. The deadline is cleared on every exit, so
 * the session RPCs after the boot never see it. */
static int efs_fuse_bootstrap(const char **nodes, uint32_t node_count)
{
    efs_net_set_deadline_ms((uint64_t)g_boot_deadline_ms);
    int rc = efs_fuse_bootstrap_body(nodes, node_count);
    efs_net_set_deadline_ms(0);
    return rc;
}

static int efs_fuse_bootstrap_body(const char **nodes, uint32_t node_count)
{
    if (efs_transport_startup("efs-fuse") != EFS_OK)
        return 1;
    /* argv addresses are bootstrap only. init_nodes assigns 1..N, which
     * will not match a cluster started with --node-id 3,4,5. Always take
     * membership and real ids from LIST_NODES. */
    {
        char host[64];
        uint16_t port = 0;
        int discovered = 0;
        const char *full = NULL; /* K484: a bootstrap address that closed the dial unanswered (-2) */
        for (unsigned attempt = 0;; attempt++) {
        full = NULL;
        for (uint32_t i = 0; i < node_count; i++) {
            if (g_boot_deadline_ms - boot_now_ms() <= 0)
                break;   /* the boot bound has passed: no further address */
            if (parse_addr(nodes[i], host, sizeof(host), &port) != 0)
                continue;
            int found = efs_client_discover_mount_nodes(&g_client, host, port);
            if (found == EFS_ERR_METADATA_ONLY) {
                fprintf(stderr, "efs-fuse: metadata-only cluster cannot be mounted\n");
                return 1;
            }
            if (found == EFS_ERR_PROTO) {
                fprintf(stderr, "efs-fuse: cluster reported an unknown member mode\n");
                return 1;
            }
            if (found == -2)
                full = nodes[i];
            if (found == 0) {
                printf("Discovered %u cluster nodes from %s\n",
                       g_client.node_count, nodes[i]);
                for (uint32_t n = 0; n < g_client.node_count; n++)
                    printf("  node id=%u %s:%u\n", g_client.nodes[n].id,
                           g_client.nodes[n].addr, g_client.nodes[n].port);
                discovered = 1;
                break;
            }
        }
        if (discovered || !full ||
            g_boot_deadline_ms - boot_now_ms() <= EFS_BOOT_MARGIN_MS + EFS_BUSY_PACE_MS(attempt))
            break;
        usleep(EFS_BUSY_PACE_MS(attempt) * 1000);
        }
        if (!discovered) {
            if (full)
                fprintf(stderr, "efs-fuse: the member at %s is at its connection limit or restarting: it closed "
                        "every connection before answering. Try the mount again later.\n", full);
            fprintf(stderr, "Could not discover cluster from any bootstrap node\n");
            return 1;
        }
    }

    /* Bootstrap metadata from the Raft+KV host: a thin RAFT_STATUS poll
     * for kv_has_root, then a local shell export — the client has the
     * shard->group->voter mapping compiled in (include/efs/kv_key.h,
     * include/efs/raft.h) and routes by it. No table is fetched. */
    if (protocol_check() != EFS_OK)
        return 1;
    printf("fetching metadata...\n");
    fflush(stdout);
    int rc = raft_bootstrap_metadata();
    if (rc != 0) {
        fprintf(stderr, "Could not establish the single Raft export root (%s). "
                "Check cluster health with efs-mgmt raft-status; initialize "
                "an unformatted cluster with efs-mgmt raft-mkfs.\n",
                efs_strerror(rc));
        return 1;
    }
    /* K33: the committed record this mount starts from; the serving process
     * installs later revisions without a remount (efs_client_view_start). */
    if (efs_client_view_mount() != EFS_OK)
        return 1;
    /* PUTs carry export_id; do not leave the hardcoded 1 if meta says otherwise. */
    g_client.export_id = g_client.export.id ? g_client.export.id : 1;
    if (g_client.export.name[0] &&
        strcmp(g_client.export.name, g_client.export_name) != 0) {
        /* Hard fail: writing into the wrong export used to be possible when
         * the server minted an empty export for an unknown name — the
         * client's flushes then lost every generation check against the real
         * export and looped STALE forever. Refuse instead. */
        fprintf(stderr,
                "ERROR: requested export '%s' but the cluster serves '%s' "
                "(id=%u). Refusing to mount the wrong export.\n",
                g_client.export_name, g_client.export.name, g_client.export_id);
        return 1;
    }
    printf("export id=%u name=%s\n", g_client.export_id,
           g_client.export.name[0] ? g_client.export.name : g_client.export_name);
    {
        /* Post-step-11 there is no bootstrap table fetch: the staging table
         * starts empty and fills on demand (client-cache Part A bounds it
         * to EFS_CLIENT_META_MB). Print cache occupancy, not a table scan. */
        struct efs_inode root;
        int rrc = efs_export_get_inode(&g_client.export, EFS_ROOT_INO, &root);
        printf("meta ready staged_rows=%llu staged_chunks=%llu "
               "staged_bytes=%llu root_get=%d mode=%o\n",
               (unsigned long long)g_client.export.inode_count,
               (unsigned long long)g_client.export.chunk_count,
               (unsigned long long)efs_export_staged_bytes(&g_client.export),
               rrc, rrc == 0 ? root.mode : 0);
    }
    fflush(stdout);
    /* The server is the sole metadata writer: no client write lease, no
     * client-side root flush. The background REPORT thread starts in .init
     * (efs_client_enable_meta_batch). */

    return 0;
}

/* A6/F1: libfuse and RPC workers share four malloc arenas, independently
 * of CPU count and whether the launcher was used. Per-core glibc defaults
 * retained tens of MiB of free holes across 74+ arenas under fixed-set
 * rewrites on large hosts. This is process policy, never a mode switch.
 * Keep glibc's initial large-allocation threshold fixed as well: otherwise
 * freeing a large transfer can raise it to MiB, putting later transient
 * frames into retained heap holes despite the bounded arena count. This
 * preserves malloc/free ownership while letting large buffers return their
 * pages on free. Other allocators do not expose these glibc policies:
 * an ASan build replaces malloc and its mallopt always fails, so the policy
 * is skipped there (K56) and stays fatal in every glibc build.
 * shortcut: relies on gcc's __SANITIZE_ADDRESS__ (the sanitizer gate's
 * compiler); a clang ASan build needs a __has_feature test. */
static int fuse_allocator_init(void)
{
#if defined(__GLIBC__) && !defined(__SANITIZE_ADDRESS__)
    if (!mallopt(M_ARENA_MAX, 4) || !mallopt(M_MMAP_THRESHOLD, 128 * 1024))
        return -1;
#endif
    return 0;
}

static size_t client_settings_text(char *buf, size_t size)
{
    int rows, cut;
    return efs_settings_render(buf, size, &rows, &cut);
}

/* io_uring=yes|no of the libfuse this process loaded: scripts/deps/build_libfuse.sh writes it into
 * <prefix>/.efs-libfuse beside <prefix>/lib/libfuse3.so; "unknown" for a library without that file. */
static const char *libfuse_io_uring(void)
{
    Dl_info di;
    char dir[PATH_MAX], marker[PATH_MAX + 16], line[128];
    const char *answer = "unknown";
    /* dlsym, not &fuse_pkgversion: in a non-PIE executable that is its PLT stub, not the library. */
    void *sym = dlsym(RTLD_DEFAULT, "fuse_pkgversion");
    if (!sym || !dladdr(sym, &di) || !di.dli_fname)
        return answer;
    snprintf(dir, sizeof(dir), "%s", di.dli_fname);
    for (int up = 0; up < 2; up++) {
        char *slash = strrchr(dir, '/');
        if (!slash)
            return answer;
        *slash = '\0';
    }
    snprintf(marker, sizeof(marker), "%s/.efs-libfuse", dir);
    FILE *f = fopen(marker, "r");
    if (!f)
        return answer;
    while (fgets(line, sizeof(line), f)) {
        if (!strncmp(line, "io_uring=yes", 12))
            answer = "yes";
        else if (!strncmp(line, "io_uring=no", 11))
            answer = "no";
    }
    fclose(f);
    return answer;
}

/* "-o io_uring" in any form libfuse takes: -o a,io_uring / -oio_uring / -o io_uring=... */
static int wants_io_uring(int argc, char **argv)
{
    for (int i = 1; i < argc; i++) {
        const char *s = argv[i];
        if (!strcmp(s, "-o") && i + 1 < argc)
            s = argv[++i];
        else if (!strncmp(s, "-o", 2))
            s += 2;
        else
            continue;
        for (const char *p = strstr(s, "io_uring"); p; p = strstr(p + 1, "io_uring"))
            if ((p == s || p[-1] == ',') && (p[8] == '\0' || p[8] == ',' || p[8] == '='))
                return 1;
    }
    return 0;
}

#if !EFS_FAULTS
/* write.c defines this only when it was built with EFS_FAULTS: a weak reference tells this plain main.o
 * whether the linked write path has hooks (tests/faults/fullwait-client does). */
void efs_fault_write_hold(efs_ino_t ino, uint32_t mib) __attribute__((weak));
#endif
/* K431: --force-discard has drained; end the FUSE loop. fuse_session_exit() sets the exit flag and posts mt_finish
 * (libfuse 3.18.3 lib/fuse_lowlevel.c:4511-4515), which wakes the main thread's sem_wait (lib/fuse_loop_mt.c:405-406);
 * it pthread_cancel()s every worker (:411-413), and a worker blocked in read() on /dev/fuse is cancellable there
 * (:142-144), while one inside a request has cancellation disabled (:145) and finishes it first. */
static void efs_control_end(void)
{
    struct fuse_session *se = g_fuse_se;
    if (se)
        fuse_session_exit(se);
}

int main(int argc, char **argv)
{
    /* Before transport, client pools or FUSE start any worker threads. */
    if (fuse_allocator_init()) {
        fprintf(stderr, "efs-fuse: cannot establish allocator policy\n");
        return 1;
    }
    if (argc==2 && !strcmp(argv[1],"--help-fuse")) {
        puts("efs-fuse - FUSE option reference\n");
        fuse_cmdline_help();fuse_lowlevel_help();return 0;
    }
    if (efs_help_requested(argc,argv)) { efs_cli_help(stdout,argv[0],NULL);return 0; }
    if (efs_env_removed_refuse("efs-fuse"))
        return 1;
    /* F5: the in-process client benchmark left the product binary; refuse
     * its flags rather than pass them to FUSE as mount options. */
    for (int i = 1; i < argc; i++) {
        if (!strcmp(argv[i], "--bench") || !strcmp(argv[i], "--bench-time") ||
            !strcmp(argv[i], "--bench-mib")) {
            fprintf(stderr, "efs-fuse: %s was removed; measure the client with efs-bench "
                    "or through a mount\n", argv[i]);
            return 2;
        }
    }
#if !EFS_FAULTS
    if (!efs_fault_write_hold)
        efs_faults_env_ignored("efs-fuse");
#endif
    if (argc >= 3 && (strcmp(argv[1], "--stop") == 0 ||
                      strcmp(argv[1], "--resume") == 0)) {
        int force = argc == 4 && strcmp(argv[3], "--force-discard") == 0;
        if (argc != 3 && !force)
            return 2;
        const char *command = strcmp(argv[1], "--resume") == 0 ? "RESUME\n" :
                              force ? "FORCE\n" : "DRAIN\n";
        int rc = efs_stop_client(argv[2], command);
        if (rc)
            fprintf(stderr, "efs-fuse: stop control refused or unavailable (%d); mount retained\n", rc);
        return rc;
    }
    /* Not efs_version_check_argv: a second line names the libfuse loaded at run time. */
    for (int i = 1; i < argc; i++) {
        if (!strcmp(argv[i], "--version")) {
            char buf[256];
            printf("%s\nlibfuse %s io_uring=%s\n", efs_version_string("efs-fuse", buf, sizeof(buf)),
                   fuse_pkgversion(), libfuse_io_uring());
            return 0;
        }
    }
    if (wants_io_uring(argc, argv) && !strcmp(libfuse_io_uring(), "no")) {
        fprintf(stderr, "efs-fuse: -o io_uring needs a libfuse built with liburing; this host's has io_uring=no: "
                "install liburing-devel (liburing-dev) and numactl-devel, then LIBFUSE_FORCE=1 scripts/deploy-libfuse.sh\n");
        return 1;
    }

    /* Line-buffer logs even when stdout is a pipe (client.sh | tee). */
    setvbuf(stdout, NULL, _IOLBF, 0);
    setvbuf(stderr, NULL, _IOLBF, 0);
    efs_log_timestamps_install();
    efs_fuse_install_crash_handlers();
    efs_settings_init(EFS_SETTINGS_CLIENT);

    int perf = 0, strace_opt = 0;
    for (int i = 1; i < argc; i++) {
        if (strcmp(argv[i], "--perf") == 0)
            perf = 1;
        else if (strcmp(argv[i], "--strace") == 0)
            strace_opt = 1;
    }

    if (argc < 3) {
        efs_cli_help(stderr,argv[0],NULL);
        return 1;
    }

    /* Server addresses are the first arguments (they contain a colon);
     * the first argument without a colon is the mountpoint. There is one
     * export and no export label argument. */
    int arg_idx = 1;
    const char *nodes[EFS_MAX_NODES];
    uint32_t node_count = 0;
    while (arg_idx < argc && strchr(argv[arg_idx], ':') != NULL &&
           node_count < EFS_MAX_NODES) {
        nodes[node_count++] = argv[arg_idx++];
    }

    if (node_count == 0 || arg_idx >= argc) {
        fprintf(stderr, "Missing mountpoint\n");
        return 1;
    }
    const char *mountpoint = argv[arg_idx++];
    /* Options follow the mountpoint. A second positional is the removed
     * export-label form (NODE LABEL MOUNTPOINT): refuse it, never guess. */
    if (arg_idx < argc && argv[arg_idx][0] != '-') {
        fprintf(stderr, "efs-fuse: unexpected argument '%s' after mountpoint '%s'.\n"
                "Usage: efs-fuse NODE:PORT [NODE:PORT ...] MOUNTPOINT [options]\n"
                "The export label argument was removed; there is one export.\n",
                argv[arg_idx], mountpoint);
        return 1;
    }
    const char *export_name = "default";

    /* Canonical absolute mountpoint, used to render host-absolute .find
     * results. realpath(..., NULL) mallocs; fall back to the raw argument. */
    {
        char *rp = realpath(mountpoint, NULL);
        strncpy(g_mountpoint, rp ? rp : mountpoint, sizeof(g_mountpoint) - 1);
        g_mountpoint[sizeof(g_mountpoint) - 1] = '\0';
        free(rp);
        size_t mpl = strlen(g_mountpoint);
        while (mpl > 1 && g_mountpoint[mpl - 1] == '/')
            g_mountpoint[--mpl] = '\0';
    }

    {
        char ver[256];
        fprintf(stderr, "%s, build=%s: starting export=%s mount=%s\n",
                efs_version_string("efs-fuse", ver, sizeof(ver)),
                EFS_BUILD_ID, export_name, g_mountpoint);
    }

    {
        /* Before any thread or RDMA buffer exists: affinity is inherited
         * and the mempolicy applies to pages touched from here on. */
        char host[64];
        uint16_t port = 0;
        if (parse_addr(nodes[0], host, sizeof(host), &port) == 0)
            numa_pin_startup(host, port);
    }

    efs_client_init_nodes(&g_client, nodes, node_count);
    strncpy(g_client.export_name, export_name, EFS_MAX_NAME - 1);
    g_client.export_id = 1;
    pthread_mutex_init(&g_client.lock, NULL);
    efs_export_init(&g_client.export, g_client.export_id, g_client.export_name);
    efs_client_setup_mount_token();

    char *fuse_argv[64];
    int fuse_argc = 0;
    fuse_argv[fuse_argc++] = argv[0];
    fuse_argv[fuse_argc++] = (char *)mountpoint;
    /* Timeouts are per lookup/getattr reply (always 0). High-level
     * attr_timeout= mount options are not valid for fuse_session_new. */
    while (arg_idx < argc && fuse_argc < 63) {
        if (strcmp(argv[arg_idx], "--perf") == 0 ||
            strcmp(argv[arg_idx], "--strace") == 0) {
            arg_idx++;
            continue;
        }
        fuse_argv[fuse_argc++] = argv[arg_idx++];
    }
    fuse_argv[fuse_argc] = NULL;

    if (perf) {
        /* The recorder is started inside efs_fuse_main_mt, AFTER the
         * daemon fork: started here it attaches to the parent, which
         * _exit()s once FUSE_INIT is answered, and perf dies with
         * "Couldn't create thread/CPU maps: No such process" (the
         * 20260929-021039-iorperf run recorded nothing on 9 clients). */
        const char *pp = getenv("EFS_PERF_PATH");
        if (pp && *pp)
            snprintf(g_perf_path, sizeof(g_perf_path), "%s", pp);
        else
            efs_tmp_path(g_perf_path, sizeof(g_perf_path), "efs-fuse-perf-%d/perf.data", (int)getpid());
        g_perf_want = 1;
    }
    if (strace_opt) {
        const char *sp = getenv("EFS_STRACE_PATH");
        if (sp && *sp)
            snprintf(g_strace_path, sizeof(g_strace_path), "%s", sp);
        else
            efs_tmp_path(g_strace_path, sizeof(g_strace_path), "efs-fuse-strace-%d.txt", (int)getpid());
        g_strace_want = 1;
    }

    int ret = efs_fuse_main_mt(fuse_argc, fuse_argv, nodes, node_count);
    stop_perf_recorder();
    /* destroy() already shut down on clean unmount; a repeat returns its
     * result. A failed flush, settle or revoke is not a clean exit. */
    efs_client_set_stop_observer(efs_stop_phase);
    if (efs_client_shutdown() != EFS_OK)
        unmount_unclean(efs_client_shutdown_reason());
    /* K431: --force-discard on a fenced session. The put tickets it still holds can never settle, and the operator asked
     * for their loss (the "force-discard" and "unstored writes are discarded" lines above name it): that is the requested
     * outcome, exit 0 (the unstored data is named by the UNMOUNT DATA LOSS line). A failed revoke, a flush error or any other unclean reason still ends with exit 1. */
    if (!ret && g_unmount_unclean && !g_unclean_other && efs_stop_force_discarded() &&
        efs_client_session_fenced() && !efs_client_session_end_reason()[0]) {
        fprintf(stderr, g_unclean_lost ?
                "efs-fuse: --force-discard: the unsettled writes are discarded as asked; exit 0\n" :
                "efs-fuse: --force-discard: nothing was left unstored; the fenced session is closed as asked; exit 0\n");
        g_unmount_unclean = 0;
    }
    if (!ret && g_unmount_unclean) {
        fprintf(stderr, "efs-fuse: unmount did not complete cleanly; exit 1\n");
        ret = 1;
    }
    /* The stop record's last word: the stop tooling reports this verdict. */
    char why[sizeof(g_unclean_reason) + 32];
    snprintf(why, sizeof(why), "%s", g_unclean_reason[0] ? g_unclean_reason : "");
    if (ret && !why[0])
        snprintf(why, sizeof(why), "efs-fuse exit %d", ret);
    efs_stop_exit(ret, ret ? why : NULL);
    return ret;
}

/* libfuse supplies max_threads=10 and an unset idle sentinel itself,
 * so zero-value fallbacks cannot establish our bounded defaults. Insert them
 * first; later explicit user options retain ordinary last-option precedence. */
static int efs_fuse_parse_cmdline(struct fuse_args *args,
                                  struct fuse_cmdline_opts *opts)
{
    if(!args || args->argc<1 || !args->argv)return -1;
    /* K220: write() can miss a set-ID bit another client just set, so no EFS
     * mount may honour one. libfuse splits the options; nosuid stays the default. */
    static const struct fuse_opt refused[]={{"suid",0,1},FUSE_OPT_END};
    struct fuse_args probe=FUSE_ARGS_INIT(args->argc,args->argv);
    int suid=0;
    if(fuse_opt_parse(&probe,&suid,refused,NULL)!=0)return -1;
    fuse_opt_free_args(&probe);
    if(suid) {
        fprintf(stderr,"efs-fuse: mount option suid is refused (a set-ID file on "
            "EFS must not grant privilege): drop suid; mount(8) adds it by itself, "
            "so give it -o nosuid, or add nosuid to the /etc/fstab options.\n");
        return -1;
    }
    struct fuse_args configured=FUSE_ARGS_INIT(0,NULL);
    for(int i=0;i<args->argc;i++) {
        if(fuse_opt_add_arg(&configured,args->argv[i])!=0)goto failed;
        /* Allow a single FUSE request for a page-aligned 1 MiB read.
         * The kernel may split an unaligned buffer at its page limit.
         * Keep the mount option in sync with conn->max_read in init. */
        if(i==0 && fuse_opt_add_arg(&configured,
            "-omax_read=1048576,max_threads=128,max_idle_threads=8")!=0)goto failed;
    }
    fuse_opt_free_args(args);
    *args=configured;
    return fuse_parse_cmdline(args,opts);
failed:
    fuse_opt_free_args(&configured);
    return -1;
}

/* K387's start rule: a mount has started only with a connection to every member that is not down. 0, or -1 with
 * the member named. */
static int boot_hold_members(void)
{
    efs_net_set_deadline_ms((uint64_t)g_boot_deadline_ms);
    efs_node_id_t unheld = efs_client_hold_members((uint64_t)(g_boot_deadline_ms - EFS_BOOT_MARGIN_MS));
    efs_net_set_deadline_ms(0);
    if (!unheld)
        return 0;
    fprintf(stderr, "efs-fuse: node %u is at its connection limit or restarting: no connection to it within "
            "the start bound. Try the mount again later.\n", unheld);
    fflush(stderr);
    return -1;
}

static int efs_fuse_main_mt(int argc, char *argv[], const char **nodes, uint32_t node_count)
{
    struct fuse_args args = FUSE_ARGS_INIT(argc, argv);
    struct fuse_cmdline_opts opts;
    struct fuse_loop_config *config = NULL;
    int ret = -1;

    if (efs_fuse_parse_cmdline(&args, &opts) != 0)
        return 1;

    if (opts.show_version) {
        printf("FUSE library version %s\n", fuse_pkgversion());
        ret = 0;
        goto out;
    }

    if (opts.show_help) {
        efs_cli_help(stdout,"efs-fuse",NULL);
        ret = 0;
        goto out;
    }

    if (!opts.mountpoint) {
        fprintf(stderr, "error: no mountpoint specified\n");
        ret = 1;
        goto out;
    }

    /* Do not fuse_daemonize(): it returns the parent at fuse_mount, before
     * the session loop, and it redirects stdout/stderr to /dev/null so a
     * `>fuse.log` wrapper only captures pre-mount lines. Fork first, mount
     * only in the child, and hold the parent until FUSE_INIT. */
    g_boot_deadline_ms = boot_now_ms() + EFS_BOOT_BOUND_MS;
    if (!opts.foreground) {
        int pfd[2];
        if (pipe(pfd) != 0) {
            ret = 1;
            goto out;
        }
        pid_t child = fork();
        if (child < 0) {
            close(pfd[0]);
            close(pfd[1]);
            ret = 1;
            goto out;
        }
        if (child > 0) {
            close(pfd[1]);
            long long rem = g_boot_deadline_ms - boot_now_ms();   /* the child's deadline, set before the fork */
            int ok = efs_fuse_wait_ready(pfd[0], child, rem > 0 ? (int)rem : 0);
            close(pfd[0]);
            /* One message per failure: a child that exits printed its own reason; only the spent
             * window (the child killed above) needs the parent's line. */
            if (ok == -2)
                fprintf(stderr, "ERROR: efs-fuse did not start serving within %ds\n",
                        EFS_BOOT_BOUND_MS / 1000);
            /* Only the child bootstraps connections. Free the launcher's
             * heap-only export shell without running client shutdown. */
            efs_export_free(&g_client.export);
            fflush(stderr);
            _exit(ok == 0 ? 0 : 1);
        }
        close(pfd[0]);
        g_fuse_ready_wr = pfd[1];
        (void)setsid();
        fprintf(stderr, "efs-fuse daemon pid=%d\n", (int)getpid());
        fflush(stderr);
    }
    if (efs_fuse_bootstrap(nodes, node_count) != 0) {
        ret = 1;
        goto out;
    }
#ifdef EFS_TABLE_CHECK
    /* K224: other threads run from here on, so whoever reads or writes the table holds idx_mu. */
    efs_export_watch(&g_client.export, idx_mu_held);
#endif
    /* K5/I23: one session per mount, committed on its owner shard before
     * the first mutation. Without it every mutation would be refused, so
     * fail the mount instead of serving a read-only surprise. K31: here,
     * after the daemon fork, so the RDMA poller it may start belongs to the
     * serving process. A failure exits the child before FUSE_INIT; the
     * waiting parent reports it. */
#if EFS_PUT_PHASE_DIAGNOSTICS
    /* A diagnostic-only, exclusive local file; never initialize on PUT. */
    if (efs_put_phase_init(getenv("EFS_PUT_PHASE_PATH"))<0)
        fprintf(stderr,"PUT-PHASE unavailable: initialization failed\n");
#endif
    /* Start the optional reporter only in the serving process, after fork.
     * A reporter started in the launcher would disappear in the child. */
    if (efs_metrics_start()) {
        fprintf(stderr, "metrics: invalid mode or unavailable new snapshot path\n");
        ret = 1;
        goto out;
    }
    /* K484: a session start is a few tries (about 4 s), and a member at its connection limit that leads the owner's
     * group answers none. NET only means no answer (refused, reset, closed, timed out): hold the members, which
     * waits inside the start bound and names one that stays full, then ask again while a try as long as the last fits.
     * Every other verdict, and a mount fenced by another cluster, ends here at once. */
    int session_rc;
    for (unsigned attempt = 0;; attempt++) {
        long long t0 = boot_now_ms();
        session_rc = efs_client_session_start();
        long long took = boot_now_ms() - t0;
        if (session_rc != EFS_ERR_NET || efs_client_session_fenced())
            break;
        if (boot_hold_members()) {
            ret = 1;
            goto out;
        }
        /* A NET start is about 4 s today (8 lost exchanges); the pause is for the day it is not. */
        long long pace = EFS_BUSY_PACE_MS(attempt);
        if (boot_now_ms() + pace + took >= g_boot_deadline_ms - EFS_BOOT_MARGIN_MS)
            break;
        usleep((useconds_t)pace * 1000u);
    }
    if (session_rc != EFS_OK) {
        int silent = 0;
        for (uint32_t i = 0; i < g_client.node_count; i++)
            silent |= g_boot_silent[i];
        /* K484: NET here, unfenced and past the hold step, is members that took a connection and did not answer. */
        int held = session_rc == EFS_ERR_NET && !silent && !efs_client_session_fenced();
        if (held)
            fputs("Could not establish the mount session: no answer to the session request within the start bound, "
                  "although these members accepted a connection:", stderr);
        else
            fprintf(stderr, "Could not establish the mount session (%s).", efs_strerror(session_rc));
        /* K449: name the members; the errno alone tells a user nothing to do. */
        for (uint32_t i = 0; i < g_client.node_count; i++) {
            if (g_boot_silent[i])
                fprintf(stderr, " No answer from node %u (%s:%u).", g_client.nodes[i].id,
                        g_client.nodes[i].addr, g_client.nodes[i].port);
            else if (held && !efs_client_node_is_down(g_client.nodes[i].id))
                fprintf(stderr, " node %u (%s:%u)", g_client.nodes[i].id,
                        g_client.nodes[i].addr, g_client.nodes[i].port);
        }
        fputc('\n', stderr);
        fflush(stderr);
        ret = 1;
        goto out;
    }
    {
        char hex[2 * EFS_OPID_UUID_LEN + 1];
        for (unsigned i = 0; i < EFS_OPID_UUID_LEN; i++)
            snprintf(hex + 2 * i, 3, "%02x", g_client.opid_uuid[i]);
        printf("session uuid=%s epoch=%u\n", hex, g_client.opid_epoch);
    }
    if (boot_hold_members()) {
        ret = 1;
        goto out;
    }
    fflush(stdout);

    /* This is the process that serves the mount (the child, or the only
     * process under -f). Attach the recorder to it; the parent above has
     * already been excluded. */
    if (g_perf_want) {
        g_perf_pid = efs_start_perf_recorder(getpid(), g_perf_path);
        if (g_perf_pid < 0)
            fprintf(stderr, "Warning: could not start perf recorder; continuing without profiling\n");
        else
            fprintf(stderr, "efs-fuse perf recorder pid=%d -> %s\n", (int)g_perf_pid, g_perf_path);
        fflush(stderr);
    }
    if (g_strace_want) {
        g_strace_pid = efs_start_strace_recorder(getpid(), g_strace_path);
        if (g_strace_pid < 0)
            fprintf(stderr, "Warning: could not start strace; continuing without it\n");
        else
            fprintf(stderr, "efs-fuse strace pid=%d -> %s\n", (int)g_strace_pid, g_strace_path);
        fflush(stderr);
    }

    struct fuse_lowlevel_ops session_ops = efs_ll_ops;
#if EFS_FAULTS
    /* The U1 whole-range fallback hook targets the ordinary write callback.
     * libfuse otherwise prefers write_buf, which owns full chunks directly.
     * Select the existing callback only for the explicit mounted fault test. */
    if (getenv("EFS_FAULT_U1_PATCH_REFUSE")) {
        session_ops.write_buf = NULL;
        fprintf(stderr, "u1-mounted callback=write\n");
    }
#endif
    g_fuse_se = fuse_session_new(&args, &session_ops, sizeof(session_ops), NULL);
    if (g_fuse_se == NULL) {
        ret = 1;
        goto out;
    }

    if (fuse_set_signal_handlers(g_fuse_se) != 0) {
        fuse_session_destroy(g_fuse_se);
        g_fuse_se = NULL;
        ret = 1;
        goto out;
    }

    /* Idle limits do not bound active request workers. Each worker owns
     * a FUSE receive buffer, stack and TLS scratch outside the cache cap. */
    config = efs_fuse_worker_config(&opts);
    if (!config) {
        fuse_remove_signal_handlers(g_fuse_se);
        fuse_session_destroy(g_fuse_se);
        g_fuse_se = NULL;
        ret = 1;
        goto out;
    }

    /* K535: a start that will be refused is refused before it mounts. */
    if (efs_stop_claim(opts.mountpoint) != 0) {
        fprintf(stderr, "efs-fuse: cannot establish safe-stop control channel\n");
        fuse_loop_cfg_destroy(config);
        fuse_remove_signal_handlers(g_fuse_se);
        fuse_session_destroy(g_fuse_se);
        g_fuse_se = NULL;
        ret = 1;
        goto out;
    }

    if (fuse_session_mount(g_fuse_se, opts.mountpoint) != 0) {
        fuse_loop_cfg_destroy(config);
        fuse_remove_signal_handlers(g_fuse_se);
        fuse_session_destroy(g_fuse_se);
        g_fuse_se = NULL;
        ret = 1;
        goto out;
    }

    efs_stop_settings_text = client_settings_text;
    efs_stop_exit_callback = efs_control_end;
    if (efs_stop_start(opts.mountpoint, efs_control_drain) != 0) {
        fprintf(stderr, "efs-fuse: cannot establish safe-stop control channel\n");
        fuse_loop_cfg_destroy(config);
        fuse_remove_signal_handlers(g_fuse_se);
        fuse_session_unmount(g_fuse_se);
        fuse_session_destroy(g_fuse_se);
        g_fuse_se = NULL;
        ret = 1;
        goto out;
    }
    (void)ll_inval_start();
    efs_client_size_cut_hook = ll_inval_cut;
    struct loop_watch watch = { .session = g_fuse_se, .mu = PTHREAD_MUTEX_INITIALIZER };
    pthread_t observer;
    int ready = efs_cond_init(&watch.cv) == 0;
    int watching = ready && pthread_create(&observer, NULL, watch_loop_exit, &watch) == 0;
    if (!watching)
        fprintf(stderr, "efs-fuse: cannot observe active calls during unmount\n");
    ret = fuse_session_loop_mt(g_fuse_se, config);
    if (watching) {
        pthread_mutex_lock(&watch.mu);
        watch.done = 1;
        pthread_cond_signal(&watch.cv);
        pthread_mutex_unlock(&watch.mu);
        pthread_join(observer, NULL);
    }
    if (ready)
        pthread_cond_destroy(&watch.cv);
    pthread_mutex_destroy(&watch.mu);
    efs_delegation_stop_callbacks();
    fuse_loop_cfg_destroy(config);
    efs_stop_detach();
    ll_inval_stop();

    /* K614: a second SIGTERM, SIGHUP or SIGINT while the unmount flushes, settles and revokes the session
     * must not end the process before the revoke. Removing libfuse's handlers here would give those signals
     * their default action; keeping them would let one call fuse_session_exit() on the session that
     * fuse_session_destroy() frees. Ignored until the process ends, so only SIGKILL ends it earlier:
     * fuse_remove_signal_handlers() below resets only libfuse's own handlers, and compares se without reading it. */
    {
        struct sigaction ign;
        memset(&ign, 0, sizeof ign);
        ign.sa_handler = SIG_IGN;
        sigemptyset(&ign.sa_mask);
        (void)sigaction(SIGHUP, &ign, NULL);
        (void)sigaction(SIGINT, &ign, NULL);
        (void)sigaction(SIGTERM, &ign, NULL);
    }
    fuse_session_unmount(g_fuse_se);
    fuse_session_destroy(g_fuse_se);
    efs_stop_finish();
    fuse_remove_signal_handlers(g_fuse_se);
    g_fuse_se = NULL;

out:
    if (g_fuse_ready_wr >= 0) {
        close(g_fuse_ready_wr);
        g_fuse_ready_wr = -1;
    }
    free(opts.mountpoint);
    fuse_opt_free_args(&args);
    return ret;
}
