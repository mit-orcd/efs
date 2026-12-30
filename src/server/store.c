#include "efs/settings.h"
#include "server_internal.h"
#include "storage_roots.h"
#ifndef EFS_BENCH_BUILD
#include "directory_sync_group.h"
#endif
#include "efs/checksum.h"
#include "efs/frag_record.h"
#include "efs/store.h"
#include "efs/kv_key.h"
#include "efs/protocol.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <fcntl.h>
#include <unistd.h>
#include <errno.h>
#include <dirent.h>
#include <pthread.h>
#include <sys/uio.h>
#include <sys/vfs.h>
#include "efs/telemetry.h"

/* writev until every iovec is consumed. O_DIRECT needs each remaining
 * iovec base/len aligned; a short write that is not a 4 KiB multiple
 * leaves an unaligned remainder and the next writev fails with EINVAL,
 * which the caller reports as EIO. */
static int writev_all(int fd, struct iovec *iov, int n)
{
    while (n > 0) {
        ssize_t w = writev(fd, iov, n);
        if (w <= 0) {
            if (w < 0 && errno == EINTR)
                continue;
            return -1;
        }
        size_t left = (size_t)w;
        while (n > 0 && left >= iov[0].iov_len) {
            left -= iov[0].iov_len;
            iov++;
            n--;
        }
        if (n > 0 && left > 0) {
            iov[0].iov_base = (uint8_t *)iov[0].iov_base + left;
            iov[0].iov_len -= left;
        }
    }
    return 0;
}

/* Fragment files are opened only with O_DIRECT (D42): there is no buffered
 * fragment path and no fallback. A file is payload || 4 KiB tail page, so
 * every offset a reader asks for is 4 KiB aligned. */
/* K598, test builds only: fragment data writes since start, and how many of them copied the payload into an
 * aligned buffer first because the source was not 4 KiB aligned. Said once at the member's stop. */
#if EFS_FAULTS
static uint64_t g_frag_writes, g_frag_bounced;
#define K598_COUNT(c) __atomic_add_fetch(&(c), 1, __ATOMIC_RELAXED)
#else
#define K598_COUNT(c) ((void)0)
#endif

int server_frag_open(const char *path, int flags, mode_t mode)
{
    int fd;
    do { fd = open(path, flags | O_DIRECT | O_CLOEXEC, mode); }
    while (fd < 0 && errno == EINTR);
    return fd;
}

/* O_DIRECT pread of len bytes at a 4 KiB aligned off into any buffer: direct
 * when buffer and len are aligned, else through an aligned bounce. Returns the
 * bytes read (short at EOF) or -1. */
ssize_t server_frag_pread(int fd, void *out, size_t len, off_t off)
{
    if (off & 4095) { errno = EINVAL; return -1; }
    size_t alloc = (len + 4095u) & ~(size_t)4095u;
    if (!alloc) alloc = 4096;
    uint8_t *bounce = NULL;
    if (len == alloc && !((uintptr_t)out & 4095u))
        bounce = out;
    else if (posix_memalign((void **)&bounce, 4096, alloc) != 0) { errno = ENOMEM; return -1; }
    size_t done = 0;
    while (done < alloc) {
        ssize_t n = pread(fd, bounce + done, alloc - done, off + (off_t)done);
        if (n < 0 && errno == EINTR) continue;
        if (n < 0) { int e = errno; if (bounce != out) free(bounce); errno = e; return -1; }
        if (n == 0) break;
        done += (size_t)n;
        if (done & 4095) break; /* EOF inside the last page */
    }
    size_t copy = done < len ? done : len;
    if (bounce != out) { memcpy(out, bounce, copy); free(bounce); }
    return (ssize_t)copy;
}

/* Startup refusal (D42): a storage root whose filesystem cannot open, write
 * and read back an aligned page with O_DIRECT is refused with the reason. */
int server_storage_direct_io_check(const char *dir, char *why, size_t why_len)
{
    char path[EFS_MAX_PATH + 64];
    snprintf(path, sizeof(path), "%s/.efs-direct-io-probe.%ld", dir, (long)getpid());
    (void)unlink(path);
    uint8_t *page = NULL;
    if (posix_memalign((void **)&page, 4096, 4096) != 0) {
        snprintf(why, why_len, "out of memory");
        return EFS_ERR_NOMEM;
    }
    for (int i = 0; i < 4096; i++) page[i] = (uint8_t)(i * 31 + 7);
    const char *step = "open";
    int fd = server_frag_open(path, O_WRONLY | O_CREAT | O_EXCL, 0600), rc = EFS_OK, e = 0;
    if (fd < 0) { e = errno; rc = EFS_ERR_IO; }
    else {
        ssize_t n = pwrite(fd, page, 4096, 0);
        if (n != 4096) { e = n < 0 ? errno : EIO; step = "write"; rc = EFS_ERR_IO; }
        if (close(fd) && rc == EFS_OK) { e = errno; step = "close"; rc = EFS_ERR_IO; }
    }
    if (rc == EFS_OK) {
        uint8_t back[4096];
        fd = server_frag_open(path, O_RDONLY, 0);
        ssize_t n = fd < 0 ? -1 : server_frag_pread(fd, back, sizeof(back), 0);
        if (n != 4096 || memcmp(back, page, 4096)) {
            e = n < 0 ? errno : EIO; step = "read back"; rc = EFS_ERR_IO;
        }
        if (fd >= 0) close(fd);
    }
    (void)unlink(path);
    free(page);
    if (rc != EFS_OK)
        snprintf(why, why_len, "O_DIRECT %s of %s failed: %s", step, path, strerror(e));
    return rc;
}

/* mkdir -p, leaf first. `path` is writable and is restored before return.
 * The top-down walk did mkdir("/data1"), mkdir("/data1/06"), ... on every
 * new fragment directory: 9 304 mkdir for 2 360 fragment writes in one
 * 120 s window, 8 176 of them EEXIST (Sep 29, fcstor003). An existing
 * tree now costs one mkdir; only a missing parent recurses. */
static void make_dir_up(char *path)
{
    char *slash;

    if (mkdir(path, 0755) == 0 || errno == EEXIST)
        return;
    if (errno != ENOENT)
        return;
    slash = strrchr(path, '/');
    if (!slash || slash == path)
        return;
    *slash = '\0';
    make_dir_up(path);
    *slash = '/';
    (void)mkdir(path, 0755);
}

static void make_dir(const char *path)
{
    size_t n = strlen(path) + 1;
    char *tmp = malloc(n);
    if (!tmp)
        return;
    memcpy(tmp, path, n);
    make_dir_up(tmp);
    free(tmp);
}

static void make_dir_for_file_hint(const char *path, int force)
{
    /* Skip full mkdir walk when the parent dir matches the last one we
     * successfully created on this thread (sequential chunk PUTs share
     * chunk>>10 dirs). */
    static __thread char last_parent[8192];
    const char *slash = strrchr(path, '/');
    size_t plen = 0;
    if (slash && slash > path)
        plen = (size_t)(slash - path);
    if (!force && plen > 0 && plen < sizeof(last_parent) && last_parent[0] &&
        strncmp(last_parent, path, plen) == 0 && last_parent[plen] == '\0')
        return;

    size_t n = strlen(path) + 1;
    char *tmp = malloc(n);
    if (!tmp)
        return;
    memcpy(tmp, path, n);

    char *last_slash = strrchr(tmp, '/');
    if (last_slash) {
        *last_slash = '\0';
        make_dir(tmp);
        if (plen > 0 && plen < sizeof(last_parent)) {
            memcpy(last_parent, path, plen);
            last_parent[plen] = '\0';
        }
    }
    free(tmp);
}

static void make_dir_for_file(const char *path)
{
    make_dir_for_file_hint(path, 0);
}

struct efs_export *server_get_export(struct efsd_server *s, efs_export_id_t id)
{
    for (uint32_t i = 0; i < s->export_count; i++) {
        if (s->exports[i].id == id)
            return &s->exports[i];
    }
    return NULL;
}

int server_export_index_locked(struct efsd_server *s, struct efs_export *ex)
{
    if (!ex)
        return -1;
    ptrdiff_t idx = ex - s->exports;
    if (idx < 0 || (uint32_t)idx >= s->export_count)
        return -1;
    return (int)idx;
}

struct efs_export *server_export_acquire_locked(struct efsd_server *s,
                                                efs_export_id_t id)
{
    struct efs_export *ex = server_get_export(s, id);
    int idx = server_export_index_locked(s, ex);
    if (idx < 0 || s->export_destroying[idx])
        return NULL;
    s->export_inflight[idx]++;
    return ex;
}

struct efs_export *server_export_acquire_or_create_locked(struct efsd_server *s,
                                                          efs_export_id_t id)
{
    struct efs_export *ex = server_export_acquire_locked(s, id);
    int nidx;

    if (ex)
        return ex;
    if (!id || s->export_count >= EFS_MAX_EXPORTS)
        return NULL;
    ex = &s->exports[s->export_count++];
    efs_export_init(ex, id, "pending");
    ex->id = id;
    nidx = server_export_index_locked(s, ex);
    if (nidx >= 0)
        s->export_inflight[nidx]++;
    return ex;
}

void server_export_put(struct efsd_server *s, struct efs_export *ex)
{
    if (!ex)
        return;
    pthread_mutex_lock(&s->lock);
    int idx = server_export_index_locked(s, ex);
    if (idx >= 0 && s->export_inflight[idx] > 0) {
        if (--s->export_inflight[idx] == 0)
            pthread_cond_broadcast(&s->export_idle_cv);
    }
    pthread_mutex_unlock(&s->lock);
}

#define EFS_USAGE_MAGIC   "EFSU"
#define EFS_USAGE_VERSION 2

static void usage_path(struct efsd_server *s, char *path, size_t path_len)
{
    const char *root = (s->storage_path_count > 0) ? s->storage_paths[0]
                                                   : s->storage_path;
    snprintf(path, path_len, "%s/meta/usage.bin", root);
}


void server_usage_mark_dirty(struct efsd_server *s)
{
    if (s)
        __atomic_store_n(&s->usage_dirty, 1, __ATOMIC_RELEASE);
}

void server_usage_flush_dirty(struct efsd_server *s)
{
    if (!s || !__atomic_exchange_n(&s->usage_dirty, 0, __ATOMIC_ACQ_REL))
        return;
    server_usage_save(s);
}

void server_usage_save(struct efsd_server *s)
{
    /* Serialize disk I/O: many writers used to race on usage.bin.tmp, causing
     * rename ENOENT storms (one thread renames the shared .tmp out from under
     * another). Unique tmp names + mutex make persistence safe. */
    static pthread_mutex_t usage_io_mu = PTHREAD_MUTEX_INITIALIZER;
    if (!s)
        return;
    uint64_t used = 0;
    pthread_mutex_lock(&s->lock);
    struct efs_node *local = server_local_node(s);
    if (local)
        used = local->used;
    __atomic_store_n(&s->usage_dirty, 0, __ATOMIC_RELEASE);
    pthread_mutex_unlock(&s->lock);

    /* Heap paths: heartbeat flushes usage and must stay stack-light (ASAN). */
    char *path = malloc(8192);
    char *tmp = malloc(8192);
    if (!path || !tmp) {
        free(path);
        free(tmp);
        server_usage_mark_dirty(s);
        return;
    }
    usage_path(s, path, 8192);

    pthread_mutex_lock(&usage_io_mu);
    make_dir_for_file(path);

    snprintf(tmp, 8192, "%s.tmp.%d.%lu", path, (int)getpid(),
             (unsigned long)pthread_self());
    FILE *f = fopen(tmp, "wb");
    if (!f) {
        efs_telemetry_log(0, "Could not save usage to %s: %s\n", tmp, strerror(errno));
        pthread_mutex_unlock(&usage_io_mu);
        free(path);
        free(tmp);
        server_usage_mark_dirty(s);
        return;
    }
    uint32_t version = EFS_USAGE_VERSION;
    if (fwrite(EFS_USAGE_MAGIC, 4, 1, f) != 1 ||
        fwrite(&version, sizeof(version), 1, f) != 1 ||
        fwrite(&used, sizeof(used), 1, f) != 1) {
        efs_telemetry_log(0, "Could not write usage to %s: %s\n", tmp, strerror(errno));
        fclose(f);
        unlink(tmp);
        pthread_mutex_unlock(&usage_io_mu);
        free(path);
        free(tmp);
        server_usage_mark_dirty(s);
        return;
    }
    fflush(f);
    fclose(f);
    if (rename(tmp, path) != 0) {
        /* Parent may have been wiped mid-flight; recreate and retry once. */
        make_dir_for_file(path);
        if (rename(tmp, path) != 0) {
            efs_telemetry_log(0, "Could not rename usage file to %s: %s\n",
                    path, strerror(errno));
            unlink(tmp);
            server_usage_mark_dirty(s);
        }
    }
    pthread_mutex_unlock(&usage_io_mu);
    free(path);
    free(tmp);
}


/* One-pass path append helpers. The snprintf chain they replace (7+ calls
 * per fragment path, 2+ paths per PUT) was ~13% of efsd CPU under the
 * 9-client ImageNet small-file storm. */
static inline char *path_append_str(char *p, const char *s)
{
    size_t n = strlen(s);
    memcpy(p, s, n);
    return p + n;
}

static inline char *path_append_u64(char *p, uint64_t v)
{
    char tmp[20];
    int n = 0;
    do {
        tmp[n++] = (char)('0' + (v % 10));
        v /= 10;
    } while (v);
    while (n)
        *p++ = tmp[--n];
    return p;
}

/* Sharded: .../exports/{id}/{d4}/{d3}/{d2}/{d1}/{d0}/{chunk>>10}
 * seg[0] is the least-significant group (rightmost path component). */
static int format_ino_chunk_dir(char *path, size_t path_len, const char *root,
                                efs_export_id_t export_id, efs_ino_t ino,
                                uint32_t chunk_index)
{
    char seg[EFS_INO_PATH_SEGS][5];
    efs_ino_path_segments(ino, seg);
    size_t root_len = strlen(root);
    /* root + literal + id + 5×("/"+4seg) + "/"+ci — bail to snprintf if the
     * caller's buffer is unexpectedly tight (never with the 8 KiB stacks). */
    if (root_len + 96 > path_len)
        return snprintf(path, path_len,
                        "%s/data/exports/%u/%s/%s/%s/%s/%s/%u", root,
                        export_id, seg[4], seg[3], seg[2], seg[1], seg[0],
                        chunk_index >> 10);
    char *p = path;
    p = path_append_str(p, root);
    p = path_append_str(p, "/data/exports/");
    p = path_append_u64(p, export_id);
    for (int i = EFS_INO_PATH_SEGS - 1; i >= 0; i--) {
        *p++ = '/';
        memcpy(p, seg[i], 4);
        p += 4;
    }
    *p++ = '/';
    p = path_append_u64(p, chunk_index >> 10);
    *p = '\0';
    return (int)(p - path);
}

/* Append "/{ci}.{fi}.{gen}" onto a dir built by format_ino_chunk_dir.
 * The wire and store entry points refuse generation 0. */
__thread uint64_t efs_tls_chunk_gen;
__thread uint64_t efs_tls_retire_mark = EFS_RETIRE_MARK_NONE;

static inline char *path_append_frag(char *p, uint32_t chunk_index,
                                     uint32_t fragment_index)
{
    *p++ = '/';
    p = path_append_u64(p, chunk_index);
    *p++ = '.';
    p = path_append_u64(p, fragment_index);
    *p++ = '.';
    p = path_append_u64(p, efs_tls_chunk_gen);
    *p = '\0';
    return p;
}

/* The writer pool picks the root (pick_write_path) before every write;
 * UINT32_MAX = no valid root was picked, and the write is refused. */
static uint32_t write_root_index(const struct efsd_server *s)
{
    uint32_t n = s->storage_path_count ? s->storage_path_count : 1;
    if (efs_tls_write_root >= 0 && (uint32_t)efs_tls_write_root < n)
        return (uint32_t)efs_tls_write_root;
    return UINT32_MAX;
}

static void fragment_path_at(struct efsd_server *s, uint32_t root_idx,
                             struct efs_export *ex, efs_ino_t ino,
                             uint32_t chunk_index, uint32_t fragment_index,
                             char *path, size_t path_len)
{
    int n = format_ino_chunk_dir(path, path_len, s->storage_paths[root_idx],
                                 ex->id, ino, chunk_index);
    if (n > 0 && (size_t)n + 48 <= path_len)
        path_append_frag(path + n, chunk_index, fragment_index);
}

/* K391: complete location index built from the startup inventory. */
static int up_lookup(struct efsd_server *s, struct efs_export *ex, efs_ino_t ino,
                     uint32_t ci, uint32_t fi, int *result);
static void up_recovered(struct efsd_server *s);

/* K457: only ENOENT says a root does not hold the fragment. Any other errno leaves that root out of this PUT's
 * placement, with one line per root and 10 s. */
static void root_probe_failed(struct efsd_server *s, uint32_t ri, int err)
{
    static uint64_t said_ms[EFS_MAX_STORAGE_PATHS];
    if (err == ENOENT)
        return;
    efs_tls_unreadable_roots |= 1u << ri;
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    uint64_t now = (uint64_t)ts.tv_sec * 1000 + (uint64_t)ts.tv_nsec / 1000000;
    uint64_t last = __atomic_load_n(&said_ms[ri], __ATOMIC_RELAXED);
    if (last && now - last < 10000)
        return;
    if (__atomic_compare_exchange_n(&said_ms[ri], &last, now, 0, __ATOMIC_RELAXED, __ATOMIC_RELAXED))
        efs_telemetry_log(0, "store: cannot probe storage root %s: %s (errno=%d); new fragments go to the other roots\n",
                          s->storage_paths[ri], strerror(err), err);
}

int server_find_fragment_root(struct efsd_server *s, struct efs_export *ex,
                              efs_ino_t ino, uint32_t chunk_index,
                              uint32_t fragment_index)
{
    uint32_t n = s->storage_path_count ? s->storage_path_count : 1;
    char path[8192];
    uint32_t ri;
    int hint = efs_tls_path_hint;

    /* First write of this fragment generation. The name cannot collide,
     * so the access() walk is pure overhead. The writer picks the
     * least-queued root when this returns "not found". */
    efs_tls_unreadable_roots = 0;
    if (hint == EFS_PATH_HINT_SKIP || efs_tls_first_write_proof)
        return -1;

    if (n > 1 && efs_tls_chunk_gen) {
        int result;
        if (up_lookup(s, ex, ino, chunk_index, fragment_index, &result))
            return result;
    }

    /* Do not fall back to gen=0 when the caller asked for a candidate.
     * A per-fragment leftover hit mixed with gen-N siblings decodes as
     * EFS_ERR_DECODE (W1 two-client RMW).
     * Called without the writer-pool lock. Holding that lock across
     * these walks serialized every PUT. A thread-local directory fd
     * removed the walk from the profile and slowed the 9-client dd.
     * W14.4: a hint from the previous PUT of this (ino, ci) is one
     * access(). The other roots are walked only when that misses. */
    if (hint >= 0 && (uint32_t)hint < n) {
        fragment_path_at(s, (uint32_t)hint, ex, ino, chunk_index,
                         fragment_index, path, sizeof(path));
        if (access(path, F_OK) == 0)
            return hint;
        root_probe_failed(s, (uint32_t)hint, errno);
    }
    for (ri = 0; ri < n; ri++) {
        if ((int)ri == hint)
            continue;
        fragment_path_at(s, ri, ex, ino, chunk_index, fragment_index, path,
                         sizeof(path));
        if (access(path, F_OK) == 0)
            return (int)ri;
        root_probe_failed(s, ri, errno);
    }
    if (!efs_tls_unreadable_roots)
        up_recovered(s);
    return -1;
}

static void frag_loc_note(efs_export_id_t export_id, efs_ino_t ino,
                          uint32_t chunk_index, uint32_t fragment_index,
                          uint64_t gen, uint32_t root);
static void frag_gc_note_write(const struct efs_export *ex, efs_ino_t ino, uint32_t chunk_index,
                               uint32_t fragment_index, uint32_t root);

/* K505: locations of fragments stored away from their home root. Unlike
 * frag_loc_cache, entries are not displaced by other fragments or generations.
 * The index is only a hint: every read is verified, and a missing entry falls
 * back to the ordinary scan. Out of memory leaves the ordinary scan in use. */
struct frag_idx_entry {
    uint64_t hash, ino, gen;
    uint32_t eid, ci, fi, root1;
};
static pthread_rwlock_t frag_idx_lock = PTHREAD_RWLOCK_INITIALIZER;
static struct frag_idx_entry *frag_idx;
static size_t frag_idx_cap, frag_idx_count;
static __thread struct efsd_server *t_frag_idx_server;
static __thread uint32_t t_frag_idx_root;

static struct frag_idx_entry frag_idx_key(efs_export_id_t eid, efs_ino_t ino,
                                          uint32_t ci, uint32_t fi, uint64_t gen)
{
    struct frag_idx_entry e = { .ino = ino, .gen = gen, .eid = eid, .ci = ci, .fi = fi };
    uint64_t h = (uint64_t)ino * 0x9e3779b97f4a7c15ull;
    h ^= (uint64_t)ci * 0xbf58476d1ce4e5b9ull;
    h ^= (uint64_t)fi * 0x94d049bb133111ebull;
    h ^= (uint64_t)eid * 0x2545f4914f6cdd1dull;
    h ^= gen * 0xd6e8feb86659fd93ull;
    h ^= h >> 30; h *= 0xbf58476d1ce4e5b9ull;
    h ^= h >> 27; h *= 0x94d049bb133111ebull;
    h ^= h >> 31;
    e.hash = h;
    return e;
}

/* The slot of the key, or the empty slot where it belongs. */
static size_t frag_idx_find(const struct frag_idx_entry *k)
{
    size_t i = (size_t)k->hash & (frag_idx_cap - 1);
    while (frag_idx[i].root1) {
        const struct frag_idx_entry *e = &frag_idx[i];
        if (e->hash == k->hash && e->ino == k->ino && e->gen == k->gen &&
            e->eid == k->eid && e->ci == k->ci && e->fi == k->fi)
            break;
        i = (i + 1) & (frag_idx_cap - 1);
    }
    return i;
}

static int frag_idx_resize(size_t cap)
{
    if (cap > SIZE_MAX / sizeof(*frag_idx)) return -1;
    struct frag_idx_entry *next = calloc(cap, sizeof(*next));
    if (!next) return -1;
    for (size_t i = 0; i < frag_idx_cap; i++) {
        if (!frag_idx[i].root1) continue;
        size_t j = (size_t)frag_idx[i].hash & (cap - 1);
        while (next[j].root1) j = (j + 1) & (cap - 1);
        next[j] = frag_idx[i];
    }
    free(frag_idx);
    frag_idx = next;
    frag_idx_cap = cap;
    return 0;
}

static int frag_idx_get(struct frag_idx_entry k, uint32_t *root)
{
    if (!__atomic_load_n(&frag_idx_count, __ATOMIC_ACQUIRE)) return 0;
    int found = 0;
    pthread_rwlock_rdlock(&frag_idx_lock);
    if (frag_idx_cap) {
        size_t i = frag_idx_find(&k);
        if (frag_idx[i].root1) {
            *root = frag_idx[i].root1 - 1;
            found = 1;
        }
    }
    pthread_rwlock_unlock(&frag_idx_lock);
    return found;
}

static void frag_idx_note(struct efsd_server *s, struct frag_idx_entry k, uint32_t root)
{
    uint32_t n = s->storage_path_count;
    if (n <= 1 || !k.gen || root >= n ||
        root == path_spread_hash(s, k.ino, k.ci, k.fi) % n)
        return;
    uint32_t old;
    if (frag_idx_get(k, &old) && old == root) return;
    pthread_rwlock_wrlock(&frag_idx_lock);
    size_t i = frag_idx_cap ? frag_idx_find(&k) : 0;
    int exists = frag_idx_cap && frag_idx[i].root1;
    if (!exists && (!frag_idx_cap || (__atomic_load_n(&frag_idx_count, __ATOMIC_RELAXED) + 1) > frag_idx_cap - frag_idx_cap / 4)) {
        size_t cap = frag_idx_cap ? frag_idx_cap * 2 : 1024;
        if (cap < frag_idx_cap || frag_idx_resize(cap)) {
            pthread_rwlock_unlock(&frag_idx_lock);
            return;
        }
        i = frag_idx_find(&k);
    }
    k.root1 = root + 1;
    frag_idx[i] = k;
    if (!exists)
        __atomic_store_n(&frag_idx_count, __atomic_load_n(&frag_idx_count, __ATOMIC_RELAXED) + 1, __ATOMIC_RELEASE);
    pthread_rwlock_unlock(&frag_idx_lock);
}

/* Remove only the recorded root: deleting another copy must retain the hint.
 * root_path, when given, names that root without scanning the other roots. */
static void frag_idx_drop(struct efsd_server *s, struct frag_idx_entry k,
                          const char *root_path, size_t root_len, int all_roots,
                          uint32_t root)
{
    if (!__atomic_load_n(&frag_idx_count, __ATOMIC_ACQUIRE)) return;
    uint32_t old;
    if (!frag_idx_get(k, &old)) return;
    pthread_rwlock_wrlock(&frag_idx_lock);
    size_t i = frag_idx_cap ? frag_idx_find(&k) : 0;
    if (frag_idx_cap && frag_idx[i].root1) {
        uint32_t at = frag_idx[i].root1 - 1;
        int match = all_roots || at == root;
        if (root_path)
            match = s && at < EFS_MAX_STORAGE_PATHS &&
                    strlen(s->storage_paths[at]) == root_len &&
                    !memcmp(s->storage_paths[at], root_path, root_len);
        if (match) {
            size_t mask = frag_idx_cap - 1, j = i;
            for (;;) {
                j = (j + 1) & mask;
                if (!frag_idx[j].root1) break;
                size_t home = (size_t)frag_idx[j].hash & mask;
                /* Keep j when its home lies cyclically in (i, j]. */
                if (i <= j ? (i < home && home <= j) : (i < home || home <= j))
                    continue;
                frag_idx[i] = frag_idx[j];
                i = j;
            }
            memset(&frag_idx[i], 0, sizeof(frag_idx[i]));
            __atomic_store_n(&frag_idx_count, __atomic_load_n(&frag_idx_count, __ATOMIC_RELAXED) - 1, __ATOMIC_RELEASE);
            if (frag_idx_cap > 1024 && __atomic_load_n(&frag_idx_count, __ATOMIC_RELAXED) < frag_idx_cap / 8)
                (void)frag_idx_resize(frag_idx_cap / 2);
        }
    }
    pthread_rwlock_unlock(&frag_idx_lock);
}

