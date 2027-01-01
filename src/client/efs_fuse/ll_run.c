#include "delegation.h"
#include "attr_wait.h"
#include "efs/metrics.h"
/* efs-fuse: low-level operation bodies (the *_run functions, read, readdir and friends). */
#include "fuse_internal.h"
#include "ll_run.h"
#include "support.h"
#include "getattr.h"
#include "open.h"
#include "append.h"
#include "write.h"
#include "namespace.h"
#include "release.h"
#include "plock_init.h"
#include "lookup.h"
#include "../reply_buffers.h"

/* K342: an EIO reply is otherwise silent on several paths (read, a blocking write()'s EAGAIN, the name calls), so each
 * one names its handler and the request's age. Diagnostic only; a fenced mount answers every call EIO, hence the cap. */
static __thread uint64_t ll_t0;
/* K517: map internal EBUSY at the reply boundary (main.c and delegation.c send through here too). EBUSY here means
 * a wait was used up or the client is stopping; Linux lists no EBUSY for those calls, so the program gets EIO. The one
 * exception is the .find fetch limit, which has its own value. */
void ll_reply_err(fuse_req_t req, int err, const char *call, uint64_t ms)
{
    static unsigned told;
    int busy = err == EBUSY;
    if (busy)
        err = EIO;
    else if (err == EFS_ERRNO_FIND_LIMIT)
        err = EBUSY;
    else if (err >= 4096) /* Never send an unrecognized private value to the kernel. */
        err = EIO;
    if (err == EIO && __atomic_fetch_add(&told, 1, __ATOMIC_RELAXED) < 1000)
        fprintf(stderr, "reply-eio call=%s ms=%llu%s\n", call, (unsigned long long)ms, busy ? " was=EBUSY" : "");
    fuse_reply_err(req, err);
}
#define fuse_reply_err(req, err) ll_reply_err(req, err, __func__, stats_now_ms() - ll_t0)

/* K398: a mount of a cluster that no longer exists serves nothing but its own .efs files. */
#define LL_REPLACED(req, ino) do { if (!virt_kind(ino) && efs_client_other_cluster()) { \
    fuse_reply_err(req, EIO); return; } } while (0)
/* K465: one request's metadata calls share one end, and a SIGKILL, no other signal, ends their waits. Scoped around
 * the handler's work: left before the reply, which frees req, and before a parked call is handed on. follow_only: the
 * RPCs keep the bounds of a caller without a scope. A dying caller never sees the errno, so none is turned into
 * EINTR. */
struct ll_request { struct efs_request_end end; struct efs_wait_scope scope; };
static void ll_request_leave(struct ll_request *q)
{
    (void)fuse_interrupt_end(0);
    efs_wait_scope_leave(&q->scope);
    efs_request_end_leave(&q->end);
}
#define LL_REQUEST(q) struct ll_request q __attribute__((cleanup(ll_request_leave))); efs_request_end_enter(&q.end); \
    efs_wait_scope_enter(&q.scope, 0); q.scope.follow_only = 1; fuse_kill_watch()

void ll_lookup(fuse_req_t req, fuse_ino_t parent, const char *name)
{
    LL_REPLACED(req, parent);
    struct fuse_entry_param e;
    int rc;
    struct deep_callback_sample path_sample = deep_callback_begin(req, name);
    struct attr_call call = {.req = req, .ino = parent, .name = name};
    efs_attr_call_begin(&call);
    t_req = req;
    ll_t0 = stats_now_ms();
    {
        LL_REQUEST(q);
        rc = efs_fuse_lookup_at(parent, name, &e);
    }
    t_req = NULL;
    if (efs_attr_call_parked(&call))
        return;
    deep_callback_reply_begin(&path_sample);
    if (rc)
        fuse_reply_err(req, -rc);
    else {
        fuse_reply_entry(req, &e);
        /* Also release lookup-only queries (stat has no RELEASE callback).
         * Queue after the reply; the notifier must not run inline while the
         * kernel holds the lookup's directory locks. */
        if (virt_kind(e.ino) == 3)
            ll_inval_entry(parent, name);
    }
    deep_callback_end(path_sample, "LOOKUP", parent, rc);
}

void ll_forget(fuse_req_t req, fuse_ino_t ino, uint64_t nlookup)
{
    if (virt_kind(ino) == 3)
        vq_nlookup_sub(ino, nlookup);
    fuse_reply_none(req);
}

void ll_forget_multi(fuse_req_t req, size_t count,
                            struct fuse_forget_data *forgets)
{
    size_t i;
    for (i = 0; i < count; i++) {
        if (virt_kind(forgets[i].ino) == 3)
            vq_nlookup_sub(forgets[i].ino, forgets[i].nlookup);
    }
    fuse_reply_none(req);
}

void ll_getattr(fuse_req_t req, fuse_ino_t ino, struct fuse_file_info *fi)
{
    LL_REPLACED(req, ino);
    struct stat st;
    int rc;
    struct deep_callback_sample path_sample = deep_callback_begin(req, NULL);
    struct attr_call call = {.req = req, .ino = ino};
    efs_attr_call_begin(&call);
    t_req = req;
    ll_t0 = stats_now_ms();
    {
        LL_REQUEST(q);
        rc = efs_fuse_getattr_ino(ino, &st, fi);
    }
    t_req = NULL;
    if (efs_attr_call_parked(&call))
        return;
    deep_callback_reply_begin(&path_sample);
    if (rc)
        fuse_reply_err(req, -rc);
    else
        fuse_reply_attr(req, &st, 0.0);
    deep_callback_end(path_sample, "GETATTR", ino, rc);
}

