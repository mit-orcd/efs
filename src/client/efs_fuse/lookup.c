/* efs-fuse: lookup, setattr and deep-callback sampling. */
#include "fuse_internal.h"
#include "delegation.h"
#include "lookup.h"
#include "support.h"
#include "find_res.h"
#include "getattr.h"
#include "namespace.h"
#include "open.h"
#include "release.h"
#include "../commands/source.h"

void fill_entry(fuse_ino_t ino, struct fuse_entry_param *e,
                       const struct stat *st)
{
    memset(e, 0, sizeof(*e));
    e->ino = ino;
    e->generation = 1;
    e->attr = *st;
    e->attr.st_ino = ino;
    e->attr_timeout = 0.0;
    e->entry_timeout = 0.0;
}

/* K159: the retried LOOKUP holds the OPEN lease.
 *
 * An OPEN that answers ESTALE (its inode was replaced by a rename; K131) makes the kernel walk the path
 * again. With entry_timeout 0 the walk is: a LOOKUP that returns the new nodeid (the kernel queues a
 * FORGET for it and drops the dentry), a second LOOKUP, then the OPEN. If the name is replaced once more
 * in between, the second OPEN is ESTALE too and the application sees it. The walk runs in the same task,
 * so the ESTALE'd OPEN arms that pid (lookup_pin_open_done); every LOOKUP of a regular file by an armed
 * pid takes the OPEN lease inside the LOOKUP (an internal O_RDONLY open of the nodeid, checked as the
 * caller, repeated while the file is gone, bounded by K159_TRIES), holding at most one reference per
 * pid: a later LOOKUP replaces it. FORGET does not touch a pin. The kernel's own OPEN then finds the
 * inode held.
 *
 * Cost: nothing on any LOOKUP or OPEN that did not follow an ESTALE (one relaxed load of each of two
 * counters that are zero). The arming and the pid's reference end together with the pid's next OPEN
 * answer: granted or refused (the OPEN took its own lease or the walk is over), or ESTALE after the walk was
 * taken (the kernel's single re-walk failed; the application sees it). Otherwise each ends when it is older
 * than the client's transport receive timeout (EFS_IO_TIMEOUT_MS, the longest one step of a walk can take;
 * session leases have no term of their own, they live until the session is fenced): lookup_pin_expire,
 * called every pass of the open retry worker (100 ms, also when idle), releases outside k159_mu and never
 * on another process's request; when the table is full (the oldest reference); and at unmount. Pid 0 (a task outside the daemon's pid namespace) is never armed. A held
 * reference is an ordinary open lease of this client's session: a client that dies or is fenced leaves it
 * to the session cleanup that reclaims every lease of that session. No sleep. At most K159_ARM armed pids
 * and K159_PINS held references. */
#define K159_ARM 16
#define K159_PINS 16
#define K159_TRIES 6
#define K159_AGE_US ((uint64_t)EFS_IO_TIMEOUT_MS * 1000u)
static pthread_mutex_t k159_mu = PTHREAD_MUTEX_INITIALIZER;
static struct { pid_t pid; int armed, walked; uint64_t us; } k159_arm[K159_ARM];
static struct { fuse_ino_t ino; pid_t pid; uint64_t seq, us; struct fuse_file_info fi; } k159_pin[K159_PINS];
static unsigned k159_armed_n, k159_pins_n;
static uint64_t k159_seq;

struct k159_gone { fuse_ino_t ino; struct fuse_file_info fi; };

/* k159_mu held. Clear the arming of `pid` and collect its references (all when pid is 0 and `all`). */
static unsigned k159_clear_locked(pid_t pid, int all, struct k159_gone *g)
{
    unsigned n = 0;
    for (unsigned a = 0; a < K159_ARM; a++)
        if (k159_arm[a].armed && (all || k159_arm[a].pid == pid)) {
            k159_arm[a].armed = 0;
            __atomic_fetch_sub(&k159_armed_n, 1, __ATOMIC_RELAXED);
        }
    for (unsigned i = 0; i < K159_PINS; i++)
        if (k159_pin[i].ino && (all || k159_pin[i].pid == pid)) {
            g[n].ino = k159_pin[i].ino; g[n++].fi = k159_pin[i].fi;
            k159_pin[i].ino = 0;
            __atomic_fetch_sub(&k159_pins_n, 1, __ATOMIC_RELAXED);
        }
    return n;
}

