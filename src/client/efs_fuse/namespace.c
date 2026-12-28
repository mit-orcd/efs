/* efs-fuse: create, mkdir, unlink, statfs, attributes, symlink, link, truncate. */
#include "delegation.h"
#include "fuse_internal.h"
#include "namespace.h"
#include "support.h"
#include "open.h"
#include "append.h"
#include "release.h"

/* A busy directory RPC is EBUSY. Mapping it to EIO made a leader-freeze
 * rmdir look like metadata corruption (Sep 23, fcstor007). */
static int fuse_unlink_errno(int urc)
{
    if (urc == 0 || urc == EFS_OK)
        return 0;
    if (urc == EFS_ERR_NOT_FOUND)
        return -ENOENT;
    if (urc == EFS_ERR_NOT_EMPTY)
        return -ENOTEMPTY;
    if (urc == EFS_ERR_ISDIR)
        return -EISDIR;
    if (urc == EFS_ERR_NOTDIR)
        return -ENOTDIR;
    if (urc == EFS_ERR_BUSY || urc == EFS_ERR_AGAIN ||
        urc == EFS_ERR_NOT_PRIMARY)
        return -EBUSY;
    if (urc == EFS_ERR_INVAL)
        return -EINVAL;
    if (urc == EFS_ERR_OVERFLOW)
        return -EOVERFLOW;
    if (urc == EFS_ERR_ACCES)
        return -EACCES;
    if (urc == EFS_ERR_NOMEM)
        return -ENOMEM;
    return -EIO;
}

static int fuse_create_errno(int create_rc, efs_ino_t parent, const char *name)
{
    (void)parent;
    (void)name;
    if (create_rc == EFS_ERR_QUOTA)
        return -ENOSPC;
    /* The authoritative refusal belongs to this request's linearization
     * point. Later LOOKUP can race with unlink/rename or lose authority;
     * neither may replace a proven EXIST verdict with IO or BUSY. */
    if (create_rc == EFS_ERR_EXIST)
        return -EEXIST;
    if (create_rc == EFS_ERR_OVERFLOW) /* K199: more directories above the file than one transaction can guard */
        return -EOVERFLOW;
    return fuse_stat_errno(create_rc == EFS_OK ? EFS_ERR_IO : create_rc);
}

/* D144 (K372 fix 2): a create whose wait ends without a verdict is EIO, not EBUSY; nothing was created. Only the
 * create waits use this; other BUSY answers (mkdir, symlink) keep EBUSY. */
static int fuse_create_wait_errno(int create_rc, efs_ino_t parent, const char *name)
{
    return create_rc == EFS_ERR_BUSY ? -EIO : fuse_create_errno(create_rc, parent, name);
}

/* Wait only before an identity is allocated. Retained requests always resume
 * their exact identity; local receipt-window pressure must not turn a short
 * burst of creates into an application-visible EBUSY. */
static int efs_fuse_create_begin_wait(struct efs_client_create_request *request,
    efs_ino_t parent, const char *name, uint32_t mode, uid_t uid, gid_t gid)
{
    uint64_t previous=efs_client_rpc_deadline_ms();
    uint64_t deadline=stats_now_ms()+30000;
    if(previous && previous<deadline)deadline=previous;
    efs_client_rpc_set_deadline_ms(deadline);
    int rc=EFS_ERR_BUSY;
    while(!efs_client_rpc_past_deadline()) {
        rc=efs_client_create_begin(request,parent,name,mode,uid,gid);
        if(rc!=EFS_ERR_BUSY || request->active)break;
        efs_client_opid_wait(1);
    }
    efs_client_rpc_set_deadline_ms(previous);
    return rc;
}

/* A transport failure can hide a committed CREATE, and STALE with no receipt
 * means a concurrent change of the directory beat it (K184). Resume the
 * retained request within the caller budget instead of failing after one try. */
static int efs_fuse_create_resume_wait(struct efs_client_create_request *request)
{
    uint64_t previous=efs_client_rpc_deadline_ms();
    uint64_t deadline=stats_now_ms()+30000;
    if(previous && previous<deadline)deadline=previous;
    efs_client_rpc_set_deadline_ms(deadline);
    int rc=EFS_ERR_BUSY;
    while(!efs_client_rpc_past_deadline()) {
        rc=efs_client_create_resume(request,0);
        if(request->complete || !request->active ||
           (rc!=EFS_ERR_BUSY && rc!=EFS_ERR_NET && rc!=EFS_ERR_STALE))break;
        usleep(1000);
    }
    if(!request->complete && efs_client_rpc_past_deadline())rc=EFS_ERR_BUSY;
    efs_client_rpc_set_deadline_ms(previous);
    return rc;
}

static void k406_unfound_log(const char *name, efs_ino_t parent, unsigned rounds)
{
    fprintf(stderr, "create %s failed (EIO): the server reports a name the lookup does not find: parent=%llu rounds=%u\n",
            name, (unsigned long long)parent, rounds);
}