void ll_setattr_run(fuse_req_t req, fuse_ino_t ino, struct stat *attr,
                       int to_set, struct fuse_file_info *fi)
{
    LL_REPLACED(req, ino);
    struct stat st;
    off_t old_size = -1;
    int rc;
    t_req = req;
    ll_t0 = stats_now_ms();
    if (to_set & FUSE_SET_ATTR_SIZE) {
        struct efs_inode row;
        /* K526: check before even the old-size lookup or a compound SETATTR.
         * The write extent needs a 32-bit exclusive chunk end. A truncate
         * record also bounds size / EFS_MIN_CHUNK_SIZE (apply_truncate_lazy_cmd).
         * open(O_TRUNC) always supplies zero directly. */
        if (attr->st_size > 0 &&
            (efs_write_extent_valid(0, (uint64_t)attr->st_size, fuse_chunk_size()) != EFS_OK ||
             (uint64_t)attr->st_size / EFS_MIN_CHUNK_SIZE > UINT32_MAX)) {
            t_req = NULL;
            fuse_reply_err(req, EFBIG);
            return;
        }
        /* Size only. st_blocks is not an input to truncate. */
        if (efs_client_stat_ino((efs_ino_t)ino, &row) == EFS_OK)
            old_size = (off_t)row.size;
    }
    {
        LL_REQUEST(q);
        rc = efs_fuse_setattr_ino(ino, attr, to_set, fi, &st);
    }
    t_req = NULL;
    /* K510: POSIX has no EBUSY for truncate() or ftruncate(), and no program retries it. Below this a BUSY keeps the
     * chunk dirty for the next try, so it is turned into EIO here, where the request answers. */
    if (rc == -EBUSY && (to_set & FUSE_SET_ATTR_SIZE))
        rc = -EIO;
    if (rc)
        fuse_reply_err(req, -rc);
    else {
        fuse_reply_attr(req, &st, 0.0);
        /* Shrink only. notify_inval_inode looks the inode up and can
         * pin pages that close would have forgotten — a grow after
         * create then races posix2 overlap. Truncate-to-zero wipes
         * all; otherwise drop pages at/after the new EOF. */
        if ((to_set & FUSE_SET_ATTR_SIZE) && old_size >= 0 &&
            attr->st_size < old_size) {
            if (attr->st_size <= 0)
                ll_inval_inode(ino, 0, 0);
            else
                ll_inval_inode(ino, attr->st_size,
                               (off_t)(((uint64_t)1 << 62) -
                                       (uint64_t)attr->st_size));
        }
    }
}

void ll_readlink(fuse_req_t req, fuse_ino_t ino)
{
    LL_REPLACED(req, ino);
    char buf[EFS_MAX_PATH];
    int rc;
    t_req = req;
    ll_t0 = stats_now_ms();
    {
        LL_REQUEST(q);
        rc = efs_fuse_readlink_ino(ino, buf, sizeof(buf));
    }
    t_req = NULL;
    if (rc)
        fuse_reply_err(req, -rc);
    else
        fuse_reply_readlink(req, buf);
}

void ll_mkdir_run(fuse_req_t req, fuse_ino_t parent, const char *name,
                     mode_t mode)
{
    LL_REPLACED(req, parent);
    efs_ino_t new_ino = 0;
    struct fuse_entry_param e;
    struct efs_inode created = {0};
    int rc;
    struct deep_callback_sample path_sample = deep_callback_begin(req, name);
    t_req = req;
    ll_t0 = stats_now_ms();
    {
        LL_REQUEST(q);
        uint64_t previous = efs_client_rpc_deadline_ms();
        uint64_t deadline = stats_now_ms() + 30000;
        if (previous && previous < deadline) deadline = previous;
        efs_client_rpc_set_deadline_ms(deadline);
        rc = efs_fuse_mkdir_at(parent, name, mode, &new_ino, &created);
        if (rc == 0) {
            /* CREATE already returned the authoritative committed row. As for
             * regular CREATE, reply that exact identity and attributes rather
             * than starting another GETATTR after success. Zero cache timeouts
             * still require fresh authorization/attributes on later operations. */
            if (created.ino != new_ino || !efs_mode_is_dir(created.mode))
                rc = -EIO;
            else
                fill_entry_row((fuse_ino_t)new_ino, &e, &created);
        }
        efs_client_rpc_set_deadline_ms(previous);
    }
    t_req = NULL;
    deep_callback_reply_begin(&path_sample);
    if (rc)
        fuse_reply_err(req, -rc);
    else
        fuse_reply_entry(req, &e);
    deep_callback_end(path_sample, "MKDIR", parent, rc);
}

void ll_unlink_run(fuse_req_t req, fuse_ino_t parent, const char *name)
{
    LL_REPLACED(req, parent);
    int rc;
    t_req = req;
    ll_t0 = stats_now_ms();
    {
        LL_REQUEST(q);
        uint64_t previous = efs_client_rpc_deadline_ms();
        efs_client_rpc_set_deadline_ms(previous && previous < efs_request_end_ms() ? previous : efs_request_end_ms());
        rc = efs_fuse_unlink_at(parent, name);
        efs_client_rpc_set_deadline_ms(previous);
    }
    t_req = NULL;
    fuse_reply_err(req, rc ? -rc : 0);
}