/* k159_mu held. Whatever is older than K159_AGE_US goes. */
static unsigned k159_expire_locked(uint64_t now, struct k159_gone *g)
{
    unsigned n = 0;
    for (unsigned a = 0; a < K159_ARM; a++)
        if (k159_arm[a].armed && now - k159_arm[a].us >= K159_AGE_US) {
            k159_arm[a].armed = 0;
            __atomic_fetch_sub(&k159_armed_n, 1, __ATOMIC_RELAXED);
        }
    for (unsigned i = 0; i < K159_PINS; i++)
        if (k159_pin[i].ino && now - k159_pin[i].us >= K159_AGE_US) {
            g[n].ino = k159_pin[i].ino; g[n++].fi = k159_pin[i].fi;
            k159_pin[i].ino = 0;
            __atomic_fetch_sub(&k159_pins_n, 1, __ATOMIC_RELAXED);
        }
    return n;
}

static void k159_release(struct k159_gone *g, unsigned n)
{
    for (unsigned i = 0; i < n; i++) (void)efs_fuse_release_ino(g[i].ino, &g[i].fi);
}

static void k159_arm_pid(pid_t pid, uint64_t now)
{
    unsigned a = 0, slot = K159_ARM;
    for (; a < K159_ARM; a++) {
        if (k159_arm[a].armed && k159_arm[a].pid == pid) return;
        if (!k159_arm[a].armed && slot == K159_ARM) slot = a;
    }
    if (slot != K159_ARM) a = slot;
    else for (a = 0, slot = 1; slot < K159_ARM; slot++) if (k159_arm[slot].us < k159_arm[a].us) a = slot;  /* oldest */
    if (!k159_arm[a].armed) __atomic_fetch_add(&k159_armed_n, 1, __ATOMIC_RELAXED);
    k159_arm[a].pid = pid; k159_arm[a].armed = 1; k159_arm[a].walked = 0; k159_arm[a].us = now;
}

static int k159_arm_has_locked(pid_t pid)
{
    for (unsigned a = 0; a < K159_ARM; a++)
        if (k159_arm[a].armed && k159_arm[a].pid == pid) return 1;
    return 0;
}

static int k159_is_armed(pid_t pid)
{
    int hit;
    pthread_mutex_lock(&k159_mu);
    hit = k159_arm_has_locked(pid);
    pthread_mutex_unlock(&k159_mu);
    return hit;
}

/* The walk of `pid` was taken without holding anything (the retry block ended with no pin): the next ESTALE
 * OPEN ends the arming instead of leaving every LOOKUP of the pid to pay an internal open. */
static void k159_walked(pid_t pid)
{
    pthread_mutex_lock(&k159_mu);
    for (unsigned a = 0; a < K159_ARM; a++)
        if (k159_arm[a].armed && k159_arm[a].pid == pid) k159_arm[a].walked = 1;
    pthread_mutex_unlock(&k159_mu);
}

/* The armed pid's LOOKUP holds `ino`: it replaces the pid's previous reference (released after the new one
 * is held, so the pid is never unprotected), and marks the walk as taken. */
static void k159_pin_put(fuse_ino_t ino, pid_t pid, const struct fuse_file_info *fi)
{
    struct k159_gone g[2]; unsigned n = 0;
    uint64_t now = fuse_now_us();
    pthread_mutex_lock(&k159_mu);
    unsigned i = 0, oldest = 0, mine = K159_PINS;
    for (; i < K159_PINS; i++) {
        if (k159_pin[i].ino && k159_pin[i].pid == pid) mine = i;
        if (k159_pin[i].seq < k159_pin[oldest].seq) oldest = i;
    }
    unsigned put = K159_PINS;
    for (i = 0; i < K159_PINS; i++) if (!k159_pin[i].ino) { put = i; break; }
    if (put == K159_PINS) put = mine != K159_PINS ? mine : oldest;
    if (k159_pin[put].ino) {
        g[n].ino = k159_pin[put].ino; g[n++].fi = k159_pin[put].fi;
        __atomic_fetch_sub(&k159_pins_n, 1, __ATOMIC_RELAXED);
    }
    if (mine != K159_PINS && mine != put) {
        g[n].ino = k159_pin[mine].ino; g[n++].fi = k159_pin[mine].fi;
        k159_pin[mine].ino = 0;
        __atomic_fetch_sub(&k159_pins_n, 1, __ATOMIC_RELAXED);
    }
    k159_pin[put].ino = ino; k159_pin[put].pid = pid; k159_pin[put].seq = ++k159_seq;
    k159_pin[put].us = now; k159_pin[put].fi = *fi;
    __atomic_fetch_add(&k159_pins_n, 1, __ATOMIC_RELAXED);
    for (unsigned a = 0; a < K159_ARM; a++)
        if (k159_arm[a].armed && k159_arm[a].pid == pid) k159_arm[a].walked = 1;
    pthread_mutex_unlock(&k159_mu);
    k159_release(g, n);
}

