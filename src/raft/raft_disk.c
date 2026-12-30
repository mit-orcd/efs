#include "efs/mkdir.h"
/* Durable efs_raft_store: per-group state in RAM, authority on disk.
 *
 * Every mutating callback logs the record FIRST and installs it into RAM
 * second, and the install is made infallible by reserving memory beforehand.
 * That ordering is deliberate: the log is the authority, so RAM may never
 * hold a mutation the log does not. The reverse — RAM ahead of the log —
 * would let last() report an entry a crash would lose, which is exactly how
 * a Raft store un-commits an acknowledged write.
 *
 * Semantics match raft_mem.c exactly; see raft.h for the contract. */

#include "raft_disk_internal.h"
#include "efs/batch_obs.h"

#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/mman.h>
#include <unistd.h>

#define REC_OVERHEAD 13u /* crc + paylen + type + group */

static struct raft_disk_group *group_of(void *ctx)
{
    return ctx;
}

/* --- RAM state (also the replay target) ------------------------------ */

/* Only the recent index window needs PTEs. The backing file is private,
 * unlinked and reconstructible from the checked authoritative log. MAP_SHARED
 * retains old index contents when DONTNEED drops their resident mappings. */
void raft_group_index_trim(struct raft_disk_group *g)
{
#if defined(__linux__)
    if(!g->log)return;
    size_t page=(size_t)sysconf(_SC_PAGESIZE),used=(size_t)g->n*sizeof(*g->log);
    size_t cold=used>RAFT_INDEX_RESIDENT_BYTES ? (used-RAFT_INDEX_RESIDENT_BYTES)/page*page : 0;
    if(cold>g->index_advised+(256u<<10)) {
        madvise(g->log,cold,MADV_DONTNEED);g->index_advised=cold;
    }
#else
    (void)g;
#endif
}

static void index_reset_residency(struct raft_disk_group *g)
{
    g->index_advised=0;raft_group_index_trim(g);
#if defined(__linux__)
    if(g->log) {
        size_t page=(size_t)sysconf(_SC_PAGESIZE);
        size_t end=((size_t)g->n*sizeof(*g->log)+page-1)/page*page;
        size_t capacity=(size_t)g->cap*sizeof(*g->log);
        if(end<capacity)madvise((uint8_t *)g->log+end,capacity-end,MADV_DONTNEED);
    }
#endif
}

static void index_cold_read(struct raft_disk_group *g,uint32_t off)
{
#if defined(__linux__)
    size_t page=(size_t)sysconf(_SC_PAGESIZE),at=(size_t)off*sizeof(*g->log);
    size_t used=(size_t)g->n*sizeof(*g->log);
    if(used>RAFT_INDEX_RESIDENT_BYTES && at+sizeof(*g->log)<used-RAFT_INDEX_RESIDENT_BYTES) {
        size_t begin=at/page*page,end=(at+sizeof(*g->log)+page-1)/page*page;
        madvise((uint8_t *)g->log+begin,end-begin,MADV_DONTNEED);
    }
#else
    (void)g;(void)off;
#endif
}