static int frag_idx_number(const char **p, uint64_t max, uint64_t *v)
{
    const char *q = *p;
    uint64_t x = 0;
    if (*q < '0' || *q > '9') return 0;
    while (*q >= '0' && *q <= '9') {
        unsigned d = (unsigned)(*q++ - '0');
        if (d > max || x > (max - d) / 10) return 0;
        x = x * 10 + d;
    }
    *p = q;
    *v = x;
    return 1;
}

static int frag_idx_parse(const char *p, struct frag_idx_entry *e)
{
    uint64_t eid, ino = 0, dir, ci, fi, gen, v;
    if (strncmp(p, "/data/exports/", 14)) return 0;
    p += 14;
    if (!frag_idx_number(&p, UINT32_MAX, &eid) || *p++ != '/') return 0;
    for (unsigned g = 0; g < EFS_INO_PATH_SEGS; g++) {
        const char *start = p;
        if (!frag_idx_number(&p, 9999, &v) || p - start != 4 || *p++ != '/') return 0;
        if (ino > (UINT64_MAX - v) / 10000) return 0;
        ino = ino * 10000 + v;
    }
    if (!frag_idx_number(&p, UINT32_MAX, &dir) || *p++ != '/' ||
        !frag_idx_number(&p, UINT32_MAX, &ci) || *p++ != '.' ||
        !frag_idx_number(&p, EFS_NUM_FRAGMENTS - 1, &fi) || *p++ != '.' ||
        !frag_idx_number(&p, UINT64_MAX, &gen) || *p || !gen || dir != (ci >> 10))
        return 0;
    *e = frag_idx_key((efs_export_id_t)eid, (efs_ino_t)ino, (uint32_t)ci, (uint32_t)fi, gen);
    return 1;
}

static void up_forget_path(struct efsd_server *s, const char *path);

static void frag_idx_forget_path(struct efsd_server *s, const char *path)
{
    up_forget_path(s, path);
    if (!s || !__atomic_load_n(&frag_idx_count, __ATOMIC_ACQUIRE)) return;
    int saved = errno;
    const char *p = path + strlen(path);
    unsigned slashes = 0;
    while (p > path) {
        --p;
        if (*p == '/' && ++slashes == 2 + EFS_INO_PATH_SEGS + 1)
            break;
    }
    struct frag_idx_entry k;
    if (slashes == 3 + EFS_INO_PATH_SEGS && p - path >= 13 &&
        !memcmp(p - 13, "/data/exports", 13) && frag_idx_parse(p - 13, &k))
        frag_idx_drop(s, k, path, (size_t)(p - 13 - path), 0, 0);
    errno = saved;
}

/* K391: unlike the read hints, this index records every fragment of a server
 * whose startup inventory completed. An absent entry proves absence only
 * while the index remains complete; allocation failure disables it. */
#define UP_DUPLICATE 0x80000000u
static pthread_rwlock_t up_lock = PTHREAD_RWLOCK_INITIALIZER;
static struct frag_idx_entry *up_tab;
static size_t up_cap, up_count;
static struct efsd_server *up_owner;
static uint32_t up_roots, up_bad;
static int up_active, up_failed, up_scanning;

static int up_eq(const struct frag_idx_entry *a, const struct frag_idx_entry *b)
{
    return a->hash == b->hash && a->ino == b->ino && a->gen == b->gen &&
           a->eid == b->eid && a->ci == b->ci && a->fi == b->fi;
}
static size_t up_slot(struct frag_idx_entry *tab, size_t cap, const struct frag_idx_entry *k)
{
    size_t i = (size_t)k->hash & (cap - 1);
    while (tab[i].root1 && !up_eq(&tab[i], k)) i = (i + 1) & (cap - 1);
    return i;
}
static void up_fail(void)
{
    __atomic_store_n(&up_failed, 1, __ATOMIC_RELEASE);
    __atomic_store_n(&up_active, 0, __ATOMIC_RELEASE);
}
static void up_note(struct efsd_server *s, struct frag_idx_entry k, uint32_t root)
{
    if (!k.gen || root >= EFS_MAX_STORAGE_PATHS) return;
    if (__atomic_load_n(&up_owner, __ATOMIC_ACQUIRE) != s ||
        __atomic_load_n(&up_failed, __ATOMIC_ACQUIRE)) return;
    pthread_rwlock_rdlock(&up_lock);
    int same = 0;
    if (up_owner == s && up_cap) {
        size_t i = up_slot(up_tab, up_cap, &k);
        same = up_tab[i].root1 && (up_tab[i].root1 & ~UP_DUPLICATE) == root + 1;
    }
    pthread_rwlock_unlock(&up_lock);
    if (same) return;
    pthread_rwlock_wrlock(&up_lock);
    if (up_owner == s && !up_failed) {
        if (!up_cap || (up_count + 1) > up_cap - up_cap / 4) {
            size_t cap = up_cap ? up_cap * 2 : 1024;
            struct frag_idx_entry *next = cap > up_cap && cap <= SIZE_MAX / sizeof(*next)
                ? calloc(cap, sizeof(*next)) : NULL;
            if (!next) up_fail();
            else {
                for (size_t i = 0; i < up_cap; i++)
                    if (up_tab[i].root1)
                        next[up_slot(next, cap, &up_tab[i])] = up_tab[i];
                free(up_tab); up_tab = next; up_cap = cap;
            }
        }
        if (!up_failed) {
            size_t i = up_slot(up_tab, up_cap, &k);
            uint32_t old = up_tab[i].root1;
            if (!old) up_count++;
            k.root1 = root + 1;
            if (old && ((old & ~UP_DUPLICATE) != root + 1 || (old & UP_DUPLICATE)))
                k.root1 |= UP_DUPLICATE;
            up_tab[i] = k;
        }
    }
    pthread_rwlock_unlock(&up_lock);
}

/* A stale entry only costs a fallback scan. Remove a deleted entry when no
 * other copy is known, or when every root was cleared. */
static void up_drop(struct efsd_server *s, const struct frag_idx_entry *k, int all)
{
    if (__atomic_load_n(&up_owner, __ATOMIC_ACQUIRE) != s) return;
    pthread_rwlock_wrlock(&up_lock);
    if (up_owner == s && up_cap) {
        size_t i = up_slot(up_tab, up_cap, k);
        if (up_tab[i].root1 && (all || !(up_tab[i].root1 & UP_DUPLICATE))) {
            size_t mask = up_cap - 1, j = i;
            for (;;) {
                j = (j + 1) & mask;
                if (!up_tab[j].root1) break;
                size_t home = (size_t)up_tab[j].hash & mask;
                if (i <= j ? (i < home && home <= j) : (i < home || home <= j))
                    continue;
                up_tab[i] = up_tab[j];
                i = j;
            }
            memset(&up_tab[i], 0, sizeof(up_tab[i]));
            up_count--;
        }
    }
    pthread_rwlock_unlock(&up_lock);
}

static int up_enabled(struct efsd_server *s)
{
    return __atomic_load_n(&up_active, __ATOMIC_ACQUIRE) &&
           __atomic_load_n(&up_owner, __ATOMIC_ACQUIRE) == s &&
           s->storage_path_count == up_roots;
}

static int up_lookup(struct efsd_server *s, struct efs_export *ex, efs_ino_t ino,
                     uint32_t ci, uint32_t fi, int *result)
{
    if (!up_enabled(s) || efs_ino_is_meta_table(ino)) return 0;
    struct frag_idx_entry k = frag_idx_key(ex->id, ino, ci, fi, efs_tls_chunk_gen);
    uint32_t entry = 0;
    int active;
    pthread_rwlock_rdlock(&up_lock);
    active = up_active && up_owner == s && s->storage_path_count == up_roots;
    if (active && up_cap) {
        size_t i = up_slot(up_tab, up_cap, &k);
        entry = up_tab[i].root1;
    }
    pthread_rwlock_unlock(&up_lock);
    if (!active) return 0;
    char path[8192];
    if (entry) {
        uint32_t root = (entry & ~UP_DUPLICATE) - 1;
        if (root >= s->storage_path_count) return 0;
        fragment_path_at(s, root, ex, ino, ci, fi, path, sizeof(path));
        if (access(path, F_OK) == 0) { *result = (int)root; return 1; }
        return 0; /* removed or unreadable: the ordinary walk decides */
    }
    /* Roots that refused a write are checked again; a recovered root returns
     * to service. Healthy servers make no extra probe here. */
    uint32_t bad = __atomic_load_n(&up_bad, __ATOMIC_ACQUIRE);
    if (bad) return 0;
    *result = -1;
    return 1;
}

static void up_recovered(struct efsd_server *s)
{
    if (__atomic_load_n(&up_bad, __ATOMIC_ACQUIRE) && up_enabled(s))
        __atomic_store_n(&up_bad, 0, __ATOMIC_RELEASE);
}

static void up_inventory(const char *full_path, size_t root_len, mode_t mode)
{
    if (!t_frag_idx_server) return;
    struct frag_idx_entry k;
    if (!frag_idx_parse(full_path + root_len, &k)) return;
    if (S_ISREG(mode)) up_note(t_frag_idx_server, k, t_frag_idx_root);
    else if (S_ISLNK(mode) && t_frag_idx_server == __atomic_load_n(&up_owner, __ATOMIC_ACQUIRE))
        up_fail();
}

static void up_inventory_begin(struct efsd_server *s)
{
    pthread_rwlock_wrlock(&up_lock);
    if (up_scanning) {
        up_fail();
    } else if (s->storage_path_count > 1 && !s->fresh_roots) {
        if (up_owner != s || up_roots != s->storage_path_count || up_failed) {
            __atomic_store_n(&up_active, 0, __ATOMIC_RELEASE);
            free(up_tab); up_tab = NULL; up_cap = up_count = 0;
            up_roots = s->storage_path_count;
            __atomic_store_n(&up_bad, 0, __ATOMIC_RELEASE);
            __atomic_store_n(&up_failed, 0, __ATOMIC_RELEASE);
            __atomic_store_n(&up_owner, s, __ATOMIC_RELEASE);
        }
    }
    up_scanning++;
    pthread_rwlock_unlock(&up_lock);
}

static void up_inventory_end(struct efsd_server *s, int rc)
{
    pthread_rwlock_wrlock(&up_lock);
    if (up_scanning) up_scanning--;
    if (up_owner == s) {
        if (rc != EFS_OK) up_fail();
        else if (!up_failed && !up_scanning)
            __atomic_store_n(&up_active, 1, __ATOMIC_RELEASE);
    }
    pthread_rwlock_unlock(&up_lock);
}

static void up_forget_path(struct efsd_server *s, const char *path)
{
    if (!s || __atomic_load_n(&up_owner, __ATOMIC_ACQUIRE) != s) return;
    int saved = errno;
    const char *p = path + strlen(path);
    unsigned slashes = 0;
    while (p > path) {
        --p;
        if (*p == '/' && ++slashes == 3 + EFS_INO_PATH_SEGS) break;
    }
    struct frag_idx_entry k;
    if (slashes == 3 + EFS_INO_PATH_SEGS && p - path >= 13 &&
        !memcmp(p - 13, "/data/exports", 13) && frag_idx_parse(p - 13, &k)) {
        /* Only the recorded root's removal forgets the entry. */
        pthread_rwlock_rdlock(&up_lock);
        int match = 0;
        if (up_owner == s && up_cap) {
            size_t i = up_slot(up_tab, up_cap, &k);
            uint32_t e = up_tab[i].root1;
            if (e) {
                uint32_t root = (e & ~UP_DUPLICATE) - 1;
                size_t len = (size_t)(p - 13 - path);
                match = strlen(s->storage_paths[root]) == len &&
                        !memcmp(s->storage_paths[root], path, len);
            }
        }
        pthread_rwlock_unlock(&up_lock);
        if (match) up_drop(s, &k, 0);
    }
    errno = saved;
}

static void frag_idx_usage_context(struct efsd_server *s, uint32_t root)
{
    t_frag_idx_server = s && s->storage_path_count > 1 ? s : NULL;
    t_frag_idx_root = root;
}

int server_fragment_path(struct efsd_server *s, struct efs_export *ex,
                         efs_ino_t ino, uint32_t chunk_index, uint32_t fragment_index,
                         char *path, size_t path_len)
{
    uint32_t root = write_root_index(s);

    if (root == UINT32_MAX) {
        efs_telemetry_log(0, "store: fragment write without a picked storage root refused\n");
        return EFS_ERR_INVAL;
    }
    fragment_path_at(s, root, ex, ino, chunk_index, fragment_index, path,
                     path_len);
    /* The GET that follows (verify-after-write, a peer's read-modify-
     * write) finds the root here instead of probing them in order. */
    frag_gc_note_write(ex, ino, chunk_index, fragment_index, root);
    frag_loc_note(ex->id, ino, chunk_index, fragment_index,
                  efs_tls_chunk_gen, root);
    frag_idx_note(s, frag_idx_key(ex->id, ino, chunk_index, fragment_index,
                                  efs_tls_chunk_gen), root);
    up_note(s, frag_idx_key(ex->id, ino, chunk_index, fragment_index,
                            efs_tls_chunk_gen), root);
    return 0;
}

/* Unlink a fragment from every storage root. A leftover .sum from
 * before the tail format is removed too; new files have no sidecar. */
int server_unlink_fragment_files(struct efsd_server *s, struct efs_export *ex,
                                  efs_ino_t ino, uint32_t chunk_index,
                                  uint32_t fragment_index)
{
    char path[8192];
    char sum_path[8200];
    uint32_t n = s->storage_path_count ? s->storage_path_count : 1;

    for (uint32_t ri = 0; ri < n; ri++) {
        fragment_path_at(s, ri, ex, ino, chunk_index, fragment_index, path,
                         sizeof(path));
        unlink(path);
        snprintf(sum_path, sizeof(sum_path), "%s.sum", path);
        unlink(sum_path);
    }
    frag_idx_drop(s, frag_idx_key(ex->id, ino, chunk_index, fragment_index,
                                  efs_tls_chunk_gen), NULL, 0, 1, 0);
    {
        struct frag_idx_entry k = frag_idx_key(ex->id, ino, chunk_index, fragment_index,
                                               efs_tls_chunk_gen);
        up_drop(s, &k, 1);
    }
    return EFS_OK;
}

void server_gc_status(struct efsd_server *s, struct efs_msg_gc_status_reply *out)
{
    memset(out, 0, sizeof(*out));
    out->version = 6;
    out->node_id = s->id;
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    uint64_t now = (uint64_t)ts.tv_sec * 1000000 + ts.tv_nsec / 1000;
#define GC_LOAD(f) __atomic_load_n(&s->gc_##f, __ATOMIC_RELAXED)
/* A concurrent update can be newer than this snapshot's clock sample. */
#define GC_AGE(t) ((t) ? (now >= (t) ? (now - (t)) / 1000 : 0) : UINT64_MAX)
    out->stage = GC_LOAD(stage);
    out->group = GC_LOAD(group);
    out->sampled_mask = GC_LOAD(sampled_mask);
    out->passes = GC_LOAD(passes);
    uint64_t start = GC_LOAD(pass_start_us), done = GC_LOAD(last_pass_us),
             del = GC_LOAD(last_delete_us);
    out->pass_elapsed_ms = start ? GC_AGE(start) : 0;
    out->last_pass_age_ms = GC_AGE(done);
    out->last_delete_age_ms = GC_AGE(del);
    out->removed_fragments = GC_LOAD(removed_fragments);
    out->removed_file_bytes = GC_LOAD(removed_file_bytes);
    out->removed_payload_bytes = GC_LOAD(removed_payload_bytes);
    out->delete_errors = GC_LOAD(delete_errors);
    out->mismatches = GC_LOAD(mismatches);
    out->sweep_errors = GC_LOAD(sweep_errors);
    out->reap_errors = GC_LOAD(reap_errors);
    out->ack_errors = GC_LOAD(ack_errors);
    out->scan_errors = GC_LOAD(scan_errors);
    out->missing_exports = GC_LOAD(missing_exports);
    for (unsigned i = 0; i < 2; i++) {
        int64_t live = server_raft_host_ledger_count(i, 0);
        out->pending[i] = live >= 0 ? (uint64_t)live : __atomic_load_n(&s->gc_pending[i], __ATOMIC_RELAXED);
        out->orphan_seen[i] = __atomic_load_n(&s->gc_orphan_seen[i], __ATOMIC_RELAXED);
        out->reap_seen[i] = __atomic_load_n(&s->gc_reap_seen[i], __ATOMIC_RELAXED);
        out->trunc_pending[i] = __atomic_load_n(&s->gc_trunc_seen[i], __ATOMIC_RELAXED);
        out->reap_capped[i] = __atomic_load_n(&s->gc_reap_capped[i], __ATOMIC_RELAXED);
        out->first_reap[i] = __atomic_load_n(&s->gc_first_reap[i], __ATOMIC_RELAXED);
        uint64_t first = __atomic_load_n(&s->gc_first_seen_us[i], __ATOMIC_RELAXED);
        out->first_seen_age_ms[i] = GC_AGE(first);
    }
    out->trunc_unswept = __atomic_load_n(&s->gc_trunc_unswept, __ATOMIC_RELAXED);
    for (unsigned i = 0; i < EFS_GC_IO_CLASSES; i++) {
#define GC_IO_LOAD(f) out->io[i].f = __atomic_load_n(&s->gc_io[i].f, __ATOMIC_RELAXED)
        GC_IO_LOAD(ops); GC_IO_LOAD(bytes); GC_IO_LOAD(errors); GC_IO_LOAD(us_sum);
#undef GC_IO_LOAD
    }
    pthread_mutex_lock(&s->lock);
    out->exports = s->export_count;
    struct efs_node *local = server_local_node(s);
    out->data_usage_bytes = local ? local->used : UINT64_MAX;
    pthread_mutex_unlock(&s->lock);
#undef GC_AGE
#undef GC_LOAD
    server_raft_host_expiry_status(&out->expiry);
    server_reclaim_status(s, &out->reclaim);
}

/* Measure completed GC syscalls, including failed attempts. This deliberately
 * does not claim physical device traffic, metadata WAL I/O or fence-page I/O. */
static uint64_t gc_clock_us(void)
{
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (uint64_t)ts.tv_sec * 1000000 + ts.tv_nsec / 1000;
}
static void gc_io_add(struct efsd_server *s, unsigned cls, uint64_t start,
                      uint64_t bytes, int error)
{
    __atomic_fetch_add(&s->gc_io[cls].bytes, bytes, __ATOMIC_RELAXED);
    __atomic_fetch_add(&s->gc_io[cls].us_sum, gc_clock_us() - start, __ATOMIC_RELAXED);
    if (error) __atomic_fetch_add(&s->gc_io[cls].errors, 1, __ATOMIC_RELAXED);
    __atomic_fetch_add(&s->gc_io[cls].ops, 1, __ATOMIC_RELAXED);
}
static int gc_sync_directory(struct efsd_server *s, int fd)
{
    uint64_t start = gc_clock_us();
    int rc;
    do { rc = fsync(fd); } while (rc < 0 && errno == EINTR);
    int saved_errno = errno;
    gc_io_add(s, 2, start, 0, rc < 0);
    errno = saved_errno;
    return rc;
}
static int gc_unlink_file(struct efsd_server *s, const char *path)
{
    uint64_t start = gc_clock_us();
    int rc = unlink(path), saved_errno = errno;
    if (rc == 0 || saved_errno == ENOENT)
        frag_idx_forget_path(s, path);
    /* An already absent object is an idempotent success, not an I/O error. */
    gc_io_add(s, 1, start, 0, rc < 0 && saved_errno != ENOENT);
    errno = saved_errno;
    return rc;
}

/* Set while a reclaim deleter defers directory syncs to its journal
 * retirement barrier (one syncfs per filesystem, reclaim.c retire_some). */
static __thread int t_gc_defer_sync;

/* PUT and checksum-test/unlink share an object lock: an immutable
 * generation avoids replacement, and the lock serializes a retried PUT with
 * the checksum test and unlink of the same object. */
#define FRAG_LOCKS 4096
static pthread_mutex_t frag_locks[FRAG_LOCKS];
/* K61: per fragment-lock bucket, how many superseded/orphan deletes ran and
 * the identities of the last FRAG_RETIRE_RING (both written under the bucket mutex). */
#define FRAG_RETIRE_RING 8
static uint64_t frag_retire_epoch[FRAG_LOCKS], frag_retire_key[FRAG_LOCKS][FRAG_RETIRE_RING];
static pthread_rwlock_t inode_gc_locks[FRAG_LOCKS];
static uint64_t inode_gc_epoch;
static pthread_mutex_t death_page_mu[64];
static pthread_once_t frag_locks_once = PTHREAD_ONCE_INIT;
static void frag_locks_init(void)
{
    for (unsigned i = 0; i < 64; i++)
        pthread_mutex_init(&death_page_mu[i], NULL);
    for (unsigned i = 0; i < FRAG_LOCKS; i++) {
        pthread_mutex_init(&frag_locks[i], NULL);
        pthread_rwlock_init(&inode_gc_locks[i], NULL);
    }
}
static pthread_mutex_t *fragment_mutex(efs_export_id_t eid, efs_ino_t ino, uint32_t ci,
                                       uint32_t fi)
{
    pthread_once(&frag_locks_once, frag_locks_init);
    uint64_t h = ino * 11400714819323198485ull;
    h ^= (uint64_t)ci * 0x9e3779b9u;
    h ^= ((uint64_t)eid << 32) ^ fi;
    return &frag_locks[(h ^ (h >> 32)) & (FRAG_LOCKS - 1)];
}

static unsigned fragment_bucket(efs_export_id_t eid, efs_ino_t ino, uint32_t ci, uint32_t fi)
{
    return (unsigned)(fragment_mutex(eid, ino, ci, fi) - frag_locks);
}
static uint64_t fragment_retire_key(efs_export_id_t eid, efs_ino_t ino, uint32_t ci,
                                    uint32_t fi)
{
    uint64_t h = (ino ^ efs_tls_chunk_gen * 0x9e3779b97f4a7c15ull) * 11400714819323198485ull;
    return h ^ ((uint64_t)ci << 32) ^ ((uint64_t)eid << 8) ^ fi;
}

/* K61: a PUT reads its authority (ticket ADMITTED / degraded mark) before it
 * holds the fragment mutex. It takes this mark first; the store compares it
 * under the mutex (fragment_retired_since), so a superseded delete that ran
 * in between refuses the late write instead of resurrecting the fragment. */
uint64_t server_fragment_retire_mark(efs_export_id_t eid, efs_ino_t ino, uint32_t ci,
                                     uint32_t fi)
{
    pthread_once(&frag_locks_once, frag_locks_init);
    return __atomic_load_n(&frag_retire_epoch[fragment_bucket(eid, ino, ci, fi)],
                           __ATOMIC_ACQUIRE);
}
/* Caller holds the fragment mutex. Retires since the mark of other identities
 * are harmless. A retire of this identity is STALE (terminal: the object was
 * superseded). More retires than the ring remembers cannot be judged (a GC
 * burst reaping many superseded generations of this very chunk): BUSY, which
 * the client retries with the same ticket and a fresh mark. STALE there was a
 * live object refused as if superseded and surfaced as EIO (the K61 ring's
 * residual, seen as the K38-signature d4_plateau EIO). Fail closed
 * either way: nothing is written. */
static int fragment_retired_since(efs_export_id_t eid, efs_ino_t ino, uint32_t ci,
                                  uint32_t fi)
{
    uint64_t mark = efs_tls_retire_mark;
    if (mark == EFS_RETIRE_MARK_NONE)
        return EFS_OK;
    unsigned b = fragment_bucket(eid, ino, ci, fi);
    uint64_t now = frag_retire_epoch[b];
    if (now == mark)
        return EFS_OK;
    if (now - mark > FRAG_RETIRE_RING)
        return EFS_ERR_BUSY;
    uint64_t key = fragment_retire_key(eid, ino, ci, fi);
    for (uint64_t e = mark; e < now; e++)
        if (frag_retire_key[b][e % FRAG_RETIRE_RING] == key)
            return EFS_ERR_STALE;
    return EFS_OK;
}

/* GC/restart accounting decodes the stored format, not transient export
 * geometry: payload (a 4 KiB multiple) || 4 KiB tail page. Any other size is
 * not a fragment this build wrote. */
static int fragment_payload_bytes(uint64_t bytes, uint64_t *payload)
{
    if (bytes >= 4096 && bytes % 4096 == 0) {
        *payload = bytes - 4096;
        return EFS_OK;
    }
    return EFS_ERR_PROTO;
}

/* A GC ACK must not outlive the directory operation it retires. Repeat the
 * parent sync for an already-absent file after a failed sync/crash retry. */