void ll_rmdir_run(fuse_req_t req, fuse_ino_t parent, const char *name)
{
    LL_REPLACED(req, parent);
    int rc;
    struct deep_callback_sample path_sample = deep_callback_begin(req, name);
    t_req = req;
    ll_t0 = stats_now_ms();
    /* Same namespace callback budget as MKDIR, covering parent reads and
     * same-opid admission retries together. Never extend an inherited bound. */
    {
        LL_REQUEST(q);
        uint64_t previous = efs_client_rpc_deadline_ms();
        uint64_t deadline = stats_now_ms() + 30000;
        if (previous && previous < deadline) deadline = previous;
        efs_client_rpc_set_deadline_ms(deadline);
        rc = efs_fuse_rmdir_at(parent, name);
        efs_client_rpc_set_deadline_ms(previous);
    }
    t_req = NULL;
    deep_callback_reply_begin(&path_sample);
    fuse_reply_err(req, rc ? -rc : 0);
    deep_callback_end(path_sample, "RMDIR", parent, rc);
}

void ll_symlink_run(fuse_req_t req, const char *link, fuse_ino_t parent,
                       const char *name)
{
    LL_REPLACED(req, parent);
    efs_ino_t new_ino = 0;
    struct fuse_entry_param e;
    int rc;
    t_req = req;
    ll_t0 = stats_now_ms();
    {
        LL_REQUEST(q);
        rc = efs_fuse_symlink_at(link, parent, name, &new_ino);
        if (rc == 0)
            rc = lookup_fill_committed((fuse_ino_t)new_ino, &e, "symlink",
                                       parent, name);
    }
    t_req = NULL;
    if (rc)
        fuse_reply_err(req, -rc);
    else
        fuse_reply_entry(req, &e);
}

void ll_rename_run(fuse_req_t req, fuse_ino_t parent, const char *name,
                      fuse_ino_t newparent, const char *newname,
                      unsigned int flags)
{
    LL_REPLACED(req, parent);
    int rc;
    efs_ino_t src_ino = 0;
    t_req = req;
    ll_t0 = stats_now_ms();
    {
        LL_REQUEST(q);
        rc = efs_fuse_rename_at(parent, name, newparent, newname, flags, &src_ino);
    }
    t_req = NULL;
    (void)src_ino;
    fuse_reply_err(req, rc ? -rc : 0);
}

void ll_link_run(fuse_req_t req, fuse_ino_t ino, fuse_ino_t newparent,
                    const char *newname)
{
    LL_REPLACED(req, ino);
    struct fuse_entry_param e;
    int rc;
    t_req = req;
    ll_t0 = stats_now_ms();
    {
        LL_REQUEST(q);
        uint64_t previous = efs_client_rpc_deadline_ms();
        efs_client_rpc_set_deadline_ms(previous && previous < efs_request_end_ms() ? previous : efs_request_end_ms());
        rc = efs_fuse_link_at(ino, newparent, newname);
        if (rc == 0)
            rc = lookup_fill_committed(ino, &e, "link", newparent, newname);
        efs_client_rpc_set_deadline_ms(previous);
    }
    t_req = NULL;
    if (rc)
        fuse_reply_err(req, -rc);
    else
        fuse_reply_entry(req, &e);
}

void ll_open_run(fuse_req_t req, fuse_ino_t ino, struct fuse_file_info *fi)
{
    LL_REPLACED(req, ino);
    int rc;
    t_req = req;
    ll_t0 = stats_now_ms();
    struct open_call call = {.req = req};
    efs_open_call_begin(&call);
    {
        LL_REQUEST(q);
        rc = efs_fuse_open_ino(ino, fi);
    }
    t_req = NULL;
    if (efs_open_call_parked(&call, ino, NULL, fi, NULL))
        return;
    ll_finish_open(req, ino, fi, rc);
}

void ll_finish_open(fuse_req_t req, fuse_ino_t ino, struct fuse_file_info *fi, int rc)
{
    t_req = req;
    ll_t0 = stats_now_ms();
    lookup_pin_open_done(req, rc);
    t_req = NULL;
    if (rc)
        fuse_reply_err(req, -rc);
    else if (fuse_reply_open(req, fi) != 0)
        (void)efs_fuse_release_ino(ino, fi);
}

/* Per-worker reply buffer. A malloc(1 MiB)/free per READ request sat
 * above glibc's mmap threshold on every call (fresh pages, kernel memset
 * and rmqueue in the read profile of a 20 GiB dd, Oct 1 2026); the
 * worker keeps one buffer sized to the largest request it has seen. */
#define LL_READ_BUF_MAX (16u << 20)

/* Preserve the single owner-query budget across an entire data request,
 * including the read copy fallback and every sparse-seek layout window. */
#define LL_DATA_DEADLINE_MS 16000u
static uint64_t ll_data_deadline_begin(void)
{
    uint64_t previous = efs_client_rpc_deadline_ms();
    uint64_t deadline = stats_now_ms() + LL_DATA_DEADLINE_MS;
    if (previous && previous < deadline)
        deadline = previous;
    efs_client_rpc_set_deadline_ms(deadline);
    return previous;
}

static void ll_data_deadline_restore(uint64_t *previous)
{
    efs_client_rpc_set_deadline_ms(*previous);
}