int efs_fuse_create_at(fuse_ino_t parent_ino, const char *name,
                              mode_t mode, struct fuse_file_info *fi,
                              efs_ino_t *out_ino, struct efs_inode *created)
{
    struct efs_inode parent;
    int rc;
    if (created)
        memset(created, 0, sizeof(*created));
    if (strlen(name) > 255)
        return -ENAMETOOLONG;
    rc = efs_client_stat_refresh((efs_ino_t)parent_ino, &parent);
    if (rc != EFS_OK)
        return fuse_stat_errno_create(rc, "stat-parent", (efs_ino_t)parent_ino, name);
    if (!efs_mode_is_dir(parent.mode))
        return -ENOTDIR;
    int wx = check_dir_wx(&parent);
    if (wx != 0)
        return wx;

    mode_t create_mode = S_IFREG | mode;
    uid_t uid;
    gid_t gid;
    efs_create_credentials(&parent, &create_mode, &uid, &gid);
    efs_ino_t ino = 0;
    /* One budget for the slot, both identities and both waits: mknod arrives with no inherited deadline. */
    uint64_t previous=efs_client_rpc_deadline_ms(),end=stats_now_ms()+30000;
    /* K372 (b): one absolute bound for this create, the abandon exchange included: 30 s wait, then the seal. */
    uint64_t bound=stats_now_ms()+60000;
    if(previous && previous<end)end=previous;
    struct efs_pending_create *pending_create;
    int create_rc;
    unsigned gone=0; /* K406 rounds: EXIST, then not found */
again: /* K406: the name answered EXIST and was gone at the lookup: a new create, the same budget. The first is
        * immediate; repeats pause 1 to 64 ms, and a name the lookup never finds ends EIO at the budget. */
    create_rc=efs_pending_create_alloc(end,&pending_create);
    if(create_rc!=EFS_OK) {
        fprintf(stderr,"create %s failed (no pending-create slot efs_rc=%d)\n",name,create_rc);
        if(gone)k406_unfound_log(name,parent.ino,gone);
        return fuse_create_wait_errno(create_rc,parent.ino,name);
    }
    efs_client_rpc_set_deadline_ms(end);
    for(int renewed=0;;renewed=1) {
        create_rc=efs_fuse_create_begin_wait(&pending_create->request,parent.ino,
            name,create_mode,uid,gid);
        if(create_rc==EFS_OK)create_rc=efs_fuse_create_resume_wait(&pending_create->request);
        /* K184: a recorded STALE that revoked nothing is the server's seal of a
         * route that moved: nothing was or will be created under that identity.
         * A layout moves a name once, so one new identity is enough. */
        if(renewed || !pending_create->request.complete || pending_create->request.revoked ||
           pending_create->request.result!=EFS_ERR_STALE)break;
        (void)efs_client_create_reset(&pending_create->request);
    }
    efs_client_rpc_set_deadline_ms(previous);
    /* The wait ended with the identity unresolved: seal it before the caller hears anything (K372 (b)). */
    if(create_rc==EFS_ERR_BUSY && pending_create->request.active && !pending_create->request.complete &&
       pending_create->request.attempted)
    {
        create_rc=efs_client_create_abandon(&pending_create->request,bound);
        /* The bound passed with no verdict: the name may still appear (L44). */
        if(create_rc==EFS_ERR_IO && !pending_create->request.complete)
            fprintf(stderr,"k372: create outcome unknown at the bound, settling in background: parent=%llu seq=%llu name=%s (the name may appear)\n",
                (unsigned long long)parent.ino,(unsigned long long)pending_create->request.wire.q.id.seq,name);
    }
    if(create_rc==EFS_OK && pending_create->request.complete) {
        ino=pending_create->request.inode.ino;
        if(created)*created=pending_create->request.inode;
    } else if(create_rc==EFS_OK)create_rc=EFS_ERR_BUSY;
    int refused=0; /* K406: the server's EXIST verdict; this identity is settled below */
    if(create_rc!=EFS_OK) {
        refused=pending_create->request.complete && pending_create->request.result==EFS_ERR_EXIST;
        if(pending_create->request.complete && pending_create->request.result!=EFS_OK) {
            (void)efs_client_create_reset(&pending_create->request);
            efs_pending_create_free(pending_create);
        } else if(!pending_create->request.attempted) {
            /* a20b3ea52: the wait ended before the first send, so nothing was sent and nothing was created */
            fprintf(stderr,"k372: create wait ended before the first send: nothing sent, nothing created (parent=%llu name=%s)\n",
                (unsigned long long)parent.ino,name);
            (void)efs_client_create_cancel(&pending_create->request);
            efs_pending_create_free(pending_create);
        } else efs_pending_create_queue(pending_create);
        pending_create=NULL;
    }
    if (create_rc != EFS_OK) {
        int e = fuse_create_wait_errno(create_rc, parent.ino, name);
        if (gone && e == -EIO)
            k406_unfound_log(name, parent.ino, gone);
        if (e == -EEXIST && fi && !(fi->flags & O_EXCL)) {
            struct efs_inode exist;
            int lrc = EFS_OK;
            for (int t = 0; t < 8; t++) {
                lrc = efs_client_rpc_lookup(g_client.export_id, parent.ino,
                                            name, &exist);
                /* Unlinked in between: POSIX creates it then (O_CREAT, no O_EXCL). */
                if (lrc == EFS_ERR_NOT_FOUND && refused) {
                    unsigned pause = gone ? 1000u << (gone < 7 ? gone - 1 : 6) : 0;
                    if (stats_now_ms() + pause / 1000 >= end) {
                        k406_unfound_log(name, parent.ino, gone + 1);
                        return -EIO;
                    }
                    if (pause)
                        usleep(pause);
                    gone++;
                    goto again;
                }
                /* An EXIST the server did not record never creates again: that create's outcome is unknown.
                 * The name may still become visible, so it gets the pauses below. */
                if (lrc == EFS_OK)
                    break;
                if (t < 7)
                    usleep(1000u << t);
            }
            if (lrc == EFS_OK) {
                /* This is an OPEN, not a newly created row. Reuse its
                 * staged-row pin, access checks, truncate and lease handoff;
                 * FileID acquisition alone does not stage a missing inode. */
                int open_rc = efs_fuse_open_ino((fuse_ino_t)exist.ino, fi);
                if (open_rc) {
                    if (open_rc == -EIO)
                        fuse_create_eio_note("reopen", parent.ino, name, "errno", open_rc);
                    return open_rc;
                }
                if (out_ino)
                    *out_ino = exist.ino;
                return 0;
            } else if (lrc == EFS_ERR_NOT_FOUND) {
                k406_unfound_log(name, parent.ino, gone + 1); /* unrecorded EXIST, name never seen */
                return -EIO;
            } else {
                e = fuse_stat_errno(lrc); /* the lookup's own failure, never EEXIST */
                fprintf(stderr, "create %s failed (lookup after EXIST efs_rc=%d)\n", name, lrc);
                return e;
            }
        } else {
            if (e != -EEXIST)
                fprintf(stderr, "create %s failed (%s efs_rc=%d)\n", name,
                        e == -EIO ? "EIO" : "err", create_rc);
            return e;
        }
    }
    if (fi) {
        int frc=efs_file_open(fi,ino);
        if(frc) {
            if(pending_create)efs_pending_create_queue(pending_create);
            if(frc==-EIO)fuse_create_eio_note("file-open",parent.ino,name,"errno",frc);
            return frc;
        }
        fuse_fi_direct_io(fi);
        int handed_off=0;
        int hrc=pending_create ? efs_open_acquire_created(ino,
            pending_create->request.generation,pending_create->request.wire.q.id.seq,
            &handed_off) : efs_open_acquire_fileid(ino,0);
        if(hrc!=EFS_OK) {
            efs_file_close(fi);
            if(pending_create) {
                if(!handed_off)efs_pending_create_queue(pending_create);
                else {
                    (void)efs_client_create_reset(&pending_create->request);
                    efs_pending_create_free(pending_create);
                }
            }
            return fuse_open_step_errno(hrc, "open-acquire", parent.ino, name);
        }
        if(pending_create) {
            /* Stage only after the open owner pins the committed empty row.
             * Do not invent dirty work solely to prevent cache eviction. */
            int stage_rc=efs_client_create_stage_open_result(&pending_create->request);
            (void)efs_client_create_reset(&pending_create->request);
            efs_pending_create_free(pending_create);
            if(stage_rc!=EFS_OK) {
                (void)efs_open_attach_delegation(ino, fi); /* D83: rights the open step gave go back with the release */
                (void)efs_fuse_release_ino(ino,fi);
                return fuse_open_step_errno(stage_rc, "stage-open", parent.ino, name);
            }
        }
        hrc = efs_open_attach_delegation(ino, fi);
        if (hrc != EFS_OK) {
            (void)efs_fuse_release_ino(ino, fi);
            return fuse_open_step_errno(hrc, "delegation", parent.ino, name);
        }
    } else if(pending_create)efs_pending_create_settle(pending_create,end);
    if (out_ino)
        *out_ino = ino;
    return 0;
}

