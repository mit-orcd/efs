#include "kv_lsm_internal.h"

#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <sys/stat.h>
#ifdef __linux__
#include <linux/falloc.h>
#endif

/* The log is <dir>/wal.<n>, n consecutive. Each file starts with a header: the magic, the ordinal (records
 * ever logged) of its first record, and a CRC of both. Replay goes on into file n+1 only when that ordinal is
 * where file n ended, so a file whose tail was lost can never be followed by newer records. A flush switches
 * appends to a new file and removes the older ones once its MANIFEST is durable. */
#define WAL_MAGIC "EFSKVW01"
#define WAL_HDR 20

int kv_buf_set(struct kv_buf *b, const uint8_t *src, uint32_t n)
{
    if (n > b->cap) {
        uint8_t *p = realloc(b->p, n);
        if (!p)
            return EFS_ERR_NOMEM;
        b->p = p;
        b->cap = n;
    }
    if (n && src)
        memcpy(b->p, src, n);
    b->len = n;
    return EFS_OK;
}

void kv_buf_free(struct kv_buf *b)
{
    free(b->p);
    b->p = NULL;
    b->len = 0;
    b->cap = 0;
}

struct kv_wal {
    int fd;
    int sync_mode;
    char dir[KV_LSM_PATH_MAX];
    uint64_t bytes;     /* Valid EOF of the current file; never includes reserved zeros. */
    uint64_t prealloc;  /* Reserved for a new file, so appends never change its size. */
    uint64_t first_no, cur_no; /* lowest file still on disk, file appends go to */
    uint64_t base;      /* ordinal of the record before append number 1 */
    int old_fd;         /* file cur_no-1 while it may hold unsynced records */
    uint64_t old_last;  /* last append number in it */
    int next_fd;        /* file cur_no+1, created, reserved and in the directory */
    pthread_mutex_t mu;
    pthread_cond_t cv;
    /* Group commit: appended counts records written, synced counts records
     * proven durable. A waiter needs synced >= its own append number; the
     * leader publishes the value it captured before its fsync, so it can
     * never claim a record that arrived after the fsync started. */
    uint64_t appended;
    uint64_t synced;
    int syncing;
    int io_failed; /* A failed append/sync cannot be followed by a successful ACK. */
    int bad; /* ... and the drive said EIO or EROFS, not a full drive (kv_note_bad) */
    /* Nested: apply of one Raft entry writes many WAL records then one
     * fsync (arch §8: amortize the persistence boundary). */
    int hold;
    uint8_t *rec;
    uint32_t rec_cap;
};

static int wal_grow(struct kv_wal *w, uint32_t need)
{
    uint8_t *p;

    if (need <= w->rec_cap)
        return EFS_OK;
    p = realloc(w->rec, need);
    if (!p)
        return EFS_ERR_NOMEM;
    w->rec = p;
    w->rec_cap = need;
    return EFS_OK;
}


static int write_all(int fd, const uint8_t *p, size_t n, uint64_t off)
{
    while (n) {
        ssize_t k = pwrite(fd, p, n, (off_t)off);
        if (k < 0) {
            if (errno == EINTR)
                continue;
            return EFS_ERR_IO;
        }
        if (k == 0)
            return EFS_ERR_IO;
        p += (size_t)k;
        n -= (size_t)k;
        off += (uint64_t)k;
    }
    return EFS_OK;
}

int kv_sync_dir(const char *dir)
{
    int fd = open(dir, O_RDONLY | O_DIRECTORY);
    if (fd < 0)return EFS_ERR_IO;
    int rc;
    do { rc=fsync(fd); } while(rc<0 && errno==EINTR);
    int closed=close(fd);
    return rc || closed ? EFS_ERR_IO : EFS_OK;
}

static void wal_path(const char *dir, uint64_t no, char *out, size_t cap)
{
    snprintf(out, cap, "%s/wal.%llu", dir, (unsigned long long)no);
}

/* Reservation is an optimization only: ordinary exact writes still decide admission. Recovery truncates the
 * zero tail. Never called on the append path: allocating can wait for the file system's journal. */