static int fragment_parent_sync(struct efsd_server *s, const char *path)
{
    char parent[8192];
    size_t len = strlen(path);
    if (len >= sizeof(parent))
        return EFS_ERR_IO;
    memcpy(parent, path, len + 1);
    char *slash = strrchr(parent, '/');
    if (!slash)
        return EFS_ERR_INVAL;
    *slash = '\0';
    /* A retry may find both the file and its former directory absent.
     * Sync the nearest surviving ancestor before acknowledging removal. */
    int fd;
    for (;;) {
        fd = open(parent, O_RDONLY | O_DIRECTORY);
        if (fd >= 0) break;
        if (errno != ENOENT) return EFS_ERR_IO;
        slash = strrchr(parent, '/');
        if (!slash) return EFS_ERR_IO;
        if (slash == parent) {
            if (!parent[1]) return EFS_ERR_IO;
            parent[1] = '\0';
        } else *slash = '\0';
    }
    int rc;
    rc = gc_sync_directory(s, fd);
    int cr = close(fd);
    return rc == 0 && cr == 0 ? EFS_OK : EFS_ERR_IO;
}

/* I25: the identity a chunk fragment file under this name must carry.
 * The generation is the caller's efs_tls_chunk_gen (part of the name). */
static void fragment_ident(const struct efs_export *ex, efs_ino_t ino,
                           uint32_t chunk_index, uint32_t fragment_index,
                           uint32_t payload_len, struct efs_frag_ident *id)
{
    memset(id, 0, sizeof(*id));
    id->kind = EFS_FRAG_KIND_CHUNK;
    id->space = ex->id;
    id->object = ino;
    id->generation = efs_tls_chunk_gen;
    id->chunk_index = chunk_index;
    id->fragment_index = fragment_index;
    id->payload_len = payload_len;
    id->coding_profile = EFS_FRAG_PROFILE_K2F1;
}

/* Every refused fragment is logged (bounded: the first 256, then every
 * 1024th), naming the path, the refusal and the first mismatching field. */
static uint64_t fragment_refusals;
uint64_t server_fragment_refusals(void)
{
    return __atomic_load_n(&fragment_refusals, __ATOMIC_RELAXED);
}
static void fragment_refused(const char *op, const char *path, int rc,
                             const char *field, const struct efs_frag_ident *id)
{
    uint64_t n = __atomic_add_fetch(&fragment_refusals, 1, __ATOMIC_RELAXED);
    if (n > 256 && n % 1024)
        return;
    efs_telemetry_log(0, "store: I25 %s refused fragment %s: %s%s%s "
            "(expected export=%u ino=%llu ci=%u fi=%u gen=%llu len=%u; refusals=%llu)\n",
            op, path, efs_strerror(rc), field ? " field=" : "", field ? field : "",
            id->space, (unsigned long long)id->object, id->chunk_index,
            id->fragment_index, (unsigned long long)id->generation,
            id->payload_len, (unsigned long long)n);
}

/* Only a proven checksum mismatch is ackable. Read/open/stat/unlink failures
 * leave the durable GC record for retry. Count only files actually unlinked. */
/* K355: the root from which this thread's last checksum delete removed a
 * fragment, plus one; zero when every root may need directory cleanup. */
static __thread uint32_t t_gc_deleted_root;
static int frag_gc_lookup(const struct efs_export *ex, efs_ino_t ino, uint32_t chunk_index,
                          uint32_t fragment_index, uint32_t *root);

int server_delete_fragment_if_sum(struct efsd_server *s, struct efs_export *ex,
                                  efs_ino_t ino, uint32_t chunk_index,
                                  uint32_t fragment_index,
                                  const uint8_t expect_sum[EFS_SUM_SIZE])
{
    t_gc_deleted_root = 0;
    if (!s || !ex || !expect_sum)
        return EFS_ERR_INVAL;
    char path[8192];
    uint32_t n = s->storage_path_count ? s->storage_path_count : 1;
    int live = 0, rc = EFS_OK;
    pthread_mutex_t *mu = fragment_mutex(ex->id, ino, chunk_index, fragment_index);
    pthread_mutex_lock(mu);
    unsigned rb = fragment_bucket(ex->id, ino, chunk_index, fragment_index);
    frag_retire_key[rb][frag_retire_epoch[rb] % FRAG_RETIRE_RING] =
        fragment_retire_key(ex->id, ino, chunk_index, fragment_index);
    __atomic_store_n(&frag_retire_epoch[rb], frag_retire_epoch[rb] + 1, __ATOMIC_RELEASE);
    /* K355: try the remembered root, then the writer's hash home, and stop
     * once the dead fragment is removed. Known duplicates keep the full scan. */
    uint32_t gc_order[EFS_MAX_STORAGE_PATHS], gc_cached = n;
    int gc_fast = n > 1 && n <= EFS_MAX_STORAGE_PATHS;
    int gc_removed = 0;
    if (gc_fast) {
        if (frag_gc_lookup(ex, ino, chunk_index, fragment_index, &gc_cached) < 0)
            gc_fast = 0;
        else {
            uint32_t k = 0;
            uint32_t home = path_spread_hash(s, ino, chunk_index, fragment_index) % n;
            if (gc_cached < n) gc_order[k++] = gc_cached;
            if (home != gc_cached) gc_order[k++] = home;
            for (uint32_t r = 0; r < n; r++)
                if (r != gc_cached && r != home) gc_order[k++] = r;
        }
    }
    uint32_t ri = 0;
    for (uint32_t gc_step = 0; gc_step < n; gc_step++) {
        struct stat st;
        uint8_t rec[EFS_FRAG_RECORD_BYTES], got[EFS_SUM_SIZE];
        uint64_t payload;
        ri = gc_fast ? gc_order[gc_step] : gc_step;
        fragment_path_at(s, ri, ex, ino, chunk_index, fragment_index, path,
                         sizeof(path));
        int fd = server_frag_open(path, O_RDONLY, 0);
        if (fd < 0) {
            if (errno == ENOENT) {
                if (gc_fast)
                    continue;
                rc = t_gc_defer_sync ? EFS_OK : fragment_parent_sync(s, path);
                if (rc == EFS_OK)
                    continue;
            }
            rc = EFS_ERR_IO;
            break;
        }
        int sr;
        do {
            sr = fstat(fd, &st);
        } while (sr < 0 && errno == EINTR);
        if (sr < 0 || !S_ISREG(st.st_mode) || st.st_size < 0 ||
            fragment_payload_bytes((uint64_t)st.st_size, &payload) != EFS_OK) {
            close(fd);
            rc = EFS_ERR_IO;
            break;
        }
        uint64_t read_start = gc_clock_us();
        ssize_t rn;
        rn = server_frag_pread(fd, rec, sizeof(rec), (off_t)payload);
        int read_errno = errno;
        gc_io_add(s, 0, read_start, rn > 0 ? (uint64_t)rn : 0,
                  rn != (ssize_t)sizeof(rec));
        errno = read_errno;
        int cr = close(fd); /* never retry close on a potentially released fd */
        if (rn != (ssize_t)sizeof(rec) || cr != 0) {
            rc = EFS_ERR_IO;
            break;
        }
        /* I25: GC acts only on a file proven to be this exact object. An
         * unknown format, a rotten record or another identity under this
         * name is neither deleted nor acknowledged: the record stays for an
         * operator, audibly. */
        struct efs_frag_ident want;
        const char *field = NULL;
        if (payload > UINT32_MAX) {
            rc = EFS_ERR_FRAG_FORMAT;
            break;
        }
        fragment_ident(ex, ino, chunk_index, fragment_index, (uint32_t)payload,
                       &want);
        int vr = efs_frag_record_verify(rec, sizeof(rec), &want, got, &field);
        if (vr != EFS_OK) {
            fragment_refused("gc", path, vr, field, &want);
            rc = vr;
            break;
        }
        if (memcmp(got, expect_sum, sizeof(got)) != 0) {
            live = 1;
            __atomic_fetch_add(&s->gc_mismatches, 1, __ATOMIC_RELAXED);
            continue;
        }
        if (gc_unlink_file(s, path) != 0) {
            if (errno == ENOENT) {
                rc = t_gc_defer_sync ? EFS_OK : fragment_parent_sync(s, path);
                if (rc == EFS_OK)
                    continue;
            }
            rc = EFS_ERR_IO;
            break;
        }
        __atomic_fetch_add(&s->gc_removed_fragments, 1, __ATOMIC_RELAXED);
        __atomic_fetch_add(&s->gc_removed_file_bytes, (uint64_t)st.st_size,
                           __ATOMIC_RELAXED);
        __atomic_fetch_add(&s->gc_removed_payload_bytes, payload, __ATOMIC_RELAXED);
        struct timespec now;
        clock_gettime(CLOCK_MONOTONIC, &now);
        __atomic_store_n(&s->gc_last_delete_us,
                         (uint64_t)now.tv_sec * 1000000u + now.tv_nsec / 1000,
                         __ATOMIC_RELAXED);
        if (!efs_ino_is_meta_table(ino) && payload) {
            pthread_mutex_lock(&s->lock);
            struct efs_node *ln = server_local_node(s);
            if (ln)
                ln->used = ln->used >= payload ? ln->used - payload : 0;
            server_quota_freed(s, payload);
            pthread_mutex_unlock(&s->lock);
            server_usage_mark_dirty(s);
        }
        gc_removed = 1;
        rc = t_gc_defer_sync ? EFS_OK : fragment_parent_sync(s, path);
        if (rc != EFS_OK)
            break;
        if (gc_fast) {
            t_gc_deleted_root = ri + 1;
            break;
        }
    }
    /* Nothing was removed: a retry of an earlier unlink must still make that
     * unlink durable before it is acknowledged. */
    if (gc_fast && rc == EFS_OK && !gc_removed && !t_gc_defer_sync) {
        for (ri = 0; ri < n; ri++) {
            fragment_path_at(s, ri, ex, ino, chunk_index, fragment_index, path,
                             sizeof(path));
            rc = fragment_parent_sync(s, path);
            if (rc != EFS_OK)
                break;
        }
    }
    if (rc != EFS_OK)
        t_gc_deleted_root = 0;
    pthread_mutex_unlock(mu);
    if (rc != EFS_OK) {
        __atomic_fetch_add(&s->gc_delete_errors, 1, __ATOMIC_RELAXED);
        return rc;
    }
    return live ? EFS_ERR_EXIST : EFS_OK;
}

/* Current FileIDs never reuse an inode number. Persist a death fence before
 * orphan cleanup so a delayed PUT cannot recreate files after collection.
 * Keep these certificates: pruning them requires a durable admission floor. */
static pthread_rwlock_t *inode_gc_lock(efs_export_id_t eid, efs_ino_t ino)
{
    pthread_once(&frag_locks_once, frag_locks_init);
    /* Low inode bits identify a shard. Mixing the allocation counter prevents
     * collection of one file from exclusively locking its whole directory. */
    return &inode_gc_locks[efs_ino_lock_slot(ino ^ ((uint64_t)eid << 32),
                                           FRAG_LOCKS)];
}
/* PUT and GC paths for the exact inode/export use this same guard. Fragment
 * reads do not take it: an unlink under an open reader is harmless, but any
 * future in-place reuse of a fragment file must retire readers first. */
static pthread_rwlock_t *server_inode_gc_lock(struct efsd_server *s,
                                            efs_export_id_t eid,efs_ino_t ino)
{
    (void)s;
    return inode_gc_lock(eid,ino);
}
pthread_rwlock_t *server_inode_guard(efs_export_id_t eid, efs_ino_t ino)
{
    return inode_gc_lock(eid, ino);
}

#define DEATH_PAGE_BYTES 2048u
#define DEATH_PAGE_BITS (DEATH_PAGE_BYTES * 8u)
static void inode_death_path(struct efsd_server *s, efs_export_id_t eid, efs_ino_t ino,
                             char path[8192])
{
    uint64_t ordinal = ino >> EFS_KV_SHARD_BITS;
    snprintf(path, 8192, "%s/meta/gc-dead/%u/%u.%llu", s->storage_paths[0], eid,
             (unsigned)(ino & EFS_KV_SHARD_MASK),
             (unsigned long long)(ordinal / DEATH_PAGE_BITS));
}
/* Compact immutable pages, atomically replaced on update. A checksum error
 * fails admission closed; no per-deleted-file inode or unbounded RAM index. */
static int death_page_read(const char *path, uint8_t page[DEATH_PAGE_BYTES])
{
    int fd = open(path, O_RDONLY | O_NOFOLLOW);
    if (fd < 0) {
        if (errno == ENOENT) {
            memset(page, 0, DEATH_PAGE_BYTES);
            return EFS_OK;
        }
        return EFS_ERR_IO;
    }
    uint8_t sum[EFS_HASH_SIZE], got[EFS_HASH_SIZE];
    struct stat st;
    int rc = EFS_OK;
    if (fstat(fd, &st) || !S_ISREG(st.st_mode) ||
        st.st_size != DEATH_PAGE_BYTES + EFS_HASH_SIZE)
        rc = EFS_ERR_IO;
    ssize_t n;
    do {
        n = pread(fd, page, DEATH_PAGE_BYTES, 0);
    } while (n < 0 && errno == EINTR);
    if (n != DEATH_PAGE_BYTES)
        rc = EFS_ERR_IO;
    do {
        n = pread(fd, sum, sizeof(sum), DEATH_PAGE_BYTES);
    } while (n < 0 && errno == EINTR);
    if (n != (ssize_t)sizeof(sum))
        rc = EFS_ERR_IO;
    if (close(fd))
        rc = EFS_ERR_IO;
    if (rc == EFS_OK) {
        efs_hash(page, DEATH_PAGE_BYTES, got);
        if (memcmp(sum, got, sizeof(sum)))
            rc = EFS_ERR_IO;
    }
    return rc;
}
void server_inode_gc_epoch_bump(void)
{
    __atomic_fetch_add(&inode_gc_epoch, 1, __ATOMIC_RELEASE);
}
/* 1 dead, 0 live, -1 unknown (refuse). W124: a journalled fence counts as
 * dead before its bitmap page is checkpointed, and a root whose reclaim
 * journal failed verification refuses every data write until recovery. */
static int inode_is_dead(struct efsd_server *s, efs_export_id_t eid, efs_ino_t ino)
{
    /* Metadata tables are never reclaimed through the journal. */
    if (__atomic_load_n(&s->reclaim_fail_closed, __ATOMIC_ACQUIRE) && !efs_ino_is_meta_table(ino))
        return -1;
    if (server_reclaim_fenced(eid, ino))
        return 1;
    static __thread struct efsd_server *last_server;
    static __thread uint64_t last_ino, last_epoch;
    static __thread uint32_t last_eid;
    static __thread int last_dead, valid;
    uint64_t epoch = __atomic_load_n(&inode_gc_epoch, __ATOMIC_ACQUIRE);
    if (valid && s == last_server && ino == last_ino && eid == last_eid &&
        epoch == last_epoch)
        return last_dead;
    char path[8192];
    uint8_t page[DEATH_PAGE_BYTES];
    inode_death_path(s, eid, ino, path);
    int rc = death_page_read(path, page);
    if (rc != EFS_OK)
        return -1;
    unsigned bit = (unsigned)((ino >> EFS_KV_SHARD_BITS) % DEATH_PAGE_BITS);
    int dead = (page[bit / 8] >> (bit % 8)) & 1;
    last_server = s;
    last_ino = ino;
    last_eid = eid;
    last_epoch = epoch;
    last_dead = dead;
    valid = 1;
    return dead;
}
/* W124: set while deleting an inode whose bytes were already credited back
 * to quota at acceptance. Its unlinks only count removed payload here; the
 * reclaim deleter settles quota once the whole inode is gone. */
static __thread uint64_t *t_gc_counted;
/* W124: set while the reclaim deleter runs. Directory syncs are skipped; the
 * journal makes the unlinks durable with server_gc_sync_roots before it
 * retires their records, and replays the deletion after a crash. */
static void gc_account_removed(struct efsd_server *s,uint64_t count,
                               uint64_t payload,uint64_t stored_bytes)
{
    if(!count)return;
    pthread_mutex_lock(&s->lock);
    if (t_gc_counted) {
        *t_gc_counted += payload;
    } else {
        struct efs_node *ln=server_local_node(s);
        if(ln)ln->used=ln->used>=payload?ln->used-payload:0;
        server_quota_freed(s,payload);
    }
    pthread_mutex_unlock(&s->lock);
    server_usage_mark_dirty(s);
    __atomic_fetch_add(&s->gc_removed_fragments,count,__ATOMIC_RELAXED);
    __atomic_fetch_add(&s->gc_removed_file_bytes,stored_bytes,__ATOMIC_RELAXED);
    __atomic_fetch_add(&s->gc_removed_payload_bytes,payload,__ATOMIC_RELAXED);
    __atomic_store_n(&s->gc_last_delete_us,gc_clock_us(),__ATOMIC_RELAXED);
}
/* Strict decimal component: digits only, no sign, at most `max` digits. */
static int recovery_digits(const char *p, unsigned max, uint64_t *out)
{
    uint64_t v = 0;
    unsigned k = 0;
    for (; p[k]; k++) {
        if (p[k] < '0' || p[k] > '9' || k >= max || v > (UINT64_MAX - 9) / 10)
            return 0;
        v = v * 10 + (uint64_t)(p[k] - '0');
    }
    *out = v;
    return k > 0;
}

/* "<ci>.<fi>.<gen>" */
static int recovery_frag_name(const char *name, uint32_t *ci, uint32_t *fi, uint64_t *gen)
{
    char tmp[96];
    uint64_t a, b;
    if (strlen(name) >= sizeof(tmp))
        return 0;
    strcpy(tmp, name);
    char *d1 = strchr(tmp, '.'), *d2 = d1 ? strchr(d1 + 1, '.') : NULL;
    if (!d1 || !d2)
        return 0;
    *d1 = *d2 = 0;
    if (!recovery_digits(tmp, 10, &a) || !recovery_digits(d1 + 1, 1, &b) ||
        !recovery_digits(d2 + 1, 20, gen) || a > UINT32_MAX || b >= EFS_NUM_FRAGMENTS || !*gen)
        return 0;
    *ci = (uint32_t)a;
    *fi = (uint32_t)b;
    return 1;
}

/* Match the recovery proof's physical key, independent of storage root
 * and generation. Admission has already fenced new writes to this inode. */
static int gc_dead_fragment(struct efsd_server *s, const char *path,
                            pthread_mutex_t *guard, struct stat *st)
{
    if (guard && pthread_mutex_lock(guard))
        return EFS_ERR_IO;

    int rc = EFS_OK;
    if (guard && lstat(path, st))
        rc = errno == ENOENT ? EFS_ERR_NOT_FOUND : EFS_ERR_IO;
    else if (!S_ISREG(st->st_mode))
        rc = EFS_ERR_IO;
    else if (gc_unlink_file(s, path))
        rc = errno == ENOENT ? EFS_ERR_NOT_FOUND : EFS_ERR_IO;

    if (guard)
        pthread_mutex_unlock(guard);
    return rc;
}

/* Bounded physical orphan sweep, called only after Raft-confirmed lane
 * sweeps. These bodies include losing CAS attempts absent from chunk rows. */
static int gc_dead_directory(struct efsd_server *s, const char *path, unsigned *left,
                             unsigned depth, efs_export_id_t eid, efs_ino_t ino)
{
    int dfd = open(path, O_RDONLY | O_DIRECTORY | O_NOFOLLOW);
    if (dfd < 0)
        return errno == ENOENT ? (t_gc_defer_sync ? EFS_OK : fragment_parent_sync(s, path)) : EFS_ERR_IO;
    DIR *dir = fdopendir(dfd);
    if (!dir) { close(dfd); return EFS_ERR_IO; }
    int rc = EFS_OK;
    for (;;) {
        errno = 0;
        struct dirent *de = readdir(dir);
        if (!de) {
            if (errno)
                rc = EFS_ERR_IO;
            break;
        }
        if (!strcmp(de->d_name, ".") || !strcmp(de->d_name, ".."))
            continue;
        char child[8192];
        if (snprintf(child, sizeof(child), "%s/%s", path, de->d_name) >=
            (int)sizeof(child)) {
            rc = EFS_ERR_IO;
            break;
        }
        struct stat st;
        if (lstat(child, &st)) {
            if (errno == ENOENT)
                continue;
            rc = EFS_ERR_IO;
            break;
        }
        if (S_ISDIR(st.st_mode)) {
            if (depth >= 1) { rc = EFS_ERR_IO; break; }
            if (!*left) { rc = EFS_ERR_BUSY; break; }
            (*left)--;
            rc = gc_dead_directory(s, child, left, depth + 1, eid, ino);
            if (rc != EFS_OK)
                break;
        } else if (S_ISREG(st.st_mode)) {
            if (!*left) {
                rc = EFS_ERR_BUSY;
                break;
            }
            uint32_t ci, fi;
            uint64_t gen;
            pthread_mutex_t *guard = NULL;
            if (depth == 1 && recovery_frag_name(de->d_name, &ci, &fi, &gen))
                guard = fragment_mutex(eid, ino, ci, fi);
            int rr = gc_dead_fragment(s, child, guard, &st);
            if (rr == EFS_ERR_NOT_FOUND)
                continue;
            if (rr != EFS_OK) {
                rc = rr;
                break;
            }
            uint64_t payload = 0, stored_bytes = (uint64_t)st.st_size;
            (*left)--;
            if (fragment_payload_bytes((uint64_t)st.st_size, &payload) != EFS_OK)
                payload = (uint64_t)st.st_size;
            gc_account_removed(s,1,payload,stored_bytes);
        } else {
            rc = EFS_ERR_IO;
            break;
        } /* Never follow links or unknown objects. */
    }
    /* Sync even a partial pass; no successful RPC may retire an undurable
     * unlink. An absent-file retry also syncs the containing directory. */
    int fd = dirfd(dir), sr;
    sr = t_gc_defer_sync ? 0 : gc_sync_directory(s, fd);
    if (sr < 0)
        rc = EFS_ERR_IO;
    if (closedir(dir))
        rc = EFS_ERR_IO;
    if (rc == EFS_OK) {
        if (rmdir(path) && errno != ENOENT)
            rc = EFS_ERR_IO;
        if (rc == EFS_OK && !t_gc_defer_sync)
            rc = fragment_parent_sync(s, path);
    }
    return rc;
}
/* The five inode path segments are scaffolding, not user directories.
 * Remove empty shared ancestors only; another live inode makes rmdir stop. */
static int gc_dead_ancestors(struct efsd_server *s, const char *inode_path)
{
    char path[8192];
    if (strlen(inode_path) >= sizeof(path)) return EFS_ERR_IO;
    strcpy(path, inode_path);
    for (unsigned level = 1; level < EFS_INO_PATH_SEGS; level++) {
        char *slash = strrchr(path, '/');
        if (!slash) return EFS_ERR_IO;
        *slash = '\0';
        if (rmdir(path) && errno != ENOENT) {
            if (errno == ENOTEMPTY || errno == EEXIST) return EFS_OK;
            return EFS_ERR_IO;
        }
        int rc = t_gc_defer_sync ? EFS_OK : fragment_parent_sync(s, path);
        if (rc != EFS_OK) return rc;
    }
    return EFS_OK;
}

/* W124: write every death bit of `inos` with one checksummed page update per
 * touched page (temp file, fsync, rename, parent syncs), not one per inode. */
struct death_ref { uint32_t shard; uint64_t page; efs_ino_t ino; };
static int death_ref_cmp(const void *a, const void *b)
{
    const struct death_ref *x = a, *y = b;
    if (x->shard != y->shard) return x->shard < y->shard ? -1 : 1;
    if (x->page != y->page) return x->page < y->page ? -1 : 1;
    return (x->ino > y->ino) - (x->ino < y->ino);
}
/* All changed pages are written as temp files, made durable with one syncfs,
 * renamed into place, and the renames made durable with a second syncfs:
 * two filesystem syncs per checkpoint however many pages it touches (orcd-mini
 * spreads inodes over ~4096 shard pages). Only the reclaim checkpoint thread
 * writes pages; death_page_mu still serialises each page's read-modify-write. */
struct death_pending { char *tmp, *path; };
static int death_sync_meta(struct efsd_server *s)
{
    int fd = open(s->storage_paths[0], O_RDONLY | O_DIRECTORY | O_CLOEXEC);
    if (fd < 0) return EFS_ERR_IO;
    int rc = syncfs(fd);
    close(fd);
    return rc ? EFS_ERR_IO : EFS_OK;
}
int server_gc_death_set_many(struct efsd_server *s, efs_export_id_t eid,
                             const efs_ino_t *inos, uint32_t n)
{
    if (!s || !eid || (n && !inos)) return EFS_ERR_INVAL;
    if (!n) return EFS_OK;
    pthread_once(&frag_locks_once, frag_locks_init);
    struct death_ref *refs = malloc((size_t)n * sizeof(*refs));
    struct death_pending *pend = calloc(n, sizeof(*pend));
    if (!refs || !pend) { free(refs); free(pend); return EFS_ERR_NOMEM; }
    for (uint32_t i = 0; i < n; i++) {
        refs[i].shard = (uint32_t)(inos[i] & EFS_KV_SHARD_MASK);
        refs[i].page = (inos[i] >> EFS_KV_SHARD_BITS) / DEATH_PAGE_BITS;
        refs[i].ino = inos[i];
    }
    qsort(refs, n, sizeof(*refs), death_ref_cmp);
    int rc = EFS_OK;
    uint32_t np = 0;
    for (uint32_t i = 0; rc == EFS_OK && i < n;) {
        uint32_t j = i;
        while (j < n && refs[j].shard == refs[i].shard && refs[j].page == refs[i].page) j++;
        pthread_mutex_t *mu = &death_page_mu[refs[i].shard % 64];
        pthread_mutex_lock(mu);
        char path[8192];
        uint8_t page[DEATH_PAGE_BYTES];
        inode_death_path(s, eid, refs[i].ino, path);
        rc = death_page_read(path, page);
        int changed = 0;
        for (uint32_t k = i; rc == EFS_OK && k < j; k++) {
            unsigned bit = (unsigned)((refs[k].ino >> EFS_KV_SHARD_BITS) % DEATH_PAGE_BITS);
            if (!(page[bit / 8] & (1u << (bit % 8)))) {
                page[bit / 8] |= (uint8_t)(1u << (bit % 8));
                changed = 1;
            }
        }
        if (rc == EFS_OK && changed) {
            char tmp[8192];
            uint8_t bytes[DEATH_PAGE_BYTES + EFS_HASH_SIZE];
            memcpy(bytes, page, DEATH_PAGE_BYTES);
            efs_hash(page, DEATH_PAGE_BYTES, bytes + DEATH_PAGE_BYTES);
            make_dir_for_file(path);
            int fd = snprintf(tmp, sizeof(tmp), "%s.tmp.XXXXXX", path) < (int)sizeof(tmp) ? mkstemp(tmp) : -1;
            if (fd < 0) rc = EFS_ERR_IO;
            else {
                size_t off = 0;
                while (rc == EFS_OK && off < sizeof(bytes)) {
                    ssize_t w = write(fd, bytes + off, sizeof(bytes) - off);
                    if (w < 0 && errno == EINTR) continue;
                    if (w <= 0) rc = EFS_ERR_IO; else off += (size_t)w;
                }
                if (close(fd)) rc = EFS_ERR_IO;
                pend[np].tmp = strdup(tmp);
                pend[np].path = strdup(path);
                if (!pend[np].tmp || !pend[np].path) rc = EFS_ERR_NOMEM;
                np++;
                if (rc != EFS_OK) unlink(tmp);
            }
        }
        pthread_mutex_unlock(mu);
        i = j;
    }
    /* Page bodies durable, then every rename, then the renames durable. An
     * unchanged page needs no rename: the final sync still covers a rename a
     * failed earlier checkpoint left undurable. */
    if (rc == EFS_OK) rc = death_sync_meta(s);
    for (uint32_t k = 0; k < np; k++) {
        if (rc == EFS_OK && rename(pend[k].tmp, pend[k].path)) rc = EFS_ERR_IO;
        if (rc != EFS_OK && pend[k].tmp) unlink(pend[k].tmp);
    }
    if (rc == EFS_OK) rc = death_sync_meta(s);
    __atomic_fetch_add(&inode_gc_epoch, 1, __ATOMIC_RELEASE);
    for (uint32_t k = 0; k < np; k++) { free(pend[k].tmp); free(pend[k].path); }
    free(pend);
    free(refs);
    return rc;
}