int efs_fuse_mkdir_at(fuse_ino_t parent_ino, const char *name, mode_t mode,
                             efs_ino_t *out_ino, struct efs_inode *created)
{
    struct efs_inode parent;
    int rc;
    if (strlen(name) > 255)
        return -ENAMETOOLONG;
    rc = efs_client_stat_refresh((efs_ino_t)parent_ino, &parent);
    if (rc != EFS_OK)
        return fuse_stat_errno(rc);
    if (!efs_mode_is_dir(parent.mode))
        return -ENOTDIR;
    int wx = check_dir_wx(&parent);
    if (wx != 0)
        return wx;
    mode_t create_mode = S_IFDIR | mode;
    uid_t uid;
    gid_t gid;
    efs_create_credentials(&parent, &create_mode, &uid, &gid);
    efs_ino_t ino = 0;
    int mk = efs_client_create_result_inode(parent.ino, name, create_mode,
                                      uid, gid, 0, &ino, created);
    /* A directory seen after refusal may belong to a competing creator.
     * Only the original RPC's proven success can satisfy this mkdir call. */
    if (mk != EFS_OK)
        return fuse_create_errno(mk, parent.ino, name);
    if (out_ino)
        *out_ino = ino;
    return 0;
}

int efs_fuse_unlink_at(fuse_ino_t parent_ino, const char *name)
{
    struct efs_inode parent;
    int rc;
    rc = efs_client_stat_refresh((efs_ino_t)parent_ino, &parent);
    if (rc != EFS_OK)
        return fuse_stat_errno(rc);
    int wx = check_dir_wx(&parent);
    if (wx != 0)
        return wx;
    int sticky = check_sticky_name(&parent, name, 0);
    if (sticky != 0)
        return sticky;
    return fuse_unlink_errno(efs_client_unlink(parent.ino, name, false));
}