int raft_group_reserve(struct raft_disk_group *g)
{
    uint32_t cap;
    struct raft_log_ent *p;
    if(g->n<g->cap)return EFS_OK;
    if(g->cap>UINT32_MAX/2)return EFS_ERR_NOMEM;
    cap=g->cap?g->cap*2:16;
    size_t bytes=(size_t)cap*sizeof(*p);
    if(bytes/sizeof(*p)!=cap)return EFS_ERR_NOMEM;
#if defined(__linux__)
    if(g->index_fd<0) {
        char path[RAFT_DISK_PATH_MAX+40];
        snprintf(path,sizeof(path),"%s/.index-%u-XXXXXX",g->d->dir,g->group);
        g->index_fd=mkstemp(path);
        if(g->index_fd<0)return EFS_ERR_IO;
        unlink(path);fcntl(g->index_fd,F_SETFD,FD_CLOEXEC);
    }
    /* Reserve actual blocks BEFORE logging an entry: a sparse mmap can SIGBUS
     * at installation after the durable append if the filesystem is full. */
    if(posix_fallocate(g->index_fd,0,(off_t)bytes))return EFS_ERR_IO;
    p=mmap(NULL,bytes,PROT_READ|PROT_WRITE,MAP_SHARED,g->index_fd,0);
    if(p==MAP_FAILED)return EFS_ERR_NOMEM;
    if(g->log)munmap(g->log,(size_t)g->cap*sizeof(*p));
    g->index_advised=0;
#else
    p=realloc(g->log,bytes);
    if(!p)return EFS_ERR_NOMEM;
#endif
    g->log=p;g->cap=cap;return EFS_OK;
}

static void cache_free(struct raft_disk_group *g,struct raft_log_ent *e)
{
    if(e->cmd){g->cache_bytes-=e->clen;free(e->cmd);e->cmd=NULL;}
}

static void cache_trim(struct raft_disk_group *g,uint64_t index)
{
    uint64_t first=g->log_base+1;
    if(!g->cache_cursor || g->cache_cursor<first)g->cache_cursor=first;
    if(index<g->cache_cursor)g->cache_cursor=index;
    while(g->cache_bytes>RAFT_COMMAND_CACHE_BYTES && g->cache_cursor<first+g->n) {
        cache_free(g,&g->log[g->cache_cursor-first]);g->cache_cursor++;
    }
    raft_group_index_trim(g);
}

void raft_group_install(struct raft_disk_group *g, uint64_t index,
                        uint64_t term, uint8_t *cmd, uint32_t clen)
{
    uint32_t off = (uint32_t)(index - (g->log_base + 1));

    if (off < g->n) {
        if (index < g->rot_low)
            g->rot_low = index;
        g->bytes_all -= g->log[off].clen;
        if (index <= g->snap_idx)
            g->bytes_old -= g->log[off].clen;
        cache_free(g,&g->log[off]);
    } else {
        off = g->n;
        g->n++;
    }
    g->bytes_all += clen;
    if (index <= g->snap_idx)
        g->bytes_old += clen;
    g->log[off].term = term;
    g->log[off].end_off = 0;
    g->log[off].clen = clen;
    g->log[off].cmd = cmd;g->log[off].payload_off=0;g->log[off].img_off=0;
    if(cmd)g->cache_bytes+=clen;
    cache_trim(g,index);
}

/* True when index is the next slot or an existing one; a gap is invalid. */
static int index_ok(const struct raft_disk_group *g, uint64_t index)
{
    uint64_t first = g->log_base + 1;

    if (index == 0 || index < first)
        return 0;
    return index - first <= (uint64_t)g->n;
}

int raft_group_put_entry(struct raft_disk_group *g, uint64_t index,
                         uint64_t term, const uint8_t *cmd, uint32_t clen)
{
    uint8_t *copy = NULL;

    if (!index_ok(g, index))
        return EFS_ERR_INVAL;
    if (clen > 0) {
        if (!cmd)
            return EFS_ERR_INVAL;
        copy = malloc(clen);
        if (!copy)
            return EFS_ERR_NOMEM;
        memcpy(copy, cmd, clen);
    }
    if (raft_group_reserve(g) != EFS_OK) {
        free(copy);
        return EFS_ERR_NOMEM;
    }
    raft_group_install(g, index, term, copy, clen);
    return EFS_OK;
}