#define LL_READ_REFS_MAX 32
static void ll_read_body(fuse_req_t req, fuse_ino_t ino, size_t size, off_t off,
                    struct fuse_file_info *fi)
{
    EFS_METRIC_SCOPE(EM_FUSE_READ);
    char *buf;
    int n, owned = 0, waits = 0;
    t_req = req;
    ll_t0 = stats_now_ms();
    /* Zero-copy reply: a chunk-aligned read whose chunks are all in the
     * read cache goes to the kernel as one writev of the cached images
     * (fuse_reply_iov; fuse_reply_data would copy a multi-buffer vector
     * into a fresh allocation in libfuse 3.10). Anything else — a
     * partial chunk, a miss, a dirty overlay, a span — takes the copy
     * path below. */
    if (efs_client_strict_ino != ino && virt_kind(ino) == 0 && size <= LL_READ_BUF_MAX &&
        !fuse_odirect_unaligned(fi, off, size)) {
        efs_ino_t file = efs_file_ino(fi, (efs_ino_t)ino);
        struct efs_read_ref refs[LL_READ_REFS_MAX];
        int nr = efs_client_read_refs(file, (uint64_t)off, size, refs,
                                      LL_READ_REFS_MAX);
        /* K684: the size was not reached in time: the copy path below waits for it (once). */
        if (nr == EFS_ERR_NET) {
            waits = 1;
            nr = 0;
        } else if (nr < 0 || efs_client_rpc_past_deadline()) {
            for (int i = 0; i < nr; ++i)
                efs_rdcache_unpin(refs[i].pin);
            t_req = NULL;
            fuse_reply_err(req, EIO);
            return;
        }
        if (nr > 0) {
            struct iovec iov[LL_READ_REFS_MAX];
            for (int i = 0; i < nr; i++) {
                iov[i].iov_base = (void *)(uintptr_t)refs[i].data;
                iov[i].iov_len = refs[i].len;
            }
            t_req = NULL;
            fuse_reply_iov(req, iov, nr);
            for (int i = 0; i < nr; i++)
                efs_rdcache_unpin(refs[i].pin);
            {
                static int logged; /* once, from any reader thread */
                if (!__atomic_exchange_n(&logged, 1, __ATOMIC_RELAXED))
                    fprintf(stderr, "efs: read reply zero-copy active (iov=%d size=%zu)\n", nr, size);
            }
            return;
        }
    }
    if (!waits && efs_client_rpc_past_deadline()) {
        t_req = NULL;
        fuse_reply_err(req, EIO);
        return;
    }
    buf = size <= LL_READ_BUF_MAX
              ? reply_buffer_get(0, size < 4096 ? 4096 : size) : NULL;
    if (!buf) {
        buf = malloc(size ? size : 1);
        owned = 1;
    }
    if (!buf) {
        t_req = NULL;
        fuse_reply_err(req, ENOMEM);
        return;
    }
    n = efs_fuse_read_ino(ino, buf, size, off, fi);
    t_req = NULL;
    if (efs_client_rpc_past_deadline())
        fuse_reply_err(req, EIO);
    else if (n < 0)
        fuse_reply_err(req, -n);
    else
        fuse_reply_buf(req, buf, (size_t)n);
    if (owned)
        free(buf);
}

/* K559: only a pending SIGKILL ends the wait for fragments not reached (K465, K472): a handled signal never fails a
 * read(). The pass in flight finishes first. */
static int ll_read_killed(void)
{
    return t_req && fuse_req_killed(t_req);
}

void ll_read(fuse_req_t req, fuse_ino_t ino, size_t size, off_t off,
             struct fuse_file_info *fi)
{
    uint64_t previous __attribute__((cleanup(ll_data_deadline_restore))) = ll_data_deadline_begin();
    struct efs_delegation_use use = {.reading = 1};
    ll_t0 = stats_now_ms();
    /* D92: a mount that knows it is fenced serves no byte it holds (the .efs files are its own text). */
    int rc = !virt_kind(ino) && efs_client_session_fenced() ? EFS_ERR_FENCED : efs_delegation_enter(fi, &use);
    if (rc == EFS_OK && use.shared)
        efs_client_strict_ino = ino;
    efs_client_read_right = rc == EFS_OK && use.owned;
    if (rc == EFS_OK) {
        struct efs_file_handle *h = efs_file_handle(fi);
        efs_read_seq_request(h ? &h->seq : NULL);
        efs_client_read_killed = ll_read_killed;
        efs_client_read_began = efs_wait_now_ms(); /* K684 */
        ll_read_body(req, ino, size, off, fi);
        efs_client_read_killed = NULL;
        efs_client_read_began = 0;
        efs_read_seq_request(NULL);
    } else
        fuse_reply_err(req, -efs_rc_to_errno(rc));
    efs_client_strict_ino = 0;
    efs_client_read_right = 0;
    efs_delegation_leave(&use);
}

void ll_write_run(fuse_req_t req, fuse_ino_t ino, const char *buf,
                     size_t size, off_t off, struct fuse_file_info *fi)
{
    int n;
    t_req = req;
    ll_t0 = stats_now_ms();
    n = efs_fuse_write(ino, buf, size, off, fi);
    t_req = NULL;
    if (n < 0)
        fuse_reply_err(req, -n);
    else
        fuse_reply_write(req, (size_t)n);
}

void ll_write_buf_run(fuse_req_t req, fuse_ino_t ino, struct fuse_bufvec *bufv,
                         off_t off, struct fuse_file_info *fi)
{
    int n;
    t_req = req;
    ll_t0 = stats_now_ms();
    n = efs_fuse_write_buf(ino, bufv, off, fi);
    t_req = NULL;
    if (n < 0)
        fuse_reply_err(req, -n);
    else
        fuse_reply_write(req, (size_t)n);
}

void ll_flush_run(fuse_req_t req, fuse_ino_t ino, struct fuse_file_info *fi)
{
    LL_REPLACED(req, ino);
    int rc;
    t_req = req;
    ll_t0 = stats_now_ms();
    rc = efs_fuse_flush_ino(ino, fi);
    int lock_rc = efs_fuse_plock_flush(ino, fi); /* K226: after the data, whatever its result */
    if (!rc)
        rc = lock_rc;
    t_req = NULL;
    fuse_reply_err(req, rc ? -rc : 0);
}