int efs_fuse_rmdir_at(fuse_ino_t parent_ino, const char *name)
{
    struct efs_inode parent;
    int rc = efs_client_stat_refresh((efs_ino_t)parent_ino, &parent);
    if (rc != EFS_OK)
        return fuse_stat_errno(rc);
    int wx = check_dir_wx(&parent);
    if (wx != 0)
        return wx;

    int sticky = check_sticky_name(&parent, name, 0);
    if (sticky != 0)
        return sticky;
    int urc = EFS_ERR_NOT_EMPTY;
    for (int attempt = 0; attempt < 20 && urc == EFS_ERR_NOT_EMPTY;
         attempt++) {
        urc = efs_client_unlink(parent.ino, name, true);
        if (urc == EFS_ERR_NOT_EMPTY) {
            struct timespec ts = { .tv_sec = 0, .tv_nsec = 1000000 };
            nanosleep(&ts, NULL);
        }
    }
    return fuse_unlink_errno(urc);
}

/* Refresh node used/quota from STATUS at most every 5 s (df callers). The
 * discovery-time values otherwise never move, and a df that never moves
 * looks like a quota bug. Best-effort: failures keep the last values. */
struct statfs_sample {
    efs_node_id_t id;
    uint64_t capacity, available, valid;
    uint64_t published_ms; /* Reservation time of the last successful STATUS for this ID. */
};
static struct statfs_sample statfs_capacity[EFS_MAX_NODES];

/* g_client.lock protects both tables. Match by ID even if the node order changes. */
static struct efs_node *statfs_node_locked(efs_node_id_t id)
{
    for (uint32_t i = 0; i < g_client.node_count && i < EFS_MAX_NODES; i++)
        if (g_client.nodes[i].id == id)
            return &g_client.nodes[i];
    return NULL;
}

static struct statfs_sample *statfs_sample_locked(efs_node_id_t id)
{
    for (uint32_t i = 0; i < EFS_MAX_NODES; i++)
        if (statfs_capacity[i].id == id)
            return &statfs_capacity[i];
    return NULL;
}

static void statfs_publish_locked(efs_node_id_t id, uint64_t start_ms,
                                  const struct efs_msg_status_reply *r)
{
    struct efs_node *node = statfs_node_locked(id);
    if (!node)
        return;
    struct statfs_sample *sample = statfs_sample_locked(id);
    if (!sample) {
        /* A new member can only displace an empty or departed entry. */
        for (uint32_t i = 0; i < EFS_MAX_NODES; i++)
            if (!statfs_capacity[i].id || !statfs_node_locked(statfs_capacity[i].id)) {
                sample = &statfs_capacity[i];
                break;
            }
    }
    if (!sample || (sample->id == id && sample->published_ms >= start_ms))
        return;
    node->used = r->used;
    node->quota = r->quota;
    *sample = (struct statfs_sample){id, r->capacity_bytes, r->available_bytes,
                                     r->capacity_valid, start_ms};
}

static void statfs_refresh_usage(void)
{
    static uint64_t last_ms;
    static pthread_mutex_t ref_mu = PTHREAD_MUTEX_INITIALIZER;
    struct timespec ts;
    pthread_mutex_lock(&ref_mu);
    if (clock_gettime(CLOCK_MONOTONIC, &ts) != 0) {
        pthread_mutex_unlock(&ref_mu);
        return;
    }
    uint64_t now_ms = (uint64_t)ts.tv_sec * 1000 + (uint64_t)ts.tv_nsec / 1000000;
    if (now_ms < last_ms || now_ms - last_ms < 5000) {
        pthread_mutex_unlock(&ref_mu);
        return;
    }
    last_ms = now_ms;
    pthread_mutex_unlock(&ref_mu);

    efs_node_id_t ids[EFS_MAX_NODES];
    pthread_mutex_lock(&g_client.lock);
    uint32_t n = g_client.node_count;
    if (n > EFS_MAX_NODES)
        n = EFS_MAX_NODES;
    for (uint32_t i = 0; i < n; i++)
        ids[i] = g_client.nodes[i].id;
    pthread_mutex_unlock(&g_client.lock);
    for (uint32_t i = 0; i < n; i++) {
        efs_node_id_t nid = ids[i];
        struct efs_conn *conn = efs_client_conn_get(nid);
        if (!conn)
            continue;
        uint8_t type;
        void *payload = NULL;
        uint32_t plen = 0;
        if (efs_conn_send_msg(conn, EFS_MSG_STATUS, NULL, 0) == 0 &&
            efs_conn_recv_msg(conn, &type, &payload, &plen) == 0 &&
            type == EFS_MSG_STATUS_REPLY &&
            plen == sizeof(struct efs_msg_status_reply)) {
            struct efs_msg_status_reply r;
            memcpy(&r, payload, sizeof(r));
            pthread_mutex_lock(&g_client.lock);
            statfs_publish_locked(nid, now_ms, &r);
            pthread_mutex_unlock(&g_client.lock);
            efs_client_conn_release(nid, conn);
        } else {
            efs_client_conn_drop(nid, conn);
        }
        free(payload);
    }
}