/* The pid's OPEN answered `rc` (called after the kernel's own OPEN took or failed to take its lease). */
void lookup_pin_open_done(fuse_req_t req, int rc)
{
    if (!__atomic_load_n(&k159_armed_n, __ATOMIC_RELAXED) && !__atomic_load_n(&k159_pins_n, __ATOMIC_RELAXED) &&
        rc != -ESTALE)
        return;
    pid_t pid = fuse_req_ctx(req)->pid;
    struct k159_gone g[K159_PINS + K159_PINS]; unsigned n = 0;
    uint64_t now = fuse_now_us();
    pthread_mutex_lock(&k159_mu);
    if (pid) {
        int walked = 0;
        for (unsigned a = 0; a < K159_ARM; a++)
            if (k159_arm[a].armed && k159_arm[a].pid == pid) walked = k159_arm[a].walked;
        if (rc == -ESTALE && !k159_arm_has_locked(pid)) { if (efs_open_retry_running()) k159_arm_pid(pid, now); }
        else if (rc != -ESTALE || walked) n += k159_clear_locked(pid, 0, g + n);
    }
    pthread_mutex_unlock(&k159_mu);
    k159_release(g, n);
}
/* The open retry worker's pass: whatever is older than K159_AGE_US goes, released outside k159_mu. */
void lookup_pin_expire(void)
{
    if (!__atomic_load_n(&k159_armed_n, __ATOMIC_RELAXED) && !__atomic_load_n(&k159_pins_n, __ATOMIC_RELAXED)) return;
    struct k159_gone g[K159_PINS]; unsigned n;
    uint64_t now = fuse_now_us();
    pthread_mutex_lock(&k159_mu);
    n = k159_expire_locked(now, g);
    pthread_mutex_unlock(&k159_mu);
    k159_release(g, n);
}
void lookup_pin_drop_all(void)
{
    struct k159_gone g[K159_PINS + K159_PINS]; unsigned n;
    pthread_mutex_lock(&k159_mu);
    n = k159_clear_locked(0, 1, g);
    pthread_mutex_unlock(&k159_mu);
    k159_release(g, n);
}

void fill_entry_row(fuse_ino_t ino, struct fuse_entry_param *e,
                           const struct efs_inode *row)
{
    struct stat st;
    fill_stat_from_inode(&st, row);
    fill_entry(ino, e, &st);
}

int lookup_fill(fuse_ino_t ino, struct fuse_entry_param *e,
                       struct fuse_file_info *fi)
{
    struct stat st;
    int rc = efs_fuse_getattr_ino(ino, &st, fi);
    if (rc != 0)
        return rc;
    fill_entry(ino, e, &st);
    if (virt_kind(ino) == 3)
        vq_nlookup_add(ino, 1);
    return 0;
}

/* The mutation already committed and dual-applied `ino`. lookup_fill with
 * no open fh refreshes strictly; a transient follow-up GETATTR failure must
 * not turn that known committed mutation into a failed creation reply.
 * Its local row is a reply fallback, never authority for a new operation. */
int lookup_fill_committed(fuse_ino_t ino, struct fuse_entry_param *e,
                                 const char *op, fuse_ino_t parent,
                                 const char *name)
{
    struct efs_inode row;
    int rc = lookup_fill(ino, e, NULL);

    if (rc == 0)
        return 0;
    if (efs_client_stat_ino((efs_ino_t)ino, &row) != EFS_OK) {
        fprintf(stderr, "fuse: %s parent=%llu name=%s ok ino=%llu "
                "but getattr rc=%d\n", op, (unsigned long long)parent,
                name ? name : "", (unsigned long long)ino, rc);
        return rc;
    }
    fprintf(stderr, "fuse: %s parent=%llu name=%s ok ino=%llu "
            "getattr rc=%d, local reply\n", op,
            (unsigned long long)parent, name ? name : "",
            (unsigned long long)ino, rc);
    fill_entry_row(ino, e, &row);
    return 0;
}

/* The first lookup identified a regular FileID. Revalidate its name,
 * parent permission and visible metadata while its owner is quiescent.
 * A K159 re-walk can discover a different file and needs its own barrier. */