static void wal_reserve(const struct kv_wal *w, int fd, uint64_t from)
{
#ifdef __linux__
    if (w->sync_mode != EFS_KV_LSM_SYNC || w->prealloc <= from) return;
    int rc;
    do { rc = fallocate(fd, 0, (off_t)from, (off_t)(w->prealloc - from)); }
    while (rc < 0 && errno == EINTR);
#else
    (void)w; (void)fd; (void)from;
#endif
}

static void wal_header(uint8_t h[WAL_HDR], uint64_t first)
{
    memcpy(h, WAL_MAGIC, 8);
    efs_store_le32(h + 8, (uint32_t)first);
    efs_store_le32(h + 12, (uint32_t)(first >> 32));
    efs_store_le32(h + 16, efs_crc32(h, 16));
}

void kv_wal_close(struct kv_wal *w)
{
    if (!w)
        return;
    if (w->fd >= 0)
        close(w->fd);
    if (w->old_fd >= 0)
        close(w->old_fd);
    if (w->next_fd >= 0)
        close(w->next_fd);
    pthread_cond_destroy(&w->cv);
    pthread_mutex_destroy(&w->mu);
    free(w->rec);
    free(w);
}

static int wal_encode(struct kv_wal *w, const struct efs_kv_item *items,
                      uint32_t n, uint32_t *out_len)
{
    uint64_t need = 8 + 4;
    uint32_t i, off;
    int rc;

    for (i = 0; i < n; i++) {
        if (items[i].op != EFS_KV_PUT && items[i].op != EFS_KV_DEL)
            return EFS_ERR_INVAL;
        if (items[i].klen == 0 || items[i].klen > KV_LSM_KLEN_MAX || !items[i].key)
            return EFS_ERR_INVAL;
        /* A DEL carries no value: its val/vlen are not encoded and must not
         * be validated. Callers build DEL items from scan callbacks that
         * only set op/key/klen over an uninitialised stack array, and the
         * memory KV (unit tests) ignores vlen on DEL — so a vlen check here
         * made the reaper's LANE_SWEEP / rsv purge fail INVAL in production
         * only, nondeterministically (`apply lane-sweep rc=-5` ~9/s on the
         * leader, 124 REAP markers re-proposed every 2 s, nothing reclaimed). */
        if (items[i].op == EFS_KV_PUT) {
            if (items[i].vlen > KV_LSM_VLEN_MAX)
                return EFS_ERR_INVAL;
            if (items[i].vlen && !items[i].val)
                return EFS_ERR_INVAL;
        }
        need += 9 + items[i].klen;
        if (items[i].op == EFS_KV_PUT)
            need += items[i].vlen;
    }
    if (need > KV_LSM_REC_MAX)
        return EFS_ERR_INVAL;
    rc = wal_grow(w, (uint32_t)need);
    if (rc != EFS_OK)
        return rc;
    off = 8;
    efs_store_le32(w->rec + off, n);
    off += 4;
    for (i = 0; i < n; i++) {
        uint32_t vlen = items[i].op == EFS_KV_PUT ? items[i].vlen : 0;
        w->rec[off++] = (uint8_t)(items[i].op == EFS_KV_PUT ? KV_OP_PUT : KV_OP_DEL);
        efs_store_le32(w->rec + off, items[i].klen);
        off += 4;
        efs_store_le32(w->rec + off, vlen);
        off += 4;
        memcpy(w->rec + off, items[i].key, items[i].klen);
        off += items[i].klen;
        if (vlen) {
            memcpy(w->rec + off, items[i].val, vlen);
            off += vlen;
        }
    }
    efs_store_le32(w->rec, efs_crc32(w->rec + 8, off - 8));
    efs_store_le32(w->rec + 4, off - 8);
    *out_len = off;
    return EFS_OK;
}