/* W124: payload bytes this node stores for one inode (all roots). */
static int inode_dir_payload(const char *path, uint64_t *payload, unsigned depth)
{
    DIR *dir = opendir(path);
    if (!dir)
        return errno == ENOENT ? EFS_OK : EFS_ERR_IO;
    int rc = EFS_OK;
    for (;;) {
        errno = 0;
        struct dirent *de = readdir(dir);
        if (!de) { if (errno) rc = EFS_ERR_IO; break; }
        if (!strcmp(de->d_name, ".") || !strcmp(de->d_name, "..")) continue;
        char child[8192];
        if (snprintf(child, sizeof(child), "%s/%s", path, de->d_name) >= (int)sizeof(child)) {
            rc = EFS_ERR_IO; break;
        }
        struct stat st;
        if (lstat(child, &st)) { if (errno == ENOENT) continue; rc = EFS_ERR_IO; break; }
        if (S_ISDIR(st.st_mode)) {
            if (depth >= 1) { rc = EFS_ERR_IO; break; }
            rc = inode_dir_payload(child, payload, depth + 1);
            if (rc != EFS_OK) break;
        } else if (S_ISREG(st.st_mode)) {
            uint64_t p = 0;
            if (fragment_payload_bytes((uint64_t)st.st_size, &p) != EFS_OK)
                p = (uint64_t)st.st_size;
            *payload += p;
        }
    }
    closedir(dir);
    return rc;
}
int server_gc_inode_payload(struct efsd_server *s, efs_export_id_t eid, efs_ino_t ino,
                            uint64_t *payload)
{
    if (!s || !eid || !payload) return EFS_ERR_INVAL;
    *payload = 0;
    for (uint32_t r = 0; r < (s->storage_path_count ? s->storage_path_count : 1); r++) {
        char path[8192];
        format_ino_chunk_dir(path, sizeof(path), s->storage_paths[r], eid, ino, 0);
        *strrchr(path, '/') = '\0';
        int rc = inode_dir_payload(path, payload, 0);
        if (rc != EFS_OK) return rc;
    }
    return EFS_OK;
}

/* W124: durably delete one fenced inode's fragments on every root, then its
 * empty scaffolding. Runs without the inode guard: the fence (journalled
 * before acceptance) already refuses every later PUT, and a PUT that held the
 * guard before the fence finished first. Idempotent. */
int server_gc_inode_delete(struct efsd_server *s, efs_export_id_t eid, efs_ino_t ino,
                           uint64_t *counted, int durable)
{
    if (!s || !eid || ino <= EFS_ROOT_INO || efs_ino_is_meta_table(ino)) return EFS_ERR_INVAL;
    int rc = EFS_OK;
    t_gc_counted = counted;
    t_gc_defer_sync = !durable;
    for (uint32_t r = 0;
         rc == EFS_OK && r < (s->storage_path_count ? s->storage_path_count : 1); r++) {
        char path[8192];
        format_ino_chunk_dir(path, sizeof(path), s->storage_paths[r], eid, ino, 0);
        *strrchr(path, '/') = '\0';
        do {
            unsigned left = 4096;
            rc = gc_dead_directory(s, path, &left, 0, eid, ino);
        } while (rc == EFS_ERR_BUSY);
        if (rc == EFS_OK) rc = gc_dead_ancestors(s, path);
    }
    t_gc_counted = NULL;
    t_gc_defer_sync = 0;
    if (rc != EFS_OK)
        __atomic_fetch_add(&s->gc_delete_errors, 1, __ATOMIC_RELAXED);
    return rc;
}

/* K133: server_delete_fragment_if_sum with the directory syncs left to the
 * caller's one server_gc_sync_roots for the whole batch. */
int server_delete_fragment_if_sum_deferred(struct efsd_server *s, struct efs_export *ex,
                                           efs_ino_t ino, uint32_t ci, uint32_t fi,
                                           const uint8_t sum[EFS_SUM_SIZE])
{
    t_gc_defer_sync = 1;
    int rc = server_delete_fragment_if_sum(s, ex, ino, ci, fi, sum);
    t_gc_defer_sync = 0;
    return rc;
}

/* W124: make every unlink and rmdir on the storage roots durable, one
 * syncfs per distinct filesystem. */
int server_gc_superseded_delete(struct efsd_server *s, efs_export_id_t eid, efs_ino_t ino,
                                uint32_t ci, uint32_t fi, uint64_t gen,
                                const uint8_t sum[EFS_SUM_SIZE], int durable)
{
    if (!s || !eid || ino <= EFS_ROOT_INO || efs_ino_is_meta_table(ino) || !gen ||
        fi >= EFS_NUM_FRAGMENTS || !sum) return EFS_ERR_INVAL;
    struct efs_export ex;
    memset(&ex, 0, sizeof(ex));
    ex.id = eid;
    uint64_t saved = efs_tls_chunk_gen;
    efs_tls_chunk_gen = gen;
    /* Not durable: the caller's journal keeps the obligation until its
     * retirement syncfs, as for inode deletes (W124). */
    t_gc_defer_sync = !durable;
    int rc = server_delete_fragment_if_sum(s, &ex, ino, ci, fi, sum);
    uint32_t gc_root = t_gc_deleted_root;
    efs_tls_chunk_gen = saved;
    if (rc == EFS_ERR_EXIST) rc = EFS_OK; /* reused slot: the dead generation is gone */
    if (rc != EFS_OK) { t_gc_defer_sync = 0; return rc; }
    /* A packed or otherwise emptied inode keeps no directories. Under the
     * inode's write guard a PUT cannot be between its mkdir and create. */
    pthread_rwlock_t *g = server_inode_guard(eid, ino);
    pthread_rwlock_wrlock(g);
    uint32_t gc_count = s->storage_path_count ? s->storage_path_count : 1;
    for (uint32_t r = gc_root ? gc_root - 1 : 0; rc == EFS_OK && r < gc_count;
         r = gc_root ? gc_count : r + 1) {
        char path[8192];
        format_ino_chunk_dir(path, sizeof(path), s->storage_paths[r], eid, ino, ci);
        if (rmdir(path)) {
            if (errno == ENOENT) continue;
            if (errno == ENOTEMPTY || errno == EEXIST) continue;
            rc = EFS_ERR_IO;
            break;
        }
        char *slash = strrchr(path, '/');
        if (!slash) { rc = EFS_ERR_IO; break; }
        *slash = '\0';
        if (rmdir(path)) {
            if (errno == ENOTEMPTY || errno == EEXIST || errno == ENOENT) {
                rc = t_gc_defer_sync ? EFS_OK : fragment_parent_sync(s, path);
                continue;
            }
            rc = EFS_ERR_IO;
            break;
        }
        rc = t_gc_defer_sync ? EFS_OK : fragment_parent_sync(s, path);
        if (rc == EFS_OK) rc = gc_dead_ancestors(s, path);
    }
    pthread_rwlock_unlock(g);
    t_gc_defer_sync = 0;
    return rc;
}

int server_gc_sync_roots(struct efsd_server *s)
{
    uint32_t n = s->storage_path_count ? s->storage_path_count : 1;
    dev_t seen[EFS_MAX_STORAGE_PATHS];
    uint32_t nseen = 0;
    for (uint32_t r = 0; r < n; r++) {
        struct stat st;
        if (stat(s->storage_paths[r], &st)) return EFS_ERR_IO;
        uint32_t j;
        for (j = 0; j < nseen && seen[j] != st.st_dev; j++) {}
        if (j < nseen) continue;
        seen[nseen++] = st.st_dev;
        int fd = open(s->storage_paths[r], O_RDONLY | O_DIRECTORY | O_CLOEXEC);
        if (fd < 0) return EFS_ERR_IO;
        uint64_t start = gc_clock_us();
        int rc = syncfs(fd);
        gc_io_add(s, 2, start, 0, rc < 0);
        close(fd);
        if (rc) return EFS_ERR_IO;
    }
    return EFS_OK;
}

/* rec, when non-NULL, receives the I25 fragment record that starts the
 * 4 KiB tail page at offset want_len; *rec_ok says whether all of its bytes
 * were present. The caller verifies it (efs_frag_verify). O_DIRECT only. */
static int read_file_bytes(const char *path,
                           uint8_t *buf, uint32_t want_len, uint32_t *got,
                           uint8_t *rec, int *rec_ok)
{
    int fd = server_frag_open(path, O_RDONLY, 0);
    if (fd < 0)
        return errno == ENOENT ? EFS_ERR_NOT_FOUND : EFS_ERR_IO;
    /* One aligned read carries the payload and, when asked, the tail page.
     * Only a whole tail page is this build's layout; anything shorter (a
     * torn write, a bare 128-byte record) has no record. */
    uint32_t span = (want_len + 4095u) & ~4095u;
    size_t alloc = (size_t)span + (rec ? 4096u : 0u);
    if (alloc < 4096)
        alloc = 4096;
    uint8_t *aligned = NULL;
    if (posix_memalign((void **)&aligned, 4096, alloc) != 0) {
        close(fd);
        return EFS_ERR_NOMEM;
    }
    ssize_t n = server_frag_pread(fd, aligned, alloc, 0);
    *got = n > 0 ? (uint32_t)((size_t)n < want_len ? (size_t)n : want_len) : 0;
    memcpy(buf, aligned, *got);
    if (rec && rec_ok && n > 0) {
        *rec_ok = n == (ssize_t)span + 4096;
        if (*rec_ok)
            memcpy(rec, aligned + span, EFS_FRAG_RECORD_BYTES);
    }
    free(aligned);
    close(fd);
    if (n < 0)
        return EFS_ERR_IO;
    return EFS_OK;
}

struct put_sync_root;
struct shard_io_arg {
    int sync_write;
    struct efsd_server *s;
    char path[8192];
    uint8_t *buf;
    uint32_t len;
    int is_write;
    uint32_t src_len; /* valid bytes at buf when fewer than len (0 = len) */
    int no_create; /* write only if the file already exists (overwrite probe) */
    int excl;      /* O_CREAT|O_EXCL: EEXIST -> EFS_ERR_EXIST, no second open */
    const uint8_t *rec; /* EFS_FRAG_RECORD_BYTES I25 record after the payload */
    int result;
    /* Data fragments are acknowledged after their write and made durable
     * by the root's background barrier (put_sync_root). */
    struct put_sync_root *sync_root;
};

/* Preserve extents for same-size rewrites, while retaining the exact payload
 * and checksum-tail length for shrinking writes. Never acknowledge failure
 * to establish that length. This does not add or remove a durability barrier. */
static int finish_shard_write(int fd, size_t bytes, int sync_write, int osync)
{
    struct stat st;
    int rc;
    do {
        rc = fstat(fd, &st);
    } while (rc < 0 && errno == EINTR);
    /* A completed write already extends the file to its new end. Avoid
     * another inode-size transaction unless an older, longer tail remains. */
    int resized = rc == 0 && st.st_size != (off_t)bytes;
    if (resized) {
        do {
            rc = ftruncate(fd, (off_t)bytes);
        } while (rc < 0 && errno == EINTR);
    }
    /* O_DIRECT alone is not durable: it bypasses the page cache but not the
     * device cache or the inode size. sync_write is an explicit fsync; a
     * benchmark fd opened O_SYNC needs it only after a length change. */
    if (rc == 0 && sync_write && (!osync || resized)) {
        do { rc = fsync(fd); } while (rc < 0 && errno == EINTR);
    }
    /* Close may report delayed storage errors even after a successful
     * write. Never retry close: the descriptor may already be released. */
    int close_rc = close(fd);
    if (rc == 0)
        rc = close_rc;
    return rc == 0 ? EFS_OK : EFS_ERR_IO;
}

#ifndef EFS_BENCH_BUILD
static struct directory_sync_group fragment_directory_syncs = DIRECTORY_SYNC_GROUP_INIT;
static int fragment_directory_barrier(void *context, int fd)
{
    (void)context;
    int rc;
    do { rc=fsync(fd); } while (rc<0 && errno==EINTR);
    return rc<0 ? EFS_ERR_IO : EFS_OK;
}
static int fragment_directory_group_barrier(void *context, int fd)
{
    (void)context;
    return directory_sync_group_run(&fragment_directory_syncs, fd,
                                    fragment_directory_barrier, NULL);
}
/* Startup/attach seals each canonical root's ancestry before publishing its
 * initialized target. Runtime PUT fences its containing directory every time;
 * pinned inode proofs may elide only previously sealed, unchanged ancestry.
 * Unknown/uninitialized roots retain the full ancestry barrier. */
static int sync_fragment_parents(struct efsd_server *s, const char *path)
{
    char parent[8192], root[EFS_MAX_PATH] = {0};
    size_t n = strlen(path);
    if (!n || n >= sizeof(parent)) return EFS_ERR_INVAL;
    if (s) {
        size_t best = 0;
        pthread_mutex_lock(&s->lock);
        for (uint32_t i = 0; i < s->storage_path_count; ++i) {
            const char *candidate = s->storage_paths[i];
            size_t length = strlen(candidate);
            if (!s->storage_roots[i] || !length || length <= best ||
                length >= n || strncmp(path, candidate, length) ||
                (length != 1 && path[length] != '/')) continue;
            memcpy(root, candidate, length + 1);
            best = length;
        }
        pthread_mutex_unlock(&s->lock);
    }
    /* Fragments use the same bounded pinned-inode ancestry proof as metadata
     * fragments. This never skips the changed containing directory or caches
     * a failed barrier. Root attach/close owns
     * descriptor lifetime; fallback below covers uninitialized/unknown roots. */
    if (root[0]) return server_storage_sync_parents_with(s, path,
                                      fragment_directory_group_barrier, NULL);
    memcpy(parent, path, n + 1);
    char *slash = strrchr(parent, '/');
    if (!slash) strcpy(parent, ".");
    else if (slash == parent) parent[1] = '\0';
    else *slash = '\0';
    for (;;) {
        int fd, rc;
        do { fd = open(parent, O_RDONLY | O_DIRECTORY | O_CLOEXEC); }
        while (fd < 0 && errno == EINTR);
        if (fd < 0) return EFS_ERR_IO;
        do { rc = fsync(fd); } while (rc < 0 && errno == EINTR);
        int closed = close(fd);
        if (rc < 0 || closed < 0) return EFS_ERR_IO;
        if (!strcmp(parent, root) || !strcmp(parent, "/") ||
            !strcmp(parent, ".")) break;
        slash = strrchr(parent, '/');
        if (!slash) strcpy(parent, ".");
        else if (slash == parent) parent[1] = '\0';
        else *slash = '\0';
    }
    return EFS_OK;
}

#define XFS_SUPER_MAGIC_ 0x58465342

/* Index of the attached storage root containing path (longest prefix), or
 * -1. root receives its path. */
static int fragment_root_lookup(struct efsd_server *s, const char *path,
                                char root[EFS_MAX_PATH])
{
    size_t n = strlen(path), best = 0;
    int idx = -1;
    pthread_mutex_lock(&s->lock);
    for (uint32_t i = 0; i < s->storage_path_count && i < EFS_MAX_STORAGE_PATHS; ++i) {
        const char *candidate = s->storage_paths[i];
        size_t length = strlen(candidate);
        if (!s->storage_roots[i] || !length || length <= best ||
            length >= n || strncmp(path, candidate, length) ||
            (length != 1 && path[length] != '/')) continue;
        memcpy(root, candidate, length + 1);
        best = length;
        idx = (int)i;
    }
    pthread_mutex_unlock(&s->lock);
    return idx;
}

/* ---- Asynchronous PUT acknowledgement ----------------------------------
 * The only data-fragment PUT mode: NFS unstable/commit
 * (docs/status/2026-10/intel-async-durability-20261015.md). A fragment is ACKed
 * after its write and close; it joins its root's open epoch. A per-root
 * syncer runs one barrier when the epoch is 200 ms old, holds 256 MiB
 * (both built in: A6 and A8 removed EFS_PUT_SYNC_BYTES and EFS_PUT_SYNC_MS),
 * or a DATA_COMMIT (client fsync) asks; PUTs wait above twice that byte
 * bound.
 *
 * Barrier: syncfs(root) (writeback and journal commit), then the epoch
 * record <root>/.efs-durable-epoch rewritten and fdatasynced. That
 * fdatasync of rewritten data issues a device cache flush even when the
 * journal had nothing to write, which also covers O_DIRECT overwrites
 * that changed no metadata. The record names the last durable (boot,
 * seq) and is written only after the fragments it covers are durable.
 * A failed barrier is sticky until restart: COMMIT and fsync return EIO;
 * PUTs continue. Shutdown runs a final barrier and marks the record
 * clean. After an unclean stop every root is recovery uncertain: COMMIT
 * returns EIO, across later restarts, until K36 verified recovery
 * (recovery.c) proves the store and calls server_put_sync_recovered.
 * Metadata-table fragments keep their per-file barriers. */
#define PUT_SYNC_RECORD ".efs-durable-epoch"
#define PUT_SYNC_RECORD_LEN 208
#define PUT_SYNC_RECORD_101_LEN 200 /* what 1.0 and 1.0.1 wrote: read, so that 1.0.2 takes their stores over */
#define PUT_SYNC_BACKOFF_MIN_NS 50000000ull
#define PUT_SYNC_BACKOFF_MAX_NS 2000000000ull
#define PUT_SYNC_FAIL_LOG_NS 60000000000ull
struct put_sync_root {
    char root[EFS_MAX_PATH];
    int fd, record_fd;
    pthread_mutex_t mu;
    pthread_cond_t cv;
    pthread_t thread;
    int thread_started;
    uint32_t boot, root_count, index; /* index: this root's place in the storage list */
    uint64_t verifier; /* retained only across a proven all-root clean stop */
    const uint64_t *finds; /* K490: the server's put_lost_finds, carried by the record */
    uint64_t seq, durable_seq;            /* open epoch, last durable epoch */
    uint64_t cur_bytes, cur_frags, cur_first_ns;
    uint64_t inflight_bytes, inflight_frags, inflight_first_ns;
    int want_now, stop, error;
    int recovery_uncertain; /* persists until K36 verified recovery or fresh format */
    uint64_t acked_bytes, synced_bytes, barriers, failures;
    uint64_t last_barrier_ns, last_barrier_us;
    /* Failed-barrier retry: delay doubles PUT_SYNC_BACKOFF_MIN_NS..MAX_NS and
     * resets on success; the log repeats at most once a minute with a count. */
    uint64_t retry_delay_ns, retry_at_ns, fail_log_ns, fail_unlogged;
    uint32_t prev_clean;
    int holds_clean; /* a clean 1.0.1 root keeps its clean mark until the daemon serves */
    /* The record as found at attach, restored if startup is abandoned
     * before this boot could acknowledge any PUT (see put_sync_abandon). */
    uint8_t prev_record[PUT_SYNC_RECORD_LEN];
    int prev_existed, prev_record_ok;
    uint32_t prev_record_len;
    /* K110 barrier history: for each earlier incarnation (verifier) of this
     * root, the position its last completed barrier covered. Written at
     * attach, trusted (ring_ok) only once verified recovery has dropped no
     * fragment it covers; ring[0] is the newest predecessor. */
    struct put_sync_ring { uint64_t verifier, position; } ring[EFS_DATA_COMMIT_RING];
    uint32_t ring_n;
    int ring_ok;                 /* atomic: the record carries it */
    uint64_t covered_until_ns;   /* a dropped file this old is covered */
    uint64_t covered_drops;      /* atomic: recovery drops of covered files */
    pthread_mutex_t rec_mu;      /* one writer of the record at a time; also
                                  * guards ring_n/ring_ok (written together) and rec_seq */
    uint64_t rec_seq;            /* the seq the record file names (under rec_mu) */
    int void_logged;             /* under mu: a forced void was logged once */
};
#define PUT_SYNC_KEEP_SEQ UINT64_MAX /* rewrite the record naming the seq it has */
static struct put_sync_root put_sync_roots[EFS_MAX_STORAGE_PATHS];
static int put_sync_state[EFS_MAX_STORAGE_PATHS]; /* 0 unset, 1 async, -1 not async */
static int put_sync_serving, put_sync_stopped; /* under put_sync_mu */
static pthread_mutex_t put_sync_mu = PTHREAD_MUTEX_INITIALIZER;
static uint64_t put_sync_window_ms = 200, put_sync_window_bytes = 256ull << 20;

static uint64_t put_sync_now_ns(void)
{
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (uint64_t)ts.tv_sec * 1000000000ull + (uint64_t)ts.tv_nsec;
}

static uint64_t put_sync_wall_ns(void)
{
    struct timespec ts;
    clock_gettime(CLOCK_REALTIME, &ts);
    return (uint64_t)ts.tv_sec * 1000000000ull + (uint64_t)ts.tv_nsec;
}

/* V4 is a fixed, checksummed record: the barrier state, the barrier history
 * ring (K110) and the count of reads that found no fragment (K490). Clean-restart reuse must not trust a torn
 * combination of old clean state and a new verifier. A malformed record, or
 * an older version (v1 text, EFSDUR02), fails closed. The one exception is the
 * take-over from 1.0.1 (EFSDUR03, 200 bytes, CRC at 192, no finds): read, never
 * reused, so it starts with a new verifier.
 *   0 magic  8 boot  16 clean  24 seq  32 time_ns  40 verifier  48 roots
 *   56 ring_ok  64 ring_n  72+16*i {verifier, position}  184 root index
 *   192 finds  200 crc32 of bytes 0..199 */
struct put_sync_record {
    uint32_t boot, clean, roots, index, ring_ok, ring_n, old; /* old: a 1.0.1 record */
    uint64_t seq, time_ns, verifier, finds;
    struct { uint64_t verifier, position; } ring[EFS_DATA_COMMIT_RING];
};
static int put_sync_record_read(int fd, struct put_sync_record *out)
{
    uint8_t rec[PUT_SYNC_RECORD_LEN + 1]={0};
    ssize_t n;
    do { n=pread(fd,rec,PUT_SYNC_RECORD_LEN+1,0); } while(n<0 && errno==EINTR);
    int old = n==PUT_SYNC_RECORD_101_LEN && !memcmp(rec,"EFSDUR03",8);
    if(!old && (n!=PUT_SYNC_RECORD_LEN || memcmp(rec,"EFSDUR04",8)))return EFS_ERR_IO;
    memset(out,0,sizeof(*out));
    out->old=(uint32_t)old;
    uint32_t sum_at=old?192:200;
    if(efs_put_epoch_read(rec+sum_at)!=efs_crc32(rec,sum_at))return EFS_ERR_IO;
    uint64_t boot=efs_put_epoch_read(rec+8),clean=efs_put_epoch_read(rec+16);
    uint64_t roots=efs_put_epoch_read(rec+48),index=efs_put_epoch_read(rec+184);
    uint64_t ok=efs_put_epoch_read(rec+56),rn=efs_put_epoch_read(rec+64);
    if(!boot || boot>=UINT32_MAX || clean>1 || !roots || roots>EFS_MAX_STORAGE_PATHS ||
       index>=roots || !efs_put_epoch_read(rec+40) || ok>1 || rn>EFS_DATA_COMMIT_RING)
        return EFS_ERR_IO;
    out->boot=(uint32_t)boot;out->clean=(uint32_t)clean;out->roots=(uint32_t)roots;
    out->index=(uint32_t)index;out->ring_ok=(uint32_t)ok;out->ring_n=(uint32_t)rn;
    out->seq=efs_put_epoch_read(rec+24);out->time_ns=efs_put_epoch_read(rec+32);
    out->verifier=efs_put_epoch_read(rec+40);
    out->finds=old?0:efs_put_epoch_read(rec+192);
    for(uint32_t i=0;i<rn;i++) {
        out->ring[i].verifier=efs_put_epoch_read(rec+72+16*i);
        out->ring[i].position=efs_put_epoch_read(rec+80+16*i);
        if(!out->ring[i].verifier || !out->ring[i].position)return EFS_ERR_IO;
    }
    return EFS_OK;
}