static int lookup_regular_barrier(fuse_ino_t parent, const char *name, struct efs_inode *row)
{
    if (!S_ISREG(row->mode)) {
        efs_client_lookup_note(row);
        efs_client_adopt_lookup(row, row);
        return 0;
    }
    if (efs_metadata_proved(row)) {
        efs_client_lookup_note(row);
        efs_client_adopt_lookup(row, NULL);
        return 0;
    }
    const struct efs_inode identified = *row;
    for (int optimistic = 1; ; optimistic = 0) {
        struct efs_metadata_barrier barrier = {.allow_shared_observation = optimistic};
        struct efs_inode directory = {0};
        int status = efs_metadata_begin(&barrier, &identified, 1);
        int result = status && efs_metadata_interrupted() ? -EINTR : fuse_stat_errno(status);
        if (status == EFS_OK) {
            status = efs_client_rpc_lookup_parent(g_client.export_id, parent, name, row, &directory);
            if (status == EFS_ERR_BUSY || status == EFS_ERR_NOT_PRIMARY)
                status = EFS_ERR_NO_QUORUM;
            result = fuse_stat_errno(status);
            if (directory.ino) {
                if (directory.ino != parent || !efs_mode_is_dir(directory.mode))
                    result = -ESTALE;
                else {
                    int access = check_dir_x(&directory);
                    if (access)
                        result = access;
                }
            } else if (!result)
                result = -EIO;
            if (!result && (row->ino != barrier.ino || row->generation != barrier.generation))
                result = -ESTALE;
        }
        int end = barrier.observing_shared ? efs_metadata_end(&barrier) : EFS_OK;
        if (barrier.observing_shared && end == EFS_ERR_STALE)
            continue;
        if (!result && end == EFS_OK) {
            efs_client_lookup_note(row);
            /* The sole owner can expose its own accepted EOF. Shared readers see
             * exactly the row returned inside the barrier, even after a failed PUT. */
            efs_client_adopt_lookup(row, barrier.local.file ? row : NULL);
            efs_metadata_read_attrs(&barrier, row);
        }
        if (!barrier.observing_shared)
            end = efs_metadata_end(&barrier);
        return result ? result : fuse_stat_errno(end);
    }
}

int efs_fuse_lookup_at(fuse_ino_t parent, const char *name,
                              struct fuse_entry_param *e)
{
    struct efs_inode prow, row;
    int rc;

    if (!name || name[0] == '\0')
        return -ENOENT;
    if (strlen(name) > 255)
        return -ENAMETOOLONG;

    if (virt_kind(parent)==4) {
        if (!commands_enabled()) return -ENOENT;
        rc=virtual_access(virt_parent(parent));if (rc) return rc;
        if (!strcmp(name,".")) return lookup_fill(parent,e,NULL);
        if (!strcmp(name,"..")) return lookup_fill(virt_parent(parent),e,NULL);
        if (!strcmp(name,".query")) return lookup_fill(virt_find_ino(virt_parent(parent)),e,NULL);
        char term[EFS_MAX_NAME];snprintf(term,sizeof(term),"@%s",name);
        if (!command_script(term)) return -ENOENT;
        fuse_ino_t id=vq_intern(virt_parent(parent),term,virtual_version(efs_command_source,sizeof(efs_command_source)-1),sizeof(efs_command_source)-1);
        if(!id)return -ENOMEM;
        rc=lookup_fill(id,e,NULL);vq_unreserve(id);return rc;
    }
    if (virt_kind(parent) == 2) {
        /* Query children authorize through the server snapshot RPC below.
         * Dot-directory traversal still needs its independent access check. */
        if (!strcmp(name,".") || !strcmp(name,"..")) {
            int access=virtual_access(virt_parent(parent));if (access) return access;
        }
        fuse_ino_t q;
        if (!commands_enabled())
            return -ENOENT;
        if (strcmp(name, ".") == 0)
            return lookup_fill(parent, e, NULL);
        if (strcmp(name, "..") == 0)
            return lookup_fill(virt_commands_ino(virt_parent(parent)), e, NULL);
        efs_ino_t dir=virt_parent(parent);
        char query[EFS_MAX_PATH];
        int n=snprintf(query,sizeof(query),"/%s/%s",EFS_FIND_NAME,name);
        if (n<0 || (size_t)n>=sizeof(query)) return -ENAMETOOLONG;
        int qr=find_res_intern(dir,query,name,&q);
        if (qr) return qr;
        qr=lookup_fill(q,e,NULL);vq_unreserve(q);return qr;
    }
    if (virt_kind(parent))
        return -ENOENT;