void ll_release(fuse_req_t req, fuse_ino_t ino, struct fuse_file_info *fi)
{
    int rc;
    t_req = req;
    ll_t0 = stats_now_ms();
    if (efs_dcache_trace_on())
        fprintf(stderr, "release ino=%llu begin\n", (unsigned long long)ino);
    rc = efs_fuse_release_ino(ino, fi);
    if (efs_dcache_trace_on())
        fprintf(stderr, "release ino=%llu rc=%d\n", (unsigned long long)ino, rc);
    t_req = NULL;
    fuse_reply_err(req, rc ? -rc : 0);
}

void ll_fsync_run(fuse_req_t req, fuse_ino_t ino, int datasync,
                     struct fuse_file_info *fi)
{
    LL_REPLACED(req, ino);
    int rc;
    t_req = req;
    ll_t0 = stats_now_ms();
    rc = efs_fuse_fsync_ino(ino, datasync, fi);
    t_req = NULL;
    fuse_reply_err(req, rc ? -rc : 0);
}

/* W26: fallocate. efs has no reservation (quota is charged at PUT, a
 * chunk that was never written is a hole the reader zero-fills), so the
 * only state a fallocate can change is the size:
 *   - mode 0, end past EOF  → extend like ftruncate (one size SETATTR;
 *     no zero fragments are written, no quota is reserved);
 *   - mode 0, end inside    → nothing to do, 0;
 *   - KEEP_SIZE inside EOF  → 0 (the bytes are already "allocated" in
 *     the only sense efs has);
 *   - KEEP_SIZE past EOF, PUNCH_HOLE, ZERO_RANGE, COLLAPSE, INSERT,
 *     UNSHARE → EOPNOTSUPP; the kernel then falls back where it can
 *     (glibc posix_fallocate writes, cp --sparse probes).
 * Without the handler libfuse answered ENOSYS, and the kernel's
 * fallocate() returned EOPNOTSUPP for every call including the extend.
 * The buffered writes are published before the size is read so an
 * extend to `end` never truncates bytes this client wrote past it. */
void ll_fallocate_run(fuse_req_t req, fuse_ino_t ino, int mode, off_t offset,
                         off_t length, struct fuse_file_info *fi)
{
    LL_REPLACED(req, ino);
    struct efs_inode row;
    uint64_t end;
    int rc, vk = virt_kind(ino);

    t_req = req;
    ll_t0 = stats_now_ms();
    if (vk) {
        t_req = NULL;
        fuse_reply_err(req, vk == 2 ? EISDIR : EACCES);
        return;
    }
    if (offset < 0 || length <= 0 ||
        (uint64_t)offset > UINT64_MAX - (uint64_t)length) {
        t_req = NULL;
        fuse_reply_err(req, EINVAL);
        return;
    }
    if (mode & ~FALLOC_FL_KEEP_SIZE) {
        t_req = NULL;
        fuse_reply_err(req, EOPNOTSUPP);
        return;
    }
    end = (uint64_t)offset + (uint64_t)length;
    rc = efs_append_flush_report("fallocate", (efs_ino_t)ino);
    if (rc != EFS_OK) {
        t_req = NULL;
        fuse_reply_err(req, rc == EFS_ERR_BUSY ? EIO : -efs_rc_to_errno(rc));
        return;
    }
    struct efs_metadata_barrier barrier = {0};
    rc = efs_client_stat_refresh((efs_ino_t)ino, &row);
    if (rc == EFS_OK)
        rc = efs_metadata_begin(&barrier, &row, 0);
    if (rc == EFS_OK)
        rc = efs_client_rpc_getattr(g_client.export_id, ino, &row);
    if (rc != EFS_OK)
        rc = rc == EFS_ERR_BUSY ? -EIO : fuse_stat_errno(rc);
    else if (efs_mode_is_dir(row.mode))
        rc = -EISDIR;
    else if (end > row.size && mode & FALLOC_FL_KEEP_SIZE)
        rc = -EOPNOTSUPP;
    /* K676: use the same extent and truncate-record limits as SETATTR,
     * before killing privileges or extending the file. */
#ifdef FUSE_USE_VERSION
    else if (efs_write_extent_valid(0, end, fuse_chunk_size()) != EFS_OK ||
             end / EFS_MIN_CHUNK_SIZE > UINT32_MAX)
#else
    /* Standalone callback fixtures have no negotiated chunk size. */
    else if (end > (uint64_t)UINT32_MAX * EFS_MIN_CHUNK_SIZE)
#endif
        rc = -EFBIG;
    else if (end > row.size) {
        LL_REQUEST(q); /* D238: ends 30 s after the last completed metadata call, as truncate(), not after a fixed 8 s */
        efs_client_metadata_seq = barrier.id.seq;
        rc = fuse_kill_privileges(ino);
        if (!rc) {
            rc = efs_client_extend(ino, end);
            rc = rc == EFS_ERR_BUSY ? -EIO : efs_rc_to_errno(rc);
        } else if (rc == -EBUSY)
            rc = -EIO;
        efs_client_metadata_seq = 0;
    }
    (void)fi;
    int end_rc = efs_metadata_end(&barrier);
    if (!rc)
        rc = end_rc == EFS_ERR_BUSY ? -EIO : efs_rc_to_errno(end_rc);
    t_req = NULL;
    fuse_reply_err(req, rc ? -rc : 0);
}