/* Caller holds w->mu. */
static int kv_wal_fsync_to_locked(struct kv_wal *w, uint64_t mine)
{
    for (;;) {
        uint64_t target;
        int rc;

        if (w->io_failed)
            return EFS_ERR_IO;
        if (w->synced >= mine)
            return EFS_OK;
        if (w->syncing) {
            pthread_cond_wait(&w->cv, &w->mu);
            continue;
        }
        w->syncing = 1;
        target = w->appended;
        /* A switch during this barrier moves appends on; what target names stays in these two. */
        int fd = w->fd, old = w->old_fd >= 0 && w->synced < w->old_last ? w->old_fd : -1;
        pthread_mutex_unlock(&w->mu);
        /* WAL recovery needs bytes and file length, not timestamp metadata.
         * fdatasync retains both durability requirements. The older file goes
         * first: replay stops at a short older file. */
        rc = (old < 0 || fdatasync(old) == 0) && fdatasync(fd) == 0 ? EFS_OK : EFS_ERR_IO;
        if (rc != EFS_OK)
            kv_note_bad(&w->bad);
#if EFS_FAULTS
        /* K545/K548 cells: this barrier fails while the named file exists. */
        const char *fail = getenv("EFS_FAULT_KV_WAL_FAIL_FILE");
        if (fail && access(fail, F_OK) == 0) {
            errno = EIO;
            kv_note_bad(&w->bad);
            rc = EFS_ERR_IO;
        }
#endif
        pthread_mutex_lock(&w->mu);
        w->syncing = 0;
        if (rc != EFS_OK) w->io_failed = 1;
        if (rc == EFS_OK && w->synced < target)
            w->synced = target;
        pthread_cond_broadcast(&w->cv);
        if (rc != EFS_OK)
            return rc;
    }
}

int kv_wal_append(struct kv_wal *w, const struct efs_kv_item *items, uint32_t n,
                  uint64_t *out_seq)
{
    uint32_t len = 0;
    uint64_t mine;
    int rc;

    if (!w || n == 0 || !items || !out_seq)
        return EFS_ERR_INVAL;
    *out_seq = 0;
    pthread_mutex_lock(&w->mu);
    if (w->io_failed) {
        pthread_mutex_unlock(&w->mu);
        return EFS_ERR_IO;
    }
    rc = wal_encode(w, items, n, &len);
    if (rc != EFS_OK) {
        pthread_mutex_unlock(&w->mu);
        return rc;
    }
    if (w->bytes > INT64_MAX - (uint64_t)len) {
        pthread_mutex_unlock(&w->mu);
        return EFS_ERR_IO;
    }
    rc = write_all(w->fd, w->rec, len, w->bytes);
    if (rc != EFS_OK) {
        kv_note_bad(&w->bad);
        w->io_failed = 1;
        pthread_cond_broadcast(&w->cv);
        pthread_mutex_unlock(&w->mu);
        return rc;
    }
    w->bytes += len;
    mine = ++w->appended;
    *out_seq = mine;
    /* Hold defers fsync to kv_wal_hold(0). Memtable apply still happens
     * in log order so a later put in the same Raft entry sees this one. */
    if (w->sync_mode == EFS_KV_LSM_NOSYNC || w->hold > 0) {
        if (w->sync_mode == EFS_KV_LSM_NOSYNC && w->synced < mine)
            w->synced = mine;
        pthread_mutex_unlock(&w->mu);
        return EFS_OK;
    }
    rc = kv_wal_fsync_to_locked(w, mine);
    pthread_mutex_unlock(&w->mu);
    return rc;
}

int kv_wal_hold(struct kv_wal *w, int on)
{
    int rc = EFS_OK;

    if (!w)
        return EFS_ERR_INVAL;
    pthread_mutex_lock(&w->mu);
    if (w->io_failed) {
        pthread_mutex_unlock(&w->mu);
        return EFS_ERR_IO;
    }
    if (on) {
        w->hold++;
    } else if (w->hold > 0) {
        w->hold--;
        if (w->hold == 0 && w->sync_mode != EFS_KV_LSM_NOSYNC)
            rc = kv_wal_fsync_to_locked(w, w->appended);
    }
    pthread_mutex_unlock(&w->mu);
    return rc;
}

/* Transfer one outer hold to a bounded persistence job. The token names
 * records already appended, never records that arrive during its barrier. */
int kv_wal_detach(struct kv_wal *w,uint64_t *prefix)
{
    if(!w || !prefix)return EFS_ERR_INVAL;
    pthread_mutex_lock(&w->mu);
    int rc=w->io_failed?EFS_ERR_IO:w->hold!=1?EFS_ERR_BUSY:EFS_OK;
    if(!rc){*prefix=w->appended;w->hold=0;}
    pthread_mutex_unlock(&w->mu);return rc;
}