int raft_group_truncate(struct raft_disk_group *g, uint64_t index)
{
    uint32_t off, i;

    if (index <= g->snap_idx || index < g->log_base + 1)
        return EFS_ERR_INVAL;
    off = (uint32_t)(index - (g->log_base + 1));
    if (off >= g->n)
        return EFS_OK;
    if (index < g->rot_low)
        g->rot_low = index;
    for (i = off; i < g->n; i++) {
        g->bytes_all -= g->log[i].clen;
        if (g->log_base + 1 + i <= g->snap_idx)
            g->bytes_old -= g->log[i].clen;
        cache_free(g,&g->log[i]);
    }
    g->n = off;
    index_reset_residency(g);
    return EFS_OK;
}

int raft_group_snap(struct raft_disk_group *g, uint64_t last_index,
                    uint64_t last_term, uint64_t base_hint)
{
    uint32_t n_in = 0, drop, i;
    uint64_t bytes;
#if EFS_FAULTS
    /* Test hook: shrink the retained window so snapshot tests fit test
     * budgets. Read once; unset/invalid means the production window. */
    static uint64_t snap_window;
    if (!snap_window) {
        const char *v = getenv("EFS_FAULT_SNAP_BYTES");
        uint64_t b = v && v[0] ? strtoull(v, NULL, 0) : 0;
        snap_window = b ? b : UINT64_MAX;
    }
    const uint64_t window = snap_window != UINT64_MAX ? snap_window
                                                      : EFS_RAFT_SNAP_BYTES;
#else
    const uint64_t window = EFS_RAFT_SNAP_BYTES;
#endif

    if (last_index < g->snap_idx)
        return EFS_ERR_INVAL;
    /* Entries the snapshot covers. A suffix past last_index (appended
     * and not yet in this image) stays put. */
    while (n_in < g->n && g->log_base + 1 + n_in <= last_index)
        n_in++;
    if (n_in > 0) {
        bytes = 0;
        for (i = 0; i < n_in; i++)
            bytes += g->log[i].clen;
        drop = 0;
        while (drop < n_in && bytes > window) {
            bytes -= g->log[drop].clen;
            g->bytes_all -= g->log[drop].clen;
            cache_free(g,&g->log[drop]);
            drop++;
        }
        if (drop) {
            memmove(g->log, g->log + drop,
                    (size_t)(g->n - drop) * sizeof(*g->log));
            g->n -= drop;
            g->log_base += drop;
        }
        /* Everything still in the log up to last_index is now "old". */
        g->bytes_old = bytes;
        /* Snapshot ran past the log end (InstallSnapshot onto a short
         * replica). A window that stops short of snap_idx would make
         * last() answer below the snapshot and open a gap before the
         * next append, so the log is emptied, as before the window. */
        if (g->n == 0 || g->log_base + g->n < last_index) {
            for (i = 0; i < g->n; i++)
                cache_free(g,&g->log[i]);
            g->n = 0;
            g->bytes_all = 0;
            g->bytes_old = 0;
            g->log_base = last_index;
        }
    } else if (g->n == 0) {
        /* Rotated file: the SNAP record is replayed before its entries.
         * base_hint is the retained window's base (0 while the first
         * window is whole: the entries from index 1 follow). A live
         * save_snap and an old 16-byte record carry RAFT_SNAP_NO_HINT
         * and compact the whole prefix. */
        if (base_hint != RAFT_SNAP_NO_HINT && base_hint <= last_index)
            g->log_base = base_hint;
        else
            g->log_base = last_index;
        g->bytes_old = 0;
    } else {
        /* Snapshot behind the whole log (n_in == 0): nothing becomes old. */
        g->bytes_old = 0;
    }
    g->snap_idx = last_index;
    g->snap_term = last_term;
    index_reset_residency(g);
#if EFS_FAULTS
    if (snap_window != UINT64_MAX)
        /* sync: test-only fault or debug hook */
        fprintf(stderr,
                "raft-snap: window-drop group=%u last=%llu base=%llu n=%u window=%llu\n",
                g->group, (unsigned long long)last_index,
                (unsigned long long)g->log_base, g->n,
                (unsigned long long)window);
#endif
    return EFS_OK;
}