    if (strcmp(name, ".") == 0)
        return lookup_fill(parent, e, NULL);
    if (strcmp(name, "..") == 0) {
        fuse_ino_t up = parent;
        if (parent != FUSE_ROOT_ID &&
            efs_client_stat_refresh((efs_ino_t)parent, &prow) == EFS_OK &&
            prow.parent)
            up = (fuse_ino_t)prow.parent;
        return lookup_fill(up, e, NULL);
    }
    /* LOOKUP returns its freshly fenced parent permission row, including
     * negative child answers. Authorize before interpreting or adopting the
     * child; this is request-local evidence, never a staging/TTL shortcut. */
    memset(&prow,0,sizeof(prow));
    int lookup_rc=efs_client_rpc_lookup_parent(g_client.export_id,(efs_ino_t)parent,name,&row,&prow);
    /* K204: the retry budget ran out with no answer: stat() and open() have no EBUSY for it, EIO. */
    if(lookup_rc==EFS_ERR_BUSY||lookup_rc==EFS_ERR_NOT_PRIMARY)lookup_rc=EFS_ERR_NO_QUORUM;
    if(!prow.ino)return fuse_stat_errno_create(lookup_rc==EFS_OK?EFS_ERR_PROTO:lookup_rc,"lookup-no-parent-row",(efs_ino_t)parent,name);
    if(prow.ino!=(efs_ino_t)parent)return fuse_stat_errno_create(EFS_ERR_PROTO,"lookup-wrong-parent-row",(efs_ino_t)parent,name);
    if (!efs_mode_is_dir(prow.mode))
        return -ENOTDIR;
    rc = check_dir_x(&prow);
    if (rc != 0)
        return rc;
    /* Local namespace rows are not peer coherence evidence. A peer may
     * rename a directory while its inode still exists: GETATTR cannot
     * validate the cached parent/name binding. Resolve every ordinary name
     * through authoritative LOOKUP before adopting its row. */
    rc = lookup_rc;
    if (!strcmp(name,".efs") && commands_enabled()) {
        if (rc==EFS_ERR_NOT_FOUND) return lookup_fill(virt_commands_ino(parent),e,NULL);
        if (rc==EFS_OK) {
            static unsigned collisions;
            unsigned count=__atomic_add_fetch(&collisions,1,__ATOMIC_RELAXED);
            if (count<=16) fprintf(stderr,"efs commands: real .efs takes precedence in directory %llu\n",(unsigned long long)parent);
            else if (count==17) fprintf(stderr,"efs commands: further real .efs collision diagnostics suppressed\n");
        }
    }
    if (rc != EFS_OK)
        return fuse_stat_errno_create(rc, "lookup", (efs_ino_t)parent, name);
    rc = lookup_regular_barrier(parent, name, &row);
    if (rc)
        return rc;
    if (__atomic_load_n(&k159_armed_n, __ATOMIC_RELAXED) && S_ISREG(row.mode) && t_req &&
        k159_is_armed(fuse_req_ctx(t_req)->pid)) {
        pid_t pid = fuse_req_ctx(t_req)->pid;
        struct efs_inode good = row;
        int pinned = 0;
        for (int t = 0; t < K159_TRIES; t++) {
            struct fuse_file_info pfi;
            memset(&pfi, 0, sizeof(pfi));
            pfi.flags = O_RDONLY;
            int orc = efs_fuse_open_ino((fuse_ino_t)row.ino, &pfi);
            if (orc == 0) { k159_pin_put((fuse_ino_t)row.ino, pid, &pfi); pinned = 1; break; }
            if (orc != -ESTALE && orc != -EBUSY && orc != -EAGAIN) break;
            /* the same parent-row checks as the first pass; a re-lookup that fails does not undo the LOOKUP that
             * succeeded: answer the last good row, holding nothing (the kernel's OPEN decides) */
            memset(&prow, 0, sizeof(prow));
            lookup_rc = efs_client_rpc_lookup_parent(g_client.export_id, (efs_ino_t)parent, name, &row, &prow);
            if (lookup_rc != EFS_OK || prow.ino != (efs_ino_t)parent || !efs_mode_is_dir(prow.mode) ||
                check_dir_x(&prow) != 0 || lookup_regular_barrier(parent, name, &row) != 0) {
                row = good;
                break;
            }
            good = row;
            if (!S_ISREG(row.mode)) break;
        }
        if (!pinned) k159_walked(pid);
    }
    fill_entry_row((fuse_ino_t)row.ino, e, &row);
    return 0;
}

/* K167: a chmod, chown or utimens by path of an inode a rename removed meets NOT_FOUND. ESTALE makes the kernel walk the path
 * again once (LOOKUP_REVAL) and land on the file the rename put there, as for truncate (namespace.c); a path that is really gone
 * fails again at the lookup with ENOENT. Linux sends no handle for fchmod, fchown or futimens either, so a descriptor on a removed
 * inode gets ESTALE too, with no retry. A handle comes with an ftruncate (open O_TRUNC sends none): such a request keeps ENOENT. */
static int setattr_gone_by_path(int rc, const struct fuse_file_info *fi)
{
    return rc == -ENOENT && !(fi && fi->fh) ? -ESTALE : rc;
}

/* utimensat(2), as Linux's setattr_prepare/may_setattr: both times UTIME_NOW (times == NULL) needs the owner or
 * write permission, else EACCES; any explicit time, or one time with the other UTIME_OMIT, needs the owner, else
 * EPERM. CAP_FOWNER stands for ownership (caller_capable). The mount has no default_permissions, so the kernel
 * checks neither. */