int kv_wal_sync_prefix(struct kv_wal *w,uint64_t prefix)
{
    if(!w)return EFS_ERR_INVAL;
    pthread_mutex_lock(&w->mu);
    int rc=prefix>w->appended?EFS_ERR_INVAL:w->io_failed?EFS_ERR_IO:EFS_OK;
    if(!rc && w->sync_mode!=EFS_KV_LSM_NOSYNC)rc=kv_wal_fsync_to_locked(w,prefix);
    pthread_mutex_unlock(&w->mu);return rc;
}

/* fsync everything appended so far; an outer hold stays owned. */
int kv_wal_sync_now(struct kv_wal *w)
{
    if(!w)return EFS_ERR_INVAL;
    pthread_mutex_lock(&w->mu);
    int rc=w->io_failed?EFS_ERR_IO:EFS_OK;
    if(!rc && w->sync_mode!=EFS_KV_LSM_NOSYNC)rc=kv_wal_fsync_to_locked(w,w->appended);
    pthread_mutex_unlock(&w->mu);return rc;
}

int kv_wal_sync_covered(struct kv_wal *w,uint64_t prefix,int *covered)
{
    if(!covered)return EFS_ERR_INVAL;
    *covered=0;
    if(!w)return EFS_ERR_INVAL;
    pthread_mutex_lock(&w->mu);
    int rc=w->io_failed?EFS_ERR_IO:prefix>w->appended?EFS_ERR_INVAL:EFS_OK;
    if(!rc)*covered=prefix<=w->synced;
    pthread_mutex_unlock(&w->mu);return rc;
}

/* Create the file the next switch moves to. One caller at a time (the flush owner); no lock is held across
 * the system calls. */
int kv_wal_prepare_next(struct kv_wal *w)
{
    char path[KV_LSM_PATH_MAX + 32];
    if (!w)
        return EFS_ERR_INVAL;
    pthread_mutex_lock(&w->mu);
    int have = w->next_fd >= 0, failed = w->io_failed;
    uint64_t no = w->cur_no + 1;
    pthread_mutex_unlock(&w->mu);
    if (failed)
        return EFS_ERR_IO;
    if (have)
        return EFS_OK;
    wal_path(w->dir, no, path, sizeof(path));
    int fd = open(path, O_WRONLY | O_CREAT | O_TRUNC, 0644);
    if (fd < 0)
        return EFS_ERR_IO;
    wal_reserve(w, fd, 0);
    if (w->sync_mode == EFS_KV_LSM_SYNC && kv_sync_dir(w->dir) != EFS_OK) {
        close(fd);
        return EFS_ERR_IO;
    }
    pthread_mutex_lock(&w->mu);
    w->next_fd = fd;
    pthread_mutex_unlock(&w->mu);
    return EFS_OK;
}

/* Move appends to the prepared file, only when every record so far is at or below applied: then the older
 * files hold nothing but what the caller is about to flush. EFS_ERR_BUSY leaves the log as it is. */
int kv_wal_switch(struct kv_wal *w, uint64_t applied)
{
    uint8_t h[WAL_HDR];
    if (!w)
        return EFS_ERR_INVAL;
    pthread_mutex_lock(&w->mu);
    int rc = w->io_failed ? EFS_ERR_IO : w->next_fd < 0 || w->appended > applied ||
             (w->old_fd >= 0 && (w->syncing || w->synced < w->old_last)) ? EFS_ERR_BUSY : EFS_OK;
    if (rc == EFS_OK) {
        wal_header(h, w->base + w->appended);
        rc = write_all(w->next_fd, h, WAL_HDR, 0);
        if (rc != EFS_OK) {
            kv_note_bad(&w->bad);
            w->io_failed = 1;
            pthread_cond_broadcast(&w->cv);
        } else {
            if (w->old_fd >= 0)
                close(w->old_fd);
            w->old_fd = w->fd;
            w->old_last = w->appended;
            w->fd = w->next_fd;
            w->next_fd = -1;
            w->cur_no++;
            w->bytes = WAL_HDR;
        }
    }
    pthread_mutex_unlock(&w->mu);
    return rc;
}

/* Remove every file older than the current one; call only when their records are in segments a durable
 * MANIFEST lists. Oldest first, each removal made durable, so the files left stay consecutive. */