/* O(1): bytes_all is the running clen sum of log[]. A walk here touched
 * every cold index page under d->mu on each rotation check. */
uint64_t raft_group_live_bytes(const struct raft_disk_group *g)
{
    uint64_t n = 0;

    if (g->term || g->voted_for != -1)
        n += REC_OVERHEAD + 12;
    if (g->snap_idx)
        n += REC_OVERHEAD + 16;
    if (g->have_cfg)
        n += REC_OVERHEAD + 8;
    return n + (uint64_t)g->n * (REC_OVERHEAD + 20) + g->bytes_all;
}

/* --- store callbacks ------------------------------------------------- */

static int disk_save_hard(void *ctx, uint64_t current_term, int32_t voted_for)
{
    struct raft_disk_group *g = group_of(ctx);
    int rc;

    if (!g)
        return EFS_ERR_INVAL;
    pthread_mutex_lock(&g->d->mu);
    raft_mut_begin(g->d);
    rc = raft_log_append(g->d, RAFT_REC_HARD, g, current_term,
                         (uint32_t)voted_for, NULL, 0, NULL, NULL);
    if (rc == EFS_OK) {
        g->term = current_term;
        g->voted_for = voted_for;
        raft_log_maybe_rotate_locked(g->d);
    }
    raft_mut_end(g->d);
    pthread_mutex_unlock(&g->d->mu);
    return rc;
}

static int disk_load_hard(void *ctx, uint64_t *current_term, int32_t *voted_for)
{
    struct raft_disk_group *g = group_of(ctx);

    if (!g || !current_term || !voted_for)
        return EFS_ERR_INVAL;
    pthread_mutex_lock(&g->d->mu);
    *current_term = g->term;
    *voted_for = g->voted_for;
    pthread_mutex_unlock(&g->d->mu);
    return EFS_OK;
}

static int disk_append(void *ctx, uint64_t index, uint64_t term,
                       const uint8_t *cmd, uint32_t clen)
{
    struct raft_disk_group *g = group_of(ctx);
    uint8_t *copy = NULL;
    uint32_t record_crc;uint64_t record_end;
    int rc;

    if (!g)
        return EFS_ERR_INVAL;
    if (clen > RAFT_CMD_MAX || (clen > 0 && !cmd))
        return EFS_ERR_INVAL;
    if (clen > 0) {
        copy = malloc(clen);
        if (!copy)
            return EFS_ERR_NOMEM;
        memcpy(copy, cmd, clen);
    }
    pthread_mutex_lock(&g->d->mu);
    raft_mut_begin(g->d);
    if (!index_ok(g, index)) {
        rc = EFS_ERR_INVAL;
        goto out;
    }
    rc = raft_group_reserve(g);
    if (rc != EFS_OK)
        goto out;
    rc = raft_log_append(g->d, RAFT_REC_ENTRY, g, index, term, cmd, clen, &record_crc, &record_end);
    if (rc != EFS_OK)
        goto out;
    raft_group_install(g, index, term, copy, clen);
    {
        uint32_t off = (uint32_t)(index - (g->log_base + 1));

        if (off < g->n)
            g->log[off].end_off = record_end;
        if (off < g->n)
            g->log[off].record_crc = record_crc;
        if(off<g->n && clen)g->log[off].payload_off=record_end-clen;
    }
    copy = NULL;
    raft_log_maybe_rotate_locked(g->d);
out:
    raft_mut_end(g->d);
    pthread_mutex_unlock(&g->d->mu);
    free(copy);
    return rc;
}