/* Write the whole record; `sync` makes it durable. A barrier whose record
 * sync failed rewrites the previous durable seq without a sync (best
 * effort), so the file never names a barrier that was reported failed. */
static int put_sync_record_put(struct put_sync_root *r, uint64_t seq, int clean, int sync)
{
    uint8_t rec[PUT_SYNC_RECORD_LEN]={0};
    if(!r->verifier || !r->root_count)return EFS_ERR_IO;
    memcpy(rec,"EFSDUR04",8);
    efs_put_epoch_write(rec+8,r->boot);efs_put_epoch_write(rec+16,clean);
    efs_put_epoch_write(rec+32,put_sync_wall_ns());
    efs_put_epoch_write(rec+40,r->verifier);efs_put_epoch_write(rec+48,r->root_count);
    pthread_mutex_lock(&r->rec_mu);
    /* ring_n and ring_ok change together under rec_mu (recovered, void), so
     * a record never pairs a voided ring with ring_ok=1. Entries never change. */
    if(seq==PUT_SYNC_KEEP_SEQ)seq=r->rec_seq;
    efs_put_epoch_write(rec+24,seq);
    uint32_t n=r->ring_n;
    efs_put_epoch_write(rec+56,(uint64_t)r->ring_ok);
    efs_put_epoch_write(rec+64,n);
    for(uint32_t i=0;i<n;i++) {
        efs_put_epoch_write(rec+72+16*i,r->ring[i].verifier);
        efs_put_epoch_write(rec+80+16*i,r->ring[i].position);
    }
    efs_put_epoch_write(rec+184,r->index);
    efs_put_epoch_write(rec+192,r->finds?__atomic_load_n(r->finds,__ATOMIC_ACQUIRE):0);
    efs_put_epoch_write(rec+200,efs_crc32(rec,200));
    ssize_t w;
    do { w = pwrite(r->record_fd, rec, sizeof(rec), 0); } while (w < 0 && errno == EINTR);
    int rc = w != (ssize_t)sizeof(rec);
    if (!rc)
        r->rec_seq = seq;
    if (!rc && sync)
        do { rc = fdatasync(r->record_fd); } while (rc < 0 && errno == EINTR);
    pthread_mutex_unlock(&r->rec_mu);
    return rc ? EFS_ERR_IO : EFS_OK;
}

static int put_sync_record_write(struct put_sync_root *r, uint64_t seq, int clean)
{
    return put_sync_record_put(r, seq, clean, 1);
}

/* A record changes length at a take-over, and at the restore after a refused one; an overwrite cannot do that in one
 * piece, and a power cut would leave neither. Such a record is written beside and renamed over. */
#define PUT_SYNC_RECORD_NEW PUT_SYNC_RECORD ".new"
static int put_sync_record_beside(struct put_sync_root *r)
{
    char path[EFS_MAX_PATH + 32];
    snprintf(path, sizeof(path), "%s/%s", r->root, PUT_SYNC_RECORD_NEW);
    int fd = open(path, O_RDWR | O_CREAT | O_TRUNC | O_CLOEXEC, 0644);
    if (fd < 0)
        return EFS_ERR_IO;
    close(r->record_fd);
    r->record_fd = fd;
    return EFS_OK;
}

/* Name the durable record written beside. */
static int put_sync_record_over(struct put_sync_root *r)
{
    char from[EFS_MAX_PATH + 32], to[EFS_MAX_PATH + 32];
    snprintf(from, sizeof(from), "%s/%s", r->root, PUT_SYNC_RECORD_NEW);
    snprintf(to, sizeof(to), "%s/%s", r->root, PUT_SYNC_RECORD);
    if (rename(from, to))
        return EFS_ERR_IO;
    int rc;
    do { rc = fsync(r->fd); } while (rc < 0 && errno == EINTR);
    return rc ? EFS_ERR_IO : EFS_OK;
}

static int put_sync_reuse_epoch(struct efsd_server *s,uint64_t *epoch)
{
    uint64_t saved=0,finds=0;int reusable=s->storage_path_count>0;
    *epoch=0;
    if(s->storage_path_count>EFS_MAX_STORAGE_PATHS)return EFS_ERR_INVAL;
    for(uint32_t i=0;i<s->storage_path_count;i++) {
        char path[EFS_MAX_PATH+32];
        snprintf(path,sizeof(path),"%s/%s",s->storage_paths[i],PUT_SYNC_RECORD);
        int fd=open(path,O_RDONLY|O_CLOEXEC);
        if(fd<0){if(errno==ENOENT){reusable=0;continue;}return EFS_ERR_IO;}
        struct put_sync_record rec;char magic[9]={0};int rc=put_sync_record_read(fd,&rec);
        if(rc && pread(fd,magic,8,0)!=8)memset(magic,0,sizeof(magic));
        close(fd);
        if(rc) {
            /* sync: startup, before the reporter exists */
            fprintf(stderr,"store: %s is not a valid EFSDUR04 durability record (starts \"%.8s\"); this build "
                    "reads no store older than 1.0.1; refusing startup, the record was not changed\n",path,magic);
            return rc;
        }
        if(rec.old)s->put_record_old=1;
        if(rec.old || !rec.clean || !rec.verifier || rec.roots!=s->storage_path_count)reusable=0;
        if(saved && saved!=rec.verifier)reusable=0;
        if(!saved)saved=rec.verifier;
        if(finds<rec.finds)finds=rec.finds;
    }
    if(reusable){*epoch=saved;s->put_lost_finds=finds;} /* K490: the count lives as long as the verifier */
    return EFS_OK;
}

/* One barrier for everything acknowledged before it started. Called by the
 * syncer only, with mu held; drops mu during I/O. */
static void put_sync_barrier_locked(struct put_sync_root *r)
{
    uint64_t target = r->seq;
    /* K110: after a failed barrier in this boot nothing later may be named.
     * Linux reports a writeback error once, so a later syncfs can succeed
     * although pages of the failed one were dropped. */
    int tainted = r->error;
    r->inflight_bytes = r->cur_bytes;
    r->inflight_frags = r->cur_frags;
    r->inflight_first_ns = r->cur_first_ns;
    r->cur_bytes = r->cur_frags = r->cur_first_ns = 0;
    r->seq++;
    r->want_now = 0;
    pthread_mutex_unlock(&r->mu);
    uint64_t t0 = put_sync_now_ns();
    int rc = syncfs(r->fd) == 0 ? EFS_OK : EFS_ERR_IO;
    if (rc == EFS_OK && !tainted) {
        rc = put_sync_record_write(r, target, 0);
        if (rc != EFS_OK) /* the record must not name a barrier that failed */
            (void)put_sync_record_put(r, r->durable_seq, 0, 0);
    }
    uint64_t t1 = put_sync_now_ns();
    pthread_mutex_lock(&r->mu);
    r->barriers++;
    r->last_barrier_ns = t1;
    r->last_barrier_us = (t1 - t0) / 1000;
    if (rc == EFS_OK) {
        if (!tainted)
            r->durable_seq = target;
        r->synced_bytes += r->inflight_bytes;
        r->retry_delay_ns = r->retry_at_ns = 0;
    } else {
        /* Durability of these writes is unknown: keep counting them as
         * unsynced and stop acknowledging asynchronously. */
        r->failures++;
        r->retry_delay_ns = !r->retry_delay_ns ? PUT_SYNC_BACKOFF_MIN_NS
            : r->retry_delay_ns * 2 > PUT_SYNC_BACKOFF_MAX_NS ? PUT_SYNC_BACKOFF_MAX_NS
            : r->retry_delay_ns * 2;
        r->retry_at_ns = t1 + r->retry_delay_ns;
        if (!r->error) {
            efs_telemetry_log(0, "store: put sync root=%s barrier failed seq=%llu; "
                    "COMMIT and fsync return EIO until restart\n",
                    r->root, (unsigned long long)target);
            r->fail_log_ns = t1;
            r->fail_unlogged = 0;
        } else if (t1 - r->fail_log_ns >= PUT_SYNC_FAIL_LOG_NS) {
            efs_telemetry_log(0, "store: put sync root=%s barrier still failing "
                    "(%llu more attempts, retry every %llu ms)\n", r->root,
                    (unsigned long long)r->fail_unlogged,
                    (unsigned long long)(r->retry_delay_ns / 1000000));
            r->fail_log_ns = t1;
            r->fail_unlogged = 0;
        } else
            r->fail_unlogged++;
        r->error = 1;
        r->cur_bytes += r->inflight_bytes;
        r->cur_frags += r->inflight_frags;
        if (r->inflight_first_ns && (!r->cur_first_ns || r->inflight_first_ns < r->cur_first_ns))
            r->cur_first_ns = r->inflight_first_ns;
    }
    r->inflight_bytes = r->inflight_frags = r->inflight_first_ns = 0;
    pthread_cond_broadcast(&r->cv);
}

static void *put_sync_thread(void *arg)
{
    struct put_sync_root *r = arg;
    pthread_mutex_lock(&r->mu);
    for (;;) {
        uint64_t now = put_sync_now_ns();
        int due = r->cur_frags &&
                  (r->want_now || r->cur_bytes >= put_sync_window_bytes ||
                   now - r->cur_first_ns >= put_sync_window_ms * 1000000ull);
        if (due && now >= r->retry_at_ns) {
            put_sync_barrier_locked(r);
            continue;
        }
        if (r->want_now && !r->cur_frags) {
            r->want_now = 0; /* nothing open; waiters are already covered */
            pthread_cond_broadcast(&r->cv);
        }
        if (r->stop)
            break;
        struct timespec until;
        clock_gettime(CLOCK_REALTIME, &until);
        uint64_t age = now - r->cur_first_ns, win = put_sync_window_ms * 1000000ull;
        uint64_t wait_ns = !r->cur_frags ? 1000000000ull : age < win ? win - age : 0;
        if (r->cur_frags && r->retry_at_ns > now && r->retry_at_ns - now > wait_ns)
            wait_ns = r->retry_at_ns - now; /* back-off after a failed barrier */
        until.tv_sec += (time_t)(wait_ns / 1000000000ull);
        until.tv_nsec += (long)(wait_ns % 1000000000ull);
        if (until.tv_nsec >= 1000000000L) { until.tv_sec++; until.tv_nsec -= 1000000000L; }
        pthread_cond_timedwait(&r->cv, &r->mu, &until);
    }
    pthread_mutex_unlock(&r->mu);
    return NULL;
}

/* Count an acknowledged-but-unsynced fragment. Waits only while the root
 * holds more than twice the byte window (bounded exposure). */
static int put_sync_note(struct put_sync_root *r, uint64_t bytes)
{
    pthread_mutex_lock(&r->mu);
    if (r->holds_clean) { /* a write ahead of the serving call: the clean mark goes first */
        if (put_sync_record_put(r, PUT_SYNC_KEEP_SEQ, 0, 1) != EFS_OK) {
            r->error = 1; /* the mark stands: this write is not acknowledged */
            pthread_mutex_unlock(&r->mu);
            return EFS_ERR_IO;
        }
        r->holds_clean = 0;
    }
    if (!r->cur_frags)
        r->cur_first_ns = put_sync_now_ns();
    r->cur_bytes += bytes;
    r->cur_frags++;
    r->acked_bytes += bytes;
    if (r->cur_bytes >= put_sync_window_bytes)
        pthread_cond_broadcast(&r->cv);
    while (r->cur_bytes + r->inflight_bytes > 2 * put_sync_window_bytes &&
           !r->stop && !(r->error && !r->inflight_frags))
        pthread_cond_wait(&r->cv, &r->mu);
    pthread_mutex_unlock(&r->mu);
    return EFS_OK;
}

/* Ask for a barrier over everything acknowledged before now; returns the seq
 * whose durability covers it (put_sync_note counts a fragment before its ACK). */
static uint64_t put_sync_commit_ask(struct put_sync_root *r)
{
    pthread_mutex_lock(&r->mu);
    uint64_t want = r->cur_frags ? r->seq
                  : r->inflight_frags ? r->seq - 1 : r->durable_seq;
    if (r->cur_frags) {
        r->want_now = 1;
        pthread_cond_broadcast(&r->cv);
    }
    pthread_mutex_unlock(&r->mu);
    return want;
}

static int put_sync_commit_wait(struct put_sync_root *r, uint64_t want)
{
    pthread_mutex_lock(&r->mu);
    while (r->durable_seq < want && !r->error && !r->stop)
        pthread_cond_wait(&r->cv, &r->mu);
    int rc = r->durable_seq >= want && !r->error && !r->recovery_uncertain ? EFS_OK : EFS_ERR_IO;
    pthread_mutex_unlock(&r->mu);
    return rc;
}

/* Wait until everything acknowledged before this call is durable. */
static int put_sync_commit_root(struct put_sync_root *r)
{
    return put_sync_commit_wait(r, put_sync_commit_ask(r));
}

/* Attach one root. Reads the previous record and starts a new boot; an
 * unclean previous stop leaves the root fenced until verified recovery. */
static void put_sync_attach(struct put_sync_root *r, const char *root,
                            uint64_t verifier, uint32_t roots, uint32_t index)
{
    snprintf(r->root, sizeof(r->root), "%s", root);
    pthread_mutex_init(&r->mu, NULL);
    pthread_mutex_init(&r->rec_mu, NULL);
    pthread_cond_init(&r->cv, NULL);
    r->fd = open(root, O_RDONLY | O_DIRECTORY | O_CLOEXEC);
    struct statfs fs;
    if (r->fd < 0 || fstatfs(r->fd, &fs) != 0) {
        if (r->fd >= 0) close(r->fd);
        r->fd = -1;
        return;
    }
    char path[EFS_MAX_PATH + 32];
    snprintf(path, sizeof(path), "%s/%s", root, PUT_SYNC_RECORD);
    int existed = access(path, F_OK) == 0;
    r->record_fd = open(path, O_RDWR | O_CREAT | O_CLOEXEC, 0644);
    if (r->record_fd < 0) {
        close(r->fd);
        r->fd = -1;
        return;
    }
    struct put_sync_record previous={.clean=1};
    r->prev_existed=existed;
    if (existed) {
        ssize_t n;
        do { n=pread(r->record_fd,r->prev_record,sizeof(r->prev_record),0); } while(n<0 && errno==EINTR);
        r->prev_record_ok = n==PUT_SYNC_RECORD_LEN || n==PUT_SYNC_RECORD_101_LEN;
        r->prev_record_len = r->prev_record_ok ? (uint32_t)n : 0;
    }
    if (existed && put_sync_record_read(r->record_fd,&previous)!=EFS_OK) {
        /* sync: startup, before the reporter exists */
        fprintf(stderr, "store: invalid durability record root=%s; refusing startup\n", root);
        close(r->record_fd); close(r->fd); r->fd = -1; return;
    }
    r->prev_clean = !existed || previous.clean;
    r->recovery_uncertain = !r->prev_clean;
    /* Keep clean=0 until verified recovery, including across later orderly
     * shutdowns: only recovery can prove what an unclean stop lost. */
    r->boot = previous.boot + 1;
    r->verifier=verifier;r->root_count=roots;r->index=index;
    /* K110: the previous incarnation's last completed barrier, newest
     * first, then what it already held if its own recovery validated it. A
     * retained verifier (clean stop) inherits the ring unchanged. */
    r->ring_ok = 1;
    /* A history belongs to the store layout that wrote it: another root count
     * or position in the storage list could attribute a barrier to a root it
     * never covered, so it is not inherited. */
    int same_layout = existed && previous.roots == roots && previous.index == index;
    if (same_layout && (!previous.clean || previous.verifier != verifier)) {
        uint64_t pos = efs_put_pos(previous.boot, previous.seq);
        if (previous.verifier && pos) {
            r->ring[0].verifier = previous.verifier;
            r->ring[0].position = pos;
            r->ring_n = 1;
        }
        for (uint32_t i = 0; previous.ring_ok && i < previous.ring_n &&
                             r->ring_n < EFS_DATA_COMMIT_RING; i++)
            r->ring[r->ring_n++] = (struct put_sync_ring){previous.ring[i].verifier,
                                                          previous.ring[i].position};
        r->ring_ok = previous.clean;
        r->covered_until_ns = previous.time_ns;
    } else if (same_layout && previous.ring_ok) {
        for (uint32_t i = 0; i < previous.ring_n; i++)
            r->ring[r->ring_n++] = (struct put_sync_ring){previous.ring[i].verifier,
                                                          previous.ring[i].position};
    }
    r->seq = 1;
    r->durable_seq = 0;
    /* Nothing is written before serving, so a cut in the first start of a clean 1.0.1 root must not fence it. */
    r->holds_clean = previous.old && previous.clean && !put_sync_serving;
    if ((previous.old && put_sync_record_beside(r) != EFS_OK) || put_sync_record_write(r, 0, r->holds_clean) != EFS_OK ||
        (previous.old && put_sync_record_over(r) != EFS_OK)) {
        close(r->record_fd);
        close(r->fd);
        r->fd = -1;
        return;
    }
    if (!existed) {
        int rc;
        do { rc = fsync(r->fd); } while (rc < 0 && errno == EINTR);
        if (rc) {
            close(r->record_fd); close(r->fd); r->fd = -1; return;
        }
    }
    if (!r->prev_clean)
        /* sync: startup, before the reporter exists */
        fprintf(stderr, "store: root=%s recovery uncertain (unclean stop after boot=%u "
                "durable seq=%llu); COMMIT returns EIO until verified recovery\n",
                root, previous.boot, (unsigned long long)previous.seq);
    r->thread_started = pthread_create(&r->thread, NULL, put_sync_thread, r) == 0;
    if (!r->thread_started) {
        close(r->record_fd);
        close(r->fd);
        r->fd = -1;
        return;
    }
    /* sync: startup, before the reporter exists */
    fprintf(stderr, "store: put sync root=%s async boot=%u window_ms=%llu window_bytes=%llu fs=%s\n",
            root, r->boot, (unsigned long long)put_sync_window_ms,
            (unsigned long long)put_sync_window_bytes,
            (unsigned long)fs.f_type == XFS_SUPER_MAGIC_ ? "xfs" : "other");
}

static struct put_sync_root *put_sync_root_for(struct efsd_server *s, const char *path)
{
    if (!s)
        return NULL;
    char root[EFS_MAX_PATH] = {0};
    int idx = fragment_root_lookup(s, path, root);
    if (idx < 0)
        return NULL;
    pthread_mutex_lock(&put_sync_mu);
    if (!put_sync_state[idx]) {
        put_sync_roots[idx].finds = &s->put_lost_finds;
        put_sync_attach(&put_sync_roots[idx], root, s->put_boot_epoch, s->storage_path_count, (uint32_t)idx);
        put_sync_state[idx] = put_sync_roots[idx].fd >= 0 ? 1 : -1;
        if (put_sync_state[idx] < 0)
            /* sync: startup, before the reporter exists */
            fprintf(stderr, "store: put sync root=%s cannot attach (epoch record "
                    "unavailable)\n", root);
    }
    struct put_sync_root *r = put_sync_state[idx] > 0 ? &put_sync_roots[idx] : NULL;
    pthread_mutex_unlock(&put_sync_mu);
    return r;
}

/* Attach every root at startup so an unclean previous stop is detected and
 * reported before the first PUT. A root that cannot attach stops startup:
 * there is no other data PUT mode to fall back to. */
int server_put_sync_init(struct efsd_server *s)
{
    if (!s) return EFS_ERR_INVAL;
    int fd = open("/dev/urandom", O_RDONLY | O_CLOEXEC);
    if (fd < 0) return EFS_ERR_IO;
    ssize_t n;
    do { n = read(fd, &s->put_boot_epoch, sizeof(s->put_boot_epoch)); } while (n < 0 && errno == EINTR);
    close(fd);
    if (n != sizeof(s->put_boot_epoch) || !s->put_boot_epoch) return EFS_ERR_IO;
    uint64_t retained=0;
    int rc=put_sync_reuse_epoch(s,&retained);
    if(rc!=EFS_OK)return rc;
    if(retained)s->put_boot_epoch=retained;
    for (uint32_t i = 0; i < s->storage_path_count && i < EFS_MAX_STORAGE_PATHS; ++i) {
        char probe[EFS_MAX_PATH + 16];
        snprintf(probe, sizeof(probe), "%s/data/x", s->storage_paths[i]);
        if (!put_sync_root_for(s, probe))
            return EFS_ERR_IO;
    }
    return EFS_OK;
}

int server_put_sync_commit(struct efsd_server *s, uint32_t *roots)
{
    (void)s;
    int rc = EFS_OK;
    uint32_t n = 0;
    int on[EFS_MAX_STORAGE_PATHS];
    uint64_t want[EFS_MAX_STORAGE_PATHS];
    /* Ask every root first: their syncers run at once, so N roots cost the
     * slowest barrier, not the sum. */
    for (uint32_t i = 0; i < EFS_MAX_STORAGE_PATHS; ++i) {
        pthread_mutex_lock(&put_sync_mu);
        on[i] = put_sync_state[i] > 0;
        pthread_mutex_unlock(&put_sync_mu);
        if (!on[i])
            continue;
        n++;
        want[i] = put_sync_commit_ask(&put_sync_roots[i]);
    }
    for (uint32_t i = 0; i < EFS_MAX_STORAGE_PATHS; ++i)
        if (on[i] && put_sync_commit_wait(&put_sync_roots[i], want[i]) != EFS_OK)
            rc = EFS_ERR_IO;
    if (roots)
        *roots = n;
    return rc;
}

/* K110: the position a fragment just stored on `root` is acknowledged at:
 * this boot and the root's open epoch, which is not earlier than the epoch
 * the fragment joined. 0 when the root has no barrier (fail closed). */
uint64_t server_put_sync_position(struct efsd_server *s, uint8_t root)
{
    if (!s || root >= s->storage_path_count || root >= EFS_MAX_STORAGE_PATHS)
        return 0;
    pthread_mutex_lock(&put_sync_mu);
    int on = put_sync_state[root] > 0;
    pthread_mutex_unlock(&put_sync_mu);
    if (!on)
        return 0;
    struct put_sync_root *r = &put_sync_roots[root];
    pthread_mutex_lock(&r->mu);
    uint64_t pos = efs_put_pos(r->boot, r->seq);
    pthread_mutex_unlock(&r->mu);
    return efs_put_ack_make(root, pos);
}

/* K110: every validated predecessor barrier, for the COMMIT reply. A root
 * still fenced or whose history recovery could not validate adds nothing. */
uint32_t server_put_sync_history(struct efs_data_commit_history *out)
{
    uint32_t n = 0;
    for (uint32_t i = 0; i < EFS_MAX_STORAGE_PATHS; ++i) {
        pthread_mutex_lock(&put_sync_mu);
        int on = put_sync_state[i] > 0;
        pthread_mutex_unlock(&put_sync_mu);
        if (!on)
            continue;
        struct put_sync_root *r = &put_sync_roots[i];
        pthread_mutex_lock(&r->mu);
        if (r->ring_ok && !r->recovery_uncertain && !r->error)
            for (uint32_t k = 0; k < r->ring_n; k++)
                out[n++] = (struct efs_data_commit_history){
                    .verifier = r->ring[k].verifier, .position = r->ring[k].position, .root = i};
        pthread_mutex_unlock(&r->mu);
    }
    return n;
}

/* K37: a member whose recovery after an unclean stop is uncertain gives no
 * evidence about its segment fragments (verified recovery, K36, may still
 * drop some); the segment audit waits until every root is settled. */
int server_put_sync_settled(void)
{
    int settled = 1;
    for (uint32_t i = 0; i < EFS_MAX_STORAGE_PATHS; ++i) {
        pthread_mutex_lock(&put_sync_mu);
        int on = put_sync_state[i] > 0;
        pthread_mutex_unlock(&put_sync_mu);
        if (!on)
            continue;
        pthread_mutex_lock(&put_sync_roots[i].mu);
        if (put_sync_roots[i].recovery_uncertain)
            settled = 0;
        pthread_mutex_unlock(&put_sync_roots[i].mu);
    }
    return settled;
}

void server_put_sync_stats(struct efsd_server *s, struct efs_msg_sync_stats_reply *out)
{
    memset(out, 0, sizeof(*out));
    out->sync_window_ms = (uint32_t)put_sync_window_ms;
    out->sync_window_bytes = put_sync_window_bytes;
    uint64_t now = put_sync_now_ns();
    for (uint32_t i = 0; s && i < s->storage_path_count && i < EFS_MAX_STORAGE_PATHS &&
                         out->count < EFS_SYNC_STATS_ROOTS; ++i) {
        struct efs_sync_root_stats *o = &out->roots[out->count++];
        snprintf(o->root, sizeof(o->root), "%s", s->storage_paths[i]);
        pthread_mutex_lock(&put_sync_mu);
        int st = put_sync_state[i];
        pthread_mutex_unlock(&put_sync_mu);
        if (st <= 0) {
            o->mode = 0;
            continue;
        }
        struct put_sync_root *r = &put_sync_roots[i];
        pthread_mutex_lock(&r->mu);
        o->mode = 2;
        o->error = (uint32_t)(r->error || r->recovery_uncertain);
        o->uncertain = (uint32_t)r->recovery_uncertain;
        o->unsynced_bytes = r->cur_bytes + r->inflight_bytes;
        o->unsynced_fragments = r->cur_frags + r->inflight_frags;
        uint64_t first = r->inflight_first_ns ? r->inflight_first_ns : r->cur_first_ns;
        o->oldest_unsynced_ms = first ? (now - first) / 1000000 : 0;
        o->acked_bytes = r->acked_bytes;
        o->synced_bytes = r->synced_bytes;
        o->boot = r->boot;
        o->prev_clean = r->prev_clean;
        o->current_seq = r->seq;
        o->durable_seq = r->durable_seq;
        o->barriers = r->barriers;
        o->barrier_failures = r->failures;
        o->last_barrier_ms_ago = r->last_barrier_ns ? (now - r->last_barrier_ns) / 1000000 : 0;
        o->last_barrier_us = r->last_barrier_us;
        pthread_mutex_unlock(&r->mu);
    }
}