int kv_wal_bad(struct kv_wal *w)
{
    return w && __atomic_load_n(&w->bad, __ATOMIC_ACQUIRE);
}

int kv_wal_drop_old(struct kv_wal *w)
{
    char path[KV_LSM_PATH_MAX + 32];
    if (!w)
        return EFS_ERR_INVAL;
    pthread_mutex_lock(&w->mu);
    while (w->syncing)
        pthread_cond_wait(&w->cv, &w->mu);
    int rc = w->io_failed ? EFS_ERR_IO : EFS_OK;
    uint64_t no = w->first_no, end = w->cur_no;
    if (rc == EFS_OK) {
        if (w->old_fd >= 0)
            close(w->old_fd);
        w->old_fd = -1;
        if (w->synced < w->old_last)
            w->synced = w->old_last; /* durable as segments */
    }
    pthread_mutex_unlock(&w->mu);
    for (; rc == EFS_OK && no < end; no++) {
        wal_path(w->dir, no, path, sizeof(path));
        if (unlink(path) != 0 || (w->sync_mode == EFS_KV_LSM_SYNC && kv_sync_dir(w->dir) != EFS_OK)) {
            kv_note_bad(&w->bad);
            rc = EFS_ERR_IO;
        }
    }
    pthread_mutex_lock(&w->mu);
    if (rc == EFS_OK)
        w->first_no = end;
    else {
        w->io_failed = 1;
        pthread_cond_broadcast(&w->cv);
    }
    pthread_mutex_unlock(&w->mu);
    return rc;
}

static int read_exact(FILE *f, uint8_t *p, uint32_t n)
{
    if (fread(p, 1, n, f) == n)
        return EFS_OK;
    return ferror(f) ? EFS_ERR_IO : EFS_ERR_NOT_FOUND;
}

static int not_durable(const char *path)
{
    /* sync: startup, before the reporter exists */
    fprintf(stderr, "kv-wal: %s: cannot write the replayed log again and sync it (errno %d, %s);"
            " the log does not open, nothing removed\n", path, errno, strerror(errno));
    return EFS_ERR_IO;
}

/* The copy replay read, on its way back into its file: in order from offset 0, AGAIN_CAP at a time, since a write
 * per record made a start on a large log take seconds. */
#define AGAIN_CAP (1u << 20)
struct again {
    uint8_t *p;
    size_t n;
    uint64_t at;
    int fd;
};

static int again_flush(struct again *a)
{
    int rc = write_all(a->fd, a->p, a->n, a->at);
    a->at += a->n;
    a->n = 0;
    return rc;
}

static int again_put(struct again *a, const uint8_t *src, size_t len)
{
    while (len) {
        size_t k = len < AGAIN_CAP - a->n ? len : AGAIN_CAP - a->n;
        memcpy(a->p + a->n, src, k);
        a->n += k;
        src += k;
        len -= k;
        if (a->n == AGAIN_CAP && again_flush(a) != EFS_OK)
            return EFS_ERR_IO;
    }
    return EFS_OK;
}

static int wal_zero_tail(FILE *f)
{
    uint8_t tail[4096];
    size_t got;
    while ((got = fread(tail, 1, sizeof(tail), f)) != 0)
        for (size_t j = 0; j < got; j++)
            if (tail[j]) return EFS_ERR_PROTO;
    return ferror(f) ? EFS_ERR_IO : EFS_OK;
}

/* One file. expect is the ordinal its header must name, or UINT64_MAX for the oldest file. *fits is 0 when
 * the file is empty or does not continue the older one: nothing was read and nothing was changed. */