static int disk_truncate_from(void *ctx, uint64_t index)
{
    struct raft_disk_group *g = group_of(ctx);
    int rc;

    if (!g)
        return EFS_ERR_INVAL;
    pthread_mutex_lock(&g->d->mu);
    raft_mut_begin(g->d);
    if (index <= g->snap_idx || index < g->log_base + 1) {
        raft_mut_end(g->d);
        pthread_mutex_unlock(&g->d->mu);
        return EFS_ERR_INVAL;
    }
    /* Beyond the end is a no-op, and logging one would only grow the file. */
    if (index - (g->log_base + 1) >= (uint64_t)g->n) {
        raft_mut_end(g->d);
        pthread_mutex_unlock(&g->d->mu);
        return EFS_OK;
    }
    rc = raft_log_append(g->d, RAFT_REC_TRUNC, g, index, 0, NULL, 0, NULL, NULL);
    if (rc == EFS_OK) {
        rc = raft_group_truncate(g, index);
        raft_log_maybe_rotate_locked(g->d);
    }
    raft_mut_end(g->d);
    pthread_mutex_unlock(&g->d->mu);
    return rc;
}

static int disk_get(void *ctx, uint64_t index, uint64_t *term, uint8_t *cmd,
                    uint32_t *clen)
{
    struct raft_disk_group *g = group_of(ctx);
    uint64_t first;
    uint32_t off, need;
    int rc = EFS_OK,found=0;

    if (!g || !term || !clen || index == 0)
        return EFS_ERR_INVAL;
    pthread_mutex_lock(&g->d->mu);
    first = g->log_base + 1;
    if (index >= first && index - first < (uint64_t)g->n) {
        off = (uint32_t)(index - first);
        goto hit;
    }
    /* The snapshot's included index, once its entry has fallen out of
     * the retained window. */
    if (index == g->snap_idx && g->snap_idx > 0) {
        *term = g->snap_term;
        *clen = 0;
        goto out;
    }
    rc = EFS_ERR_NOT_FOUND;
    goto out;
hit:
    found=1;need = g->log[off].clen;
    *term = g->log[off].term;
    if (*clen < need) {
        *clen = need; /* short buffer: report the size the caller needs */
        rc = EFS_ERR_INVAL;
        goto out;
    }
    if (need > 0) {
        if (!cmd) {
            rc = EFS_ERR_INVAL;
            goto out;
        }
        if(g->log[off].cmd)memcpy(cmd,g->log[off].cmd,need);
        else {rc=raft_log_read_command(g,off,g->d->fd,cmd);if(rc)goto out;}
    }
    *clen = need;
out:
    if(found)index_cold_read(g,off);
    pthread_mutex_unlock(&g->d->mu);
    return rc;
}

static int disk_last(void *ctx, uint64_t *index, uint64_t *term)
{
    struct raft_disk_group *g = group_of(ctx);

    if (!g || !index || !term)
        return EFS_ERR_INVAL;
    pthread_mutex_lock(&g->d->mu);
    if (g->n == 0) {
        *index = g->snap_idx;
        *term = g->snap_term;
    } else {
        *index = g->log_base + g->n;
        *term = g->log[g->n - 1].term;
    }
    pthread_mutex_unlock(&g->d->mu);
    return EFS_OK;
}

static int disk_save_snap(void *ctx, uint64_t last_index, uint64_t last_term)
{
    struct raft_disk_group *g = group_of(ctx);
    int rc;

    if (!g)
        return EFS_ERR_INVAL;
    pthread_mutex_lock(&g->d->mu);
    raft_mut_begin(g->d);
    /* Only a backwards snapshot is invalid. A snapshot AHEAD of the log end
     * is the whole point of InstallSnapshot onto a behind/fresh follower:
     * raft_group_snap clamps the drop to what the log actually holds (same
     * as raft_mem), and replay of this record applies the same clamp. The
     * old "last_index - snap_idx > n" guard rejected exactly that case,
     * which wedged any follower whose log never held the snapshotted
     * prefix (on_snap_req got INVAL after a successful snap_put and
     * returned without replying — the leader retried forever). */
    if (last_index < g->snap_idx) {
        raft_mut_end(g->d);
        pthread_mutex_unlock(&g->d->mu);
        return EFS_ERR_INVAL;
    }
    rc = raft_log_append(g->d, RAFT_REC_SNAP, g, last_index, last_term, NULL,
                         0, NULL, NULL);
    if (rc == EFS_OK) {
        rc = raft_group_snap(g, last_index, last_term, RAFT_SNAP_NO_HINT);
        /* A snapshot can drop almost the whole file. The usual check
         * waits until the file doubles, which would leave a multi-GB
         * log on disk after the prefix is dead. */
        g->d->check_at = 0;
        raft_log_maybe_rotate_locked(g->d);
    }
    raft_mut_end(g->d);
    pthread_mutex_unlock(&g->d->mu);
    return rc;
}