static int check_utimens_perm(fuse_ino_t ino, int to_set)
{
    const struct fuse_ctx *ctx = ll_ctx();
    if (virt_kind(ino) || !ctx)
        return 0;
    /* uid 0 of the initial namespace: every id is mapped there, so no row is needed. */
    if (!ctx->uid && caller_capable(CAP_FOWNER, -1, -1))
        return 0;
    struct efs_inode row;
    int rc = efs_client_rpc_getattr_permissions(g_client.export_id, (efs_ino_t)ino, &row);
    if (rc != EFS_OK)
        return fuse_stat_errno(rc);
    if (ctx->uid == row.uid || caller_capable(CAP_FOWNER, row.uid, -1)) /* inode_owner_or_capable */
        return 0;
    int touch = (to_set & FUSE_SET_ATTR_ATIME_NOW) && (to_set & FUSE_SET_ATTR_MTIME_NOW);
    return touch ? check_access(&row, ctx->uid, ctx->gid, W_OK) : -EPERM;
}

/* K467: authorize both parts of the kernel's chown on one permission
 * row. No chmod may reach the member before the owner change. */
static int fuse_chmod_chown(fuse_ino_t ino, mode_t mode, uid_t uid, gid_t gid)
{
    if (virt_kind(ino))
        return -EACCES;
    struct efs_inode row;
    int rc = efs_client_rpc_getattr_permissions(g_client.export_id, ino, &row);
    if (rc != EFS_OK)
        return fuse_stat_errno(rc);
    const struct fuse_ctx *ctx = ll_ctx();
    if (ctx) {
        if (ctx->uid != row.uid && !caller_capable(CAP_FOWNER, row.uid, -1))
            return -EPERM;
        gid_t group = gid == (gid_t)-1 ? row.gid : gid;
        if ((mode & S_ISGID) && !caller_in_inode_group(group) &&
            !caller_capable(CAP_FSETID, row.uid, group))
            mode &= ~S_ISGID;
    }
    rc = check_chown_perm(&row, uid, gid);
    if (rc)
        return rc;
    return efs_rc_to_errno(efs_client_chmod_chown(ino, mode, uid, gid));
}

static int fuse_setattr_apply(fuse_ino_t ino, struct stat *attr, int to_set,
                                struct fuse_file_info *fi)
{
    int rc = 0;
    const struct fuse_ctx *ctx = ll_ctx();
    /* Linux compounds kernel privilege removal with SIZE. This is not a
     * user's chmod: an authorized writable foreign file/descriptor may be
     * truncated. The truncate entry removes current privilege bits only
     * after write authorization, without restoring the kernel's stale mode.
     * Preserve explicit MODE handling and ordinary chmod ownership. */
    int mode_only = !(to_set & FUSE_SET_ATTR_SIZE) || !ctx ||
        ((to_set & FUSE_SET_ATTR_MODE) && caller_capable(CAP_FSETID, -1, -1));
    int set_mode = (to_set & FUSE_SET_ATTR_MODE) && mode_only;
    if (to_set & (FUSE_SET_ATTR_UID | FUSE_SET_ATTR_GID)) {
        uid_t uid = (to_set & FUSE_SET_ATTR_UID) ? attr->st_uid : (uid_t)-1;
        gid_t gid = (to_set & FUSE_SET_ATTR_GID) ? attr->st_gid : (gid_t)-1;
        if (set_mode)
            rc = setattr_gone_by_path(fuse_chmod_chown(ino, attr->st_mode, uid, gid), fi);
        else
            rc = setattr_gone_by_path(efs_fuse_chown_ino(ino, uid, gid), fi);
        if (rc)
            return rc;
    } else if (set_mode) {
        rc = setattr_gone_by_path(efs_fuse_chmod_ino(ino, attr->st_mode), fi);
        if (rc)
            return rc;
    }
    if (to_set & FUSE_SET_ATTR_SIZE) {
        rc = efs_fuse_truncate_ino(ino, attr->st_size, fi);
        if (rc)
            return rc;
    }
    if (to_set & (FUSE_SET_ATTR_ATIME | FUSE_SET_ATTR_MTIME |
                  FUSE_SET_ATTR_ATIME_NOW | FUSE_SET_ATTR_MTIME_NOW)) {
        /* The times that come with SIZE are the truncate's own, authorized above. */
        if (!(to_set & FUSE_SET_ATTR_SIZE)) {
            rc = setattr_gone_by_path(check_utimens_perm(ino, to_set), fi);
            if (rc)
                return rc;
        }
        struct timespec tv[2];
        tv[0].tv_sec = 0;
        tv[1].tv_sec = 0;
        tv[0].tv_nsec = UTIME_OMIT;
        tv[1].tv_nsec = UTIME_OMIT;
        if (to_set & FUSE_SET_ATTR_ATIME_NOW)
            tv[0].tv_nsec = UTIME_NOW;
        else if (to_set & FUSE_SET_ATTR_ATIME) {
            tv[0].tv_sec = attr->st_atim.tv_sec;
            tv[0].tv_nsec = attr->st_atim.tv_nsec;
        }
        if (to_set & FUSE_SET_ATTR_MTIME_NOW)
            tv[1].tv_nsec = UTIME_NOW;
        else if (to_set & FUSE_SET_ATTR_MTIME) {
            tv[1].tv_sec = attr->st_mtim.tv_sec;
            tv[1].tv_nsec = attr->st_mtim.tv_nsec;
        }
        rc = setattr_gone_by_path(efs_fuse_utimens_ino(ino, tv), fi);
        if (rc)
            return rc;
    }
    return 0;
}