int efs_fuse_statfs(const char *path, struct statvfs *stbuf)
{
    (void)path;
    memset(stbuf, 0, sizeof(*stbuf));

    statfs_refresh_usage();
    pthread_mutex_lock(&g_client.lock);

    /* Use distinct-node placement over server filesystem capacity and available
     * bytes, bounded by configured quotas. A node whose capacity reading is
     * unavailable (capacity_valid == 0) falls back to its quota. */
    uint64_t quota[EFS_MAX_NODES], room[EFS_MAX_NODES];
    uint32_t nn = g_client.node_count, all_quota = 1;
    if (nn > EFS_MAX_NODES)
        nn = EFS_MAX_NODES;
    for (uint32_t i = 0; i < nn; i++) {
        uint64_t q = g_client.nodes[i].quota, u = g_client.nodes[i].used;
        quota[i] = q;
        room[i] = q > u ? q - u : 0;
        const struct statfs_sample *sample = statfs_sample_locked(g_client.nodes[i].id);
        if (sample && sample->valid) {
            quota[i] = sample->capacity;
            room[i] = sample->available;
        } else if (q == 0) {
            all_quota = 0;
        }
    }
    uint64_t total_logical = all_quota ? efs_capacity_logical(quota, nn) : 0;
    uint64_t avail = all_quota ? efs_capacity_logical(room, nn) : 0;
    if (avail > total_logical)
        avail = total_logical;

    stbuf->f_bsize = 512;
    stbuf->f_frsize = 512;
    stbuf->f_blocks = total_logical / 512;
    stbuf->f_bfree = avail / 512;
    stbuf->f_bavail = avail / 512;
    /* Inode counts: the local table is a bounded cache and QUERY_STATS
     * carries no cluster file count, so report the architecture's
     * 2^32-object design target rather than a cache-derived number that
     * would only mislead. */
    stbuf->f_files = 1ULL << 32;
    stbuf->f_ffree = 1ULL << 32;
    stbuf->f_favail = 1ULL << 32;
    stbuf->f_namemax = 255; /* NAME_MAX; EFS_MAX_NAME is 256 with NUL */

    pthread_mutex_unlock(&g_client.lock);
    return 0;
}

int efs_rc_to_errno(int rc)
{
    switch (rc) {
    case EFS_OK:            return 0;
    case EFS_ERR_NOT_FOUND: return -ENOENT;
    case EFS_ERR_EXIST:     return -EEXIST;
    case EFS_ERR_NOMEM:     return -ENOMEM;
    case EFS_ERR_INVAL:     return -EINVAL;
    case EFS_ERR_QUOTA:     return -ENOSPC;
    case EFS_ERR_NOT_EMPTY: return -ENOTEMPTY;
    case EFS_ERR_ISDIR:     return -EISDIR;
    case EFS_ERR_NOTDIR:    return -ENOTDIR;
    case EFS_ERR_ACCES:     return -EACCES;
    case EFS_ERR_NAMETOOLONG: return -ENAMETOOLONG;
    case EFS_ERR_NODATA:    return -ENODATA;
    case EFS_ERR_OVERFLOW: return -EOVERFLOW;
    case EFS_ERR_ILSEQ: return -EILSEQ;
    case EFS_ERR_UNSUPPORTED: return -EIO;
    case EFS_ERR_FRAG_FORMAT: return -EIO;
    case EFS_ERR_FRAG_IDENTITY: return -EIO;
    case EFS_ERR_FENCED:    return -EIO; /* mount session fenced (I23) */
    case EFS_ERR_UNREGISTERED: return -EIO;
    case EFS_ERR_BUSY:
        return -EBUSY;
    case EFS_ERR_AGAIN:
        return -EAGAIN;
    case EFS_ERR_NOLCK:
        return -ENOLCK;
    case EFS_ERR_NO_QUORUM:
    case EFS_ERR_NET:
    default:                return -EIO;
    }
}

int efs_fuse_chmod_ino(fuse_ino_t ino, mode_t mode)
{
    int rc;
    if (virt_kind(ino))
        return -EACCES;
    struct efs_inode row;
    rc = efs_client_rpc_getattr_permissions(g_client.export_id, (efs_ino_t)ino, &row);
    if (rc != EFS_OK)
        return fuse_stat_errno(rc);
    const struct fuse_ctx *ctx = ll_ctx();
    if (ctx) {
        /* setattr_prepare(), fs/attr.c: inode_owner_or_capable, then in_group_or_capable for set-group-ID. */
        if (ctx->uid != row.uid && !caller_capable(CAP_FOWNER, row.uid, -1))
            return -EPERM;
        if ((mode & S_ISGID) && !caller_in_inode_group(row.gid) && !caller_capable(CAP_FSETID, row.uid, row.gid))
            mode &= ~S_ISGID;
    }
    rc = efs_client_chmod((efs_ino_t)ino, mode);
    if (rc != 0) {
        fprintf(stderr, "chmod ino=%llu failed: %s\n",
                (unsigned long long)ino, efs_strerror(rc));
        fflush(stderr);
        return efs_rc_to_errno(rc);
    }
    return 0;
}