void ll_opendir(fuse_req_t req, fuse_ino_t ino, struct fuse_file_info *fi)
{
    LL_REPLACED(req, ino);
    struct efs_dirh *dh;
    int vk = virt_kind(ino);
    t_req = req;
    ll_t0 = stats_now_ms();
    if (vk == 1 || vk == 3) {
        t_req = NULL;
        fuse_reply_err(req, ENOTDIR);
        return;
    }
    if (vk == 2 || vk == 4) {
        if (!commands_enabled()) {
            t_req = NULL;
            fuse_reply_err(req, ENOENT);
            return;
        }
        dh = dirh_new((efs_ino_t)ino);
        if (!dh) {
            t_req = NULL;
            fuse_reply_err(req, ENOMEM);
            return;
        }
        if (fi)
            fi->fh = (uint64_t)(uintptr_t)dh;
        else
            dirh_free(dh);
        t_req = NULL;
        fuse_reply_open(req, fi);
        return;
    }
    {
        struct efs_inode row;
        int rc;
        {
            LL_REQUEST(q);
            rc = efs_client_stat_ino((efs_ino_t)ino, &row);
        }
        t_req = NULL;
        if (rc != EFS_OK) {
            fuse_reply_err(req, -fuse_stat_errno(rc));
            return;
        }
        if (!efs_mode_is_dir(row.mode)) {
            fuse_reply_err(req, ENOTDIR);
            return;
        }
        dh = dirh_new(row.ino);
        if (!dh) {
            fuse_reply_err(req, ENOMEM);
            return;
        }
        if (fi)
            fi->fh = (uint64_t)(uintptr_t)dh;
        else
            dirh_free(dh);
        fuse_reply_open(req, fi);
    }
}

void ll_readdir(fuse_req_t req, fuse_ino_t ino, size_t size, off_t off,
                       struct fuse_file_info *fi)
{
    LL_REPLACED(req, ino);
    struct efs_dirh *dh = (fi && fi->fh)
                              ? (struct efs_dirh *)(uintptr_t)fi->fh
                              : NULL;
    struct efs_dirh local;
    char *buf;
    size_t used = 0;
    off_t cookie = 1;
    int rc;

    t_req = req;
    ll_t0 = stats_now_ms();
    if (!dh) {
        memset(&local, 0, sizeof(local));
        local.ino = (efs_ino_t)ino;
        local.parent_ino = FUSE_ROOT_ID;
        local.self_mode = S_IFDIR | 0755;
        local.parent_mode = S_IFDIR | 0755;
        dh = &local;
    }
    /* rewinddir(): offset 0 reads the directory again (K522). Virtual entries do not change. */
    if (off == 0 && dh->listed && !virt_kind(ino))
        dirh_rewind(dh);
    /* Cookies: 1='.', 2='..', 3.. = entries. Last emitted is 2+count.
     * The kernel's next READDIR passes that cookie as off. */
    if (dh->done && off >= 2 + (off_t)dh->col.count) {
        t_req = NULL;
        fuse_reply_buf(req, "", 0);
        return;
    }
    /* Entry i has cookie i + 3. Without a handle nothing is kept, so list all. */
    size_t first = off > 2 ? (size_t)off - 2 : 0;
    if (!dh->listed || (!dh->done && dh->col.count <= first)) {
        {
            LL_REQUEST(q);
            rc = dirh_fill(dh, ino, dh == &local ? SIZE_MAX : first);
        }
        if (rc != 0) {
            t_req = NULL;
            if (dh == &local) {
                free(local.col.ents);
                free(local.col.name_index);
            }
            fuse_reply_err(req, -rc);
            return;
        }
    }
    /* One reply buffer per FUSE worker; a du does ~2 READDIRs per
     * directory and malloc/free of the 128 KiB were visible (cfree 3.8 %
     * of client cycles on the Spark profile). */
    buf = reply_buffer_get(1, size ? size : 1);
    if (!buf) {
        t_req = NULL;
        if (dh == &local)
            free(local.col.ents);
        fuse_reply_err(req, ENOMEM);
        return;
    }
    if (off < cookie) {
        if (dirbuf_add(req, buf, size, &used, ".", ino, dh->self_mode, cookie))
            goto send;
    }
    cookie++;
    if (off < cookie) {
        if (dirbuf_add(req, buf, size, &used, "..", dh->parent_ino,
                       dh->parent_mode, cookie))
            goto send;
    }
    /* Start at the caller's place, not at entry 0. */
    for (size_t i = first; i < dh->col.count; i++)
        if (dirbuf_add(req, buf, size, &used, dh->col.ents[i].name,
                       (fuse_ino_t)dh->col.ents[i].st.st_ino,
                       dh->col.ents[i].st.st_mode, (off_t)i + 3))
            break;
    /* .stats / .find are lookup-only (same as the high-level path
     * intercept). Emitting them here makes shutil.rmtree / posix listdir
     * see reserved names and fail unlink with EACCES. */
send:
    t_req = NULL;
    fuse_reply_buf(req, buf, used);
    if (dh == &local)
        free(local.col.ents);
}

void ll_releasedir(fuse_req_t req, fuse_ino_t ino,
                          struct fuse_file_info *fi)
{
    (void)ino;
    if (fi && fi->fh)
        dirh_free((struct efs_dirh *)(uintptr_t)fi->fh);
    fuse_reply_err(req, 0);
}

void ll_statfs(fuse_req_t req, fuse_ino_t ino)
{
    LL_REPLACED(req, ino);
    struct statvfs stbuf;
    int rc;
    (void)ino;
    t_req = req;
    ll_t0 = stats_now_ms();
    {
        LL_REQUEST(q);
        rc = efs_fuse_statfs(NULL, &stbuf);
    }
    t_req = NULL;
    if (rc)
        fuse_reply_err(req, -rc);
    else
        fuse_reply_statfs(req, &stbuf);
}