static int disk_load_snap(void *ctx, uint64_t *last_index, uint64_t *last_term)
{
    struct raft_disk_group *g = group_of(ctx);

    if (!g || !last_index || !last_term)
        return EFS_ERR_INVAL;
    pthread_mutex_lock(&g->d->mu);
    *last_index = g->snap_idx;
    *last_term = g->snap_term;
    pthread_mutex_unlock(&g->d->mu);
    return EFS_OK;
}

static int disk_save_cfg(void *ctx, uint32_t cfg_old, uint32_t cfg_new)
{
    struct raft_disk_group *g = group_of(ctx);
    int rc;

    if (!g)
        return EFS_ERR_INVAL;
    pthread_mutex_lock(&g->d->mu);
    raft_mut_begin(g->d);
    rc = raft_log_append(g->d, RAFT_REC_CFG, g, cfg_old, cfg_new, NULL, 0, NULL, NULL);
    if (rc == EFS_OK) {
        g->cfg_old = cfg_old;
        g->cfg_new = cfg_new;
        g->have_cfg = 1;
        raft_log_maybe_rotate_locked(g->d);
    }
    raft_mut_end(g->d);
    pthread_mutex_unlock(&g->d->mu);
    return rc;
}

static int disk_load_cfg(void *ctx, uint32_t *cfg_old, uint32_t *cfg_new)
{
    struct raft_disk_group *g = group_of(ctx);
    int rc = EFS_OK;

    if (!g || !cfg_old || !cfg_new)
        return EFS_ERR_INVAL;
    pthread_mutex_lock(&g->d->mu);
    if (!g->have_cfg) {
        rc = EFS_ERR_NOT_FOUND;
    } else {
        *cfg_old = g->cfg_old;
        *cfg_new = g->cfg_new;
    }
    pthread_mutex_unlock(&g->d->mu);
    return rc;
}

/* The disk owns every group, so a group cannot be destroyed on its own —
 * a replica that restarts must find its log where it left it. */
static void disk_destroy(void *ctx)
{
    (void)ctx;
}

/* One fsync for a multi-entry AppendEntries. Not the shared sync_hold:
 * the pump calls this while it owns the host lock, and waiting out other
 * threads' holds would deadlock on that lock. */
static int disk_can_share_batch(void *ctx, void *other)
{
    struct raft_disk_group *a = group_of(ctx), *b = group_of(other);
    /* An inner defer_end alone cannot prove durability. A separate global
     * sync hold is fine: the outermost defer_end still covers our prefix. */
    return a && b && a != b && a->d == b->d && a->d &&
           a->d->sync_mode == EFS_RAFT_DISK_SYNC && !raft_log_defer_active();
}

static int disk_batch_begin(void *ctx)
{
    if (!group_of(ctx))
        return EFS_ERR_INVAL;
    raft_log_defer_begin();
    return EFS_OK;
}

static int disk_batch_end(void *ctx)
{
    struct raft_disk_group *g = group_of(ctx);

    if (!g)
        return EFS_ERR_INVAL;
    return raft_log_defer_end(g->d);
}

static uint64_t disk_log_floor(void *ctx)
{
    struct raft_disk_group *g = group_of(ctx);
    uint64_t floor;

    if (!g)
        return 1;
    pthread_mutex_lock(&g->d->mu);
    floor = g->log_base + 1;
    pthread_mutex_unlock(&g->d->mu);
    return floor;
}