static int replay_file(const char *path, uint64_t expect, uint64_t *first, uint64_t *records, uint64_t *end_off,
                       int *fits, int read_only,
                       int (*cb)(void *user, uint8_t op, const uint8_t *key,
                                 uint32_t klen, const uint8_t *val, uint32_t vlen),
                       void *user)
{
    FILE *f;
    uint8_t hdr[8], head[WAL_HDR] = {0}, zero[WAL_HDR] = {0};
    uint8_t *buf = NULL;
    uint32_t cap = 0;
    off_t valid_end = 0;
    int rc = EFS_OK, repair_tail = 0;

    *fits = 0;
    *records = 0;
    /* Recovery owns the WAL exclusively, before the append descriptor opens.
     * A discarded tail must be removed before any subsequent append. */
    f = fopen(path, read_only ? "rb" : "r+b");
    if (!f)
        return EFS_ERR_IO;
    size_t got_head = fread(head, 1, WAL_HDR, f);
    if (ferror(f)) { fclose(f); return EFS_ERR_IO; }
    /* A header is written with the file's first records and made durable with them, so a file without one
     * holds nothing that was ever acknowledged. A wrong non-zero header is damage. */
    if (got_head < WAL_HDR || !memcmp(head, zero, WAL_HDR)) {
        if (read_only)
            rc = memcmp(head, zero, WAL_HDR) ? EFS_ERR_PROTO : wal_zero_tail(f);
        fclose(f);
        return rc;
    }
    uint8_t want[WAL_HDR];
    *first = efs_load_le32(head + 8) | (uint64_t)efs_load_le32(head + 12) << 32;
    wal_header(want, *first);
    if (memcmp(head, want, WAL_HDR)) { fclose(f); return EFS_ERR_PROTO; }
    if (expect != UINT64_MAX && *first != expect) { fclose(f); return read_only ? EFS_ERR_PROTO : EFS_OK; }
    *fits = 1;
    valid_end = WAL_HDR;
    /* A failed fdatasync can leave its pages readable, clean and not on disk, so that a later one does not write
     * them: only writing them again does, and the log goes on after them (K584). So every byte kept is written again,
     * from the copy replay read. */
    struct again again = {.p = read_only ? NULL : malloc(AGAIN_CAP), .fd = fileno(f)};
    if (!read_only && !again.p) { fclose(f); return EFS_ERR_NOMEM; }
    if (!read_only && again_put(&again, head, WAL_HDR) != EFS_OK) rc = not_durable(path);
    while (rc == EFS_OK) {
        uint32_t crc, paylen, n, off, i;

        if (read_only) memset(hdr, 0, sizeof(hdr));
        rc = read_exact(f, hdr, 8);
        if (rc != EFS_OK) {
            if (rc == EFS_ERR_NOT_FOUND) {
                off_t end = ftello(f);
                if (end < 0) rc = EFS_ERR_IO;
                else { repair_tail = end != valid_end; rc = EFS_OK; }
            }
            break;
        }
        crc = efs_load_le32(hdr);
        paylen = efs_load_le32(hdr + 4);
        if (paylen < 4 || paylen > KV_LSM_REC_MAX) {
            repair_tail = 1;
            break;
        }
        if (paylen > cap) {
            uint8_t *p = realloc(buf, paylen);
            if (!p) {
                rc = EFS_ERR_NOMEM;
                break;
            }
            buf = p;
            cap = paylen;
        }
        rc = read_exact(f, buf, paylen);
        if (rc != EFS_OK) {
            if (rc == EFS_ERR_NOT_FOUND) { repair_tail = 1; rc = EFS_OK; }
            break;
        }
        if (efs_crc32(buf, paylen) != crc) { repair_tail = 1; break; }
        n = efs_load_le32(buf);
        if (!n || n > (paylen - 4) / 10) { rc = EFS_ERR_PROTO; break; }
        /* Validate the entire atomic batch before applying its first item.
         * CRC-valid malformed data is an error, not authority to truncate. */
        off = 4;
        for (i = 0; i < n && rc == EFS_OK; i++) {
            uint8_t op;
            uint32_t klen, vlen;

            if (off + 9 > paylen) {
                rc = EFS_ERR_PROTO;
                break;
            }
            op = buf[off++];
            klen = efs_load_le32(buf + off);
            off += 4;
            vlen = efs_load_le32(buf + off);
            off += 4;
            if ((op != KV_OP_PUT && op != KV_OP_DEL) || !klen ||
                klen > KV_LSM_KLEN_MAX || vlen > KV_LSM_VLEN_MAX ||
                (op == KV_OP_DEL && vlen) ||
                (uint64_t)off + klen + vlen > paylen) {
                rc = EFS_ERR_PROTO;
                break;
            }
            off += klen + vlen;
        }
        if (rc == EFS_OK && off != paylen) rc = EFS_ERR_PROTO;
        if (rc != EFS_OK) break;
        if (!read_only && (again_put(&again, hdr, 8) != EFS_OK || again_put(&again, buf, paylen) != EFS_OK)) {
            rc = not_durable(path);
            break;
        }
        off = 4;
        for (i = 0; i < n; i++) {
            uint8_t op = buf[off++];
            uint32_t klen = efs_load_le32(buf + off); off += 4;
            uint32_t vlen = efs_load_le32(buf + off); off += 4;
            rc = cb(user, op, buf + off, klen, buf + off + klen, vlen);
            if (rc != EFS_OK) break;
            off += klen + vlen;
        }
        if (rc != EFS_OK) break;
        valid_end = ftello(f);
        if (valid_end < 0) { rc = EFS_ERR_IO; break; }
        (*records)++;
    }
    /* Offline inspection accepts exact EOF and preallocated zero padding.
     * Anything else requiring recovery cannot yield a trustworthy count. */
    if (read_only && repair_tail && memcmp(hdr, zero, sizeof(hdr)) != 0)
        rc = EFS_ERR_PROTO;
    /* Never repair after an I/O/callback/structural error: preserve evidence
     * and refuse open. Only the existing torn/CRC-invalid tail rule permits it. */
    if (rc == EFS_OK && repair_tail) {
        /* A damaged frame followed by nonzero records is not merely an EOF
         * reservation/torn tail. In particular, older builds could append
         * acknowledged bytes behind an invalid header. Preserve that evidence
         * and refuse recovery instead of silently erasing the later writes. */
        rc = wal_zero_tail(f);
    }
    /* Older files stay part of the log until a flush removes them: what is kept is durable before anything is cut,
     * appended or removed. */
    if (!read_only && rc == EFS_OK && (again_flush(&again) != EFS_OK || fdatasync(fileno(f)) != 0)) rc = not_durable(path);
    if (!read_only && rc == EFS_OK && repair_tail &&
        (ftruncate(fileno(f), valid_end) != 0 || fdatasync(fileno(f)) != 0)) rc = not_durable(path);
    free(again.p);
    free(buf);
    *end_off = (uint64_t)valid_end;
    if (fclose(f) != 0 && rc == EFS_OK) rc = EFS_ERR_IO;
    return rc;
}