/* libfuse 3.16 does not expose FUSE_WRITE_KILL_SUIDGID. Share explicit
 * privilege removal between already-authorized WRITE and SIZE entrypoints.
 * A writable descriptor may belong to a foreign UID or retain write rights
 * after chmod, so this is not arbitrary chmod authorization. */
int fuse_kill_privileges(fuse_ino_t ino)
{
    const struct fuse_ctx *ctx = ll_ctx();
    if (virt_kind(ino) || !ctx)
        return 0;
    /* uid 0 that may keep the bits costs no request; CAP_FSETID needs no row. */
    if (!ctx->uid && caller_capable(CAP_FSETID, -1, -1))
        return 0;
    /* Only DAC fields are consumed; keep writer epoch/hint state intact. */
    struct efs_inode row;
    int rc = efs_client_rpc_getattr_permissions(g_client.export_id, (efs_ino_t)ino, &row);
    if (rc != EFS_OK)
        return fuse_stat_errno(rc);
    mode_t mode = row.mode & ~S_ISUID;
    if (row.mode & S_IXGRP)
        mode &= ~S_ISGID;
    /* setattr_should_drop_suidgid(), fs/attr.c: capable(CAP_FSETID) keeps the bits. */
    if (mode == row.mode || (ctx->uid && caller_capable(CAP_FSETID, -1, -1)))
        return 0;
    if (efs_client_metadata_seq) /* truncate and fallocate hold the barrier */
        return efs_rc_to_errno(efs_client_chmod(row.ino, mode));
    /* K392: as chmod() does. Without a barrier the member refuses it while any mount holds cache rights. */
    struct efs_metadata_barrier barrier = {0};
    rc = efs_metadata_begin(&barrier, &row, 0);
    if (rc == EFS_OK) {
        efs_client_metadata_seq = barrier.id.seq;
        /* One level deep: a regular file's barrier has a non-zero seq. The mode is read again under it. */
        rc = fuse_kill_privileges(ino);
        efs_client_metadata_seq = 0;
    } else
        rc = efs_rc_to_errno(rc);
    int end = efs_metadata_end(&barrier);
    return rc ? rc : efs_rc_to_errno(end);
}

int fuse_kill_write_privileges(fuse_ino_t ino, struct fuse_file_info *fi,
                               size_t size, off_t off)
{
    if (!size || off < 0 || !fi || !fi->fh ||
        (fi->flags & O_ACCMODE) == O_RDONLY)
        return 0;
    /* K220: no permission question when the row this mount holds shows no set-ID bit; no row or no mode: ask.
     * shortcut: a bit another client set that no reply has shown this mount is not cleared; the metadata member
     * clearing at REPORT closes that (K220 design, option C). */
    struct efs_inode held;
    if (efs_client_stat_local((efs_ino_t)ino, &held) == EFS_OK &&
        S_ISREG(held.mode) && !(held.mode & (S_ISUID | S_ISGID)))
        return 0;
    return fuse_kill_privileges(ino);
}

int efs_fuse_chown_ino(fuse_ino_t ino, uid_t uid, gid_t gid)
{
    struct efs_inode row;
    int rc;
    if (virt_kind(ino))
        return -EACCES;
    rc = efs_client_stat_refresh((efs_ino_t)ino, &row);
    if (rc != EFS_OK)
        return fuse_stat_errno(rc);
    rc = check_chown_perm(&row, uid, gid);
    if (rc != 0)
        return rc;
    rc = efs_client_chown(row.ino, uid, gid);
    return efs_rc_to_errno(rc);
}

int efs_fuse_symlink_at(const char *link, fuse_ino_t parent_ino,
                               const char *name, efs_ino_t *out_ino)
{
    struct efs_inode parent;
    int rc = efs_client_stat_refresh((efs_ino_t)parent_ino, &parent);
    if (rc != EFS_OK)
        return fuse_stat_errno(rc);
    if (!efs_mode_is_dir(parent.mode))
        return -ENOTDIR;
    int wx = check_dir_wx(&parent);
    if (wx != 0)
        return wx;
    mode_t create_mode = S_IFLNK | 0777;
    uid_t uid;
    gid_t gid;
    efs_create_credentials(&parent, &create_mode, &uid, &gid);
    size_t len = strnlen(link, EFS_MAX_PATH);
    if (!len) return -ENOENT;
    if (len >= EFS_MAX_PATH) return -ENAMETOOLONG;
#if EFS_FAULTS
    /* Negative control before the atomic mutation, never after a partial
     * namespace publication. Normal clients contain no fault hook. */
    const char *fault_marker = getenv("EFS_FAULT_SYMLINK_CREATE_FILE");
    if (!strcmp(name, "soak-symlink-fault") && fault_marker &&
        !unlink(fault_marker))
        return -EBUSY;
#endif
    efs_ino_t ino = 0;
    int create_rc = efs_client_symlink_result(parent.ino, name,
                        (const uint8_t *)link, (uint32_t)len, uid, gid, &ino);
    if (create_rc != EFS_OK)
        return fuse_create_errno(create_rc, parent.ino, name);
    if (out_ino)
        *out_ino = ino;
    return 0;
}