/* K510: after an applied truncate the SETATTR answer (the post-cut row) is in the local cache, put there by resize_file:
 * that is the reply, no GETATTR. Only without a cached row is the attribute read made, and its own errno is returned. */
static int size_applied_reply(fuse_ino_t ino, const struct stat *attr, struct stat *reply,
                              struct fuse_file_info *fi, const struct efs_metadata_barrier *barrier)
{
    struct efs_inode row;
    if (efs_client_stat_local((efs_ino_t)ino, &row) != EFS_OK)
        return barrier ? efs_fuse_getattr_paused(barrier, reply) : efs_fuse_getattr_ino(ino, reply, fi);
    fill_stat_from_inode(reply, &row);
    reply->st_size = attr->st_size;
    return 0;
}

static int fuse_setattr_held(fuse_ino_t ino, struct stat *attr, int to_set,
                             struct fuse_file_info *fi, struct stat *reply)
{
    if (virt_kind(ino) || !(to_set & (FUSE_SET_ATTR_MODE | FUSE_SET_ATTR_UID | FUSE_SET_ATTR_GID |
                                      FUSE_SET_ATTR_ATIME | FUSE_SET_ATTR_MTIME |
                                      FUSE_SET_ATTR_ATIME_NOW | FUSE_SET_ATTR_MTIME_NOW))) {
        int rc = fuse_setattr_apply(ino, attr, to_set, fi);
        if (rc)
            return rc;
        if (to_set & FUSE_SET_ATTR_SIZE)
            return size_applied_reply(ino, attr, reply, fi, NULL);
        return efs_fuse_getattr_ino(ino, reply, fi);
    }
    struct efs_inode row;
    int rc = efs_client_stat_refresh(ino, &row);
    if (rc != EFS_OK)
        return setattr_gone_by_path(efs_rc_to_errno(rc), fi);
    struct efs_metadata_barrier barrier = {0};
    int applied = 0;
    rc = efs_metadata_begin(&barrier, &row, 0);
    if (rc == EFS_OK) {
        efs_client_metadata_seq = barrier.id.seq;
        /* K410: a kill ends the wait of chmod/chown/utimens. follow_only: the RPCs keep the bounds of a caller without
         * a scope; a plain scope would make the SETATTR count as bounded and switch its no-progress wait off. The watch
         * ends before the getattr and the barrier end: a cancelled record would cut them. */
        struct efs_wait_scope scope;
        const int watch = !(to_set & FUSE_SET_ATTR_SIZE);
        if (watch) {
            efs_wait_scope_enter(&scope, 0);
            scope.follow_only = 1;
            fuse_kill_watch();
        }
        rc = fuse_setattr_apply(ino, attr, to_set, fi);
        if (watch) {
            rc = fuse_interrupt_end(rc);
            efs_wait_scope_leave(&scope);
        }
        efs_client_metadata_seq = 0;
        if (!rc && (to_set & FUSE_SET_ATTR_SIZE)) {
            applied = 1;
            rc = size_applied_reply(ino, attr, reply, fi, S_ISREG(row.mode) ? &barrier : NULL);
        } else if (!rc)
            rc = S_ISREG(row.mode) ? efs_fuse_getattr_paused(&barrier, reply) :
                                     efs_fuse_getattr_ino(ino, reply, fi);
    } else
        rc = efs_rc_to_errno(rc);
    int end = efs_metadata_end(&barrier);
    if (applied && end != EFS_OK) {
        /* K510: the truncate is applied; the barrier's end failing afterwards does not turn it into a failed call. */
        fprintf(stderr, "fuse: setattr ino=%llu: truncate applied, barrier end failed (rc=%d); the call stands\n",
                (unsigned long long)ino, end);
        return rc;
    }
    return rc ? rc : efs_rc_to_errno(end);
}