static int cmp_u64(const void *a, const void *b)
{
    uint64_t x = *(const uint64_t *)a, y = *(const uint64_t *)b;
    return x < y ? -1 : x > y;
}

/* The wal.<n> numbers in dir, sorted. */
static int wal_list(const char *dir, uint64_t **out, size_t *out_n)
{
    DIR *d = opendir(dir);
    uint64_t *v = NULL;
    size_t n = 0, cap = 0;
    int rc = EFS_OK;
    if (!d)
        return EFS_ERR_IO;
    struct dirent *e;
    while (rc == EFS_OK && (errno = 0, e = readdir(d)) != NULL) {
        if (strncmp(e->d_name, "wal.", 4) || !e->d_name[4] ||
            strspn(e->d_name + 4, "0123456789") != strlen(e->d_name + 4))
            continue;
        if (n == cap) {
            uint64_t *p = realloc(v, (cap = cap ? cap * 2 : 8) * sizeof(*v));
            if (!p) { rc = EFS_ERR_NOMEM; break; }
            v = p;
        }
        v[n++] = strtoull(e->d_name + 4, NULL, 10);
    }
    if (rc == EFS_OK && errno)
        rc = EFS_ERR_IO;
    closedir(d);
    if (rc == EFS_OK && n > 1) {
        qsort(v, n, sizeof(*v), cmp_u64);
        for (size_t i = 1; i < n; i++)
            if (v[i] != v[i - 1] + 1) rc = EFS_ERR_PROTO;
    }
    if (rc != EFS_OK) { free(v); return rc; }
    *out = v;
    *out_n = n;
    return EFS_OK;
}

/* Inspect the same complete, ordered records as recovery, without taking
 * ownership of the log or making a damaged tail look like an empty store. */
