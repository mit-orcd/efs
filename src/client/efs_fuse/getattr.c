/* efs-fuse: getattr and readdir collection. */
#include "fuse_internal.h"
#include "delegation.h"
#include "getattr.h"
#include "support.h"
#include "find_res.h"
#include "namespace.h"
#include "release.h"
#include "../commands/source.h"
#include "efs/busy_pace.h"

uint64_t fuse_now_us(void)
{
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (uint64_t)ts.tv_sec * 1000000ull + (uint64_t)ts.tv_nsec / 1000ull;
}

/* SETATTR already holds the regular file's mutation barrier through commit.
 * Read its reply row before releasing that same barrier. */
int efs_fuse_getattr_paused(const struct efs_metadata_barrier *barrier, struct stat *stbuf)
{
    struct efs_inode row;
    int rc = efs_client_rpc_getattr(g_client.export_id, barrier->ino, &row);
    if (rc != EFS_OK)
        return fuse_stat_errno(rc);
    if (row.ino != barrier->ino || row.generation != barrier->generation)
        return -ESTALE;
    fill_stat_from_inode(stbuf, &row);
    return 0;
}

int efs_fuse_getattr_ino(fuse_ino_t ino, struct stat *stbuf,
                                struct fuse_file_info *fi)
{
    int vk = virt_kind(ino);
    int rc;
    if (vk == 1 || vk == 2) {
        int access = virtual_access(virt_parent(ino));
        if (access) return access;
    }
    if (vk==4) {
        if (!commands_enabled()) return -ENOENT;
        rc=virtual_access(virt_parent(ino));if (rc) return rc;
        memset(stbuf,0,sizeof(*stbuf));stbuf->st_ino=ino;
        stbuf->st_mode=S_IFDIR|0555;stbuf->st_nlink=2;return 0;
    }
    struct efs_file_handle *vh = efs_file_handle(fi);
    if ((vk == 1 || vk == 3) && vh && vh->snapshot) {
        memset(stbuf, 0, sizeof(*stbuf));
        stbuf->st_ino = ino;
        stbuf->st_mode = S_IFREG | 0444;
        if (vk==3) {
            char term[EFS_MAX_NAME];efs_ino_t dir;
            if (!vq_lookup(ino,&dir,term,sizeof(term)) && command_script(term)) stbuf->st_mode=S_IFREG|0555;
        }
        stbuf->st_nlink = 1;
        stat_set_size_blocks(stbuf, vh->snapshot_len, vh->snapshot_len);
        return 0;
    }
    /* Linux can omit fi for fstat. A genuinely open virtual inode keeps
     * its immutable attributes even after server feature disablement. */
    if (vk==3) {
        size_t length;char term[EFS_MAX_NAME];efs_ino_t directory;
        if (vq_pinned_size(ino,&length,1) && !vq_lookup(ino,&directory,term,sizeof(term))) {
            memset(stbuf,0,sizeof(*stbuf));stbuf->st_ino=ino;
            stbuf->st_mode=S_IFREG | (command_script(term) ? 0555 : 0444);
            stbuf->st_nlink=1;stat_set_size_blocks(stbuf,length,length);return 0;
        }
    }
    if (vk == 1) {
        struct efs_inode parent;
        if (!feature_enabled(EFS_FEATURE_STATS))
            return -ENOENT;
        if (efs_client_stat_ino(virt_parent(ino), &parent) != EFS_OK)
            return -ENOENT;
        rc = stats_fill_stat(&parent, stbuf);
        if (rc == 0)
            stbuf->st_ino = ino;
        return rc;
    }
    if (vk == 2) {
        struct efs_inode parent;
        if (!commands_enabled())
            return -ENOENT;
        if (efs_client_stat_ino(virt_parent(ino), &parent) != EFS_OK)
            return -ENOENT;
        rc = find_dir_fill_stat(&parent, stbuf);
        if (rc == 0)
            stbuf->st_ino = ino;
        return rc;
    }
    if (vk == 3) {
        efs_ino_t dir_ino;
        char term[EFS_MAX_NAME];
        char query_path[EFS_MAX_PATH];
        struct efs_inode parent;
        if (!commands_enabled())
            return -ENOENT;
        if (vq_lookup(ino, &dir_ino, term, sizeof(term)) != 0)
            return -ENOENT;
        rc=virtual_access(dir_ino);if (rc) return rc;
        if (command_script(term)) {
            memset(stbuf,0,sizeof(*stbuf));stbuf->st_ino=ino;stbuf->st_mode=S_IFREG|0555;stbuf->st_nlink=1;
            stat_set_size_blocks(stbuf,sizeof(efs_command_source)-1,sizeof(efs_command_source)-1);return 0;
        }
        if (efs_client_stat_ino(dir_ino, &parent) != EFS_OK)
            return -ENOENT;
        size_t pinned_len;
        if (vq_pinned_size(ino, &pinned_len, 0)) {
            memset(stbuf, 0, sizeof(*stbuf));
            stbuf->st_ino=ino; stbuf->st_mode=S_IFREG | 0444; stbuf->st_nlink=1;
            stbuf->st_uid=parent.uid; stbuf->st_gid=parent.gid;
            stat_set_size_blocks(stbuf,pinned_len,pinned_len);
            return 0;
        }
        snprintf(query_path,sizeof(query_path),"/%s/%s",EFS_FIND_NAME,term);
        rc = find_query_fill_stat(&parent, query_path, term, stbuf);
        if (rc == 0)
            stbuf->st_ino = ino;
        return rc;
    }