int efs_fuse_setattr_ino(fuse_ino_t ino, struct stat *attr, int to_set,
                         struct fuse_file_info *fi, struct stat *reply)
{
    if (!(to_set & FUSE_SET_ATTR_SIZE))
        return fuse_setattr_held(ino, attr, to_set, fi, reply);
    /* Linux can combine SIZE with mode/timestamps. The nested truncate
     * then uses this compound barrier; the request's end (K510, D64) bounds
     * discovery, apply, reply attributes and barrier completion. */
    int rc = fuse_setattr_held(ino, attr, to_set, fi, reply);
    /* K510: a spent bound (the caller's or the request's) answers EIO, as the truncate step does (namespace.c). */
    if (rc == -EBUSY && efs_client_rpc_past_deadline())
        rc = -EIO;
    return rc;
}

int dirbuf_add(fuse_req_t req, char *buf, size_t bufsize, size_t *used,
                      const char *name, fuse_ino_t ino, mode_t mode, off_t next)
{
    struct stat st;
    size_t sz;
    memset(&st, 0, sizeof(st));
    st.st_ino = ino;
    st.st_mode = mode;
    sz = fuse_add_direntry(req, buf + *used, bufsize - *used, name, &st, next);
    if (sz > bufsize - *used)
        return 1;
    *used += sz;
    return 0;
}

/* Explicit bounded deep-path diagnostics. Normal callbacks do not read a
 * clock or write a line. This records callback service, not kernel queue time;
 * join caller PID/monotonic time to the transparent syscall observer. */
static int deep_callback_name(const char *name)
{
    return name && name[0] == 'd' && name[1] >= '0' && name[1] <= '9' &&
           name[2] >= '0' && name[2] <= '9' && name[3] == '\0';
}


struct deep_callback_sample deep_callback_begin(fuse_req_t req, const char *name)
{
    struct deep_callback_sample sample = {0};
    static int enabled;
    static unsigned samples;
    static pid_t callers[128];
    int state = __atomic_load_n(&enabled, __ATOMIC_ACQUIRE);
    if (!state) {
        state = getenv("EFS_RPC_PROF") && getenv("EFS_DEEP_PATH_PROF") ? 2 : 1;
        __atomic_store_n(&enabled, state, __ATOMIC_RELEASE);
    }
    if (state != 2)
        return sample;
    const struct fuse_ctx *ctx = fuse_req_ctx(req);
    if (!ctx || ctx->pid <= 0)
        return sample;
    int selected = deep_callback_name(name), found = 0;
    for (unsigned i = 0; i < 128; ++i) {
        pid_t pid = __atomic_load_n(&callers[i], __ATOMIC_RELAXED);
        if (pid == ctx->pid) { found = 1; break; }
        if (!pid && selected) {
            if (__atomic_compare_exchange_n(&callers[i], &pid, ctx->pid, 0,
                                             __ATOMIC_RELAXED, __ATOMIC_RELAXED) ||
                pid == ctx->pid) { found = 1; break; }
        }
    }
    if (!found)
        return sample;
    unsigned slot = __atomic_load_n(&samples, __ATOMIC_RELAXED);
    do {
        if (slot >= 16384)
            return sample;
    } while (!__atomic_compare_exchange_n(&samples, &slot, slot + 1, 0,
                                         __ATOMIC_RELAXED, __ATOMIC_RELAXED));
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    sample.begin = (uint64_t)ts.tv_sec * UINT64_C(1000000000) + (uint64_t)ts.tv_nsec;
    sample.pid = (long)ctx->pid;
    memcpy(sample.name, selected ? name : "other", selected ? 4 : 6);
    return sample;
}

/* Capture before reply without logging; the after-reply record never
 * dereferences a freed fuse_req or its message/name buffer. */
void deep_callback_reply_begin(struct deep_callback_sample *sample)
{
    if (!sample->begin)
        return;
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    sample->service_end = (uint64_t)ts.tv_sec * UINT64_C(1000000000) + (uint64_t)ts.tv_nsec;
}

void deep_callback_end(struct deep_callback_sample sample, const char *op,
                              fuse_ino_t parent, int rc)
{
    if (!sample.begin)
        return;
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    uint64_t end = (uint64_t)ts.tv_sec * UINT64_C(1000000000) + (uint64_t)ts.tv_nsec;
    fprintf(stderr, "PATH-PROF op=%s pid=%ld parent=%llu name=%s mono_ns=%llu elapsed_ns=%llu rc=%d reply_ns=%llu\n",
            op, sample.pid, (unsigned long long)parent, sample.name,
            (unsigned long long)sample.begin,
            (unsigned long long)(sample.service_end - sample.begin), rc,
            (unsigned long long)(end - sample.service_end));
}