void ll_access(fuse_req_t req, fuse_ino_t ino, int mask)
{
    LL_REPLACED(req, ino);
    int rc;
    struct deep_callback_sample path_sample = deep_callback_begin(req, NULL);
    t_req = req;
    ll_t0 = stats_now_ms();
    {
        LL_REQUEST(q);
        rc = efs_fuse_access_ino(ino, mask);
    }
    t_req = NULL;
    deep_callback_reply_begin(&path_sample);
    fuse_reply_err(req, rc ? -rc : 0);
    deep_callback_end(path_sample, "ACCESS", ino, rc);
}

/* nfsd creates through vfs_create, which the FUSE kernel module turns
 * into FUSE_MKNOD, not FUSE_CREATE (only open(O_CREAT) uses the atomic
 * create). With no .mknod handler libfuse replied ENOSYS and the NFS
 * client saw EIO for every create. Regular files reuse the create path;
 * there is no open here, so no fh/open-note bookkeeping. */
void ll_mknod_run(fuse_req_t req, fuse_ino_t parent, const char *name,
                     mode_t mode, dev_t rdev)
{
    LL_REPLACED(req, parent);
    efs_ino_t new_ino = 0;
    struct fuse_entry_param e;
    int rc;
    (void)rdev;
    t_req = req;
    ll_t0 = stats_now_ms();
    if (!S_ISREG(mode))
        rc = -EPERM;
    else {
        LL_REQUEST(q);
        rc = efs_fuse_create_at(parent, name, mode, NULL, &new_ino, NULL);
        if (rc == 0)
            rc = lookup_fill_committed((fuse_ino_t)new_ino, &e, "mknod",
                                       parent, name);
    }
    t_req = NULL;
    if (rc)
        fuse_reply_err(req, -rc);
    else
        fuse_reply_entry(req, &e);
}

void ll_create_run(fuse_req_t req, fuse_ino_t parent, const char *name,
                      mode_t mode, struct fuse_file_info *fi)
{
    LL_REPLACED(req, parent);
    t_req = req;
    ll_t0 = stats_now_ms();
    struct open_call call = {.req = req};
    efs_open_call_begin(&call);
    struct efs_inode created = {0};
    int rc;
    {
        LL_REQUEST(q);
        rc = efs_fuse_create_at(parent, name, mode, fi, NULL, &created);
    }
    t_req = NULL;
    if (efs_open_call_parked(&call, parent, name, fi, &created)) {
        return;
    }
    ll_finish_create(req, fi, &created, rc);
}

void ll_finish_create(fuse_req_t req, struct fuse_file_info *fi,
                      const struct efs_inode *result, int rc)
{
    struct fuse_entry_param e;
    const struct efs_inode created = *result;
    t_req = req;
    ll_t0 = stats_now_ms();
    int opened = (rc == 0);
    if (rc == 0 && created.ino) {
        /* CREATE already returned this committed row. A fresh GETATTR here
         * adds a quorum read solely to construct the same syscall's reply.
         * Keep zero attribute/entry TTLs and do not populate the lookup memo:
         * subsequent fstat and peer mutations still use their normal path. */
        struct stat st;
        fill_stat_from_inode(&st, &created);
        fill_entry((fuse_ino_t)created.ino, &e, &st);
    } else if (rc == 0) {
        /* O_CREAT without O_EXCL may have opened an existing file. */
        rc = lookup_fill((fuse_ino_t)efs_file_ino(fi, 0), &e, fi);
    }
    t_req = NULL;
    if (rc) {
        /* A successful open followed by failed reply construction has no
         * kernel descriptor and therefore will never receive RELEASE. */
        if (opened)
            (void)efs_fuse_release_ino(0, fi);
        fuse_reply_err(req, -rc);
    } else if (fuse_reply_create(req, &e, fi) != 0) {
        /* Interrupted requests may reject the reply after CREATE/HOLD has
         * committed. Keep the namespace effect, release only our open ref. */
        (void)efs_fuse_release_ino(e.ino, fi);
    }
}

void ll_getlk(fuse_req_t req, fuse_ino_t ino, struct fuse_file_info *fi,
                     struct flock *lock)
{
    LL_REPLACED(req, ino);
    int rc;
    t_req = req;
    ll_t0 = stats_now_ms();
    rc = efs_fuse_getlk_ino(ino, fi, lock);
    t_req = NULL;
    if (rc)
        fuse_reply_err(req, -rc);
    else
        fuse_reply_lock(req, lock);
}

void ll_setlk(fuse_req_t req, fuse_ino_t ino, struct fuse_file_info *fi,
                     struct flock *lock, int sleep)
{
    LL_REPLACED(req, ino);
    int rc;
    t_req = req;
    ll_t0 = stats_now_ms();
    if (!sleep || lock->l_type == F_UNLCK) {
        /* K518: a non-blocking lock or an unlock waits for an operation number as the request does (its end); F_SETLKW
         * keeps its own wait */
        LL_REQUEST(q);
        rc = efs_fuse_setlk_ino(ino, fi, lock, sleep);
    } else
        rc = efs_fuse_setlk_ino(ino, fi, lock, sleep);
    t_req = NULL;
    fuse_reply_err(req, rc ? -rc : 0);
}

void ll_flock(fuse_req_t req, fuse_ino_t ino, struct fuse_file_info *fi,
                     int op)
{
    LL_REPLACED(req, ino);
    int rc;
    t_req = req;
    ll_t0 = stats_now_ms();
    rc = efs_fuse_flock_ino(ino, fi, op);
    t_req = NULL;
    fuse_reply_err(req, rc ? -rc : 0);
}