static uint64_t disk_durable_index(void *ctx)
{
    struct raft_disk_group *g = group_of(ctx);

    if (!g)
        return 0;
    if (g->d->sync_mode != EFS_RAFT_DISK_SYNC)
        return UINT64_MAX; /* the no-sync modes promise no durability to wait for */
    return efs_raft_disk_covered_index(g->d, g->group, efs_raft_disk_synced_bytes(g->d));
}

static uint64_t disk_log_new_bytes(void *ctx)
{
    struct raft_disk_group *g = group_of(ctx);
    uint64_t n;

    if (!g)
        return 0;
    pthread_mutex_lock(&g->d->mu);
    n = g->bytes_all >= g->bytes_old ? g->bytes_all - g->bytes_old : 0;
    pthread_mutex_unlock(&g->d->mu);
    return n;
}

static const struct efs_raft_store disk_ops = {
    .save_hard = disk_save_hard,
    .load_hard = disk_load_hard,
    .append = disk_append,
    .truncate_from = disk_truncate_from,
    .get = disk_get,
    .last = disk_last,
    .save_snap = disk_save_snap,
    .load_snap = disk_load_snap,
    .save_cfg = disk_save_cfg,
    .load_cfg = disk_load_cfg,
    .destroy = disk_destroy,
    .batch_begin = disk_batch_begin,
    .batch_end = disk_batch_end,
    .durable_index = disk_durable_index,
    .can_share_batch = disk_can_share_batch,
    .log_floor = disk_log_floor,
    .log_new_bytes = disk_log_new_bytes,
};

/* --- open / close ---------------------------------------------------- */

struct raft_disk_group *raft_group_get(struct efs_raft_disk *d, uint32_t group)
{
    struct raft_disk_group *g;

    if (group >= RAFT_DISK_MAX_GROUPS)
        return NULL;
    if (d->g[group])
        return d->g[group];
    g = calloc(1, sizeof(*g));
    if (!g)
        return NULL;
    g->ops = disk_ops;
    g->d = d;
    g->group = group;
    g->voted_for = -1;g->index_fd=-1;g->rot_low=UINT64_MAX;
    d->g[group] = g;
    return g;
}

struct efs_raft_store *efs_raft_disk_group(struct efs_raft_disk *d,
                                           uint32_t group)
{
    struct raft_disk_group *g;

    if (!d)
        return NULL;
    pthread_mutex_lock(&d->mu);
    g = raft_group_get(d, group);
    pthread_mutex_unlock(&d->mu);
    return g ? &g->ops : NULL;
}

static int mkdir_p(const char *path)
{
    char buf[RAFT_DISK_PATH_MAX];
    return efs_mkdir_p(path, buf, sizeof(buf));
}

struct efs_raft_disk *efs_raft_disk_open(const char *dir, int sync_mode)
{
    struct efs_raft_disk *d;
    char path[RAFT_DISK_PATH_MAX + 32];
    struct stat st;
    size_t dlen;