int efs_fuse_readlink_ino(fuse_ino_t ino, char *buf, size_t size)
{
    if (!buf || size == 0)
        return -EINVAL;
    uint8_t target[EFS_MAX_PATH];
    uint32_t length = sizeof(target);
    int rc = efs_client_rpc_readlink(g_client.export_id, (efs_ino_t)ino,
                                    target, &length);
    if (rc != EFS_OK)
        return efs_rc_to_errno(rc);
    size_t copied = length < size - 1 ? length : size - 1;
    memcpy(buf, target, copied);
    buf[copied] = '\0';
    return 0;
}

int efs_fuse_link_at(fuse_ino_t src_ino, fuse_ino_t newparent,
                            const char *newname)
{
    struct efs_inode src, parent;
    int rc;
    if (virt_kind(src_ino) || virt_kind(newparent))
        return -EACCES;
    rc = efs_client_stat_refresh((efs_ino_t)src_ino, &src);
    if (rc != EFS_OK)
        return fuse_stat_errno(rc);
    if (efs_mode_is_dir(src.mode))
        return -EPERM;
    rc = efs_client_stat_refresh((efs_ino_t)newparent, &parent);
    if (rc != EFS_OK)
        return fuse_stat_errno(rc);
    int wx = check_dir_wx(&parent);
    if (wx != 0)
        return wx;
    rc = efs_client_link(src.ino, parent.ino, newname);
    return rc == EFS_ERR_NOT_PRIMARY ? -EBUSY : efs_rc_to_errno(rc);
}

int efs_fuse_utimens_ino(fuse_ino_t ino, const struct timespec tv[2])
{
    if (virt_kind(ino))
        return -EACCES;

    /* tv[0]=atime, tv[1]=mtime; honor UTIME_OMIT / UTIME_NOW. */
    int set_a = tv && tv[0].tv_nsec != UTIME_OMIT;
    int set_m = tv && tv[1].tv_nsec != UTIME_OMIT;
    if (!set_a && !set_m)
        return 0;

    struct timespec now;
    int have_now = 0;
    uint64_t asec = 0, msec = 0;
    uint32_t nsec = 0, ansec = 0;
    if (set_a) {
        if (tv[0].tv_nsec == UTIME_NOW) {
            clock_gettime(CLOCK_REALTIME, &now);
            have_now = 1;
            asec = (uint64_t)now.tv_sec;
            ansec = (uint32_t)now.tv_nsec;
        } else {
            asec = (uint64_t)tv[0].tv_sec;
            ansec = (uint32_t)tv[0].tv_nsec;
            if (ansec >= 1000000000u)
                ansec = 0;
        }
    }
    if (set_m) {
        if (tv[1].tv_nsec == UTIME_NOW) {
            if (!have_now)
                clock_gettime(CLOCK_REALTIME, &now);
            msec = (uint64_t)now.tv_sec;
            nsec = (uint32_t)now.tv_nsec;
        } else {
            msec = (uint64_t)tv[1].tv_sec;
            nsec = (uint32_t)tv[1].tv_nsec;
            if (nsec >= 1000000000u)
                nsec = 0;
        }
    }
    /* Map the real status. Collapsing every rc to EIO turned a missing
     * inode row into "Input/output error" on rsync's set-times, which is
     * both wrong and undiagnosable — chmod hits the same SETATTR handler
     * and reported the ENOENT correctly. */
    int rc;
    /* Order the buffered data ahead of the time it must not disturb.
     * write() is client-buffered; its PUBLISH reaches the server in the
     * close REPORT with the publish time and the row's CURRENT mtime_gen,
     * so a utimens issued between the last write and close was overruled
     * by the stat MAX (ecopy's write → futimens → close → rename gave
     * every file its close time, results/measure/20260930-044100-*).
     * Flushing here lands the publish under the old generation; the
     * SETATTR then bumps it and fences the lanes. A clean inode skips
     * this; ecopy's close REPORT afterwards is empty and is skipped. */
    if (set_m) {
        rc = efs_utimens_flush_dirty((efs_ino_t)ino);
        if (efs_dcache_trace_on())
            fprintf(stderr, "utimens ino=%llu flush rc=%d\n",
                    (unsigned long long)ino, rc);
        if (rc != EFS_OK)
            return efs_rc_to_errno(rc);
    }
    if (set_a && set_m) {
        rc = efs_client_utimens_both(ino, msec, nsec, asec, ansec);
        if (efs_dcache_trace_on())
            fprintf(stderr, "utimens ino=%llu setattr rc=%d\n",
                    (unsigned long long)ino, rc);
        return efs_rc_to_errno(rc);
    }
    if (set_a) {
        rc = efs_client_set_atime(ino, asec, ansec);
        if (rc != EFS_OK)
            return efs_rc_to_errno(rc);
    }
    if (set_m) {
        rc = efs_client_utimens(ino, msec, nsec);
        if (rc != EFS_OK)
            return efs_rc_to_errno(rc);
    }
    return 0;
}