/* From here PUTs may be acknowledged; an exit can no longer prove that
 * this boot changed nothing, so put_sync_abandon becomes a no-op. A root that
 * still carries its clean mark loses it here, durably, or nothing is served. */
int server_put_sync_serving(void)
{
    int rc = EFS_OK;
    pthread_mutex_lock(&put_sync_mu);
    for (uint32_t i = 0; i < EFS_MAX_STORAGE_PATHS && rc == EFS_OK; ++i)
        if (put_sync_state[i] > 0 && put_sync_roots[i].holds_clean)
            if ((rc = put_sync_record_put(&put_sync_roots[i], PUT_SYNC_KEEP_SEQ, 0, 1)) == EFS_OK)
                put_sync_roots[i].holds_clean = 0;
    if (rc == EFS_OK)
        put_sync_serving = 1;
    pthread_mutex_unlock(&put_sync_mu);
    return rc;
}

/* Startup refused after the roots were attached (quota, listen, join...).
 * Attach already rewrote each record as this boot, unclean; left so, the
 * next start would fence every root (recovery uncertain, COMMIT EIO) for a
 * boot that wrote nothing. Before serving, no PUT can have been accepted:
 * restore each untouched root's previous record verbatim (or remove a
 * record this boot created). A crash runs no exit handler and stays
 * unclean; a boot that acknowledged any PUT is never restored. */
void server_put_sync_abandon(void)
{
    pthread_mutex_lock(&put_sync_mu);
    int skip = put_sync_serving || put_sync_stopped;
    put_sync_stopped = 1;
    pthread_mutex_unlock(&put_sync_mu);
    if (skip)
        return;
    for (uint32_t i = 0; i < EFS_MAX_STORAGE_PATHS; ++i) {
        if (put_sync_state[i] <= 0)
            continue;
        struct put_sync_root *r = &put_sync_roots[i];
        pthread_mutex_lock(&r->mu);
        int touched = r->acked_bytes || r->cur_frags || r->inflight_frags ||
                      r->durable_seq;
        r->stop = 1;
        pthread_cond_broadcast(&r->cv);
        pthread_mutex_unlock(&r->mu);
        if (r->thread_started)
            pthread_join(r->thread, NULL);
        if (touched || (r->prev_existed && !r->prev_record_ok))
            continue;
        int ok;
        if (r->prev_existed) {
            int old = r->prev_record_len == PUT_SYNC_RECORD_101_LEN;
            ssize_t w = -1;
            int rc = -1;
            if (!old || put_sync_record_beside(r) == EFS_OK) {
                do { w = pwrite(r->record_fd, r->prev_record, r->prev_record_len, 0); }
                while (w < 0 && errno == EINTR);
                do { rc = fdatasync(r->record_fd); } while (rc < 0 && errno == EINTR);
            }
            ok = w == (ssize_t)r->prev_record_len && !rc && (!old || put_sync_record_over(r) == EFS_OK);
        } else {
            char path[EFS_MAX_PATH + 32];
            snprintf(path, sizeof(path), "%s/%s", r->root, PUT_SYNC_RECORD);
            int rc;
            ok = !unlink(path);
            do { rc = fsync(r->fd); } while (rc < 0 && errno == EINTR);
            ok = ok && !rc;
        }
        /* sync: startup, before the reporter exists */
        fprintf(stderr, "store: put sync root=%s startup abandoned before serving; "
                "previous durability record %s\n", r->root,
                ok ? (r->prev_existed ? "restored" : "removed") : "NOT restored");
    }
}

/* Final barrier, then mark every async root clean. */
int server_put_sync_stop(struct efsd_server *s)
{
    (void)s;
    int all_clean = 1;
    pthread_mutex_lock(&put_sync_mu);
    put_sync_stopped = 1;
    pthread_mutex_unlock(&put_sync_mu);
    for (uint32_t i = 0; i < EFS_MAX_STORAGE_PATHS; ++i) {
        pthread_mutex_lock(&put_sync_mu);
        int on = put_sync_state[i] > 0;
        pthread_mutex_unlock(&put_sync_mu);
        if (!on)
            continue;
        struct put_sync_root *r = &put_sync_roots[i];
        int ok = put_sync_commit_root(r) == EFS_OK;
        pthread_mutex_lock(&r->mu);
        r->stop = 1;
        pthread_cond_broadcast(&r->cv);
        pthread_mutex_unlock(&r->mu);
        if (r->thread_started)
            pthread_join(r->thread, NULL);
        int clean = ok && !r->error &&
                    syncfs(r->fd) == 0 &&
                    put_sync_record_write(r, r->durable_seq, 1) == EFS_OK;
        efs_telemetry_log(0, "store: put sync root=%s stopped %s durable_seq=%llu\n", r->root,
                clean ? "clean" : r->recovery_uncertain && !r->error
                    ? "UNCLEAN (recovery not verified)" : "UNCLEAN (barrier failed)",
                (unsigned long long)r->durable_seq);
        if (!clean)
            all_clean = 0;
    }
#if EFS_FAULTS
    efs_telemetry_log(0, "store: fragment writes=%llu bounce_copies=%llu (source not 4 KiB aligned)\n",
            (unsigned long long)__atomic_load_n(&g_frag_writes, __ATOMIC_RELAXED),
            (unsigned long long)__atomic_load_n(&g_frag_bounced, __ATOMIC_RELAXED));
#endif
    return all_clean ? 0 : -1;
}

/* ---- K36 verified recovery: the store side (recovery.c drives it) ---- */

int server_put_sync_uncertain(void)
{
    int any = 0;
    for (uint32_t i = 0; i < EFS_MAX_STORAGE_PATHS; ++i) {
        pthread_mutex_lock(&put_sync_mu);
        int on = put_sync_state[i] > 0;
        pthread_mutex_unlock(&put_sync_mu);
        if (!on)
            continue;
        pthread_mutex_lock(&put_sync_roots[i].mu);
        any |= put_sync_roots[i].recovery_uncertain;
        pthread_mutex_unlock(&put_sync_roots[i].mu);
    }
    return any;
}

/* The boot counter: every attached root's record, read back from disk,
 * names this boot (previous + 1) as running (clean=0) under this process's
 * verifier and root count. A record that does not prove that fails. */
int server_put_sync_identity(struct efsd_server *s, char *why, size_t n)
{
    uint32_t attached = 0;
    for (uint32_t i = 0; i < EFS_MAX_STORAGE_PATHS; ++i) {
        pthread_mutex_lock(&put_sync_mu);
        int st = put_sync_state[i];
        pthread_mutex_unlock(&put_sync_mu);
        if (st <= 0)
            continue;
        struct put_sync_root *r = &put_sync_roots[i];
        struct put_sync_record rec;
        int rc = EFS_ERR_IO;
        attached++;
        /* A barrier rewrites the record in place (pwrite, mu dropped): a
         * read racing it can see a torn copy. Only a stable bad read fails. */
        for (int k = 0; k < 20 && rc != EFS_OK; k++) {
            if (k)
                usleep(10000);
            rc = put_sync_record_read(r->record_fd, &rec);
        }
        if (rc != EFS_OK) {
            snprintf(why, n, "durability record of %s unreadable", r->root);
            return EFS_ERR_IO;
        }
        if (rec.boot != r->boot || rec.clean || rec.verifier != r->verifier ||
            rec.roots != r->root_count) {
            snprintf(why, n, "durability record of %s names boot=%u clean=%u, this boot is %u",
                     r->root, rec.boot, rec.clean, r->boot);
            return EFS_ERR_STALE;
        }
    }
    if (!s || attached != s->storage_path_count) {
        snprintf(why, n, "%u of %u roots attached", attached, s ? s->storage_path_count : 0);
        return EFS_ERR_IO;
    }
    return EFS_OK;
}

/* K110: a file the history covered is gone or unprovable, so the root's
 * predecessor barriers prove nothing about it: forget the ring now, in
 * memory and on disk. Also after the fence cleared. K328: EFS_ERR_IO when
 * the record could not be written; the caller must then keep the file, or
 * write no mark. The root's error stays set (COMMIT EIO) until restart. */
static int put_sync_void(struct put_sync_root *r, const char *why, int always)
{
    pthread_mutex_lock(&r->mu);
    pthread_mutex_lock(&r->rec_mu);
    uint32_t had = r->ring_n;
    r->ring_n = 0;
    pthread_mutex_unlock(&r->rec_mu);
    /* After a failed write the disk may still hold a ring memory dropped. */
    int stale = had || r->error;
    int say = had || (always && !r->void_logged);
    if (always)
        r->void_logged = 1;
    pthread_mutex_unlock(&r->mu);
    if (say)
        efs_telemetry_log(0, "store: put sync root=%s barrier history forgotten (%u entries): %s\n",
                r->root, had, why);
    /* Retrying is sound only because the whole record is rewritten with
     * pwrite: a bare fdatasync retried after an error can report success. */
    if (!stale || put_sync_record_put(r, PUT_SYNC_KEEP_SEQ, 0, 1) == EFS_OK)
        return EFS_OK;
    pthread_mutex_lock(&r->mu);
    r->error = 1;
    pthread_cond_broadcast(&r->cv);
    pthread_mutex_unlock(&r->mu);
    efs_telemetry_log(0, "store: put sync root=%s cannot write the forgotten barrier history; "
            "COMMIT and fsync return EIO until restart\n", r->root);
    return EFS_ERR_IO;
}

/* A covered file whose root cannot be told, or a published fragment lost
 * that no mark explains: every root forgets its history. EFS_ERR_IO when
 * any root's record could not be written (the others are still voided). */
int server_put_sync_void_all(const char *why)
{
    int rc = EFS_OK;
    for (uint32_t i = 0; i < EFS_MAX_STORAGE_PATHS; ++i) {
        pthread_mutex_lock(&put_sync_mu);
        int on = put_sync_state[i] > 0;
        pthread_mutex_unlock(&put_sync_mu);
        if (on && put_sync_void(&put_sync_roots[i], why, 1) != EFS_OK)
            rc = EFS_ERR_IO;
    }
    return rc;
}

/* Verified: clear every root's fence. The record stays clean=0 until an
 * orderly stop proves its final barrier, as for any running boot.
 * K110: the predecessor barrier history is validated only when recovery
 * dropped no file the earlier barriers covered; otherwise it is forgotten
 * (a client then keeps those fragments lost). The verdict is recorded
 * durably before the fence clears, so a kill right after cannot make a
 * later boot trust an unvalidated ring. */
void server_put_sync_recovered(void)
{
    for (uint32_t i = 0; i < EFS_MAX_STORAGE_PATHS; ++i) {
        pthread_mutex_lock(&put_sync_mu);
        int on = put_sync_state[i] > 0;
        pthread_mutex_unlock(&put_sync_mu);
        if (!on)
            continue;
        struct put_sync_root *r = &put_sync_roots[i];
        /* A drop of a covered file voided the ring already (put_sync_void);
         * what is left is validated. Lock order: mu, then rec_mu. */
        pthread_mutex_lock(&r->mu);
        pthread_mutex_lock(&r->rec_mu);
        r->ring_ok = 1;
        pthread_mutex_unlock(&r->rec_mu);
        pthread_mutex_unlock(&r->mu);
        /* Best effort: an unwritten verdict leaves ring_ok=0 on disk, which
         * a later boot discards. KEEP_SEQ: a barrier may have written a
         * higher seq since; the verdict must not lower it. */
        (void)put_sync_record_put(r, PUT_SYNC_KEEP_SEQ, 0, 1);
        pthread_mutex_lock(&r->mu);
        r->recovery_uncertain = 0;
        pthread_mutex_unlock(&r->mu);
    }
}

/* Remove an unprovable fragment file durably. Only the successful unlink
 * owns its physical quota debit; ENOENT is idempotent success, not a second
 * debit of bytes another deleter already accounted for. */
int server_recovery_drop(struct efsd_server *s, const char *path, uint64_t bytes, int charged,
                         struct server_recovery_files *c)
{
    /* K110: a file written before the predecessor's last barrier record is
     * one that barrier may have covered; dropping it voids the history, at
     * once, whether or not the fence has cleared. An unreadable time or an
     * unknown root counts as covered (every root forgets). The file stays
     * until the voided history is on disk (K328). */
    struct stat st;
    char root[EFS_MAX_PATH];
    int idx = s ? fragment_root_lookup(s, path, root) : -1;
    if (idx >= 0 && idx < EFS_MAX_STORAGE_PATHS) {
        struct put_sync_root *r = &put_sync_roots[idx];
        uint64_t mtime = stat(path, &st) ? 0 :
            (uint64_t)st.st_mtim.tv_sec * 1000000000ull + (uint64_t)st.st_mtim.tv_nsec;
        if (!mtime || mtime <= r->covered_until_ns) {
            if (put_sync_void(r, "recovery dropped a file it covered", 0) != EFS_OK)
                return EFS_ERR_IO;
            __atomic_fetch_add(&r->covered_drops, 1, __ATOMIC_RELAXED);
        }
    } else if (server_put_sync_void_all("recovery dropped a file under an unknown root") != EFS_OK)
        return EFS_ERR_IO;
    int removed_here = !unlink(path);
    if (removed_here)
        frag_idx_forget_path(s, path);
    if (!removed_here && errno != ENOENT)
        return EFS_ERR_IO;
    /* Account the physical effect even when the following namespace
     * barrier fails. Return that IO failure unchanged; a retry must fence
     * the absent name, without losing or repeating this debit. Restart
     * inventories the physical files again before admitting writes. */
    if (!removed_here)
        return fragment_parent_sync(s, path);
    __atomic_fetch_add(&c->dropped, 1, __ATOMIC_RELAXED);
    __atomic_fetch_add(&c->bytes_dropped, bytes, __ATOMIC_RELAXED);
    server_disk_freed(s, bytes);
    if (charged) {
        server_quota_freed(s, bytes);
        pthread_mutex_lock(&s->lock);
        struct efs_node *ln = server_local_node(s);
        if (ln)
            ln->used = ln->used >= bytes ? ln->used - bytes : 0;
        pthread_mutex_unlock(&s->lock);
        server_usage_mark_dirty(s);
    }
    efs_telemetry_log(0, "store: recovery dropped %s (%llu bytes)\n", path,
            (unsigned long long)bytes);
    return fragment_parent_sync(s, path);
}

/* Is this verdict a proof the file is not the object (wrong bytes, record or
 * identity)? A read error (EFS_ERR_IO, also an fd or memory shortage) proves
 * nothing either way and never licenses deleting a fragment. */
int server_recovery_unprovable(int rc)
{
    return rc == EFS_ERR_CHECKSUM || rc == EFS_ERR_FRAG_FORMAT || rc == EFS_ERR_FRAG_IDENTITY;
}

/* Read a whole fragment file and prove it: an I25 record naming exactly
 * `want` (its payload length from the file size), BLAKE3(payload) equal to
 * the record's digest and, when `expect` is set, to `expect`. EFS_OK
 * proven, NOT_FOUND absent, CHECKSUM/FRAG_* unprovable (*bytes: its
 * payload, or its size when the size is no fragment size), IO when the
 * file could not be read. */
int server_recovery_prove_file(const char *path, struct efs_frag_ident *want,
                               const uint8_t *expect, uint64_t *bytes)
{
    *bytes = 0;
    int fd = server_frag_open(path, O_RDONLY | O_NOFOLLOW, 0);
    if (fd < 0)
        return errno == ENOENT ? EFS_ERR_NOT_FOUND : EFS_ERR_IO;
    struct stat st;
    uint64_t payload = 0;
    if (fstat(fd, &st) || !S_ISREG(st.st_mode)) {
        close(fd);
        return EFS_ERR_IO;
    }
    *bytes = (uint64_t)st.st_size;
    if (fragment_payload_bytes((uint64_t)st.st_size, &payload) != EFS_OK ||
        payload > (64ull << 20)) {
        close(fd);
        return EFS_ERR_FRAG_FORMAT; /* torn: no fragment has this size */
    }
    *bytes = payload;
    uint8_t *buf = malloc((size_t)st.st_size ? (size_t)st.st_size : 1);
    if (!buf) {
        close(fd);
        return EFS_ERR_NOMEM;
    }
    int rc = server_frag_pread(fd, buf, (size_t)st.st_size, 0) == (ssize_t)st.st_size
                 ? EFS_OK : EFS_ERR_IO;
    close(fd);
    if (rc == EFS_OK) {
        uint8_t digest[EFS_SUM_SIZE], got[EFS_SUM_SIZE];
        const char *field = NULL;
        want->payload_len = (uint32_t)payload;
        rc = efs_frag_record_verify(buf + payload, (size_t)st.st_size - (size_t)payload, want,
                                    digest, &field);
        if (rc == EFS_OK) {
            efs_sum(buf, (size_t)payload, got);
            if (memcmp(got, digest, EFS_SUM_SIZE) ||
                (expect && memcmp(digest, expect, EFS_SUM_SIZE)))
                rc = EFS_ERR_CHECKSUM;
        }
    }
    free(buf);
    return rc;
}

/* One chunk fragment name on one root, under the object lock a PUT holds:
 * proven, absent, or unprovable and dropped. */
static int recovery_chunk_path(struct efsd_server *s, uint32_t root, efs_export_id_t eid,
                               efs_ino_t ino, uint32_t ci, uint32_t fi, uint64_t gen,
                               const uint8_t *expect, struct server_recovery_files *c)
{
    char path[8192];
    struct efs_export ex = {.id = eid};
    uint64_t saved = efs_tls_chunk_gen, bytes = 0;
    efs_tls_chunk_gen = gen;
    fragment_path_at(s, root, &ex, ino, ci, fi, path, sizeof(path));
    struct efs_frag_ident want;
    fragment_ident(&ex, ino, ci, fi, 0, &want);
    efs_tls_chunk_gen = saved;
    pthread_mutex_t *mu = fragment_mutex(eid, ino, ci, fi);
    pthread_mutex_lock(mu);
    int rc = server_recovery_prove_file(path, &want, expect, &bytes);
    if (rc != EFS_ERR_NOT_FOUND)
        __atomic_fetch_add(&c->checked, 1, __ATOMIC_RELAXED);
    if (server_recovery_unprovable(rc)) {
        /* Provably not this object: never served, so drop it. A read error
         * falls through as IO and recovery stays fenced. */
        rc = server_recovery_drop(s, path, bytes, !efs_ino_is_meta_table(ino), c) == EFS_OK
                 ? EFS_ERR_NOT_FOUND : EFS_ERR_IO;
    }
    pthread_mutex_unlock(mu);
    return rc;
}

int server_recovery_fragment_check(struct efsd_server *s, efs_export_id_t eid, efs_ino_t ino,
                                   uint32_t ci, uint32_t fi, uint64_t gen,
                                   const uint8_t expect[EFS_SUM_SIZE],
                                   struct server_recovery_files *c)
{
    uint32_t n = s->storage_path_count ? s->storage_path_count : 1;
    int proven = 0;
    if (!eid || !ino || !gen || fi >= EFS_NUM_FRAGMENTS)
        return EFS_ERR_INVAL;
    for (uint32_t r = 0; r < n; r++) {
        int rc = recovery_chunk_path(s, r, eid, ino, ci, fi, gen, expect, c);
        if (rc == EFS_OK)
            proven = 1;
        else if (rc != EFS_ERR_NOT_FOUND)
            return rc;
    }
    return proven ? EFS_OK : EFS_ERR_NOT_FOUND;
}

struct recovery_walk {
    struct efsd_server *s;
    struct server_recovery_files *c;
    const int *stop;
    uint32_t root;
    int rc;
};

/* exports/<eid>/<s4>/<s3>/<s2>/<s1>/<s0>/<ci/1024>/<ci>.<fi>.<gen>: level
 * 0 is the export directory, levels 1..5 the inode segments, 6 the chunk
 * group, 7 the fragment files. Anything else is counted, never touched. */
static void recovery_walk_dir(struct recovery_walk *w, const char *dir, int level,
                              uint64_t eid, uint64_t ino, uint64_t cdir)
{
    DIR *d = opendir(dir);
    if (!d) {
        if (errno != ENOENT && w->rc == EFS_OK)
            w->rc = EFS_ERR_IO;
        return;
    }
    struct dirent *e;
    while (w->rc == EFS_OK && !__atomic_load_n(w->stop, __ATOMIC_RELAXED) && (e = readdir(d))) {
        if (!strcmp(e->d_name, ".") || !strcmp(e->d_name, ".."))
            continue;
        char path[8192];
        snprintf(path, sizeof(path), "%s/%s", dir, e->d_name);
        uint64_t v = 0;
        if (level == 7) {
            uint32_t ci, fi;
            uint64_t gen;
            if (e->d_type != DT_REG && e->d_type != DT_UNKNOWN) {
                __atomic_fetch_add(&w->c->foreign, 1, __ATOMIC_RELAXED);
                continue;
            }
            if (!recovery_frag_name(e->d_name, &ci, &fi, &gen) || ci >> 10 != cdir) {
                __atomic_fetch_add(&w->c->foreign, 1, __ATOMIC_RELAXED);
                continue;
            }
            int rc = recovery_chunk_path(w->s, w->root, (efs_export_id_t)eid, ino, ci, fi, gen,
                                         NULL, w->c);
            if (rc != EFS_OK && rc != EFS_ERR_NOT_FOUND)
                w->rc = rc;
            continue;
        }
        int ok = level == 0 ? recovery_digits(e->d_name, 10, &v) && v && v <= UINT32_MAX
               : level <= 5 ? strlen(e->d_name) == 4 && recovery_digits(e->d_name, 4, &v)
                            : recovery_digits(e->d_name, 7, &v);
        if (!ok || (e->d_type != DT_DIR && e->d_type != DT_UNKNOWN)) {
            __atomic_fetch_add(&w->c->foreign, 1, __ATOMIC_RELAXED);
            continue;
        }
        if (level == 0)
            recovery_walk_dir(w, path, 1, v, 0, 0);
        else if (level <= 5)
            recovery_walk_dir(w, path, level + 1, eid, ino * 10000u + v, 0);
        else
            recovery_walk_dir(w, path, 7, eid, ino, v);
    }
    closedir(d);
}

int server_recovery_scan_local(struct efsd_server *s, struct server_recovery_files *c,
                               const int *stop)
{
    uint32_t n = s->storage_path_count ? s->storage_path_count : 1;
    for (uint32_t r = 0; r < n; r++) {
        char top[EFS_MAX_PATH + 32];
        struct recovery_walk w = {s, c, stop, r, EFS_OK};
        snprintf(top, sizeof(top), "%s/data/exports", s->storage_paths[r]);
        recovery_walk_dir(&w, top, 0, 0, 0, 0);
        if (w.rc != EFS_OK)
            return w.rc;
        if (__atomic_load_n(stop, __ATOMIC_RELAXED))
            return EFS_ERR_BUSY;
    }
    return server_segment_recovery_scan(s, c, stop);
}
#else
/* Benchmark and storage unit builds attach no durability record. */
int server_put_sync_settled(void)
{
    return 1;
}
#endif

static int finish_fragment_put(struct shard_io_arg *a, int fd, size_t bytes)
{
#ifdef EFS_BENCH_BUILD
    /* Benchmark sync remains opt-in and keeps its existing O_SYNC semantics. */
    return finish_shard_write(fd, bytes, a->sync_write, a->sync_write);
#else
    /* Production PUT ACKs must be durable. O_DIRECT is not a barrier and
     * production does not open O_SYNC, so always establish an explicit file
     * barrier, including same-length writes and checksum tails. */
    if (a->sync_root) {
        /* Acknowledged now; durable at the root's next barrier or when a
         * client COMMIT (fsync) asks for one. */
        int rc = finish_shard_write(fd, bytes, 0, 0);
        if (rc != EFS_OK)
            return rc;
        return put_sync_note(a->sync_root, bytes);
    }
    int rc = finish_shard_write(fd, bytes, 1, 0);
    return rc == EFS_OK ? sync_fragment_parents(a->s, a->path) : rc;
#endif
}

/* Connection and writer threads reuse aligned pages, then release them at
 * thread retirement. Raw __thread pointers leaked on every short TCP session. */
struct shard_io_buffers {
    uint8_t *tail;
    uint8_t *bounce;
    uint32_t bounce_len;
};
static pthread_key_t shard_io_buffers_key;
static pthread_once_t shard_io_buffers_once = PTHREAD_ONCE_INIT;
static int shard_io_buffers_key_error;
static void shard_io_buffers_free(void *value)
{
    struct shard_io_buffers *buffers = value;
    if (!buffers) return;
    free(buffers->tail);
    free(buffers->bounce);
    free(buffers);
}
static void shard_io_buffers_init(void)
{
    shard_io_buffers_key_error = pthread_key_create(&shard_io_buffers_key,
                                                   shard_io_buffers_free);
}
static struct shard_io_buffers *shard_io_buffers_get(void)
{
    if (pthread_once(&shard_io_buffers_once, shard_io_buffers_init) != 0 ||
        shard_io_buffers_key_error) return NULL;
    struct shard_io_buffers *buffers = pthread_getspecific(shard_io_buffers_key);
    if (!buffers) {
        buffers = calloc(1, sizeof(*buffers));
        if (!buffers) return NULL;
        if (pthread_setspecific(shard_io_buffers_key, buffers) != 0) {
            free(buffers);
            return NULL;
        }
    }
    return buffers;
}