    struct efs_inode row;
    struct efs_inode raw;
    rc = efs_client_rpc_getattr(g_client.export_id, ino, &raw);
    if (rc != EFS_OK)
        return fuse_stat_errno(rc);
    int proved = S_ISREG(raw.mode) && efs_metadata_proved(&raw);
    efs_client_adopt_lookup(&raw, &row);
    if (proved)
        row = raw;
    else if (S_ISREG(row.mode)) {
        const struct efs_inode identified = row;
        for (int optimistic = 1; ; optimistic = 0) {
            struct efs_metadata_barrier barrier = {.allow_shared_observation = optimistic};
            rc = efs_metadata_begin(&barrier, &identified, 1);
            if (rc == EFS_OK)
                rc = barrier.local.file ? efs_client_stat_open(ino, &row) :
                                         efs_client_rpc_getattr(g_client.export_id, ino, &row);
            if (rc == EFS_OK)
                efs_metadata_read_attrs(&barrier, &row);
            int end = efs_metadata_end(&barrier);
            if (barrier.observing_shared && end == EFS_ERR_STALE)
                continue;
            if (rc != EFS_OK || end != EFS_OK)
                return efs_metadata_interrupted() ? -EINTR : fuse_stat_errno(rc != EFS_OK ? rc : end);
            break;
        }
    }
    fill_stat_from_inode(stbuf, &row);
    return 0;
}




static int efs_fuse_readdir_ino(fuse_ino_t ino, struct readdir_collect_arg *col,
                                struct efs_inode *self_out);

struct efs_dirh *dirh_new(efs_ino_t ino)
{
    struct efs_dirh *dh = calloc(1, sizeof(*dh));
    if (!dh)
        return NULL;
    dh->ino = ino;
    dh->parent_ino = FUSE_ROOT_ID;
    dh->self_mode = S_IFDIR | 0755;
    dh->parent_mode = S_IFDIR | 0755;
    return dh;
}

void dirh_free(struct efs_dirh *dh)
{
    if (!dh)
        return;
    free(dh->col.ents);
    free(dh->col.name_index);
    free(dh);
}

static int dirh_pages(struct efs_dirh *dh, size_t want);

/* rewinddir(): forget what was read; the next pages start at the beginning. */
void dirh_rewind(struct efs_dirh *dh)
{
    free(dh->col.name_index);
    dh->col.name_index = NULL;
    dh->col.name_index_cap = 0;
    dh->col.count = 0;
    dh->next_src = 0;
    dh->next_name[0] = '\0';
    dh->done = 0;
}

/* Hold entry `want` (from 0), or the whole listing when it is shorter. The first
 * call checks permission; pages are fetched only as far as the reader is. */
int dirh_fill(struct efs_dirh *dh, fuse_ino_t ino, size_t want)
{
    struct efs_inode row, prow;
    int rc;

    if (dh->listed)
        return dirh_pages(dh, want);
    memset(&row, 0, sizeof(row));
    rc = efs_fuse_readdir_ino(ino, &dh->col, &row);
    if (rc != 0 && virt_kind(ino) != 2)
        return rc;
    if (row.ino != 0)
        dh->ino = row.ino;
    dh->done = virt_kind(ino) != 0; /* virtual entries are all there */
    dh->self_mode = S_IFDIR | 0755;
    dh->parent_mode = S_IFDIR | 0755;
    dh->parent_ino = FUSE_ROOT_ID;
    /* The listing's own stat of this dir is the row; no second table walk. */
    if (row.ino != 0 || efs_client_stat_ino((efs_ino_t)ino, &row) == EFS_OK) {
        dh->self_mode = row.mode;
        if (row.parent)
            dh->parent_ino = (fuse_ino_t)row.parent;
    }
    if (virt_kind(ino) == 2) dh->parent_ino = virt_commands_ino(virt_parent(ino));
    if (virt_kind(ino) == 4) dh->parent_ino = virt_parent(ino);
    if (efs_client_stat_ino((efs_ino_t)dh->parent_ino, &prow) == EFS_OK)
        dh->parent_mode = prow.mode;
    dh->listed = 1;
    return dirh_pages(dh, want);
}