void ll_lseek(fuse_req_t req, fuse_ino_t ino, off_t off, int whence,
                     struct fuse_file_info *fi)
{
    LL_REPLACED(req, ino);
    uint64_t previous __attribute__((cleanup(ll_data_deadline_restore))) = ll_data_deadline_begin();
    off_t r;
    t_req = req;
    ll_t0 = stats_now_ms();
    r = efs_fuse_lseek_ino(ino, off, whence, fi);
    t_req = NULL;
    if (efs_client_rpc_past_deadline())
        fuse_reply_err(req, EIO);
    else if (r < 0)
        fuse_reply_err(req, (int)-r);
    else
        fuse_reply_lseek(req, r);
}

static int xattr_user_name(const char *name)
{
    size_t n;

    if (!name || !name[0])
        return -EINVAL;
    n = strlen(name);
    if (n > EFS_XATTR_NAME_MAX)
        return -ERANGE;
    /* security.* and system.* stay unsupported. Accepting them makes every
     * create pay a Raft round trip for the LSM label. */
    if (strncmp(name, "user.", 5) != 0)
        return -EOPNOTSUPP;
    if (n == 5)
        return -EINVAL;
    return 0;
}

/* K478: a members' BUSY answer to an xattr call is EIO; efs_rc_to_errno keeps EBUSY for the other callers */
static int xattr_rc_to_errno(int rc)
{
    return rc == EFS_ERR_BUSY ? -EIO : efs_rc_to_errno(rc);
}

void ll_setxattr_run(fuse_req_t req, fuse_ino_t ino, const char *name,
                        const char *value, size_t size, int flags)
{
    LL_REPLACED(req, ino);
    int rc;

    t_req = req;
    ll_t0 = stats_now_ms();
    rc = xattr_user_name(name);
    if (rc == 0 && virt_kind(ino))
        rc = -EOPNOTSUPP;
    if (rc == 0 && size > EFS_XATTR_VALUE_MAX)
        rc = -ERANGE;
    if (rc == 0) {
        uint32_t fl = (uint32_t)flags;

        if ((fl & ~(EFS_XATTR_CREATE | EFS_XATTR_REPLACE)) != 0 ||
            ((fl & EFS_XATTR_CREATE) && (fl & EFS_XATTR_REPLACE)))
            rc = -EINVAL;
    }
    if (rc == 0) {
        {
            LL_REQUEST(q);
            rc = efs_client_rpc_xattr(g_client.export_id, (efs_ino_t)ino,
                                      EFS_XATTR_SET, (uint32_t)flags, name,
                                      (uint16_t)strlen(name), value, (uint32_t)size,
                                      NULL, NULL);
            if (rc)
                rc = xattr_rc_to_errno(rc);
        }
    }
    t_req = NULL;
    fuse_reply_err(req, rc ? -rc : 0);
}

void ll_getxattr(fuse_req_t req, fuse_ino_t ino, const char *name,
                        size_t size)
{
    LL_REPLACED(req, ino);
    uint8_t buf[EFS_XATTR_VALUE_MAX];
    uint32_t n = sizeof(buf);
    int rc;

    t_req = req;
    ll_t0 = stats_now_ms();
    rc = xattr_user_name(name);
    if (rc == 0 && virt_kind(ino))
        rc = -EOPNOTSUPP;
    if (rc == 0) {
        {
            LL_REQUEST(q);
            rc = efs_client_rpc_xattr(g_client.export_id, (efs_ino_t)ino,
                                      EFS_XATTR_GET, 0, name,
                                      (uint16_t)strlen(name), NULL, 0, buf, &n);
            if (rc)
                rc = xattr_rc_to_errno(rc);
        }
    }
    t_req = NULL;
    if (rc)
        fuse_reply_err(req, -rc);
    else if (size == 0)
        fuse_reply_xattr(req, n);
    else if (size < n)
        fuse_reply_err(req, ERANGE);
    else
        fuse_reply_buf(req, (const char *)buf, n);
}

void ll_listxattr(fuse_req_t req, fuse_ino_t ino, size_t size)
{
    LL_REPLACED(req, ino);
    uint8_t buf[EFS_XATTR_BLOB_MAX];
    uint32_t n = sizeof(buf);
    int rc = 0;

    t_req = req;
    ll_t0 = stats_now_ms();
    if (virt_kind(ino))
        rc = -EOPNOTSUPP;
    if (rc == 0) {
        {
            LL_REQUEST(q);
            rc = efs_client_rpc_xattr(g_client.export_id, (efs_ino_t)ino,
                                      EFS_XATTR_LIST, 0, NULL, 0, NULL, 0, buf, &n);
            if (rc)
                rc = xattr_rc_to_errno(rc);
        }
    }
    t_req = NULL;
    if (rc)
        fuse_reply_err(req, -rc);
    else if (size == 0)
        fuse_reply_xattr(req, n);
    else if (size < n)
        fuse_reply_err(req, ERANGE);
    else
        fuse_reply_buf(req, (const char *)buf, n);
}

void ll_removexattr_run(fuse_req_t req, fuse_ino_t ino, const char *name)
{
    LL_REPLACED(req, ino);
    int rc;

    t_req = req;
    ll_t0 = stats_now_ms();
    rc = xattr_user_name(name);
    if (rc == 0 && virt_kind(ino))
        rc = -EOPNOTSUPP;
    if (rc == 0) {
        {
            LL_REQUEST(q);
            rc = efs_client_rpc_xattr(g_client.export_id, (efs_ino_t)ino,
                                      EFS_XATTR_REMOVE, 0, name,
                                      (uint16_t)strlen(name), NULL, 0, NULL, NULL);
            if (rc)
                rc = xattr_rc_to_errno(rc);
        }
    }
    t_req = NULL;
    fuse_reply_err(req, rc ? -rc : 0);
}