static int efs_fuse_truncate_run(fuse_ino_t ino, off_t size,
                                 struct fuse_file_info *fi)
{
    if (efs_client_rpc_past_deadline())
        return -EAGAIN;
    /* K167: a truncate by path (no open handle) whose inode a rename replaced meets NOT_FOUND here or in the server's
     * truncate. ESTALE makes the kernel walk the path again once (do_sys_truncate, LOOKUP_REVAL), landing on the new file;
     * ENOENT would end the call. A handle (ftruncate) keeps ENOENT. */
    int by_path = !fi || !fi->fh;
    if (by_path) {
        struct efs_inode row;
        int rc = efs_client_stat_refresh((efs_ino_t)ino, &row);
        if (rc == EFS_ERR_NOT_FOUND)
            return -ESTALE;
        if (rc != EFS_OK)
            return efs_rc_to_errno(rc);
        if (efs_mode_is_dir(row.mode))
            return -EISDIR;
        const struct fuse_ctx *ctx = ll_ctx();
        if (ctx && check_access(&row, ctx->uid, ctx->gid, W_OK) != 0)
            return -EACCES;
    }
    /* SIZE's descriptor was validated by the kernel; fi->flags is absent
     * on SETATTR. Remove privileges after authorization, without adding a
     * metadata question between publication and the truncate cut (K207). */
    int prc = fuse_kill_privileges(ino);
    if (prc != 0)
        return prc == -ENOENT && by_path ? -ESTALE : prc;
    /* K170: publish what is buffered first, waiting for cache room; at the deadline EAGAIN, uncut. */
    /* K490: except bytes no flush can store, their chunk's old data being unreadable: they stay dirty, and those the
     * cut removes are dropped after it. */
    efs_dcache_truncate_scope(1);
    int rc = efs_append_flush_report("truncate", (efs_ino_t)ino);
    efs_dcache_truncate_scope(0);
    if (rc == EFS_OK)
        rc = efs_client_truncate((efs_ino_t)ino, (uint64_t)size);
    if (rc == EFS_OK)
        efs_dcache_truncate_unread((efs_ino_t)ino, (uint64_t)size);
    if (rc == EFS_ERR_NOT_FOUND && by_path)
        return -ESTALE;
    return efs_rc_to_errno(rc);
}

/* K280: a truncate to the size the file has changes nothing. With this mount's own exclusive rights no peer can have
 * changed it, so the size is the one a stat() under those rights shows: no barrier, no recall of the mount's own
 * rights (which waits behind a publication's RESOLVEs for as long as the members take). `row` is the authoritative
 * row. An open handle only (the by-path checks stay); a setuid/setgid file keeps the kernel's privilege removal. */
static int truncate_same_size_own(fuse_ino_t ino, const struct efs_inode *row, off_t size, struct fuse_file_info *fi)
{
    struct efs_inode cur;
    struct efs_metadata_barrier own = {0};
    int same = 0;
    if (fi && fi->fh && S_ISREG(row->mode) && !(row->mode & (S_ISUID | S_ISGID)) &&
        efs_metadata_local(&own, row) == EFS_OK && own.local.file)
        same = efs_client_stat_open((efs_ino_t)ino, &cur) == EFS_OK && cur.size == (uint64_t)size;
    efs_metadata_end(&own);
    return same;
}

int efs_fuse_truncate_ino(fuse_ino_t ino, off_t size,
                                 struct fuse_file_info *fi)
{
    int vk = virt_kind(ino);
    if (size < 0)
        return -EINVAL;
    if (vk == 2 || vk == 4)
        return -EISDIR;
    if (vk)
        return -EACCES;
    if (efs_client_metadata_seq)
        return efs_fuse_truncate_run(ino, size, fi); /* compound SETATTR holds the barrier */
    uint64_t previous = efs_client_rpc_deadline_ms();
    /* K510: an absolute end of EFS_WAIT_B_MS (30 s) from the start, not a no-progress budget. A member's file_held BUSY
     * keeps it (busy_end equals the end). Whoever shortens the caller's deadline says where such an answer may move it:
     * here for open(O_TRUNC), also under create's 30 s; lookup.c where SETATTR set the end already. */
    uint64_t start = stats_now_ms(), deadline = start + EFS_WAIT_B_MS, busy_end = start + EFS_WAIT_B_MS;
    if (previous && previous < deadline)
        deadline = previous;
    if (previous && previous < busy_end)
        busy_end = previous;
    int own = deadline != previous;
    /* Include access discovery and flushing without extending a caller budget. */
    efs_client_rpc_set_deadline_ms(deadline);
    struct efs_metadata_barrier barrier = {0};
    struct efs_inode row;
    int rc = efs_client_stat_refresh(ino, &row);
    if (rc == EFS_OK && truncate_same_size_own(ino, &row, size, fi)) {
        return 0;
    }
    if (rc == EFS_OK)
        rc = efs_metadata_begin(&barrier, &row, 0);
    if (rc == EFS_OK) {
        efs_client_metadata_seq = barrier.id.seq;
        rc = efs_fuse_truncate_run(ino, size, fi);
        efs_client_metadata_seq = 0;
    } else
        rc = rc == EFS_ERR_NOT_FOUND && !(fi && fi->fh) ? -ESTALE : efs_rc_to_errno(rc);
    int end = efs_metadata_end(&barrier);
    if (!rc && end != EFS_OK) /* K510: the cut is applied; its barrier's end failing later does not undo it */
        fprintf(stderr, "fuse: truncate ino=%llu: applied, barrier end failed (rc=%d); the call stands\n",
                (unsigned long long)ino, end);
    /* Only what was changed here: a caller's own bound that a BUSY answer moved stays, its reply is still to be read. */
    if (own)
        efs_client_rpc_set_deadline_ms(previous);
    return rc;
}