/* Keep first-seen names while merging shard pages. Indices survive ents
 * reallocations; this temporary index is released once the listing is filled. */
static size_t readdir_name_hash(const char *name)
{
    uint64_t hash = UINT64_C(14695981039346656037);
    for (const unsigned char *p = (const unsigned char *)name; *p; p++) {
        hash ^= *p;
        hash *= UINT64_C(1099511628211);
    }
    return (size_t)hash;
}

static int readdir_name_reserve(struct readdir_collect_arg *col, size_t need)
{
    size_t cap = col->name_index_cap ? col->name_index_cap : 32;
    if (need > SIZE_MAX / 2)
        return -ENOMEM;
    while (cap / 2 < need) {
        if (cap > SIZE_MAX / 2)
            return -ENOMEM;
        cap *= 2;
    }
    if (cap == col->name_index_cap)
        return 0;
    if (cap > SIZE_MAX / sizeof(size_t))
        return -ENOMEM;
    size_t *index = calloc(cap, sizeof(*index));
    if (!index)
        return -ENOMEM;
    for (size_t i = 0; i < col->count; i++) {
        size_t slot = readdir_name_hash(col->ents[i].name) & (cap - 1);
        while (index[slot])
            slot = (slot + 1) & (cap - 1);
        index[slot] = i + 1;
    }
    free(col->name_index);
    col->name_index = index;
    col->name_index_cap = cap;
    return 0;
}

/* Append one page, skipping name dups (spread dirs merge per-shard scans).
 * Returns 0 or -ENOMEM. */
static int readdir_collect_page(struct readdir_collect_arg *col,
                                const struct efs_inode *ents, uint32_t n)
{
    if (n == 0)
        return 0;
    if ((size_t)n > SIZE_MAX - col->count)
        return -ENOMEM;
    size_t need = col->count + n;
    if (readdir_name_reserve(col, need) != 0)
        return -ENOMEM;
    if (need > col->cap) {
        size_t ncap = col->cap ? col->cap : 16;
        while (ncap < need) {
            if (ncap > SIZE_MAX / 2)
                return -ENOMEM;
            ncap *= 2;
        }
        if (ncap > SIZE_MAX / sizeof(*col->ents))
            return -ENOMEM;
        struct readdir_ent *ne = realloc(col->ents, ncap * sizeof(*ne));
        if (!ne)
            return -ENOMEM;
        col->ents = ne;
        col->cap = ncap;
    }
    for (uint32_t i = 0; i < n; i++) {
        if (ents[i].ino == 0 || ents[i].name[0] == '\0')
            continue;
        if (strncmp(ents[i].name, ".fuse_hidden", 12) == 0)
            continue;
        if (strncmp(ents[i].name, ".parked-", 8) == 0)
            continue;
        size_t slot = readdir_name_hash(ents[i].name) & (col->name_index_cap - 1);
        while (col->name_index[slot] &&
               strcmp(col->ents[col->name_index[slot] - 1].name, ents[i].name) != 0)
            slot = (slot + 1) & (col->name_index_cap - 1);
        if (col->name_index[slot])
            continue;
        struct readdir_ent *e = &col->ents[col->count];
        memset(e, 0, sizeof(*e));
        strncpy(e->name, ents[i].name, EFS_MAX_NAME - 1);
        e->st.st_ino = ents[i].ino;
        e->st.st_mode = ents[i].mode;
        col->name_index[slot] = ++col->count;
    }
    return 0;
}

static int efs_fuse_readdir_ino(fuse_ino_t ino, struct readdir_collect_arg *col,
                                struct efs_inode *self_out)
{
    if (virt_kind(ino)==4) {
        if (!commands_enabled()) return -ENOENT;
        int rc=virtual_access(virt_parent(ino));if (rc) return rc;
        const char *names[]={"help","ls","find","stats"};
        col->ents=calloc(4,sizeof(*col->ents));if (!col->ents) return -ENOMEM;
        col->count=col->cap=4;
        for (unsigned i=0;i<4;i++) {
            snprintf(col->ents[i].name,sizeof(col->ents[i].name),"%s",names[i]);
            col->ents[i].st.st_mode=S_IFREG|0555;
        }
        return 0;
    }
    if (virt_kind(ino) == 2) {
        if (!commands_enabled())
            return -ENOENT;
        return 0; /* .find lists nothing; queries are explicit lookups */
    }
    if (virt_kind(ino))
        return -ENOTDIR;