static void *shard_io_thread(void *arg)
{
    struct shard_io_arg *a = arg;
    if (a->is_write) {
        int flags = O_WRONLY;
#ifdef EFS_BENCH_BUILD
        if (a->sync_write) flags |= O_SYNC;
#endif
        if (!a->no_create)
            flags |= O_CREAT;
        if (a->excl)
            flags |= O_EXCL;
        int fd = server_frag_open(a->path, flags, 0644);
        if (fd < 0 && errno == EEXIST && a->excl) {
            a->result = EFS_ERR_EXIST; /* caller: overwrite, do not charge */
            return NULL;
        }
        if (fd < 0 && errno == ENOENT && a->no_create) {
            a->result = EFS_ERR_NOT_FOUND; /* caller: charge quota + create */
            return NULL;
        }
        if (fd < 0 && errno == ENOENT) {
            /* Empty-parent pruning can invalidate the thread-local hint.
             * An observed missing pathname requires a real mkdir walk. */
            make_dir_for_file_hint(a->path, 1);
            fd = server_frag_open(a->path, flags, 0644);
        }
        if (fd < 0 && a->excl && up_enabled(a->s) &&
            (errno == EIO || errno == EACCES || errno == EPERM ||
             errno == EROFS || errno == ENOTDIR || errno == ENODEV)) {
            int first_errno = errno;
            uint32_t original = write_root_index(a->s), nroot = a->s->storage_path_count;
            struct frag_idx_entry k;
            if (original < nroot &&
                frag_idx_parse(a->path + strlen(a->s->storage_paths[original]), &k)) {
                root_probe_failed(a->s, original, first_errno);
                __atomic_fetch_or(&up_bad, 1u << original, __ATOMIC_RELEASE);
                struct efs_export ex = {.id = k.eid};
                for (uint32_t step = 1; step < nroot; step++) {
                    uint32_t root = (original + step) % nroot;
                    char candidate[8192];
                    fragment_path_at(a->s, root, &ex, (efs_ino_t)k.ino, k.ci, k.fi,
                                     candidate, sizeof(candidate));
                    if (strlen(candidate) >= sizeof(a->path)) continue;
                    up_note(a->s, k, root);
                    fd = server_frag_open(candidate, flags, 0644);
                    if (fd < 0 && errno == ENOENT) {
                        make_dir_for_file_hint(candidate, 1);
                        fd = server_frag_open(candidate, flags, 0644);
                    }
                    if (fd >= 0) {
                        strcpy(a->path, candidate);
                        efs_tls_write_root = (int)root;
#ifndef EFS_BENCH_BUILD
                        a->sync_root = put_sync_root_for(a->s, a->path);
#endif
                        frag_gc_note_write(&ex, (efs_ino_t)k.ino, k.ci, k.fi, root);
                        frag_loc_note(ex.id, (efs_ino_t)k.ino, k.ci, k.fi, k.gen, root);
                        frag_idx_note(a->s, k, root);
                        break;
                    }
                    if (errno != EEXIST && errno != ENOENT)
                        __atomic_fetch_or(&up_bad, 1u << root, __ATOMIC_RELEASE);
                }
            }
        }
        if (fd < 0) {
            a->result = EFS_ERR_IO;
            return NULL;
        }
        K598_COUNT(g_frag_writes); /* before the paths part */
        size_t written = 0;
        /* Payload padded to 4 KiB, then the record on its own 4 KiB tail
         * page, so one O_DIRECT write carries both. No .sum inode. A short
         * or unaligned payload is zero-padded through the bounce buffer. */
        uint32_t span = (a->len + 4095u) & ~4095u;
        if (span < 4096)
            span = 4096;
        uint32_t alloc = span + (a->rec ? 4096u : 0u);
        uint32_t src = a->src_len && a->src_len < a->len ? a->src_len : a->len;
        /* Zero payloads (store-bench / dd if=/dev/zero): write from a
         * process-wide pre-zeroed O_DIRECT buffer — no per-PUT memset
         * or memcpy of the 64 KiB fragment. */
        int is_zero = !a->rec && (a->len > 0) &&
                      (efs_tls_write_known_zero ||
                       efs_bytes_are_zero(a->buf, src));
        const uint8_t *wbuf;
        if (is_zero) {
            /* Never free after publish: writers may still reference the
             * prior buffer. Grow by replacing the pointer without free. */
            static uint8_t *zero_dio;
            static uint32_t zero_dio_alloc;
            static pthread_mutex_t zero_dio_mu = PTHREAD_MUTEX_INITIALIZER;
            pthread_mutex_lock(&zero_dio_mu);
            if (!zero_dio || zero_dio_alloc < alloc) {
                uint8_t *fresh = NULL;
                if (posix_memalign((void **)&fresh, 4096, alloc) != 0) {
                    pthread_mutex_unlock(&zero_dio_mu);
                    close(fd);
                    a->result = EFS_ERR_NOMEM;
                    return NULL;
                }
                memset(fresh, 0, alloc);
                zero_dio = fresh;
                zero_dio_alloc = alloc;
            }
            wbuf = zero_dio;
            pthread_mutex_unlock(&zero_dio_mu);
        } else if (((uintptr_t)a->buf & 4095u) == 0 && a->len > 0 &&
                   (a->len & 4095u) == 0 && src == a->len) {
            /* Fast path: an RDMA PUT's data lies on a 4096 boundary in its
             * assembly buffer (rdma_message.c), so O_DIRECT writes straight
             * out of it, with no 64 KiB bounce copy per fragment.
             * Only when no pad is needed: the bounce path zero-pads
             * short tails and the on-disk image must not change.
             * With a digest (D20) the 4 KiB tail page is a second
             * iovec from a per-thread aligned page; one writev carries
             * payload + tail. Until Oct 1 the digest forced every
             * fragment through the 64 KiB memcpy below. */
            if (a->rec) {
                struct shard_io_buffers *buffers = shard_io_buffers_get();
                if (!buffers || (!buffers->tail &&
                    posix_memalign((void **)&buffers->tail, 4096, 4096) != 0)) {
                    close(fd);
                    a->result = EFS_ERR_NOMEM;
                    return NULL;
                }
                memcpy(buffers->tail, a->rec, EFS_FRAG_RECORD_BYTES);
                memset(buffers->tail + EFS_FRAG_RECORD_BYTES, 0,
                       4096 - EFS_FRAG_RECORD_BYTES);
                static int once_zc;
                if (!__atomic_load_n(&once_zc, __ATOMIC_RELAXED) &&
                __sync_bool_compare_and_swap(&once_zc, 0, 1))
                    efs_telemetry_log(0, "store: put O_DIRECT zero-copy "
                            "(payload+record writev) len=%u\n", a->len);
                struct iovec iov[2] = {
                    { .iov_base = a->buf, .iov_len = a->len },
                    { .iov_base = buffers->tail, .iov_len = 4096 },
                };
                int rc = writev_all(fd, iov, 2);
                if (rc != 0) {
                    close(fd);
                    a->result = EFS_ERR_IO;
                    return NULL;
                }
                a->result = finish_fragment_put(a, fd, (size_t)a->len + 4096);
                return NULL;
            }
            wbuf = a->buf;
        } else {
            K598_COUNT(g_frag_bounced);
            /* Per-thread O_DIRECT bounce buffer for unaligned sources
             * (TCP receive buffers, short payloads). posix_memalign+free per PUT was pure
             * churn, so the buffer is cached per thread. */
            struct shard_io_buffers *buffers = shard_io_buffers_get();
            if (!buffers) {
                close(fd);
                a->result = EFS_ERR_NOMEM;
                return NULL;
            }
            if (buffers->bounce_len < alloc) {
                free(buffers->bounce);
                buffers->bounce = NULL;
                buffers->bounce_len = 0;
                if (posix_memalign((void **)&buffers->bounce, 4096, alloc) != 0) {
                    close(fd);
                    a->result = EFS_ERR_NOMEM;
                    return NULL;
                }
                buffers->bounce_len = alloc;
            }
            static int once_bounce;
            if (a->rec && !__atomic_load_n(&once_bounce, __ATOMIC_RELAXED) &&
                __sync_bool_compare_and_swap(&once_bounce, 0, 1))
                efs_telemetry_log(0, "store: put O_DIRECT bounce copy "
                        "(buf align=%u len=%u)\n",
                        (unsigned)((uintptr_t)a->buf & 4095u), a->len);
            memcpy(buffers->bounce, a->buf, src);
            memset(buffers->bounce + src, 0, alloc - src);
            if (a->rec)
                memcpy(buffers->bounce + span, a->rec, EFS_FRAG_RECORD_BYTES);
            wbuf = buffers->bounce;
        }
        while (written < alloc) {
            ssize_t n = write(fd, wbuf + written, alloc - written);
            if (n <= 0) {
                close(fd);
                a->result = EFS_ERR_IO;
                return NULL;
            }
            written += (size_t)n;
        }
        a->result = finish_fragment_put(a, fd, written);
    } else {
        uint32_t got = 0;
        a->result = read_file_bytes(a->path, a->buf, a->len, &got,
                                    NULL, NULL);
        if (a->result == EFS_OK && got < a->len)
            memset(a->buf + got, 0, a->len - got);
    }
    return NULL;
}

/* Resolved-location cache for multi-root reads. Adaptive write
 * placement makes the root non-deterministic, so without a hint every GET
 * open()-probes roots×layouts through a deep dir walk — the top server CPU
 * cost at scale. A hit turns the probe into one open; the open itself
 * validates the entry (ENOENT -> reprobe and refill). Caveat: if an
 * overwrite left duplicate fragments on several roots, a cached entry may
 * return a different copy than canonical probe order would (both are
 * checksum-valid generations; the probe order itself is already arbitrary
 * in that case).
 *
 * Process-wide, unlocked. It was per thread, and a GET is served by
 * whichever of the hundreds of conn threads holds the conn, so nearly
 * every GET re-probed (Sep 29 ecopy window on fcstor003: 149 770 openat,
 * 51 130 of them ENOENT, for 845 pread). A torn entry is harmless: a
 * mismatched key misses, a wrong root gets ENOENT from the open and is
 * reprobed. PUT primes it (server_fragment_path). */
/* Sized so a multi-client streaming working set (several thousand
 * fragments) fits; a direct-mapped cache smaller than the cyclical
 * working set thrashes to ~0% hits. */
#define FRAG_LOC_CACHE_SIZE 65536
struct frag_loc {
    efs_export_id_t export_id;
    efs_ino_t ino;
    uint64_t gen;
    uint32_t chunk_index;
    uint32_t fragment_index;
    uint8_t root;
    uint8_t valid;
};
static struct frag_loc frag_loc_cache[FRAG_LOC_CACHE_SIZE];
#define FRAG_LOC_SET(loc, f, v) __atomic_store_n(&(loc)->f, (v), __ATOMIC_RELAXED)
#define FRAG_LOC_GET(loc, f) __atomic_load_n(&(loc)->f, __ATOMIC_RELAXED)

static uint32_t frag_loc_slot(efs_export_id_t export_id, efs_ino_t ino,
                              uint32_t chunk_index, uint32_t fragment_index)
{
    uint64_t h = (uint64_t)ino * 0x9e3779b97f4a7c15ull;
    h ^= (uint64_t)chunk_index * 0xbf58476d1ce4e5b9ull;
    h ^= (uint64_t)fragment_index << 1;
    h ^= (uint64_t)export_id * 0x2545f4914f6cdd1dull;
    h ^= h >> 29;
    return (uint32_t)h & (FRAG_LOC_CACHE_SIZE - 1);
}

static void frag_loc_note(efs_export_id_t export_id, efs_ino_t ino,
                          uint32_t chunk_index, uint32_t fragment_index,
                          uint64_t gen, uint32_t root)
{
    struct frag_loc *loc =
        &frag_loc_cache[frag_loc_slot(export_id, ino, chunk_index,
                                      fragment_index)];

    if (root > 0xff)
        return;
    /* K99: fills and reads race (two writers, or a writer and a GET), so
     * every field is a relaxed atomic. A mix of two fills is only a hint:
     * the reader rechecks the key, a wrong root gets ENOENT and is
     * reprobed, and the read is identity- and digest-verified. */
    FRAG_LOC_SET(loc, valid, 0);
    FRAG_LOC_SET(loc, export_id, export_id);
    FRAG_LOC_SET(loc, ino, ino);
    FRAG_LOC_SET(loc, gen, gen);
    FRAG_LOC_SET(loc, chunk_index, chunk_index);
    FRAG_LOC_SET(loc, fragment_index, fragment_index);
    FRAG_LOC_SET(loc, root, (uint8_t)root);
    FRAG_LOC_SET(loc, valid, 1);
}

/* K355: buckets in which this process saw one fragment written to two roots.
 * Those deletions still visit every root. A collision only causes a full scan. */
static uint64_t frag_gc_duplicates[FRAG_LOC_CACHE_SIZE / 64];

static void frag_gc_note_write(const struct efs_export *ex, efs_ino_t ino, uint32_t chunk_index,
                               uint32_t fragment_index, uint32_t root)
{
    uint32_t slot = frag_loc_slot(ex->id, ino, chunk_index, fragment_index);
    struct frag_loc *loc = &frag_loc_cache[slot];
    if (FRAG_LOC_GET(loc, valid) && FRAG_LOC_GET(loc, export_id) == ex->id &&
        FRAG_LOC_GET(loc, ino) == ino && FRAG_LOC_GET(loc, chunk_index) == chunk_index &&
        FRAG_LOC_GET(loc, fragment_index) == fragment_index &&
        FRAG_LOC_GET(loc, gen) == efs_tls_chunk_gen && FRAG_LOC_GET(loc, root) != root)
        __atomic_fetch_or(&frag_gc_duplicates[slot / 64], 1ull << (slot % 64), __ATOMIC_RELEASE);
}

static int frag_gc_lookup(const struct efs_export *ex, efs_ino_t ino, uint32_t chunk_index,
                          uint32_t fragment_index, uint32_t *root)
{
    uint32_t slot = frag_loc_slot(ex->id, ino, chunk_index, fragment_index);
    struct frag_loc *loc = &frag_loc_cache[slot];
    if (__atomic_load_n(&frag_gc_duplicates[slot / 64], __ATOMIC_ACQUIRE) & (1ull << (slot % 64)))
        return -1;
    if (FRAG_LOC_GET(loc, valid) && FRAG_LOC_GET(loc, export_id) == ex->id &&
        FRAG_LOC_GET(loc, ino) == ino && FRAG_LOC_GET(loc, chunk_index) == chunk_index &&
        FRAG_LOC_GET(loc, fragment_index) == fragment_index &&
        FRAG_LOC_GET(loc, gen) == efs_tls_chunk_gen)
        *root = FRAG_LOC_GET(loc, root);
    return 0;
}

/* One root's copy, read and verified: one open and one aligned read; the I25
 * record is the tail of that file. I25 GET gate: missing/torn record, unknown
 * format, another identity, or (data fragments) a payload that does not hash
 * to the recorded digest are all refused with distinct codes; the bytes are
 * never served. Metadata-table pages verify identity only: their payload
 * integrity is the EFSR root checksums. */
static int fragment_read_root(struct efsd_server *s, uint32_t root,
                              struct efs_export *ex, efs_ino_t ino,
                              uint32_t chunk_index, uint32_t fragment_index,
                              uint8_t *data, uint32_t *data_len,
                              uint8_t checksum[EFS_SUM_SIZE])
{
    uint8_t rec[EFS_FRAG_RECORD_BYTES];
    int rec_ok = 0;
    uint32_t got = 0;
    char path[8300];
    fragment_path_at(s, root, ex, ino, chunk_index, fragment_index, path,
                     sizeof(path));
    int rc = read_file_bytes(path, data, server_frag_len(ex, ino), &got, rec,
                             &rec_ok);
    if (rc != EFS_OK)
        return rc;
    *data_len = got;
    struct efs_frag_ident want;
    const char *field = NULL;
    fragment_ident(ex, ino, chunk_index, fragment_index,
                   server_frag_len(ex, ino), &want);
    if (efs_ino_is_meta_table(ino))
        rc = efs_frag_record_verify(rec, rec_ok ? sizeof(rec) : 0, &want,
                                    checksum, &field);
    else if (*data_len != want.payload_len)
        rc = EFS_ERR_CHECKSUM; /* torn: shorter than the export geometry */
    else
        rc = efs_frag_verify(data, *data_len, rec, rec_ok ? sizeof(rec) : 0,
                             &want, checksum, &field);
    if (rc != EFS_OK)
        fragment_refused("get", path, rc, field, &want);
    return rc;
}

/* EFS_OK: the bytes of a copy that verified; checksum is then the payload
 * digest and *sum_ok is EFS_STORE_SUM_PRESENT. Roots: the cached one, the
 * writer's home (K267), then 0..n-1. A copy that cannot be read or does not
 * verify does not end the scan. With no good copy the answer is, by
 * precedence, an integrity refusal (the handler sends it as INTEGRITY), else
 * another error (sent as not-found), else not-found: a refusal met on any
 * root is never lost to an unreadable one. */
static int read_fragment_verified(struct efsd_server *s, struct efs_export *ex,
                                  efs_ino_t ino, uint32_t chunk_index,
                                  uint32_t fragment_index, uint8_t *data,
                                  uint32_t *data_len,
                                  uint8_t checksum[EFS_SUM_SIZE], int *sum_ok)
{
    *sum_ok = 0;
    uint32_t n = s->storage_path_count ? s->storage_path_count : 1;
    uint32_t cached = n, home = 0;
    struct frag_loc *loc = NULL;
    int indexed = 0;
    if (n != 1) {
        loc = &frag_loc_cache[frag_loc_slot(ex->id, ino, chunk_index,
                                            fragment_index)];
        uint32_t root = FRAG_LOC_GET(loc, root);
        if (FRAG_LOC_GET(loc, valid) && FRAG_LOC_GET(loc, export_id) == ex->id &&
            FRAG_LOC_GET(loc, ino) == ino &&
            FRAG_LOC_GET(loc, chunk_index) == chunk_index &&
            FRAG_LOC_GET(loc, fragment_index) == fragment_index &&
            FRAG_LOC_GET(loc, gen) == efs_tls_chunk_gen && root < n)
            cached = root;
        home = path_spread_hash(s, ino, chunk_index, fragment_index) % n;
        if (cached == n) {
            uint32_t indexed_root;
            if (frag_idx_get(frag_idx_key(ex->id, ino, chunk_index, fragment_index,
                                          efs_tls_chunk_gen), &indexed_root) &&
                indexed_root < n) {
                cached = indexed_root;
                indexed = 1;
            }
        }
    }
    int failed = EFS_ERR_NOT_FOUND;
    for (uint32_t k = 0; k < n + 2; k++) {
        uint32_t ri = k == 0 ? cached : k == 1 ? home : k - 2;
        if (ri >= n || (k > 0 && ri == cached) || (k > 1 && ri == home))
            continue;
        int rc = fragment_read_root(s, ri, ex, ino, chunk_index, fragment_index,
                                    data, data_len, checksum);
        if (rc == EFS_OK) {
            if (loc && (ri != cached || indexed))
                frag_loc_note(ex->id, ino, chunk_index, fragment_index,
                              efs_tls_chunk_gen, ri);
            if (loc && ri != cached && ri != home)
                frag_idx_note(s, frag_idx_key(ex->id, ino, chunk_index, fragment_index,
                                              efs_tls_chunk_gen), ri);
            *sum_ok = EFS_STORE_SUM_PRESENT;
            return EFS_OK;
        }
        if (ri == cached) {
            FRAG_LOC_SET(loc, valid, 0);
            if (indexed)
                frag_idx_drop(s, frag_idx_key(ex->id, ino, chunk_index, fragment_index,
                                              efs_tls_chunk_gen), NULL, 0, 0, ri);
        }
        if (rc == EFS_ERR_FRAG_FORMAT || rc == EFS_ERR_FRAG_IDENTITY ||
            rc == EFS_ERR_CHECKSUM ||
            (failed == EFS_ERR_NOT_FOUND && rc != EFS_ERR_NOT_FOUND))
            failed = rc;
    }
    /* K490: every miss counts, whatever was asked for: a member cannot tell a lost fragment from one it never had. */
    __atomic_add_fetch(&s->put_lost_finds, 1, __ATOMIC_ACQ_REL);
    return failed;
}



#ifdef EFS_BENCH_BUILD
/* The bench build has no barrier syncer (put_sync is not compiled): nothing is proven. */
int server_store_prove(struct efsd_server *s, struct efs_export *ex, struct server_prove_item *it, uint32_t n)
{
    (void)s; (void)ex; (void)it; (void)n;
    return EFS_ERR_IO;
}
#else
/* K344: prove named fragments of an earlier incarnation. The identity is the
 * caller's (export 1, inode, chunk, slot, generation = the ticket's object,
 * length, BLAKE3); the file's own header is checked against it, never trusted
 * for it. Under the fragment mutexes (taken in bucket order, held from the
 * checksum through the barrier, so a same-slot retire or retried PUT cannot
 * interleave), each copy is read in full and verified, then ONE barrier per
 * root that holds a proven copy: syncfs(root), which commits the file data and
 * the directory entry, and the root's record. A failed or uncertain barrier
 * turns every PROVEN into ERROR. */
static int prove_bucket_cmp(const void *a, const void *b)
{
    unsigned x = *(const unsigned *)a, y = *(const unsigned *)b;
    return x < y ? -1 : x > y;
}

int server_store_prove(struct efsd_server *s, struct efs_export *ex, struct server_prove_item *it, uint32_t n)
{
    uint32_t roots = s->storage_path_count ? s->storage_path_count : 1;
    unsigned buckets[EFS_DATA_PROVE_MAX], nb = 0;
    uint32_t found[EFS_DATA_PROVE_MAX];
    uint64_t saved_gen = efs_tls_chunk_gen, saved_mark = efs_tls_retire_mark;
    int rc = EFS_OK;
    if (!n || n > EFS_DATA_PROVE_MAX)
        return EFS_ERR_INVAL;
    for (uint32_t k = 0; k < n; k++) {
        efs_tls_chunk_gen = it[k].object;
        buckets[nb++] = fragment_bucket(ex->id, it[k].ino, it[k].ci, it[k].fi);
        it[k].verdict = EFS_PROVE_ERROR;
        found[k] = UINT32_MAX;
    }
    qsort(buckets, nb, sizeof(buckets[0]), prove_bucket_cmp);
    unsigned u = 0;
    for (unsigned k = 0; k < nb; k++)
        if (!k || buckets[k] != buckets[k - 1])
            buckets[u++] = buckets[k];
    nb = u;
    for (unsigned k = 0; k < nb; k++)
        pthread_mutex_lock(&frag_locks[buckets[k]]);
    uint32_t cap = 0;
    uint8_t *buf = NULL;
    for (uint32_t k = 0; k < n; k++) {
        struct server_prove_item *p = &it[k];
        efs_tls_chunk_gen = p->object;
        /* The member's own reclaim fence (journal-backed): the inode was unlinked and is being reclaimed. */
        if (server_reclaim_fenced(ex->id, p->ino)) { p->verdict = EFS_PROVE_ABSENT; continue; }
        /* A retire of this identity since the authority was read: superseded. */
        efs_tls_retire_mark = p->mark;
        int r = fragment_retired_since(ex->id, p->ino, p->ci, p->fi);
        efs_tls_retire_mark = EFS_RETIRE_MARK_NONE;
        if (r == EFS_ERR_STALE) { p->verdict = EFS_PROVE_ABSENT; continue; }
        /* BUSY: more retires than the ring remembers cannot be judged now. Transient: the client keeps the
         * fragment pending and the next fsync asks again with a fresh mark. */
        if (r != EFS_OK)
            continue;
        /* The inode's fragment length is not the ticket's: no file under this name can be this object. Permanent. */
        if (server_frag_len(ex, p->ino) != p->fragment_len) { p->verdict = EFS_PROVE_ABSENT; continue; }
        if (cap < p->fragment_len) {
            free(buf);
            buf = malloc(p->fragment_len);
            cap = buf ? p->fragment_len : 0;
            if (!buf)
                continue;
        }
        int failed = EFS_ERR_NOT_FOUND;
        for (uint32_t ri = 0; ri < roots && found[k] == UINT32_MAX; ri++) {
            uint32_t got = 0;
            uint8_t sum[EFS_SUM_SIZE];
            int rr = fragment_read_root(s, ri, ex, p->ino, p->ci, p->fi, buf, &got, sum);
            if (rr == EFS_OK && got == p->fragment_len && !memcmp(sum, p->sum, EFS_SUM_SIZE))
                found[k] = ri;
            else if (rr == EFS_OK)
                failed = EFS_ERR_CHECKSUM; /* another object under this name */
            else if (rr == EFS_ERR_FRAG_FORMAT || rr == EFS_ERR_FRAG_IDENTITY || rr == EFS_ERR_CHECKSUM)
                failed = EFS_ERR_CHECKSUM;
            else if (rr != EFS_ERR_NOT_FOUND && failed == EFS_ERR_NOT_FOUND)
                failed = rr;
        }
        if (found[k] != UINT32_MAX)
            p->verdict = EFS_PROVE_PROVEN;
        else if (failed == EFS_ERR_NOT_FOUND || failed == EFS_ERR_CHECKSUM)
            p->verdict = EFS_PROVE_ABSENT;
    }
    free(buf);
    uint64_t mask = 0;
    for (uint32_t k = 0; k < n; k++)
        if (it[k].verdict == EFS_PROVE_PROVEN)
            mask |= 1ull << found[k];
    for (uint32_t ri = 0; ri < roots && ri < EFS_MAX_STORAGE_PATHS && rc == EFS_OK; ri++) {
        if (!(mask & (1ull << ri)))
            continue;
        pthread_mutex_lock(&put_sync_mu);
        int on = put_sync_state[ri] > 0;
        pthread_mutex_unlock(&put_sync_mu);
        if (!on) {
            rc = EFS_ERR_IO;
            break;
        }
        /* Nothing of this boot is open on the root: count a zero-byte entry so the
         * syncer runs the barrier, then wait for it (EIO when the root is in error or
         * recovery uncertain). */
        put_sync_note(&put_sync_roots[ri], 0);
        rc = put_sync_commit_root(&put_sync_roots[ri]);
    }
    if (rc != EFS_OK)
        for (uint32_t k = 0; k < n; k++)
            if (it[k].verdict == EFS_PROVE_PROVEN)
                it[k].verdict = EFS_PROVE_ERROR;
    for (unsigned k = nb; k-- > 0;)
        pthread_mutex_unlock(&frag_locks[buckets[k]]);
    efs_tls_chunk_gen = saved_gen;
    efs_tls_retire_mark = saved_mark;
    return rc;
}