int kv_wal_read_only(const char *dir, int unopened_bulk,
                     int (*cb)(void *, uint8_t, const uint8_t *, uint32_t,
                               const uint8_t *, uint32_t), void *user)
{
    char path[KV_LSM_PATH_MAX + 32];
    uint64_t *no = NULL, next = 0;
    size_t n = 0;
    int rc = wal_list(dir, &no, &n);
    if (unopened_bulk) {
        free(no);
        return rc == EFS_OK && n ? EFS_ERR_PROTO : rc;
    }
    for (size_t i = 0; rc == EFS_OK && i < n; i++) {
        uint64_t first, count, end;
        int fits;
        wal_path(dir, no[i], path, sizeof(path));
        rc = replay_file(path, i ? next : UINT64_MAX, &first, &count, &end, &fits, 1, cb, user);
        if (rc != EFS_OK)
            break;
        /* kv_wal_prepare_next reserves one zero-filled part after the active log. */
        if (!fits && i && i + 1 == n)
            break;
        if (!fits || first > UINT64_MAX - count) {
            rc = EFS_ERR_PROTO;
            break;
        }
        next = first + count;
    }
    free(no);
    return rc == EFS_OK && n == 0 ? EFS_ERR_PROTO : rc;
}

int kv_wal_open(const char *dir, int sync_mode, uint64_t prealloc,
                int (*cb)(void *user, uint8_t op, const uint8_t *key,
                          uint32_t klen, const uint8_t *val, uint32_t vlen),
                void *user, struct kv_wal **out)
{
    char path[KV_LSM_PATH_MAX + 32];
    uint64_t *no = NULL, first = 0, records = 0, next = 0, end_off = 0;
    size_t n = 0, kept = 0;
    int fits, rc;

    if (!dir || !cb || !out || strlen(dir) >= KV_LSM_PATH_MAX)
        return EFS_ERR_INVAL;
    rc = wal_list(dir, &no, &n);
    if (rc != EFS_OK)
        return rc;
    uint64_t valid = 0;
    for (; kept < n; kept++) {
        wal_path(dir, no[kept], path, sizeof(path));
        rc = replay_file(path, kept ? next : UINT64_MAX, &first, &records, &end_off, &fits, 0, cb, user);
        if (rc != EFS_OK || !fits)
            break;
        next = first + records;
        valid = end_off;
    }
    /* What does not continue the log goes, newest first so what is left stays consecutive. */
    for (size_t i = n; rc == EFS_OK && i > kept; i--) {
        wal_path(dir, no[i - 1], path, sizeof(path));
        if (unlink(path) != 0 || kv_sync_dir(dir) != EFS_OK)
            rc = EFS_ERR_IO;
    }
    struct kv_wal *w = rc == EFS_OK ? calloc(1, sizeof(*w)) : NULL;
    if (rc == EFS_OK && !w)
        rc = EFS_ERR_NOMEM;
    if (rc != EFS_OK) {
        free(no);
        return rc;
    }
    w->sync_mode = sync_mode;
    memcpy(w->dir, dir, strlen(dir) + 1);
    w->prealloc = prealloc;
    w->fd = w->old_fd = w->next_fd = -1;
    w->base = next;
    w->first_no = kept ? no[0] : 1;
    w->cur_no = kept ? no[kept - 1] : 1;
    w->bytes = kept ? valid : WAL_HDR;
    wal_path(dir, w->cur_no, path, sizeof(path));
    free(no);
    w->fd = open(path, O_WRONLY | O_CREAT, 0644);
    if (w->fd < 0)
        rc = EFS_ERR_IO;
    if (rc == EFS_OK && !kept) {
        uint8_t h[WAL_HDR];
        wal_header(h, 0);
        rc = write_all(w->fd, h, WAL_HDR, 0);
    }
    if (rc == EFS_OK) {
        wal_reserve(w, w->fd, w->bytes);
        rc = kv_sync_dir(dir);
    }
    if (rc == EFS_OK && pthread_mutex_init(&w->mu, NULL) != 0)
        rc = EFS_ERR_IO;
    else if (rc == EFS_OK && pthread_cond_init(&w->cv, NULL) != 0) {
        pthread_mutex_destroy(&w->mu);
        rc = EFS_ERR_IO;
    }
    if (rc != EFS_OK) {
        if (w->fd >= 0)
            close(w->fd);
        free(w);
        return rc;
    }
    *out = w;
    return EFS_OK;
}