    struct efs_inode parent;
    /* Local directory rows may be overwritten by an older LOOKUP reply.
     * Listing permission must come from a fresh authority read, including
     * peer chmod; the local cache cannot authorize enumeration. */
    int rc = efs_client_stat_refresh((efs_ino_t)ino, &parent);
    if (rc == EFS_ERR_ACCES)
        return -EACCES;
    if (rc != EFS_OK)
        return fuse_stat_errno(rc);
    if (!efs_mode_is_dir(parent.mode))
        return -ENOTDIR;
    {
        const struct fuse_ctx *ctx = ll_ctx();
        if (ctx && check_access(&parent, ctx->uid, ctx->gid, R_OK) != 0)
            return -EACCES;
    }
    if (self_out)
        *self_out = parent;
    return 0;
}

/* One page. A member that cannot serve it yet is asked again until the request's end (D64), as the
 * first page's calls are; the RPC itself stops at 16 attempts. A failed call publishes nothing. */
static int dirh_page(efs_ino_t ino, struct efs_inode *ents, uint32_t *n,
                     uint32_t *src, char *name, uint32_t *done)
{
    const uint64_t end = efs_request_end_ms();
    int rc;

    efs_client_rpc_set_deadline_ms(end);
    for (unsigned tries = 0; ; tries++) {
        rc = efs_client_rpc_readdir_cur(g_client.export_id, ino, ents, n, src, name, done);
        if ((rc != EFS_ERR_BUSY && rc != EFS_ERR_NOT_PRIMARY && rc != EFS_ERR_NET) ||
            efs_client_rpc_past_deadline() || efs_wait_now_ms() >= end)
            break;
        usleep(EFS_BUSY_PACE_MS(tries) * 1000u);
    }
    efs_client_rpc_set_deadline_ms(0);
    if (rc == EFS_OK)
        efs_request_end_renew();
    return rc;
}

static int dirh_pages(struct efs_dirh *dh, size_t want)
{
    while (!dh->done && dh->col.count <= want) {
        struct efs_inode ents[EFS_READDIR_MAX];
        uint32_t n = EFS_READDIR_MAX, src = dh->next_src, done = 0;
        char name[EFS_MAX_NAME];
        memcpy(name, dh->next_name, sizeof(name));
        int rc = dirh_page(dh->ino, ents, &n, &src, name, &done);
        if (rc == EFS_ERR_BUSY || rc == EFS_ERR_NOT_PRIMARY)
            return -EIO; /* POSIX lists no EBUSY for readdir() */
        if (rc != 0)
            return fuse_stat_errno(rc);
        if (readdir_collect_page(&dh->col, ents, n) != 0)
            return -ENOMEM;
        dh->next_src = src;
        memcpy(dh->next_name, name, sizeof(name));
        dh->done = done != 0;
        /* A bounded scan may consume only tombstones/shadowed names.
         * The RPC decoder requires a progressing cursor; only done is EOF. */
    }
    if (dh->done) { /* no more pages: the set of names seen is not needed */
        free(dh->col.name_index);
        dh->col.name_index = NULL;
        dh->col.name_index_cap = 0;
    }
    return 0;
}

int efs_fuse_access_ino(fuse_ino_t ino, int mask)
{
    if (virt_kind(ino)) {
        if (!commands_enabled()) return -ENOENT;
        if (mask & W_OK) return -EACCES;
        efs_ino_t parent=virt_parent(ino);
        if (virt_kind(ino)==3) {
            char term[EFS_MAX_NAME];
            if (vq_lookup(ino,&parent,term,sizeof(term))) return -ENOENT;
            if ((mask & X_OK) && !command_script(term)) return -EACCES;
        }
        return virtual_access(parent);
    }
    struct efs_inode row;
    int lrc = efs_client_stat_refresh((efs_ino_t)ino, &row);
    if (lrc == EFS_ERR_ACCES)
        return -EACCES;
    if (lrc != EFS_OK)
        return fuse_stat_errno(lrc);
    const struct fuse_ctx *ctx = ll_ctx();
    if (!ctx)
        return 0;
    /* access() checks a non-root real uid without its capabilities. chdir() and chroot() send the same request,
     * always X_OK alone on a directory: there the capability counts, or a permitted chdir() is refused. */
    if (ctx->uid && ((mask & (R_OK | W_OK)) || !efs_mode_is_dir(row.mode)))
        return check_mode(&row, ctx->uid, ctx->gid, mask);
    return check_access(&row, ctx->uid, ctx->gid, mask);
}

int efs_fuse_truncate_ino(fuse_ino_t ino, off_t size,
                                 struct fuse_file_info *fi);
int efs_fuse_release_ino(fuse_ino_t ino, struct fuse_file_info *fi);