#endif

int server_read_fragment_with_sum(struct efsd_server *s, struct efs_export *ex,
                                  efs_ino_t ino, uint32_t ci, uint32_t fi,
                                  uint8_t *data, uint32_t *len, uint8_t sum[EFS_SUM_SIZE], int *sum_ok)
{
    return read_fragment_verified(s, ex, ino, ci, fi, data, len, sum, sum_ok);
}

/* efsd.c's stop flag. Weak: test and bench binaries link this file without it. */
extern int server_stop_requested(void) __attribute__((weak));

static uint64_t compute_dir_usage(const char *path, size_t root_len)
{
    uint64_t total = 0;
    DIR *d = opendir(path);
    if (!d)
        return errno == ENOENT ? 0 : UINT64_MAX;

    struct dirent *entry;
    for (;;) {
        /* K291: the start-up inventory can take tens of seconds; a stop
         * must not wait for it, or the sender's SIGKILL leaves the roots
         * unclean. A cut-short count is no count. */
        if (server_stop_requested && server_stop_requested()) {
            total = UINT64_MAX;
            break;
        }
        errno = 0;
        entry = readdir(d);
        if (!entry) {
            if (errno) total = UINT64_MAX;
            break;
        }
        if (entry->d_name[0] == '.')
            continue;
        char full_path[8192];
        snprintf(full_path, sizeof(full_path), "%s/%s", path, entry->d_name);

        /* Sharded: skip the meta-table inode leaf and everything under it. */
        if (server_storage_metadata_path(full_path + root_len))
            continue;

        struct stat st;
        if (lstat(full_path, &st) != 0) {
            if (errno == ENOENT) continue;
            total = UINT64_MAX; break;
        }
        uint64_t bytes = 0;
        if (S_ISDIR(st.st_mode)) {
            bytes = compute_dir_usage(full_path, root_len);
        } else if (S_ISLNK(st.st_mode)) {
            up_inventory(full_path, root_len, st.st_mode);
        } else if (S_ISREG(st.st_mode)) {
            struct frag_idx_entry k;
            up_inventory(full_path, root_len, st.st_mode);
            if (t_frag_idx_server && frag_idx_parse(full_path + root_len, &k))
                frag_idx_note(t_frag_idx_server, k, t_frag_idx_root);
            uint64_t payload;
            bytes = fragment_payload_bytes((uint64_t)st.st_size, &payload) == EFS_OK
                ? payload : (uint64_t)st.st_size;
        }
        if (bytes == UINT64_MAX || bytes > UINT64_MAX - total) {
            total = UINT64_MAX; break;
        }
        total += bytes;
    }
    if (closedir(d) != 0) total = UINT64_MAX;
    return total;
}

uint64_t server_compute_usage(const char *path)
{
    char data_path[8192];
    snprintf(data_path, sizeof(data_path), "%s/data", path);
    int mode = server_storage_root_mode(path);
    /* Unmarked (0) or the current root format; anything else is refused. */
    return mode != 0 && mode != (int)EFS_STORAGE_ROOT_FORMAT ? UINT64_MAX
                                                           : compute_dir_usage(data_path, strlen(path));
}

/* Full inventory remains mandatory. Ordinary-file roots are independent;
 * at most three helpers plus the caller overlap their read-only walks.
 * Every helper is joined before publishing counts or returning an error. */
struct usage_scan_batch {
    struct efsd_server *server;
    uint64_t *usage;
    uint32_t count, next;
};
static void *usage_scan_worker(void *arg)
{
    struct usage_scan_batch *batch = arg;
    for (;;) {
        uint32_t root = __atomic_fetch_add(&batch->next, 1, __ATOMIC_RELAXED);
        if (root >= batch->count) break;
        frag_idx_usage_context(batch->server, root);
        batch->usage[root] = server_compute_usage(batch->server->storage_paths[root]);
        frag_idx_usage_context(NULL, 0);
    }
    return NULL;
}

int server_compute_roots_usage(struct efsd_server *s, uint64_t *usage)
{
    if (!s || !usage) return EFS_ERR_INVAL;
    uint32_t count = s->storage_path_count ? s->storage_path_count : 1;
    if (count > EFS_MAX_STORAGE_PATHS) return EFS_ERR_INVAL;
    for (uint32_t i = 0; i < count; i++) usage[i] = UINT64_MAX;
    struct usage_scan_batch batch = { .server = s, .usage = usage, .count = count };
    up_inventory_begin(s);
    pthread_t helpers[3];
    unsigned created = 0;
    while (created < 3 && created + 1 < count) {
        if (pthread_create(&helpers[created], NULL, usage_scan_worker, &batch)) break;
        created++;
    }
    usage_scan_worker(&batch);
    for (unsigned i = 0; i < created; i++) pthread_join(helpers[i], NULL);
    for (uint32_t i = 0; i < count; i++)
        if (usage[i] == UINT64_MAX) {
            up_inventory_end(s, EFS_ERR_IO);
            return EFS_ERR_IO;
        }
    up_inventory_end(s, EFS_OK);
    return EFS_OK;
}

uint64_t server_compute_local_usage(struct efsd_server *s)
{
    uint64_t usage[EFS_MAX_STORAGE_PATHS];
    if (server_compute_roots_usage(s, usage) != EFS_OK) return UINT64_MAX;
    uint32_t n = s->storage_path_count ? s->storage_path_count : 1;
    uint64_t raw = 0;
    for (uint32_t i = 0; i < n; i++) {
        uint64_t bytes = usage[i];
        if (bytes == UINT64_MAX || bytes > UINT64_MAX - raw)
            return UINT64_MAX;
        raw += bytes;
    }
    return raw;
}

void server_format_storage_paths(const struct efsd_server *s, char *buf, size_t buflen)
{
    if (!buf || buflen == 0)
        return;
    buf[0] = '\0';
    if (!s)
        return;
    uint32_t n = s->storage_path_count ? s->storage_path_count : 1;
    size_t off = 0;
    for (uint32_t i = 0; i < n; i++) {
        const char *p = (s->storage_path_count > 0) ? s->storage_paths[i]
                                                    : s->storage_path;
        if (!p || !*p)
            continue;
        int wrote;
        if (off == 0)
            wrote = snprintf(buf + off, buflen - off, "%s", p);
        else
            wrote = snprintf(buf + off, buflen - off, ",%s", p);
        if (wrote < 0 || (size_t)wrote >= buflen - off)
            break;
        off += (size_t)wrote;
    }
}

struct efs_node *server_local_node(struct efsd_server *s)
{
    if (!s)
        return NULL;
    for (uint32_t i = 0; i < s->node_count; i++) {
        if (s->nodes[i].id == s->id)
            return &s->nodes[i];
    }
    /* Membership table lost this node (corrupt load / race). Re-insert so
     * fragment writes are not rejected with EFS_ERR_INVAL. */
    if (s->id != 0 && s->node_count < EFS_MAX_NODES) {
        struct efs_node *n = &s->nodes[s->node_count++];
        memset(n, 0, sizeof(*n));
        n->id = s->id;
        strncpy(n->addr, s->addr, sizeof(n->addr) - 1);
        n->port = s->port;
        server_format_storage_paths(s, n->storage_path, sizeof(n->storage_path));
        n->quota = s->quota;
        return n;
    }
    return NULL;
}

void server_dedupe_nodes_locked(struct efsd_server *s)
{
    if (!s || s->node_count <= 1)
        return;
    struct efs_node *unique = malloc(sizeof(struct efs_node) * EFS_MAX_NODES);
    if (!unique)
        return;
    memset(unique, 0, sizeof(struct efs_node) * EFS_MAX_NODES);
    uint32_t unique_count = 0;
    for (uint32_t i = 0; i < s->node_count && i < EFS_MAX_NODES; i++) {
        if (s->nodes[i].id == 0)
            continue;
        int seen = 0;
        for (uint32_t j = 0; j < unique_count; j++) {
            if (unique[j].id == s->nodes[i].id) {
                seen = 1;
                break;
            }
        }
        if (!seen)
            unique[unique_count++] = s->nodes[i];
    }
    memcpy(s->nodes, unique, sizeof(s->nodes));
    s->node_count = unique_count;
    free(unique);
}

void server_sync_local_membership(struct efsd_server *s)
{
    if (!s || s->id == 0)
        return;
    pthread_mutex_lock(&s->lock);
    server_dedupe_nodes_locked(s);
    struct efs_node *local = NULL;
    for (uint32_t i = 0; i < s->node_count; i++) {
        if (s->nodes[i].id == s->id) {
            local = &s->nodes[i];
            break;
        }
    }
    if (!local) {
        if (s->node_count >= EFS_MAX_NODES) {
            pthread_mutex_unlock(&s->lock);
            /* sync: startup, before the reporter exists */
            fprintf(stderr, "Cannot insert local node %u: membership full\n",
                    s->id);
            return;
        }
        local = &s->nodes[s->node_count++];
        memset(local, 0, sizeof(*local));
        local->id = s->id;
    }
    strncpy(local->addr, s->addr, sizeof(local->addr) - 1);
    local->addr[sizeof(local->addr) - 1] = '\0';
    local->port = s->port;
    server_format_storage_paths(s, local->storage_path, sizeof(local->storage_path));
    local->quota = s->quota;
    local->token = s->mstore.token;
    /* used left as-is (usage.bin / prior counter). */
    server_dedupe_nodes_locked(s);
    pthread_mutex_unlock(&s->lock);
}

int server_write_fragment_with_sum_sync(struct efsd_server *s, struct efs_export *ex,
                                        efs_ino_t ino, uint32_t chunk_index,
                                        uint32_t fragment_index,
                                        const uint8_t *data, uint32_t data_len,
                                        const uint8_t checksum[EFS_SUM_SIZE]);

/* path must be the server_fragment_path() result for this fragment.
 * Every fragment file carries the I25 record (frag_record.h) after its
 * 4 KiB-padded payload: a 4 KiB tail page written with O_DIRECT. checksum
 * is the payload digest the caller already verified (data PUT) or NULL,
 * in which case the payload is hashed here. */
static int server_write_fragment_to_path(struct efsd_server *s, struct efs_export *ex,
                                         efs_ino_t ino, uint32_t chunk_index,
                                         uint32_t fragment_index,
                                         const uint8_t *data, uint32_t data_len,
                                         const char *path,
                                         const uint8_t *checksum)
{
    /* Quota charges logical fragment size once per fragment. A first
     * write (EFS_PATH_HINT_SKIP: the name cannot exist) creates in one
     * open. Any other PUT tries O_CREAT|O_EXCL first — success is a new
     * file and is charged; EEXIST is an overwrite and is not. The old
     * no-create probe failed ENOENT on every fresh fragment (~180 µs
     * and an 11-component walk, Oct 1). */
    int may_charge = (!efs_ino_is_meta_table(ino));
    int first_write = (efs_tls_path_hint == EFS_PATH_HINT_SKIP);

    struct shard_io_arg arg;
    memset(&arg, 0, sizeof(arg));
    arg.s = s;
    arg.buf = (uint8_t *)data;
    /* The stored payload is the fixed fragment length; a shorter body is
     * zero-padded, so a caller's digest must cover the padded payload. */
    arg.len = server_frag_len(ex, ino);
    arg.src_len = data_len;
    if (data_len > arg.len)
        return EFS_ERR_INVAL;
    arg.is_write = 1;
#ifdef EFS_BENCH_BUILD
    arg.sync_write = s->bench_sync;
#endif
    uint8_t digest[EFS_SUM_SIZE], rec[EFS_FRAG_RECORD_BYTES];
    struct efs_frag_ident ident;
    if (!checksum) {
        if (data_len == arg.len) {
            efs_sum(data, data_len, digest);
        } else {
            uint8_t *padded = calloc(1, arg.len);
            if (!padded)
                return EFS_ERR_NOMEM;
            memcpy(padded, data, data_len);
            efs_sum(padded, arg.len, digest);
            free(padded);
        }
        checksum = digest;
    }
    fragment_ident(ex, ino, chunk_index, fragment_index, arg.len, &ident);
    if (efs_frag_record_encode(&ident, checksum, rec) != EFS_OK)
        return EFS_ERR_INVAL; /* incomplete identity: never an unbound file */
    arg.rec = rec;
    arg.result = EFS_ERR_IO;
    size_t plen = strlen(path);
    if (plen >= sizeof(arg.path))
        plen = sizeof(arg.path) - 1;
    memcpy(arg.path, path, plen);
    arg.path[plen] = '\0';
#ifndef EFS_BENCH_BUILD
    if (!efs_ino_is_meta_table(ino))
        arg.sync_root = put_sync_root_for(s, arg.path);
#endif

    int do_charge = 0;
    if (may_charge && !first_write) {
        int under;
        pthread_mutex_lock(&s->lock);
        struct efs_node *local = server_local_node(s);
        if (!local) {
            pthread_mutex_unlock(&s->lock);
            return EFS_ERR_INVAL;
        }
        under = data_len <= UINT64_MAX - local->used &&
                (!s->quota || (local->used <= s->quota && data_len <= s->quota - local->used));
        pthread_mutex_unlock(&s->lock);
        if (under) {
            arg.excl = 1;
            arg.no_create = 0;
            arg.result = EFS_ERR_IO;
            shard_io_thread(&arg);
            if (arg.result == EFS_OK)
                do_charge = 1; /* created; charge below, do not write again */
            else if (arg.result != EFS_ERR_EXIST)
                return EFS_ERR_IO;
        }
        if (!do_charge) {
            arg.excl = 0;
            arg.no_create = 1;
            arg.result = EFS_ERR_IO;
            shard_io_thread(&arg);
            if (arg.result == EFS_OK)
                return EFS_OK; /* overwrite: no charge */
            if (!under)
                return EFS_ERR_QUOTA;
            if (arg.result != EFS_ERR_NOT_FOUND)
                return EFS_ERR_IO;
            do_charge = 1;
        }
    } else if (may_charge) {
        do_charge = 1; /* first write: one O_CREAT, no probe open */
    }

    /* EXCL already wrote the bytes. Charge and return. */
    if (do_charge && arg.excl && arg.result == EFS_OK) {
        int flush_usage = 0;
        pthread_mutex_lock(&s->lock);
        struct efs_node *local = server_local_node(s);
        if (local) {
            int full = data_len > UINT64_MAX - local->used ||
                (s->quota && (local->used > s->quota || data_len > s->quota - local->used))
                    ? EFS_ERR_QUOTA
                    : server_phys_admit_locked(s, arg.path, data_len) ? SERVER_ERR_DISK_FULL : 0;
            if (full) {
                pthread_mutex_unlock(&s->lock);
                unlink(arg.path);
                return full;
            }
            local->used += data_len;
            static uint64_t charged_since_save;
            uint64_t sum = __atomic_add_fetch(&charged_since_save,
                                              (uint64_t)data_len,
                                              __ATOMIC_RELAXED);
            if (sum >= (64ull << 20)) {
                __atomic_store_n(&charged_since_save, 0, __ATOMIC_RELAXED);
                flush_usage = 1;
            }
        }
        pthread_mutex_unlock(&s->lock);
        if (flush_usage)
            server_usage_save(s);
        return EFS_OK;
    }

    int charge_quota = do_charge;
    int flush_usage = 0;
    if (charge_quota) {
        pthread_mutex_lock(&s->lock);
        struct efs_node *local = server_local_node(s);
        if (!local) {
            pthread_mutex_unlock(&s->lock);
            return EFS_ERR_INVAL;
        }
        int full = data_len > UINT64_MAX - local->used ||
                (s->quota && (local->used > s->quota || data_len > s->quota - local->used))
                    ? EFS_ERR_QUOTA
                    : server_phys_admit_locked(s, arg.path, data_len) ? SERVER_ERR_DISK_FULL : 0;
        if (full) {
            pthread_mutex_unlock(&s->lock);
            return full;
        }
        local->used += data_len;
        /* Persist at most every ~64 MiB charged (writer thread, not heartbeat). */
        static uint64_t charged_since_save;
        uint64_t sum = __atomic_add_fetch(&charged_since_save, (uint64_t)data_len,
                                          __ATOMIC_RELAXED);
        if (sum >= (64ull << 20)) {
            __atomic_store_n(&charged_since_save, 0, __ATOMIC_RELAXED);
            flush_usage = 1;
        }
        pthread_mutex_unlock(&s->lock);
        if (flush_usage)
            server_usage_save(s);
    }

    /* One full fragment on the writer-selected storage root. */
    arg.no_create = 0;
    arg.result = EFS_ERR_IO;
    shard_io_thread(&arg);
    if (arg.result != EFS_OK) {
        if (charge_quota) {
            pthread_mutex_lock(&s->lock);
            struct efs_node *local = server_local_node(s);
            if (local && local->used >= data_len)
                local->used -= data_len;
            pthread_mutex_unlock(&s->lock);
            server_usage_mark_dirty(s);
        }
        return EFS_ERR_IO;
    }
    return EFS_OK;
}

int server_write_fragment_sync(struct efsd_server *s, struct efs_export *ex,
                               efs_ino_t ino, uint32_t chunk_index, uint32_t fragment_index,
                               const uint8_t *data, uint32_t data_len)
{
    char path[8192];
    int prc = server_fragment_path(s, ex, ino, chunk_index, fragment_index, path,
                                   sizeof(path));
    if (prc != EFS_OK)
        return prc;
    pthread_rwlock_t *im = server_inode_gc_lock(s,ex->id,ino);
    pthread_rwlock_rdlock(im);
    int dead = inode_is_dead(s, ex->id, ino);
    if (dead) { pthread_rwlock_unlock(im); return dead > 0 ? EFS_ERR_STALE : EFS_ERR_IO; }
    pthread_mutex_t *mu = fragment_mutex(ex->id, ino, chunk_index, fragment_index);
    pthread_mutex_lock(mu);
    int retired = fragment_retired_since(ex->id, ino, chunk_index, fragment_index);
    if (retired != EFS_OK) {
        pthread_mutex_unlock(mu);
        pthread_rwlock_unlock(im);
        return retired;
    }
    int rc = server_write_fragment_to_path(s, ex, ino, chunk_index,
                                         fragment_index, data, data_len, path,
                                         NULL);
    pthread_mutex_unlock(mu);
    pthread_rwlock_unlock(im);
    return rc;
}

/* Combined fragment+checksum write. The digest is the tail of the
 * fragment file; there is no sidecar. */
int server_write_fragment_with_sum_sync(struct efsd_server *s, struct efs_export *ex,
                                        efs_ino_t ino, uint32_t chunk_index,
                                        uint32_t fragment_index,
                                        const uint8_t *data, uint32_t data_len,
                                        const uint8_t checksum[EFS_SUM_SIZE])
{
    char path[8192];
    int prc = server_fragment_path(s, ex, ino, chunk_index, fragment_index, path,
                                   sizeof(path));
    if (prc != EFS_OK)
        return prc;
    pthread_rwlock_t *im = server_inode_gc_lock(s,ex->id,ino);
    pthread_rwlock_rdlock(im);
    int dead = inode_is_dead(s, ex->id, ino);
    if (dead) { pthread_rwlock_unlock(im); return dead > 0 ? EFS_ERR_STALE : EFS_ERR_IO; }
    pthread_mutex_t *mu = fragment_mutex(ex->id, ino, chunk_index, fragment_index);
    pthread_mutex_lock(mu);
    int retired = fragment_retired_since(ex->id, ino, chunk_index, fragment_index);
    if (retired != EFS_OK) {
        pthread_mutex_unlock(mu);
        pthread_rwlock_unlock(im);
        return retired;
    }
    int rc = server_write_fragment_to_path(s, ex, ino, chunk_index,
                                         fragment_index, data, data_len, path,
                                         checksum);
    pthread_mutex_unlock(mu);
    pthread_rwlock_unlock(im);
    return rc;
}

#define EFS_NODES_MAGIC "EFSN"
#define EFS_NODES_VERSION 2 /* K33: struct efs_node carries the store token */

#ifndef EFS_BENCH_BUILD
static void nodes_path_at(struct efsd_server *s, uint32_t root_idx,
                          char *path, size_t path_len)
{
    snprintf(path, path_len, "%s/meta/cluster_nodes.bin", s->storage_paths[root_idx]);
}
#endif

void server_nodes_mark_dirty(struct efsd_server *s)
{
    s->nodes_dirty = 1;
}

void server_nodes_flush_dirty(struct efsd_server *s)
{
    pthread_mutex_lock(&s->lock);
    int dirty = s->nodes_dirty;
    s->nodes_dirty = 0;
    pthread_mutex_unlock(&s->lock);
    if (dirty)
        server_save_nodes(s);
}

void server_save_nodes(struct efsd_server *s)
{
#ifdef EFS_BENCH_BUILD
    (void)s;
    return; /* the store benchmark has no cluster membership */
#else

    /* Snapshot membership under the lock, then do all disk I/O unlocked so a
     * slow fsync never serializes every connection handler behind s->lock. */
    EFS_NODE_TABLE(nodes_snap);
    uint32_t node_count;
    if (!nodes_snap)
        return;
    pthread_mutex_lock(&s->lock);
    node_count = s->node_count;
    if (node_count > EFS_MAX_NODES)
        node_count = EFS_MAX_NODES;
    memcpy(nodes_snap, s->nodes, sizeof(struct efs_node) * node_count);
    pthread_mutex_unlock(&s->lock);

    uint32_t nroots = s->storage_path_count ? s->storage_path_count : 1;
    for (uint32_t ri = 0; ri < nroots; ri++) {
        char path[8192];
        nodes_path_at(s, ri, path, sizeof(path));
        make_dir_for_file(path);

        FILE *f = fopen(path, "wb");
        if (!f) {
            efs_telemetry_log(0, "Could not save cluster nodes to %s: %s\n",
                    path, strerror(errno));
            continue;
        }

        fwrite(EFS_NODES_MAGIC, 4, 1, f);
        uint32_t version = EFS_NODES_VERSION;
        fwrite(&version, sizeof(version), 1, f);
        fwrite(&node_count, sizeof(node_count), 1, f);
        if (node_count > 0)
            fwrite(nodes_snap, sizeof(struct efs_node), node_count, f);

        fflush(f);
        fsync(fileno(f));
        fclose(f);
    }
#endif
}

void server_load_nodes(struct efsd_server *s)
{
#ifdef EFS_BENCH_BUILD
    (void)s;
    return;
#else

    char path[8192];
    uint32_t nroots = s->storage_path_count ? s->storage_path_count : 1;
    FILE *f = NULL;
    for (uint32_t ri = 0; ri < nroots; ri++) {
        nodes_path_at(s, ri, path, sizeof(path));
        f = fopen(path, "rb");
        if (f)
            break;
    }
    if (!f)
        return;

    char magic[4];
    if (fread(magic, 4, 1, f) != 1 || memcmp(magic, EFS_NODES_MAGIC, 4) != 0) {
        fclose(f);
        return;
    }

    uint32_t version;
    uint32_t node_count;
    if (fread(&version, sizeof(version), 1, f) != 1 || version != EFS_NODES_VERSION ||
        fread(&node_count, sizeof(node_count), 1, f) != 1 ||
        node_count == 0 || node_count > EFS_MAX_NODES) {
        fclose(f);
        return;
    }

    EFS_NODE_TABLE(loaded);
    EFS_NODE_TABLE(unique);
    if (!loaded || !unique || fread(loaded, sizeof(struct efs_node), node_count, f) != node_count) {
        fclose(f);
        return;
    }
    fclose(f);

    /* Deduplicate by node id, keeping the first occurrence. */
    uint32_t unique_count = 0;
    for (uint32_t i = 0; i < node_count; i++) {
        int seen = 0;
        for (uint32_t j = 0; j < unique_count; j++) {
            if (unique[j].id == loaded[i].id) {
                seen = 1;
                break;
            }
        }
        if (!seen)
            unique[unique_count++] = loaded[i];
    }

    pthread_mutex_lock(&s->lock);
    memcpy(s->nodes, unique, sizeof(*unique) * EFS_MAX_NODES);
    s->node_count = unique_count;
    server_heartbeat_apply_locked(s);
    pthread_mutex_unlock(&s->lock);

    printf("Loaded %u persisted cluster node(s) from %s/meta/cluster_nodes.bin\n",
           unique_count, s->storage_path);
    for (uint32_t i = 0; i < unique_count; i++) {
        printf("  persisted node %u: %s:%u\n",
               unique[i].id, unique[i].addr, unique[i].port);
    }
#endif
}

int server_rejoin_cluster(struct efsd_server *s)
{
    EFS_NODE_TABLE(nodes);
    if (!nodes)
        return -1;
    pthread_mutex_lock(&s->lock);
    uint32_t node_count = s->node_count;
    memcpy(nodes, s->nodes, sizeof(*nodes) * EFS_MAX_NODES);
    pthread_mutex_unlock(&s->lock);

    if (node_count <= 1)
        return -1;

    for (uint32_t i = 0; i < node_count; i++) {
        if (!__atomic_load_n(&s->running, __ATOMIC_ACQUIRE)) return -1;
        if (nodes[i].id == s->id)
            continue;
        printf("Trying to rejoin via persisted peer %s:%u (node %u)...\n",
               nodes[i].addr, nodes[i].port, nodes[i].id);
        if (server_join_cluster(s, nodes[i].addr, nodes[i].port) == 0) {
            printf("Rejoined cluster via %s:%u\n", nodes[i].addr, nodes[i].port);
            return 0;
        }
        printf("Failed to rejoin via %s:%u\n", nodes[i].addr, nodes[i].port);
    }
    /* sync: startup, before the reporter exists */
    fprintf(stderr, "Could not rejoin any of the %u persisted peer(s)\n", node_count - 1);
    return -1;
}