    efs_batch_obs_init();
    if (!dir)
        return NULL;
    dlen = strlen(dir);
    if (dlen == 0 || dlen >= RAFT_DISK_PATH_MAX)
        return NULL;
    if (mkdir_p(dir) != EFS_OK)
        return NULL;
    d = calloc(1, sizeof(*d));
    if (!d)
        return NULL;
    d->rec = malloc(RAFT_REC_MAX);
    if (!d->rec) {
        free(d);
        return NULL;
    }
    memcpy(d->dir, dir, dlen + 1);
    d->sync_mode = sync_mode;
    d->check_at = RAFT_ROTATE_MIN_BYTES;
    if (pthread_mutex_init(&d->mu, NULL) != 0 ||
        pthread_cond_init(&d->cv, NULL) != 0 ||
        pthread_cond_init(&d->rot_cv, NULL) != 0) {
        free(d->rec);
        free(d);
        return NULL;
    }
    snprintf(path, sizeof(path), "%s/raft.log", dir);
    d->fd = open(path, O_RDWR | O_CREAT, 0644);
    if (d->fd < 0) {
        efs_raft_disk_close(d);
        return NULL;
    }
    /* K663: a failed fstat() is not a new, empty log: that would write a new header over the log. */
    if (fstat(d->fd, &st) != 0) {
        int e = errno;

        fprintf(stderr, "raft-log: open refused: %s/raft.log: fstat failed (errno %d, %s)\n", d->dir, e,
                strerror(e));
        efs_raft_disk_close(d);
        return NULL;
    }
    d->bytes = (uint64_t)st.st_size;
    if (raft_log_replay(d) != EFS_OK) {
        efs_raft_disk_close(d);
        return NULL;
    }
    d->synced_bytes = d->bytes;
    /* Production rotates on its own thread so no caller lock (the host
     * pump holds h->mu across save_snap) waits for the rewrite. NOSYNC
     * (tests, simulator) keeps the deterministic inline rotation. */
    if (sync_mode == EFS_RAFT_DISK_SYNC)
        (void)raft_log_rotator_start(d);
    return d;
}

void efs_raft_disk_close(struct efs_raft_disk *d)
{
    uint32_t i, k;

    if (!d)
        return;
    raft_log_rotator_stop(d);
    for (i = 0; i < RAFT_DISK_MAX_GROUPS; i++) {
        struct raft_disk_group *g = d->g[i];

        if (!g)
            continue;
        for (k = 0; k < g->n; k++)
            free(g->log[k].cmd);
#if defined(__linux__)
        if(g->log)munmap(g->log,(size_t)g->cap*sizeof(*g->log));
        if(g->index_fd>=0)close(g->index_fd);
#else
        free(g->log);
#endif
        free(g);
    }
    if (d->fd >= 0)
        close(d->fd);
    pthread_mutex_destroy(&d->mu);
    pthread_cond_destroy(&d->cv);
    pthread_cond_destroy(&d->rot_cv);
    free(d->rec);
    free(d);
}

int efs_raft_disk_rotate(struct efs_raft_disk *d)
{
    int rc;

    if (!d)
        return EFS_ERR_INVAL;
    pthread_mutex_lock(&d->mu);
    while (d->rotating)
        pthread_cond_wait(&d->cv, &d->mu);
    rc = raft_log_rotate_locked(d);
    pthread_mutex_unlock(&d->mu);
    return rc;
}

uint64_t efs_raft_disk_bytes(const struct efs_raft_disk *d)
{
    return d ? d->bytes : 0;
}

uint64_t efs_raft_disk_synced_bytes(struct efs_raft_disk *d)
{
    uint64_t n;

    if (!d)
        return 0;
    pthread_mutex_lock(&d->mu);
    n = d->base + d->synced_bytes;
    pthread_mutex_unlock(&d->mu);
    return n;
}

uint64_t efs_raft_disk_covered_index(struct efs_raft_disk *d, uint32_t group,
                                    uint64_t synced)
{
    struct raft_disk_group *g;
    uint64_t best = 0;
    uint32_t i;

    if (!d || group >= RAFT_DISK_MAX_GROUPS)
        return 0;
    pthread_mutex_lock(&d->mu);
    g = d->g[group];
    /* Offsets grow with the file. The tail is the unsynced part, so
     * walk back to the first record the fsync already covers. */
    if (g) {
        i = g->n;
        while (i > 0) {
            uint64_t off = g->log[i - 1].end_off;

            i--;
            if (off == 0 || off <= synced) {
                best = g->log_base + 1 + i;
                break;
            }
        }
    }
    pthread_mutex_unlock(&d->mu);
    return best;
}
