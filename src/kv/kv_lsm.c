#include "efs/mkdir.h"
#include "kv_lsm_internal.h"
#include "efs/telemetry.h"
#include "efs/kv_key.h"
#include "efs/raft.h"
#include "blake3.h"

#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
#include <sys/stat.h>
#include <unistd.h>

#define KV_LSM_MAGIC 0x4B564C31u /* KVL1 */
/* Private to the apply thread, never exported as a snapshot/committed view. */
struct apply_cleanup_key { uint32_t klen; uint8_t *key; };
static __thread struct {
    struct kv_lsm *owner;
    struct kv_mtab mt;
    int failed, committing;
    /* Staged keys whose last write in this scope was a cleanup delete
     * (efs_kv_lsm_cleanup_scope). The commit at apply_end runs after the
     * caller's cleanup scope closed, so the mark travels with the key. */
    struct apply_cleanup_key *cleanup;
    uint32_t ncleanup, cleanup_cap;
} apply_scope;
/* Per-item cleanup marks for the batch apply_end is committing. */
static __thread const uint8_t *lsm_commit_cleanup;
__thread struct lsm_owner lsm_owned[LSM_OWNER_SLOTS];
__thread struct lsm_owner lsm_reading[LSM_OWNER_SLOTS];

#if EFS_FAULTS
int efs_kv_lsm_thread_holds_view(void)
{
    for (int i = 0; i < LSM_OWNER_SLOTS; i++)
        if (lsm_reading[i].l || lsm_owned[i].l)
            return 1;
    return 0;
}
#endif
/* Per-thread value buffer for point gets (was l->scratch under l->mu).
 * A key destructor frees it when a worker thread exits; without one each
 * short-lived reader leaked its grown buffer. */
static __thread struct kv_buf t_get_buf;
static __thread int t_get_buf_owned;
static pthread_key_t t_get_buf_key;
static pthread_once_t t_get_buf_once = PTHREAD_ONCE_INIT;
static int t_get_buf_key_ok;
static void t_get_buf_release(void *p) { kv_buf_free(p); }
static void t_get_buf_key_init(void)
{ t_get_buf_key_ok = !pthread_key_create(&t_get_buf_key, t_get_buf_release); }
static struct kv_buf *get_buf(void)
{
    if (!t_get_buf_owned) {
        pthread_once(&t_get_buf_once, t_get_buf_key_init);
        /* Without a key the buffer still works; it is only not reclaimed. */
        if (t_get_buf_key_ok) pthread_setspecific(t_get_buf_key, &t_get_buf);
        t_get_buf_owned = 1;
    }
    return &t_get_buf;
}
static int apply_staging(struct kv_lsm *l)
{ return apply_scope.owner == l && !apply_scope.committing; }


/* K507: a read that fails while apply is staging is this member's failure, not
 * the command's verdict. Like lsm_decode_error, poison the scope, so apply_end
 * refuses the cursor whatever the command did with the code. A block that does
 * not validate is EFS_ERR_STORE at once. A read error stays IO (the core retries
 * the entry) until the same block has failed on every attempt across
 * apply_io_dwell_ms, at least KV_APPLY_IO_PASSES of them: an error of a moment
 * must not halt a group, and a member that retries for ever looks alive and
 * applies nothing. K580: a read refused memory is NOMEM, never STORE: no verdict either, the entry is tried again. */
#define KV_APPLY_IO_PASSES 3
#define KV_APPLY_IO_DWELL_MS 2000u
static int apply_read_failed(struct kv_lsm *l, int rc, const uint8_t *key, uint32_t klen)
{
    if (!apply_staging(l) || rc >= 0 || rc == EFS_ERR_NOT_FOUND)
        return rc;
    if (!apply_scope.failed) {
        uint64_t ms = 0;
        unsigned passes = rc == EFS_ERR_IO ? kv_seg_apply_io_failed(&ms) : 0;
        uint32_t dwell = l->apply_io_dwell_ms ? l->apply_io_dwell_ms : KV_APPLY_IO_DWELL_MS;
        int lasting = passes >= KV_APPLY_IO_PASSES && ms >= dwell;
        apply_scope.failed = rc == EFS_ERR_NOMEM || (rc == EFS_ERR_IO && !lasting) ? rc : EFS_ERR_STORE;
        if (rc == EFS_ERR_IO && passes)
            efs_telemetry_log(0, "kv-store: apply read error, pass %u over %llu ms%s\n", passes,
                              (unsigned long long)ms, lasting ? ", lasting" : ", retried");
        if (apply_scope.failed == EFS_ERR_STORE)
            efs_telemetry_log(0, "kv-store: apply read failed rc=%d key_len=%u key=%02x%02x%02x\n", rc, klen,
                              klen > 0 ? key[0] : 0, klen > 1 ? key[1] : 0, klen > 2 ? key[2] : 0);
    }
    return apply_scope.failed;
}

void kv_seg_path(const struct kv_lsm *l, int level, uint64_t seq, char *out,
                 size_t n)
{
    snprintf(out, n, "%s/seg-%d-%010llu.sst", l->dir, level,
             (unsigned long long)seq);
}

/* The caller names a directory, not a tree it has to pre-build; a store
 * per shard under a per-node root is the expected layout. */
static int mkdir_p(const char *path)
{
    char buf[KV_LSM_PATH_MAX];
    return efs_mkdir_p(path, buf, sizeof(buf));
}

/* --- memtable -------------------------------------------------------- */

/* The key lives in the entry's own allocation: the memtable binary
 * search dereferences e[mid] then its key on every probe, and two
 * dependent cache misses per probe was 13 % of efsd (perf, Sep 26). */
static void ent_free(struct kv_ent *e)
{
    if (!e)
        return;
    free(e->val);
    free(e);
}

void kv_mtab_clear(struct kv_mtab *m)
{
    uint32_t i;

    for (i = 0; i < m->n; i++)
        ent_free(m->e[i]);
    free(m->e);
    free(m->pfx);
    m->e = NULL;
    m->pfx = NULL;
    m->n = 0;
    m->cap = 0;
    m->bytes = 0;
}

/* Metadata keys start with shard/kind followed by a big-endian inode.
 * Eight bytes omit the low inode bits, causing full pointer/key loads for
 * most comparisons within a shard. Sixteen bytes distinguish those keys
 * while retaining ordered search and the exact fallback for longer keys,
 * embedded zeros and different lengths. This is only an in-memory index. */
static __uint128_t key_pfx(const uint8_t *key, uint32_t klen)
{
    uint64_t hi = 0, lo = 0;
    uint32_t n = klen < 16 ? klen : 16;

    /* Build each word separately: variable 128-bit shifts need multiple
     * machine operations on the lookup hot path. Read exactly min(klen,16)
     * bytes, including unaligned and short keys; ordering is unchanged. */
    for (uint32_t i = 0; i < n && i < 8; i++)
        hi |= (uint64_t)key[i] << (56 - 8 * i);
    for (uint32_t i = 8; i < n; i++)
        lo |= (uint64_t)key[i] << (120 - 8 * i);
    return ((__uint128_t)hi << 64) | lo;
}

/* Index of key, or the insertion point with *found = 0. */
uint32_t kv_mtab_pos(const struct kv_mtab *m, const uint8_t *key,
                         uint32_t klen, int *found)
{
    uint32_t lo = 0, hi = m->n;
    __uint128_t kp = key_pfx(key, klen);

    *found = 0;
    while (lo < hi) {
        uint32_t mid = lo + (hi - lo) / 2;
        __uint128_t mp = m->pfx[mid];
        int c = mp < kp ? -1 : mp > kp ? 1 :
                kv_key_cmp(m->e[mid]->key, m->e[mid]->klen, key, klen);
        if (c == 0) {
            *found = 1;
            return mid;
        }
        if (c < 0)
            lo = mid + 1;
        else
            hi = mid;
    }
    return lo;
}

int kv_mtab_set(struct kv_mtab *m, uint8_t op, const uint8_t *key,
                    uint32_t klen, const uint8_t *val, uint32_t vlen)
{
    struct kv_ent *e;
    uint32_t at;
    int found;

    if (op == KV_OP_DEL)
        vlen = 0;
    at = kv_mtab_pos(m, key, klen, &found);
    if (found) {
        uint8_t *nv = NULL;

        if (vlen) {
            nv = malloc(vlen);
            if (!nv)
                return EFS_ERR_NOMEM;
            memcpy(nv, val, vlen);
        }
        e = m->e[at];
        m->bytes -= e->vlen;
        free(e->val);
        e->val = nv;
        e->vlen = vlen;
        e->op = op;
        m->bytes += vlen;
        return EFS_OK;
    }
    if (m->n == m->cap) {
        uint32_t cap = m->cap ? m->cap * 2 : 64;
        struct kv_ent **p = realloc(m->e, cap * sizeof(*p));
        __uint128_t *q;
        if (!p)
            return EFS_ERR_NOMEM;
        m->e = p;
        q = realloc(m->pfx, cap * sizeof(*q));
        if (!q)
            return EFS_ERR_NOMEM;
        m->pfx = q;
        m->cap = cap;
    }
    e = calloc(1, sizeof(*e) + klen);
    if (!e)
        return EFS_ERR_NOMEM;
    e->key = (uint8_t *)(e + 1);
    memcpy(e->key, key, klen);
    e->klen = klen;
    if (vlen) {
        e->val = malloc(vlen);
        if (!e->val) {
            ent_free(e);
            return EFS_ERR_NOMEM;
        }
        memcpy(e->val, val, vlen);
    }
    e->vlen = vlen;
    e->op = op;
    if (at < m->n) {
        memmove(&m->e[at + 1], &m->e[at], (m->n - at) * sizeof(*m->e));
        memmove(&m->pfx[at + 1], &m->pfx[at], (m->n - at) * sizeof(*m->pfx));
    }
    m->e[at] = e;
    m->pfx[at] = key_pfx(key, klen);
    m->n++;
    m->bytes += klen + vlen + sizeof(*e) + sizeof(e) + sizeof(*m->pfx);
    return EFS_OK;
}

/* Transfer a prepared sorted batch. Capacity failure leaves both tables
 * untouched; successful transfer consumes the source entries. */
int kv_mtab_merge(struct kv_mtab *m, struct kv_mtab *pending)
{
    /* Remember positions in the original sorted table for small batches.
     * Capacity growth preserves indices. During a backward merge each
     * smaller key still addresses the untouched prefix, even if several
     * insertions have the same lower bound. Large batches need no scratch
     * allocation and retain the prefix search. */
    enum { POSITIONS = 32 };
    struct { uint32_t at; int found; } pos[POSITIONS];
    int reuse = pending->n <= POSITIONS;
    uint32_t added = 0, total, i;
    int rc = EFS_OK;
    if(m==pending)return EFS_ERR_INVAL;
    for (i = 0; i < pending->n; i++) {
        int found;
        uint32_t at = kv_mtab_pos(m, pending->e[i]->key, pending->e[i]->klen, &found);
        if (reuse) {
            pos[i].at = at;
            pos[i].found = found;
        }
        added += !found;
    }
    if (added > UINT32_MAX - m->n) {
        rc = EFS_ERR_NOMEM;
        goto out;
    }
    total = m->n + added;
    if (total > m->cap) {
        uint32_t cap = m->cap && m->cap <= UINT32_MAX / 2 ? m->cap * 2 : total;
        if (cap < total) cap = total;
        struct kv_ent **e = malloc((size_t)cap * sizeof(*e));
        __uint128_t *pfx = malloc((size_t)cap * sizeof(*pfx));
        if (!e || !pfx) {
            free(e);
            free(pfx);
            rc = EFS_ERR_NOMEM;
            goto out;
        }
        if (m->n) {
            memcpy(e, m->e, (size_t)m->n * sizeof(*e));
            memcpy(pfx, m->pfx, (size_t)m->n * sizeof(*pfx));
        }
        free(m->e);
        free(m->pfx);
        m->e = e;
        m->pfx = pfx;
        m->cap = cap;
    }
    if (!added) {
        /* Update-only batches need no whole-table walk or pointer movement. */
        for (i = 0; i < pending->n; i++) {
            int found;
            struct kv_ent *e = pending->e[i];
            uint32_t at = reuse ? pos[i].at : kv_mtab_pos(m, e->key, e->klen, &found);
            m->bytes -= m->e[at]->vlen;
            m->bytes += e->vlen;
            ent_free(m->e[at]);
            m->e[at] = e;
            pending->e[i] = NULL;
        }
    } else {
        uint32_t old = m->n, next = pending->n, dest = total;
        while (next) {
            struct kv_ent *e = pending->e[next - 1];
            struct kv_mtab prefix = *m;
            int found;
            /* Only the untouched prefix remains searchable. Find the entire
             * intervening run without dereferencing each unrelated entry. */
            prefix.n = old;
            uint32_t at;
            if (reuse) {
                at = pos[next - 1].at;
                found = pos[next - 1].found;
            } else {
                at = kv_mtab_pos(&prefix, e->key, e->klen, &found);
            }
            uint32_t start = at + (uint32_t)found, run = old - start;
            dest -= run;
            if (run && dest != start) {
                memmove(&m->e[dest], &m->e[start], (size_t)run * sizeof(*m->e));
                memmove(&m->pfx[dest], &m->pfx[start], (size_t)run * sizeof(*m->pfx));
            }
            if (found) {
                m->bytes -= m->e[at]->vlen;
                m->bytes += e->vlen;
                ent_free(m->e[at]);
            } else {
                m->bytes += e->klen + e->vlen + sizeof(*e) +
                            sizeof(e) + sizeof(*m->pfx);
            }
            old = at;
            --next;
            --dest;
            m->e[dest] = e;
            m->pfx[dest] = pending->pfx[next];
            pending->e[next] = NULL;
        }
        m->n = total;
    }
    kv_mtab_clear(pending);
out:
    return rc;
}

/* Prepare replacements atomically, collapsing duplicate keys in input order.
 * The owned sorted batch then merges with each old run moved at most once. */
int kv_mtab_batch(struct kv_mtab *m, const struct efs_kv_item *items, uint32_t n)
{
    struct kv_mtab pending = {0};
    uint32_t i;
    int rc = EFS_OK;

    if (n == 1)
        return kv_mtab_set(m, items[0].op == EFS_KV_PUT ? KV_OP_PUT : KV_OP_DEL,
                           items[0].key, items[0].klen, items[0].val, items[0].vlen);
    for (i = 0; i < n; i++) {
        rc = kv_mtab_set(&pending,
                        items[i].op == EFS_KV_PUT ? KV_OP_PUT : KV_OP_DEL,
                        items[i].key, items[i].klen, items[i].val, items[i].vlen);
        if (rc != EFS_OK)
            goto out;
    }
    rc = kv_mtab_merge(m, &pending);
out:
    kv_mtab_clear(&pending);
    return rc;
}

/* Bound insertion work to a small sorted delta instead of shifting the large
 * table once per record. */
int kv_mtab_merge_full(struct kv_mtab *m, struct kv_mtab *pending)
{
    if (pending->n < 1024 && pending->bytes < (256u << 10))
        return EFS_OK;
    return kv_mtab_merge(m, pending);
}

/* --- live set -------------------------------------------------------- */

static void drop_segs(struct kv_lsm *l)
{
    uint32_t i;

    free(l->candidate_bits);
    l->candidate_bits = NULL;
    l->candidate_words = 0;
    kv_candidates_changed(l);
    for (i = 0; i < l->n_l0; i++)
        kv_seg_close(l->l0[i].seg);
    for (i = 0; i < l->n_l1; i++)
        kv_seg_close(l->l1[i].seg);
    l->n_l0 = 0;
    l->n_l1 = 0;
}

/* Rebuildable query hints are paired with the exact authoritative MANIFEST.
 * Persist before its rename. A crash between the two invalidates only hints.
 * Compaction persists flushed counters, never counters for a live WAL tail. */
struct query_checkpoint {
    uint64_t magic,lineage[2],revision[4096];
    uint8_t manifest[32],digest[32];
};
static int query_manifest_digest(const char *path,uint8_t digest[32])
{
    FILE *f=fopen(path,"rb");
    if(!f && errno!=ENOENT)return EFS_ERR_IO;
    blake3_hasher h;blake3_hasher_init(&h);
    uint8_t buffer[4096];size_t n;
    if(f){while((n=fread(buffer,1,sizeof(buffer),f)))blake3_hasher_update(&h,buffer,n);
        int bad=ferror(f);fclose(f);if(bad)return EFS_ERR_IO;}
    blake3_hasher_finalize(&h,digest,32);return EFS_OK;
}
/* What one MANIFEST (and its query checkpoint) says, taken under mu, written without it. */
struct manifest_snap {
    uint64_t next_seq;
    uint32_t required, n_l0, n_l1;
    uint64_t lineage[2], revision[4096];
    uint64_t seq[]; /* n_l0 newest first, then n_l1 */
};

static int query_checkpoint_write(const char *dir,const uint64_t lineage[2],const uint64_t revision[4096],
                                  const char *manifest)
{
    struct query_checkpoint *q=calloc(1,sizeof(*q));if(!q)return EFS_ERR_NOMEM;
    q->magic=UINT64_C(0x4546535152455631);
    memcpy(q->lineage,lineage,sizeof(q->lineage));
    memcpy(q->revision,revision,sizeof(q->revision));
    int rc=query_manifest_digest(manifest,q->manifest);
    blake3_hasher h;blake3_hasher_init(&h);
    blake3_hasher_update(&h,q,offsetof(struct query_checkpoint,digest));
    blake3_hasher_finalize(&h,q->digest,32);
    char path[KV_LSM_PATH_MAX+32],temp[KV_LSM_PATH_MAX+32];
    snprintf(path,sizeof(path),"%s/QUERY-REVISIONS",dir);
    snprintf(temp,sizeof(temp),"%s/QUERY-REVISIONS.new",dir);
    FILE *f=rc?NULL:fopen(temp,"wb");if(!rc && !f)rc=EFS_ERR_IO;
    if(f){if(fwrite(q,1,sizeof(*q),f)!=sizeof(*q) || fflush(f) || fsync(fileno(f)))rc=EFS_ERR_IO;
        if(fclose(f) && !rc)rc=EFS_ERR_IO;}
    if(!rc && rename(temp,path))rc=EFS_ERR_IO;
    if(rc)unlink(temp);
    free(q);return rc;
}
static int query_checkpoint_load(struct kv_lsm *l)
{
    char path[KV_LSM_PATH_MAX+32],manifest[KV_LSM_PATH_MAX+32];
    snprintf(path,sizeof(path),"%s/QUERY-REVISIONS",l->dir);
    snprintf(manifest,sizeof(manifest),"%s/MANIFEST",l->dir);
    struct query_checkpoint *q=calloc(1,sizeof(*q));if(!q)return EFS_ERR_NOMEM;
    FILE *f=fopen(path,"rb");int valid=0;
    if(f){valid=fread(q,1,sizeof(*q),f)==sizeof(*q) && fgetc(f)==EOF && !ferror(f);fclose(f);}
    uint8_t digest[32];blake3_hasher h;blake3_hasher_init(&h);
    blake3_hasher_update(&h,q,offsetof(struct query_checkpoint,digest));blake3_hasher_finalize(&h,digest,32);
    valid=valid && q->magic==UINT64_C(0x4546535152455631) && (q->lineage[0] || q->lineage[1]) && !memcmp(q->digest,digest,32);
    if(valid)valid=!query_manifest_digest(manifest,digest) && !memcmp(q->manifest,digest,32);
    if(valid){memcpy(l->query_lineage,q->lineage,sizeof(q->lineage));
        memcpy(l->query_revision,q->revision,sizeof(q->revision));
        memcpy(l->query_flushed,q->revision,sizeof(q->revision));}
    free(q);
    if(valid)return EFS_OK;
    /* A new incarnation prevents equal numeric revisions from reusing an
     * index built before a missing/corrupt sidecar or a restored KV backup. */
    f=fopen("/dev/urandom","rb");
    if(!f)return EFS_ERR_IO;
    valid=fread(l->query_lineage,1,sizeof(l->query_lineage),f)==sizeof(l->query_lineage);fclose(f);
    if(!valid || !(l->query_lineage[0] || l->query_lineage[1]))return EFS_ERR_IO;
    (void)query_checkpoint_write(l->dir,l->query_lineage,l->query_flushed,manifest); /* optional derived state */
    (void)kv_sync_dir(l->dir); /* optional derived state */
    return EFS_OK;
}
static struct manifest_snap *manifest_take(const struct kv_lsm *l)
{
    struct manifest_snap *m = malloc(sizeof(*m) + ((size_t)l->n_l0 + l->n_l1) * sizeof(m->seq[0]));
    if (!m)
        return NULL;
    m->next_seq = l->next_seq;
    m->required = l->required_reader;
    m->n_l0 = l->n_l0;
    m->n_l1 = l->n_l1;
    memcpy(m->lineage, l->query_lineage, sizeof(m->lineage));
    memcpy(m->revision, l->query_flushed, sizeof(m->revision));
    for (uint32_t i = 0; i < l->n_l0; i++)
        m->seq[i] = l->l0[i].seq;
    for (uint32_t i = 0; i < l->n_l1; i++)
        m->seq[l->n_l0 + i] = l->l1[i].seq;
    return m;
}

/* K418: the MANIFEST ends with "END <rows> <fnv1a-64 of the row lines, hex>". A cut file has no end line, or a
 * count or hash that does not match its rows, and is refused. */
#define MANIFEST_FNV_BASIS 1469598103934665603ull
#define MANIFEST_FNV_PRIME 1099511628211ull
/* K549: pair number nth of level 1 segments over one key range, by their places in l1: a starts first and reaches
 * into b. A segment whose last key cannot be read is not counted here (it has its own line at the open). */
int kv_l1_pair(const struct kv_lsm *l, uint32_t nth, uint32_t *a, uint32_t *b)
{
    const uint8_t *fk, *lk, *hi = NULL;
    uint32_t fl, ll, hil = 0, at = 0;

    for (uint32_t i = 0; i < l->n_l1; i++) {
        if (hi && kv_seg_first_key(l->l1[i].seg, &fk, &fl) == EFS_OK && kv_key_cmp(fk, fl, hi, hil) <= 0 && !nth--) {
            *a = at;
            *b = i;
            return 1;
        }
        if (kv_seg_last_key(l->l1[i].seg, &lk, &ll) == EFS_OK && (!hi || kv_key_cmp(lk, ll, hi, hil) > 0)) {
            hi = lk;
            hil = ll;
            at = i;
        }
    }
    return 0;
}

/* K543: level 1 segments are disjoint, and a point get reads only one of them. Two over one range, left by a
 * compaction of an earlier version, hide rows and can bring deleted ones back: name them. A segment whose last key
 * cannot be read hides its pair from that test, and is the likely damaged one: it gets its own line. */
static void report_l1_overlaps(const struct kv_lsm *l)
{
    const uint8_t *fk, *lk, *hi = NULL;
    uint32_t fl, ll, hil = 0, at = 0;

    for (uint32_t i = 0; i < l->n_l1; i++) {
        int rc = kv_seg_last_key(l->l1[i].seg, &lk, &ll);
        if (rc != EFS_OK && rc != EFS_ERR_NOMEM) /* a failed malloc says nothing about the store */
            /* sync: startup, before the reporter exists */
            fprintf(stderr, "kv-lsm: %s: the last block of level 1 segment seg-1-%010llu.sst cannot be read (rc %d):"
                    " this server's metadata may be damaged; stop this server and do not let it supply its metadata to"
                    " another (K543)\n", l->dir, (unsigned long long)l->l1[i].seq, rc);
        if (hi && kv_seg_first_key(l->l1[i].seg, &fk, &fl) == EFS_OK && kv_key_cmp(fk, fl, hi, hil) <= 0)
            /* sync: startup, before the reporter exists */
            fprintf(stderr, "kv-lsm: %s: level 1 segments seg-1-%010llu.sst and seg-1-%010llu.sst cover one key range:"
                    " reads of this store can miss rows and return deleted ones; stop this server and do not let it supply its"
                    " metadata to another (K543)\n", l->dir,
                    (unsigned long long)l->l1[at].seq, (unsigned long long)l->l1[i].seq);
        if (rc == EFS_OK && (!hi || kv_key_cmp(lk, ll, hi, hil) > 0)) {
            hi = lk;
            hil = ll;
            at = i;
        }
    }
}

static uint64_t manifest_fnv(uint64_t h, const char *s)
{
    for (; *s; s++)
        h = (h ^ (uint8_t)*s) * MANIFEST_FNV_PRIME;
    return h;
}

static int manifest_store(const char *dir, const struct manifest_snap *m, int *bad)
{
    char path[KV_LSM_PATH_MAX + 32];
    char tmp[KV_LSM_PATH_MAX + 32];
    char row[64];
    FILE *f;
    uint32_t i;
    uint64_t h = MANIFEST_FNV_BASIS;
    char hdr[64];

    snprintf(path, sizeof(path), "%s/MANIFEST", dir);
    snprintf(tmp, sizeof(tmp), "%s/MANIFEST.tmp", dir);
    f = fopen(tmp, "wb");
    if (!f) {
        kv_note_bad(bad);
        return EFS_ERR_IO;
    }
    snprintf(hdr, sizeof(hdr), "KVLSM2 %llu %u\n", (unsigned long long)m->next_seq, m->required);
    if (fputs(hdr, f) < 0)
        goto fail;
    h = manifest_fnv(h, hdr);
    for (i = 0; i < m->n_l0 + m->n_l1; i++) {
        snprintf(row, sizeof(row), "%d %llu\n", i < m->n_l0 ? 0 : 1, (unsigned long long)m->seq[i]);
        if (fputs(row, f) < 0)
            goto fail;
        h = manifest_fnv(h, row);
    }
    if (fprintf(f, "END %u %016llx\n", m->n_l0 + m->n_l1, (unsigned long long)h) < 0)
        goto fail;
    if (fflush(f) != 0 || fsync(fileno(f)) != 0)
        goto fail;
    if(fclose(f)!=0) {
        kv_note_bad(bad);unlink(tmp);return EFS_ERR_IO;
    }
    (void)query_checkpoint_write(dir,m->lineage,m->revision,tmp);
    if (rename(tmp, path) != 0) {
        kv_note_bad(bad);
        unlink(tmp);
        return EFS_ERR_IO;
    }
    int rc = kv_sync_dir(dir);
    if (rc != EFS_OK)
        kv_note_bad(bad);
    return rc;

fail:
    kv_note_bad(bad);
    fclose(f);
    unlink(tmp);
    return EFS_ERR_IO;
}

int kv_manifest_write(struct kv_lsm *l)
{
    struct manifest_snap *m = manifest_take(l);
    int rc = m ? manifest_store(l->dir, m, &l->store_bad) : EFS_ERR_NOMEM;
    free(m);
    return rc;
}

int kv_manifest_publish(struct kv_lsm *l, int drop_mu)
{
    while (l->manifest_busy)
        lsm_cond_wait(l, &l->cv);
    struct manifest_snap *m = manifest_take(l);
    if (!m)
        return EFS_ERR_NOMEM;
    l->manifest_busy = 1;
    int rc;
    if (drop_mu) {
        lsm_unlock(l);
        rc = manifest_store(l->dir, m, &l->store_bad);
        lsm_lock(l);
    } else {
        int yielded = lsm_view_yield(l);
        rc = manifest_store(l->dir, m, &l->store_bad);
        lsm_view_reclaim(l, yielded);
    }
    l->manifest_busy = 0;
    pthread_cond_broadcast(&l->cv);
    free(m);
    return rc;
}

/* A fresh store gets its MANIFEST before its log. */
static int durable_format(struct kv_lsm *l)
{
    if (l->durable_reader)
        return EFS_OK;
    /* A store from before the numbered log may have only its "wal": refuse it untouched. */
    char old[KV_LSM_PATH_MAX + 32];
    snprintf(old, sizeof(old), "%s/wal", l->dir);
    if (access(old, F_OK) == 0) {
        /* sync: startup, before the reporter exists */
        fprintf(stderr, "kv-lsm: %s is an unnumbered log from an older build; refusing\n", old);
        return EFS_ERR_PROTO;
    }
    /* Every capability at once: a binary that accepts a numbered log has them all, so raising one later would
     * protect nothing and would put a MANIFEST write and its wait on the apply path. */
    l->required_reader = EFS_KV_READER_SUPPORTED;
    int rc = kv_manifest_write(l);
    if (!rc)
        l->durable_reader = l->required_reader;
    return rc;
}

/* Any .sst the MANIFEST does not list is a crashed flush or compaction
 * output; the MANIFEST rename is the only commit point. */
static void gc_orphans(struct kv_lsm *l)
{
    DIR *d = opendir(l->dir);
    struct dirent *de;

    if (!d)
        return;
    while ((de = readdir(d))) {
        int level = -1;
        unsigned long long seq = 0;
        uint32_t i;
        int live = 0;
        char path[KV_LSM_PATH_MAX + 64];

        if (sscanf(de->d_name, "seg-%d-%llu.sst", &level, &seq) != 2) {
            size_t n = strlen(de->d_name);
            if (n > 4 && strcmp(de->d_name + n - 4, ".tmp") == 0) {
                snprintf(path, sizeof(path), "%s/%s", l->dir, de->d_name);
                unlink(path);
            }
            continue;
        }
        for (i = 0; i < l->n_l0 && !live; i++)
            live = l->l0[i].seq == seq && level == 0;
        for (i = 0; i < l->n_l1 && !live; i++)
            live = l->l1[i].seq == seq && level == 1;
        if (!live) {
            snprintf(path, sizeof(path), "%s/%s", l->dir, de->d_name);
            unlink(path);
        }
    }
    closedir(d);
}

int kv_l0_reserve(struct kv_lsm *l, uint32_t need)
{
    struct seg_slot *p;
    uint32_t cap;

    if (need <= l->l0_cap)
        return EFS_OK;
    cap = l->l0_cap ? l->l0_cap : 16u;
    while (cap < need) {
        if (cap > (1u << 20))
            return EFS_ERR_NOMEM;
        cap *= 2u;
    }
    p = realloc(l->l0, (size_t)cap * sizeof(*p));
    if (!p)
        return EFS_ERR_NOMEM;
    l->l0 = p;
    l->l0_cap = cap;
    return EFS_OK;
}

uint64_t kv_l0_bytes(const struct kv_lsm *l)
{
    uint64_t n = 0;
    uint32_t i;

    for (i = 0; i < l->n_l0; i++)
        n += kv_seg_data_bytes(l->l0[i].seg);
    return n;
}

int kv_l1_reserve(struct kv_lsm *l, uint32_t need)
{
    struct seg_slot *p;
    uint32_t cap;

    if (need <= l->l1_cap)
        return EFS_OK;
    cap = l->l1_cap ? l->l1_cap : 16u;
    while (cap < need) {
        if (cap > (1u << 30))
            return EFS_ERR_NOMEM;
        cap *= 2u;
    }
    p = realloc(l->l1, (size_t)cap * sizeof(*p));
    if (!p)
        return EFS_ERR_NOMEM;
    l->l1 = p;
    l->l1_cap = cap;
    return EFS_OK;
}

int kv_l1_cmp(const void *a, const void *b)
{
    const struct seg_slot *x = a, *y = b;
    const uint8_t *xk = NULL, *yk = NULL;
    uint32_t xl = 0, yl = 0;

    if (kv_seg_first_key(x->seg, &xk, &xl) != EFS_OK)
        return 1;
    if (kv_seg_first_key(y->seg, &yk, &yl) != EFS_OK)
        return -1;
    return kv_key_cmp(xk, xl, yk, yl);
}

/* K407 part 2: a missing MANIFEST with segment files present means the list was lost, not that the store is
 * new. Count the segment files (the names gc_orphans() would collect). EFS_OK when there are none; otherwise
 * refuse, and delete nothing. */
static int manifest_lost_check(const char *dir)
{
    DIR *d = opendir(dir);
    struct dirent *de;
    unsigned n = 0;

    if (!d)
        return EFS_ERR_IO;
    errno = 0;
    while ((de = readdir(d))) {
        int level = -1;
        unsigned long long seq = 0;

        if (sscanf(de->d_name, "seg-%d-%llu.sst", &level, &seq) == 2)
            n++;
    }
    if (errno != 0) {
        closedir(d);
        return EFS_ERR_IO;
    }
    closedir(d);
    if (n == 0)
        return EFS_OK;
    /* sync: startup, before the reporter exists */
    fprintf(stderr, "kv-lsm: %s has %u segment file(s) and no MANIFEST; refusing, nothing deleted\n", dir, n);
    return EFS_ERR_PROTO;
}

static int manifest_load(struct kv_lsm *l)
{
    char path[KV_LSM_PATH_MAX + 32];
    char spath[KV_LSM_PATH_MAX + 64];
    FILE *f;
    char line[128];
    unsigned long long ns = 0;
    uint64_t h = MANIFEST_FNV_BASIS;
    int rc = EFS_OK;

    snprintf(path, sizeof(path), "%s/MANIFEST", l->dir);
    f = fopen(path, "rb");
    if (!f)
        /* A missing list is an empty store only with no segment file; any other failure would let gc_orphans unlink live segments. */
        return errno == ENOENT ? manifest_lost_check(l->dir) : EFS_ERR_IO;
    unsigned requirements=0;char extra;
    if (!fgets(line, sizeof(line), f)) {
        fclose(f);
        return EFS_ERR_PROTO;
    }
    {
        /* Refuse unknown or archived capabilities before opening any rows. */
        char canonical[128];
        if(sscanf(line,"KVLSM2 %llu %u %c",&ns,&requirements,&extra)!=2 ||
           !(requirements & EFS_KV_READER_WAL_NUMBERED) || (requirements & ~EFS_KV_READER_SUPPORTED)) {
            /* sync: startup, before the reporter exists */
            fprintf(stderr,"kv-lsm: %s/MANIFEST has an unsupported or malformed "
                    "reader requirement (%.40s); refusing\n",l->dir,line);
            fclose(f);return EFS_ERR_PROTO;
        }
        snprintf(canonical,sizeof(canonical),"KVLSM2 %llu %u\n",ns,requirements);
        if(strcmp(line,canonical)){fclose(f);return EFS_ERR_PROTO;}
        h = manifest_fnv(MANIFEST_FNV_BASIS, line); /* K418: the header is under the end-line hash */
        l->required_reader=l->durable_reader=requirements;
    }
    l->next_seq = ns;
    /* K418: rows count and hash up to the end line; EOF without it, or a count or hash that differs, is refused. */
    uint64_t rows = 0;
    unsigned long long want_rows = 0, want_hash = 0;
    int ended = 0;
    while (fgets(line, sizeof(line), f)) {
        int level;
        unsigned long long seq;
        struct kv_seg *s = NULL;

        if (!strncmp(line, "END ", 4)) {
            char canon[64];
            if (sscanf(line, "END %llu %llx", &want_rows, &want_hash) != 2) {
                rc = EFS_ERR_PROTO;
                break;
            }
            snprintf(canon, sizeof(canon), "END %llu %016llx\n", want_rows, want_hash);
            if (strcmp(line, canon)) {
                rc = EFS_ERR_PROTO;
                break;
            }
            ended = 1;
            break;
        }
        h = manifest_fnv(h, line);
        rows++;
        if (sscanf(line, "%d %llu", &level, &seq) != 2) {
            rc = EFS_ERR_PROTO;
            break;
        }
        if (level != 0 && level != 1) {
            rc = EFS_ERR_PROTO;
            break;
        }
        /* L0 and L1 are both growable lists. Admission is L0 bytes. */
        if (level == 0) {
            rc = kv_l0_reserve(l, l->n_l0 + 1);
            if (rc != EFS_OK)
                break;
        }
        if (level == 1) {
            rc = kv_l1_reserve(l, l->n_l1 + 1);
            if (rc != EFS_OK)
                break;
        }
        kv_seg_path(l, level, seq, spath, sizeof(spath));
        rc = kv_seg_open(spath, &s);
        if (rc != EFS_OK)
            break;
        if (level == 0) {
            seg_slot_set(&l->l0[l->n_l0], s);
            l->l0[l->n_l0].seq = seq;
            l->l0[l->n_l0].level = 0;
            l->n_l0++;
        } else {
            seg_slot_set(&l->l1[l->n_l1], s);
            l->l1[l->n_l1].seq = seq;
            l->l1[l->n_l1].level = 1;
            l->n_l1++;
        }
    }
    /* A read error ends the loop like EOF; the rows after it must not be taken as absent. */
    if (rc == EFS_OK && ferror(f))
        rc = EFS_ERR_IO;
    /* The end line must be last and must match the rows read; without it the list may be cut short. */
    if (rc == EFS_OK && (!ended || fgets(line, sizeof(line), f) != NULL ||
                         rows != want_rows || h != want_hash)) {
        /* sync: startup, before the reporter exists */
        fprintf(stderr, "kv-lsm: %s/MANIFEST has no end line or its rows do not match (%llu rows read); refusing, nothing deleted\n",
                l->dir, (unsigned long long)rows);
        rc = EFS_ERR_PROTO;
    }
    fclose(f);
    if (rc != EFS_OK)
        return rc;
    /* MANIFEST order is L0 recency authority. An async fold reserves its
     * output id while unlocked, possibly AFTER a newer concurrent flush.
     * Publication keeps that newer flush ahead of the older folded values;
     * sorting by allocation id on restart would reverse that ordering and
     * resurrect stale values/tombstones.
     * Keep exactly the order atomically persisted by the publisher. */
    if (l->n_l1 > 1)
        qsort(l->l1, l->n_l1, sizeof(l->l1[0]), kv_l1_cmp);
    report_l1_overlaps(l);
    kv_candidates_changed(l);
    return EFS_OK;
}

/* --- reads ----------------------------------------------------------- */
#include "kv_candidates.h"

/* EFS_OK with *op, or NOT_FOUND when no level speaks about the key.
 * The outermost shared reader drops view_rw only around a pinned
 * segment pread. Writers and nested readers keep their locks. The
 * memtables are newer than every segment and rechecked after each pread. */
static int lookup_mt(struct kv_lsm *l, const uint8_t *key, uint32_t klen,
                     struct kv_buf *out, uint8_t *op)
{
    int found;
    const struct kv_mtab *mt = &l->pending_mt;
    uint32_t at = kv_mtab_pos(mt, key, klen, &found);
    if(!found) {
        mt = &l->mt;
        at = kv_mtab_pos(mt, key, klen, &found);
    }
    if (!found && l->imm) {
        mt = &l->imm->mt;
        at = kv_mtab_pos(mt, key, klen, &found);
    }

    if (!found)
        return EFS_ERR_NOT_FOUND;
    *op = mt->e[at]->op;
    return kv_buf_set(out, mt->e[at]->val, mt->e[at]->vlen);
}

struct lsm_view {
    uint32_t n0, n1;
    struct kv_seg *a, *b;
    uint64_t revision;
};

static void lsm_view_get(struct kv_lsm *l, struct lsm_view *v)
{
    v->n0 = l->n_l0;
    v->n1 = l->n_l1;
    v->a = v->n0 ? l->l0[0].seg : NULL;
    v->b = v->n1 ? l->l1[0].seg : NULL;
    v->revision = l->segment_revision;
}

static int lsm_view_same(const struct lsm_view *x, const struct lsm_view *y)
{
    return x->revision == y->revision && x->n0 == y->n0 &&
           x->n1 == y->n1 && x->a == y->a && x->b == y->b;
}

static int lookup_locked(struct kv_lsm *l, const uint8_t *key, uint32_t klen,
                         struct kv_buf *out, uint8_t *op)
{
    uint32_t i;
    int kr = kv_key_range(key, klen);
    int rc = lookup_mt(l, key, klen, out, op);

    if (rc != EFS_ERR_NOT_FOUND)
        return rc;
    struct kv_candidates candidates;
    kv_candidates_init(l, &candidates, key, klen, key, klen, 1, 0);
    while ((i = kv_candidates_next(l, &candidates)) < l->n_l0+l->n_l1) {
        const struct seg_slot *sl = i < l->n_l0 ? &l->l0[i] : &l->l1[i-l->n_l0];
        if (seg_slot_excludes(sl, kr))
            continue;
        rc = kv_seg_get(sl->seg, key, klen, out, op);
        if (rc != EFS_ERR_NOT_FOUND)
            return rc;
    }
    return EFS_ERR_NOT_FOUND;
}

static int lookup(struct kv_lsm *l, const uint8_t *key, uint32_t klen,
                  struct kv_buf *out, uint8_t *op)
{
    int guard = 0;
    int kr = kv_key_range(key, klen);
    kv_seg_apply_io_forget(); /* only this call's failed read may be counted */
    if (apply_staging(l)) {
        int found;
        uint32_t at = kv_mtab_pos(&apply_scope.mt, key, klen, &found);
        if (found) {
            struct kv_ent *e = apply_scope.mt.e[at];
            *op = e->op;
            return kv_buf_set(out, e->val, e->vlen);
        }
    }

    for (;;) {
        struct lsm_view snap;
        uint32_t i, n;
        int rc;

        if (guard++ > 16)
            return lookup_locked(l, key, klen, out, op);
        rc = lookup_mt(l, key, klen, out, op);
        if (rc != EFS_ERR_NOT_FOUND)
            return rc;
        lsm_view_get(l, &snap);
        n = l->n_l0 + l->n_l1;
        struct kv_candidates candidates;
        kv_candidates_init(l, &candidates, key, klen, key, klen, 1, 0);
        while ((i = kv_candidates_next(l, &candidates)) < n) {
            const struct seg_slot *sl = i < l->n_l0 ? &l->l0[i]
                                                    : &l->l1[i - l->n_l0];
            struct kv_seg *s;
            struct kv_seg_io io;
            uint8_t *blk = NULL;
            int need_io = 0;

            /* One int compare against the slot's range span; the two
             * key compares inside the probe are for the segments that
             * survive it. */
            if (seg_slot_excludes(sl, kr))
                continue;
            s = sl->seg;
            rc = kv_seg_probe(s, key, klen, out, op, &need_io, &io);
            if (rc != EFS_OK || !need_io) {
                if (rc != EFS_ERR_NOT_FOUND)
                    return rc;
                continue;
            }
            kv_seg_pin(s);
            /* Only the outermost shared reader drops its lock around the
             * pread; writers and nested readers stay held. */
            int shared = !lsm_writer_owned(l) && lsm_reader_outermost(l);
            if (shared)
                pthread_rwlock_unlock(&l->view_rw);
            rc = kv_seg_read(&io, &blk);
            if (shared)
                pthread_rwlock_rdlock(&l->view_rw);
            if (rc != EFS_OK) {
                /* counted under the pin: a compaction during the pread leaves it the only reference */
                rc = apply_read_failed(l, rc, key, klen);
                kv_seg_unpin(s);
                return rc;
            }
            {
                struct lsm_view now;

                lsm_view_get(l, &now);
                rc = kv_seg_install(s, &io, blk, key, klen, out, op);
                kv_seg_unpin(s);
                if (!lsm_view_same(&snap, &now) || rc == EFS_ERR_AGAIN)
                    goto restart;
            }
            /* A put that landed during the pread is in the memtable and
             * is newer than this segment. A miss here still has to walk
             * older segments: the name is absent only if every level
             * says so. */
            {
                int mrc = lookup_mt(l, key, klen, out, op);

                if (mrc != EFS_ERR_NOT_FOUND)
                    return mrc;
            }
            if (rc != EFS_ERR_NOT_FOUND)
                return rc;
        }
        /* The view stays locked since the initial search or the last
         * post-pread recheck. No newer memtable entry can appear here. */
        {
            struct lsm_view now;

            lsm_view_get(l, &now);
            if (!lsm_view_same(&snap, &now))
                goto restart;
        }
        return EFS_ERR_NOT_FOUND;
    restart:
        ;
    }
}

int kv_seg_merge_first(struct kv_seg_iter *it, const uint8_t *first, uint32_t first_len, const uint8_t **key,
                       uint32_t *klen, const uint8_t **val, uint32_t *vlen, uint8_t *op)
{
    int rc;

    kv_seg_iter_set_seq(it, 1);
    rc = kv_seg_iter_next(it, key, klen, val, vlen, op);
    if (rc == EFS_ERR_NOT_FOUND || (rc == EFS_OK && kv_key_cmp(*key, *klen, first, first_len) != 0))
        return EFS_ERR_PROTO;
    return rc;
}

int kv_msrc_advance(struct kv_lsm *l, struct msrc *s, const uint8_t *lower,
                    uint32_t lower_len)
{
    for (;;) {
        if (!s->it) {
            const struct kv_mtab *m = s->mt ? s->mt : &l->mt;
            if (s->mi >= m->n) {
                s->done = 1;
                return EFS_OK;
            }
            s->key = m->e[s->mi]->key;
            s->klen = m->e[s->mi]->klen;
            s->val = m->e[s->mi]->val;
            s->vlen = m->e[s->mi]->vlen;
            s->op = m->e[s->mi]->op;
            s->mi++;
        } else {
            int rc = kv_seg_iter_next(s->it, &s->key, &s->klen, &s->val,
                                      &s->vlen, &s->op);
            if (rc == EFS_ERR_NOT_FOUND) {
                s->done = 1;
                return EFS_OK;
            }
            if (rc != EFS_OK)
                return rc;
        }
        if (lower_len == 0 ||
            kv_key_cmp(s->key, s->klen, lower, lower_len) >= 0)
            return EFS_OK;
    }
}

/* Merges memtable and every segment in precedence order. Newest wins per
 * key; tombstones are consumed, never emitted.
 *
 * `prefix` bounds the range and `start` (optional) is where to begin inside
 * it, so resuming a paged scan seeks every source instead of replaying the
 * range. The termination test stays on `prefix`: `start` moves the cursor,
 * it never widens or narrows what qualifies. */
/* W44 step a: what the calling thread's prefix scans cost. Per thread so
 * the GC thread's numbers are not mixed with handler lookups; read and
 * reset by efs_kv_lsm_scan_stats. */
static __thread struct efs_kv_scan_stats t_scan_stats;

void efs_kv_lsm_scan_stats(struct efs_kv_scan_stats *out, int reset)
{
    if (out)
        *out = t_scan_stats;
    if (reset)
        memset(&t_scan_stats, 0, sizeof(t_scan_stats));
}

struct scan_work_bound {
    uint32_t max_keys, consumed, last_len;
    uint8_t last[EFS_KV_KEY_MAX];
};


static int merge_scan(struct kv_lsm *l, int private_read,
                      const uint8_t *prefix, uint32_t plen,
                      const uint8_t *start, uint32_t slen,
                      int (*cb)(void *user, const uint8_t *key, uint32_t klen,
                                const uint8_t *val, uint32_t vlen),
                      void *user, struct scan_work_bound *bound)
{
    struct msrc stack_src[KV_SCAN_STACK_SRCS];
    struct msrc *src = stack_src;
    const uint8_t *seek = slen ? start : prefix;
    uint32_t seek_len = slen ? slen : plen;
    uint32_t nsrc = 0, i, cap = KV_SCAN_STACK_SRCS;
    uint32_t need = 1 + (l->pending_mt.n != 0) + (l->imm != NULL) + apply_staging(l);
    _Static_assert(sizeof(stack_src) / sizeof(*stack_src) == KV_SCAN_STACK_SRCS, "cap is the array");
    struct kv_candidates candidates, sizing;
    int src_heap = 0;
    int rc = EFS_OK;
    int from_cb = 0;

    t_scan_stats.scans++;
    kv_seg_apply_io_forget();
    kv_candidates_init(l, &candidates, seek, seek_len, prefix, plen, 0, private_read);
    sizing = candidates;
    if (private_read) {
        /* Size only relevant sources. The old allocation used every source
         * segment even for a point/prefix lookup and grew with the namespace. */
        need=1+(l->pending_mt.n!=0)+(l->imm!=NULL);
        for(i=0;i<l->n_l0+l->n_l1;i++){
            struct seg_slot *sl=i<l->n_l0?&l->l0[i]:&l->l1[i-l->n_l0];
            int excluded=0;
            if(seek_len){rc=kv_seg_snapshot_excludes(sl->seg,seek,seek_len,prefix,plen,&excluded);if(rc)return rc;}
            if(excluded)continue;
            if(need==KV_LSM_SNAPSHOT_SCAN_SEGS+1)return EFS_ERR_BUSY;
            need++;
        }
    } else {
        while (kv_candidates_next(l, &sizing) < l->n_l0+l->n_l1)
            need++;
    }
    if (need > cap) {
        src = calloc(need, sizeof(*src));
        if (!src)
            return apply_read_failed(l, EFS_ERR_NOMEM, seek, seek_len);
        src_heap = 1;
        cap = need;
    } else {
        memset(src, 0, need * sizeof(*src));
    }
    if (apply_staging(l)) {
        src[nsrc].mt = &apply_scope.mt;
        if (seek_len) {
            int found;
            src[nsrc].mi = kv_mtab_pos(&apply_scope.mt, seek, seek_len, &found);
        }
        nsrc++;
    }
    if(l->pending_mt.n) {
        src[nsrc].mt = &l->pending_mt;
        if(seek_len) {
            int found;
            src[nsrc].mi=kv_mtab_pos(&l->pending_mt,seek,seek_len,&found);
        }
        nsrc++;
    }
    src[nsrc].mt = &l->mt;
    src[nsrc].mi = 0;
    if (l->mt.n && seek_len) {
        int found;
        src[nsrc].mi = kv_mtab_pos(&l->mt, seek, seek_len, &found);
    }
    nsrc++;
    if (l->imm) {
        src[nsrc].mt = &l->imm->mt;
        if (seek_len) {
            int found;
            src[nsrc].mi = kv_mtab_pos(&l->imm->mt, seek, seek_len, &found);
        }
        nsrc++;
    }
    while ((i = kv_candidates_next(l, &candidates)) < l->n_l0+l->n_l1) {
        struct seg_slot *sl = i < l->n_l0 ? &l->l0[i] : &l->l1[i - l->n_l0];

        /* L1 is range-partitioned: a 3-byte txn-record prefix lives in
         * one or two of its segments. Opening the rest cost one pread
         * each under l->mu on every PREPARE/RESOLVE apply. */
        if(seek_len){
            int excluded=0;
            if(private_read){rc=kv_seg_snapshot_excludes(sl->seg,seek,seek_len,prefix,plen,&excluded);if(rc)goto out;}
            else excluded=kv_seg_excludes(sl->seg,seek,seek_len,prefix,plen);
            if(excluded)continue;
        }
        if (nsrc >= cap) {
            rc = EFS_ERR_NOMEM;
            goto out;
        }
        rc = kv_seg_iter_open(sl->seg, &src[nsrc].it);
        if (rc != EFS_OK)
            goto out;
        kv_seg_iter_set_private(src[nsrc].it,private_read);
        rc = kv_seg_iter_seek(src[nsrc].it, seek, seek_len);
        if (rc != EFS_OK)
            goto out;
        nsrc++;
        t_scan_stats.segs++;
    }
    for (i = 0; i < nsrc; i++) {
        rc = kv_msrc_advance(l, &src[i], seek, seek_len);
        if (rc != EFS_OK)
            goto out;
    }
    for (;;) {
        uint32_t win = nsrc;
        const struct msrc *second = NULL;
        int tied;

        /* Keep the two lowest heads. Strict comparison preserves the
         * newest source on ties, including a winning tombstone. */
        for (i = 0; i < nsrc; i++) {
            if (src[i].done)
                continue;
            if (second && kv_key_cmp(src[i].key, src[i].klen, second->key,
                                      second->klen) >= 0)
                continue;
            if (win == nsrc ||
                kv_key_cmp(src[i].key, src[i].klen, src[win].key,
                           src[win].klen) < 0) {
                if (win != nsrc)
                    second = &src[win];
                win = i;
            } else {
                second = &src[i];
            }
        }
        if (win == nsrc)
            break;
        tied = second && kv_key_cmp(src[win].key, src[win].klen, second->key,
                                    second->klen) == 0;
consume:
        if (!kv_has_prefix(src[win].key, src[win].klen, prefix, plen))
            break; /* ordered, so nothing further can match */
        if (bound && bound->consumed == bound->max_keys) {
            rc = 1;
            goto out;
        }
        t_scan_stats.keys++;
        if (src[win].op == KV_OP_PUT) {
            t_scan_stats.emitted++;
            rc = cb(user, src[win].key, src[win].klen, src[win].val,
                    src[win].vlen);
            if (rc != 0) {
                from_cb = 1;
                goto out;
            }
        } else {
            t_scan_stats.tombstones++;
        }
        /* Work includes hidden tombstones. Only consumed keys advance the
         * work cursor; a callback refusal retains its own live-row cursor. */
        if (bound) {
            if (src[win].klen > sizeof(bound->last)) { rc=EFS_ERR_INVAL;goto out; }
            memcpy(bound->last,src[win].key,src[win].klen);
            bound->last_len=src[win].klen;bound->consumed++;
        }
        for (i = 0; tied && i < nsrc; i++) {
            if (src[i].done || i == win)
                continue;
            if (kv_key_cmp(src[i].key, src[i].klen, src[win].key,
                           src[win].klen) != 0)
                continue;
            rc = kv_msrc_advance(l, &src[i], seek, seek_len);
            if (rc != EFS_OK)
                goto out;
        }
        rc = kv_msrc_advance(l, &src[win], seek, seek_len);
        if (rc != EFS_OK)
            goto out;
        /* With no ties, no other iterator moved. Reuse this winner only
         * while strictly ahead. Equality needs a fresh precedence check. */
        if (!tied && !src[win].done &&
            (!second || kv_key_cmp(src[win].key, src[win].klen, second->key,
                                   second->klen) < 0))
            goto consume;
    }

out:
    if (!from_cb)
        rc = apply_read_failed(l, rc, seek, seek_len);
    for (i = 0; i < nsrc; i++)
        kv_seg_iter_close(src[i].it);
    if (src_heap)
        free(src);
    return rc;
}

/* --- efs_kv_ops ------------------------------------------------------ */


/* Depth of the calling thread's dead-inode cleanup scope; see kv_lsm.h. */
static __thread unsigned lsm_cleanup_depth;
void efs_kv_lsm_cleanup_scope(int enter)
{
    if (enter) lsm_cleanup_depth++;
    else if (lsm_cleanup_depth) lsm_cleanup_depth--;
}

static int cleanup_kind(const uint8_t *key, uint32_t len, uint8_t op)
{
    return len>=3 && op==EFS_KV_DEL && (key[2]==EFS_KV_KIND_INODE ||
           key[2]==EFS_KV_KIND_LANE || key[2]==EFS_KV_KIND_DIR_LANE ||
           key[2]==EFS_KV_KIND_APPEND_CUR);
}

static unsigned ino_slot(uint64_t ino)
{
    return (unsigned)((ino * 0x9E3779B97F4A7C15ull) >> 52); /* 0..4095 */
}

/* K269: the inode number is at offset 3, or 4 in a wrapped intent or reduce
 * key. Every kind the reduction reads must be listed here. */
static void ino_dirty(struct kv_lsm *l, const uint8_t *key, uint32_t len)
{
    uint32_t at;
    switch (key[2]) {
    case EFS_KV_KIND_INODE: case EFS_KV_KIND_LANE: case EFS_KV_KIND_DIR_LANE: case EFS_KV_KIND_APPEND_CUR:
        at=3; break;
    case EFS_KV_KIND_INTENT: case EFS_KV_KIND_REDUCE:
        at=4; break;
    default: return;
    }
    if (len<at+8) return;
    uint64_t ino=0;
    for (unsigned i=0;i<8;i++) ino=ino<<8|key[at+i];
    l->ino_revision[ino_slot(ino)]++;
}

static void metadata_dirty(struct kv_lsm *l, const uint8_t *key, uint32_t len,uint8_t op,
                           int cleanup)
{
    if (len<3) return;
    ino_dirty(l,key,len);
    uint32_t shard=((uint32_t)key[0]<<8)|key[1];
    if (shard>EFS_KV_SHARD_MASK) return;
    if (l->query_tracking && (key[2]==EFS_KV_KIND_INTENT || key[2]==EFS_KV_KIND_GUARD ||
        key[2]==EFS_KV_KIND_REDUCE || key[2]==EFS_KV_KIND_DECISION)) {
        if (l->transaction_revision!=UINT64_MAX) l->transaction_revision++;
        unsigned kind=key[2]==EFS_KV_KIND_INTENT?0:key[2]==EFS_KV_KIND_GUARD?1:
                      key[2]==EFS_KV_KIND_REDUCE?2:3;
        unsigned slot=2*kind+(op==EFS_KV_DEL);
        if(l->transaction_activity[slot]!=UINT64_MAX)l->transaction_activity[slot]++;
    }
    switch (key[2]) {
    case EFS_KV_KIND_INODE: case EFS_KV_KIND_DENTRY: case EFS_KV_KIND_LANE: case EFS_KV_KIND_DIR_LANE:
    case EFS_KV_KIND_INTENT: case EFS_KV_KIND_GUARD: case EFS_KV_KIND_REDUCE:
    case EFS_KV_KIND_DECISION: case EFS_KV_KIND_PVER: case EFS_KV_KIND_DSEQ:
    case EFS_KV_KIND_EXPORT: case EFS_KV_KIND_APPEND_CUR:
        if(l->query_revision[shard]!=UINT64_MAX)l->query_revision[shard]++;
        /* Cleanup of an already-unlinked inode changes no published name.
         * The query revision above still forces an exact rebuild of this
         * shard; only the refresh trigger waits for another change. */
        if((lsm_cleanup_depth || cleanup) && cleanup_kind(key,len,op)) {
            if(l->query_tracking && l->cleanup_deferred!=UINT64_MAX)l->cleanup_deferred++;
            break;
        }
        if(l->query_tracking && l->metadata_revision[shard]!=UINT64_MAX) {
            l->metadata_revision[shard]++;
#if EFS_FAULTS
            /* Numeric diagnostic only; count exactly the refresh triggers,
             * including cleanup that was not deferred by the rule above. */
            if(l->dirty_trace_enabled && l->dirty_kind[key[2]][op==EFS_KV_DEL]!=UINT64_MAX)
                l->dirty_kind[key[2]][op==EFS_KV_DEL]++;
#endif
        }
        break;
    default: break;
    }
}

static int lsm_batch_committed(void *ctx, const struct efs_kv_item *items, uint32_t n)
{
    struct kv_lsm *l = ctx;
    uint64_t seq = 0;
    uint32_t i;
    int rc, arc;

    if (!l || (n > 0 && !items))
        return EFS_ERR_INVAL;
    /* A flag check before the WAL append: mu suffices. The exclusive view
     * is taken once, below, for the memtable update. */
    lsm_peek_lock(l);
    if (l->fail_next_batch) {
        l->fail_next_batch = 0;
        lsm_peek_unlock(l);
        return EFS_ERR_IO;
    }
    if (l->io_failed) {
        lsm_peek_unlock(l);
        return EFS_ERR_IO;
    }
    lsm_peek_unlock(l);
    if (n == 0)
        return EFS_OK;
    /* Durable first unless a sync-hold is open: then the record is written
     * and applied, and kv_wal_hold(0) fsyncs the group. Concurrent batches
     * still share one fsync when hold is off. */
    arc = kv_wal_append(l->wal, items, n, &seq);
    if (arc != EFS_OK && seq == 0)
        return arc;
    lsm_lock(l);
    /* Apply in log order: a crash replays the WAL, so the visible order must
     * be the logged order even when several batches shared one fsync. */
    while (l->apply_next != seq && !l->io_failed)
        lsm_cond_wait(l, &l->cv);
    if (l->apply_next != seq) {
        lsm_unlock(l);
        return EFS_ERR_IO;
    }
    if (arc != EFS_OK)
        l->io_failed = 1;
    rc = arc;
    if (rc == EFS_OK)
        rc = kv_mtab_batch(&l->pending_mt, items, n);
    /* WAL/apply order and visibility still share this mutex; buffered entries
     * are newer scan/get sources. */
    if(rc==EFS_OK)
        rc=kv_mtab_merge_full(&l->mt,&l->pending_mt);
    /* The record is durable already. Refuse further writes after any failed
     * RAM apply; cold replay remains the source of truth. */
    if (rc != EFS_OK)
        l->io_failed = 1;
    else
        for (i = 0; i < n; i++)
            metadata_dirty(l, items[i].key, items[i].klen, items[i].op,
                           lsm_commit_cleanup ? lsm_commit_cleanup[i] : 0);
    /* Publish the applied WAL watermark first: a freeze below switches the log only when nothing is
     * logged past it. */
    l->apply_next = seq + 1;
    /* K580: the batch is logged and readable, so a refused flush is not its result: raft would apply the
     * entry again. The next batch asks again; what poisons the engine in there still does. */
    if (rc == EFS_OK)
        (void)kv_maybe_flush_locked(l);
    pthread_cond_broadcast(&l->cv);
    lsm_unlock(l);
    return rc;
}

/* The last staged write to a key decides whether it is a cleanup delete. */
static int apply_cleanup_find(const uint8_t *key, uint32_t klen)
{
    for (uint32_t i=0;i<apply_scope.ncleanup;i++)
        if (apply_scope.cleanup[i].klen==klen && !memcmp(apply_scope.cleanup[i].key,key,klen))
            return (int)i;
    return -1;
}
static int apply_cleanup_note(const uint8_t *key, uint32_t klen, int cleanup)
{
    int at=apply_cleanup_find(key,klen);
    if (!cleanup) {
        if (at>=0) {
            free(apply_scope.cleanup[at].key);
            apply_scope.cleanup[at]=apply_scope.cleanup[--apply_scope.ncleanup];
        }
        return EFS_OK;
    }
    if (at>=0) return EFS_OK;
    if (apply_scope.ncleanup==apply_scope.cleanup_cap) {
        uint32_t cap=apply_scope.cleanup_cap?apply_scope.cleanup_cap*2:16;
        struct apply_cleanup_key *grown=realloc(apply_scope.cleanup,cap*sizeof(*grown));
        if (!grown) return EFS_ERR_NOMEM;
        apply_scope.cleanup=grown;apply_scope.cleanup_cap=cap;
    }
    uint8_t *copy=malloc(klen);
    if (!copy) return EFS_ERR_NOMEM;
    memcpy(copy,key,klen);
    apply_scope.cleanup[apply_scope.ncleanup++]=(struct apply_cleanup_key){klen,copy};
    return EFS_OK;
}
static void apply_cleanup_clear(void)
{
    for (uint32_t i=0;i<apply_scope.ncleanup;i++) free(apply_scope.cleanup[i].key);
    free(apply_scope.cleanup);
}

static int lsm_batch(void *ctx, const struct efs_kv_item *items, uint32_t n)
{
    struct kv_lsm *l = ctx;
    if (!l || (n && !items)) return EFS_ERR_INVAL;
    if (apply_staging(l)) {
        if (apply_scope.failed) return apply_scope.failed;
        for (uint32_t i=0; i<n; i++) {
            const struct efs_kv_item *it=&items[i];
            /* As in the WAL encoder: a DEL's val/vlen are uninitialised
             * scan-callback stack bytes, never validated. Checking them made
             * a truncate's LANE_FENCE fail INVAL on one replica only, and
             * the sticky scope failure retried that index forever. */
            if (!it->key || !it->klen || it->klen>KV_LSM_KLEN_MAX ||
                (it->op!=EFS_KV_PUT && it->op!=EFS_KV_DEL) ||
                (it->op==EFS_KV_PUT && (it->vlen>KV_LSM_VLEN_MAX || (it->vlen && !it->val))))
                return apply_scope.failed=EFS_ERR_INVAL;
            int found;
            uint32_t at=kv_mtab_pos(&apply_scope.mt,it->key,it->klen,&found);
            uint64_t bytes=apply_scope.mt.bytes;
            if (found) bytes-=apply_scope.mt.e[at]->vlen;
            else bytes+=sizeof(struct kv_ent)+sizeof(struct kv_ent *)+sizeof(uint64_t)+it->klen;
            bytes+=it->op==EFS_KV_PUT?it->vlen:0;
            if ((!found && apply_scope.mt.n==EFS_KV_APPLY_KEYS) || bytes>EFS_KV_APPLY_BYTES)
                return apply_scope.failed=EFS_ERR_TXN_FULL;
            int rc=kv_mtab_set(&apply_scope.mt,it->op,it->key,it->klen,it->val,it->vlen);
            if (rc!=EFS_OK) return apply_scope.failed=rc;
            rc=apply_cleanup_note(it->key,it->klen,lsm_cleanup_depth &&
                                  cleanup_kind(it->key,it->klen,it->op));
            if (rc!=EFS_OK) return apply_scope.failed=rc;
        }
        return EFS_OK;
    }
    int owned=apply_scope.owner==l;
    if (!owned) pthread_rwlock_rdlock(&l->writers);
    int rc=lsm_batch_committed(l,items,n);
    if (!owned) pthread_rwlock_unlock(&l->writers);
    return rc;
}

static int lsm_put(void *ctx, const uint8_t *key, uint32_t klen,
                   const uint8_t *val, uint32_t vlen)
{
    struct efs_kv_item it;

    if (!key || klen == 0 || (vlen > 0 && !val))
        return EFS_ERR_INVAL;
    it.op = EFS_KV_PUT;
    it.key = key;
    it.klen = klen;
    it.val = val;
    it.vlen = vlen;
    return lsm_batch(ctx, &it, 1);
}

static int lsm_get_held(struct kv_lsm *l, struct kv_buf *buf,
                        const uint8_t *key, uint32_t klen, uint8_t *val, uint32_t *vlen)
{
    uint8_t op = 0;
    int rc = apply_read_failed(l, lookup(l, key, klen, buf, &op), key, klen);
    if (rc == EFS_OK && op == KV_OP_DEL)
        rc = EFS_ERR_NOT_FOUND;
    if (rc == EFS_OK) {
        uint32_t need = buf->len;

        if (*vlen < need || (need > 0 && !val)) {
            *vlen = need;
            rc = EFS_ERR_INVAL;
        } else {
            if (need)
                memcpy(val, buf->p, need);
            *vlen = need;
        }
    }
    return rc;
}

static int lsm_get(void *ctx, const uint8_t *key, uint32_t klen, uint8_t *val,
                   uint32_t *vlen)
{
    struct kv_lsm *l = ctx;
    if (!l || !key || klen == 0 || !vlen)
        return EFS_ERR_INVAL;
    struct kv_buf *buf = get_buf();
    int shared = lsm_rlock(l);
    int rc = lsm_get_held(l, buf, key, klen, val, vlen);
    lsm_runlock(l, shared);
    return rc;
}

static int lsm_del(void *ctx, const uint8_t *key, uint32_t klen)
{
    struct kv_lsm *l = ctx;
    struct efs_kv_item it;
    uint8_t op = 0;
    int rc;

    if (!l || !key || klen == 0)
        return EFS_ERR_INVAL;
    int shared = lsm_rlock(l);
    rc = apply_read_failed(l, lookup(l, key, klen, get_buf(), &op), key, klen);
    lsm_runlock(l, shared);
    if (rc == EFS_OK && op == KV_OP_DEL)
        rc = EFS_ERR_NOT_FOUND;
    if (rc != EFS_OK)
        return rc;
    it.op = EFS_KV_DEL;
    it.key = key;
    it.klen = klen;
    it.val = NULL;
    it.vlen = 0;
    return lsm_batch(ctx, &it, 1);
}

static int lsm_scan_from(void *ctx, const uint8_t *prefix, uint32_t plen,
                         const uint8_t *start, uint32_t slen,
                         int (*cb)(void *user, const uint8_t *key,
                                   uint32_t klen, const uint8_t *val,
                                   uint32_t vlen),
                         void *user)
{
    struct kv_lsm *l = ctx;
    int rc;

    if (!l || !cb || (plen > 0 && !prefix) || (slen > 0 && !start))
        return EFS_ERR_INVAL;
    int shared = lsm_rlock(l);
    rc = merge_scan(l, 0, prefix, plen, start, slen, cb, user, NULL);
    lsm_runlock(l, shared);
    return rc;
}

static int lsm_scan_prefix(void *ctx, const uint8_t *prefix, uint32_t plen,
                           int (*cb)(void *user, const uint8_t *key,
                                     uint32_t klen, const uint8_t *val,
                                     uint32_t vlen),
                           void *user)
{
    return lsm_scan_from(ctx, prefix, plen, NULL, 0, cb, user);
}

static int lsm_scan(void *ctx,
                    int (*cb)(void *user, const uint8_t *key, uint32_t klen,
                              const uint8_t *val, uint32_t vlen),
                    void *user)
{
    return lsm_scan_prefix(ctx, NULL, 0, cb, user);
}

static void lsm_destroy(void *ctx)
{
    struct kv_lsm *l = ctx;

    if (!l)
        return;
    kv_flusher_stop(l);
    kv_compactor_stop(l);
    for (struct efs_kv_lsm_view *v = l->held; v; v = v->next)
        v->l = NULL; /* its flush failed: the view outlives the store with its memtable */
    l->held = NULL;
    kv_imm_unref(l->imm);
    l->imm = NULL;
    kv_wal_close(l->wal);
    drop_segs(l);
    free(l->l0);
    l->l0 = NULL;
    l->l0_cap = 0;
    free(l->l1);
    l->l1 = NULL;
    l->l1_cap = 0;
    kv_mtab_clear(&l->mt);
    kv_mtab_clear(&l->pending_mt);
    kv_buf_free(&l->scratch);
    pthread_cond_destroy(&l->flush_cv);
    pthread_cond_destroy(&l->compact_cv);
    pthread_cond_destroy(&l->cv);
    pthread_mutex_destroy(&l->mu);
    pthread_rwlock_destroy(&l->writers);
    pthread_rwlock_destroy(&l->view_rw);
    pthread_mutex_destroy(&l->peek_mu);
    pthread_mutex_destroy(&l->cand_mu);
    free(l);
}


static int lsm_decode_error(void *ctx, const uint8_t *key, uint32_t klen)
{
    struct kv_lsm *l = ctx;
    if (!l->decode_error) return EFS_ERR_PROTO;
    l->decode_error(l->decode_error_ctx, key, klen);
    if (apply_staging(l)) {
        /* A command family may normalize business rejections. Stored decode
         * refusal is not one: poison the scope itself so no masked return
         * can commit its staged rows or applied cursor. */
        apply_scope.failed = EFS_ERR_UNSUPPORTED;
        return EFS_ERR_UNSUPPORTED;
    }
    return EFS_ERR_NOT_PRIMARY;
}
static const struct efs_kv_ops lsm_ops = {
    .put = lsm_put,
    .get = lsm_get,
    .del = lsm_del,
    .scan = lsm_scan,
    .scan_prefix = lsm_scan_prefix,
    .scan_from = lsm_scan_from,
    .batch = lsm_batch,
    .destroy = lsm_destroy,
    .decode_error = lsm_decode_error,
};

int efs_kv_lsm_get_first(struct efs_kv *kv,
    const uint8_t *first, uint32_t flen, uint8_t *fval, uint32_t *fvlen,
    const uint8_t *key, uint32_t klen, uint8_t *val, uint32_t *vlen, int *first_found)
{
    if (!kv || !first || !flen || !fvlen || !key || !klen || !vlen || !first_found)
        return EFS_ERR_INVAL;
    /* Wrappers must see both calls, including faults on either key. */
    if (kv->ops != &lsm_ops) {
        int rc = efs_kv_get(kv, first, flen, fval, fvlen);
        *first_found = rc == EFS_OK;
        return rc == EFS_ERR_NOT_FOUND ? efs_kv_get(kv, key, klen, val, vlen) : rc;
    }
    struct kv_lsm *l = kv->ctx;
    if (!l)
        return EFS_ERR_INVAL;
    struct kv_buf *buf = get_buf();
    /* Do not nest lsm_get here: only an outer reader can release the
     * view around a pinned pread and recheck the memtables afterwards. */
    int shared = lsm_rlock(l);
    int rc = lsm_get_held(l, buf, first, flen, fval, fvlen);
    *first_found = rc == EFS_OK;
    if (rc == EFS_ERR_NOT_FOUND)
        rc = lsm_get_held(l, buf, key, klen, val, vlen);
    lsm_runlock(l, shared);
    return rc;
}

void efs_kv_lsm_set_decode_error(struct efs_kv *kv,
    void (*callback)(void *, const uint8_t *, uint32_t), void *ctx)
{
    if (!kv || kv->ops != &lsm_ops) return;
    struct kv_lsm *l = kv->ctx;
    l->decode_error = callback;
    l->decode_error_ctx = ctx;
}

static int replay_item(void *user, uint8_t op, const uint8_t *key,
                       uint32_t klen, const uint8_t *val, uint32_t vlen)
{
    struct kv_lsm *l = user;

    if (op != KV_OP_PUT && op != KV_OP_DEL)
        return EFS_ERR_PROTO;
    int rc=kv_mtab_set(&l->pending_mt, op, key, klen, val, vlen);
    if(!rc)rc=kv_mtab_merge_full(&l->mt,&l->pending_mt);
    if(!rc){int enabled=l->query_tracking;l->query_tracking=0;metadata_dirty(l,key,klen,op==KV_OP_PUT?EFS_KV_PUT:EFS_KV_DEL,0);l->query_tracking=enabled;}
    return rc;
}

static struct efs_kv *lsm_open_store(const char *dir, const struct efs_kv_lsm_cfg *cfg, int inspect)
{
    struct efs_kv *kv;
    struct kv_lsm *l;
    pthread_mutexattr_t mattr;
    size_t dlen;

    if (!dir)
        return NULL;
    dlen = strlen(dir);
    if (dlen == 0 || dlen >= KV_LSM_PATH_MAX)
        return NULL;
    if (!inspect && mkdir_p(dir) != EFS_OK)
        return NULL;
    kv = calloc(1, sizeof(*kv));
    l = calloc(1, sizeof(*l));
    if (l) l->query_tracking=1;
    if (!kv || !l) {
        free(kv);
        free(l);
        return NULL;
    }
    l->magic = KV_LSM_MAGIC;
    static uint64_t opens; /* before WAL replay, which bumps */
    uint64_t stamp=__atomic_add_fetch(&opens,1,__ATOMIC_RELAXED)<<40;
    for (unsigned i=0;i<4096;i++) l->ino_revision[i]=stamp;
    memcpy(l->dir, dir, dlen + 1);
    if (cfg)
        l->cfg = *cfg;
    l->l0_cap_bytes = l->cfg.l0_bytes ? l->cfg.l0_bytes : KV_LSM_L0_BYTES;
#if EFS_FAULTS
    {
        const char *trace=getenv("EFS_QUERY_STAGE_TRACE");
        l->dirty_trace_enabled=trace && !strcmp(trace,"1");
        /* W23 test hook: reach the L0 cap without writing 1 GiB. */
        const char *v = getenv("EFS_FAULT_L0_BYTES");
        unsigned long long b = v && v[0] ? strtoull(v, NULL, 0) : 0;
        if (b >= (1u << 20)) {
            l->l0_cap_bytes = b;
            /* sync: test-only fault or debug hook */
            fprintf(stderr, "kv-fault: l0 cap %llu bytes\n", b);
        }
        /* Same hook for the memtable size, so the derived budget scales
         * down with the cap on a slow test host. */
        v = getenv("EFS_FAULT_MEMTABLE_BYTES");
        b = v && v[0] ? strtoull(v, NULL, 0) : 0;
        if (b >= (64u << 10) && b <= (64u << 20) && !l->cfg.memtable_max) {
            l->cfg.memtable_max = (uint32_t)b;
            /* sync: test-only fault or debug hook */
            fprintf(stderr, "kv-fault: memtable %llu bytes\n", b);
        }
    }
#endif
    l->mem_budget = efs_kv_lsm_mem_budget(l->l0_cap_bytes, l->cfg.memtable_max);
    l->next_seq = 1;
    l->apply_next = 1;
    /* Recursive: a scan callback is allowed to read the same store (
     * efs_meta_apply_check does exactly that), and the callback runs with
     * the structural state held. Writing from a callback is not supported. */
    if (pthread_mutexattr_init(&mattr) != 0) {
        free(kv);
        free(l);
        return NULL;
    }
    pthread_mutexattr_settype(&mattr, PTHREAD_MUTEX_RECURSIVE);
    if (pthread_mutex_init(&l->mu, &mattr) != 0) {
        pthread_mutexattr_destroy(&mattr);
        free(kv);
        free(l);
        return NULL;
    }
    if (pthread_cond_init(&l->cv, NULL) != 0) {
        pthread_mutex_destroy(&l->mu);
        pthread_mutexattr_destroy(&mattr);
        free(kv);
        free(l);
        return NULL;
    }
    if (pthread_cond_init(&l->compact_cv, NULL) != 0 || pthread_cond_init(&l->flush_cv, NULL) != 0) {
        pthread_cond_destroy(&l->cv);
        pthread_mutex_destroy(&l->mu);
        pthread_mutexattr_destroy(&mattr);
        free(kv);
        free(l);
        return NULL;
    }
    pthread_mutexattr_destroy(&mattr);
    if (pthread_rwlock_init(&l->writers,NULL) != 0) {
        pthread_cond_destroy(&l->compact_cv);
        pthread_cond_destroy(&l->cv);
        pthread_mutex_destroy(&l->mu);
        free(kv); free(l); return NULL;
    }
    {
        pthread_rwlockattr_t ra;
        pthread_rwlockattr_init(&ra);
#ifdef __GLIBC__
        /* Raft apply must not starve behind a stream of metadata reads. */
        pthread_rwlockattr_setkind_np(&ra, PTHREAD_RWLOCK_PREFER_WRITER_NONRECURSIVE_NP);
#endif
        int vrc = pthread_rwlock_init(&l->view_rw, &ra);
        int prc = vrc ? -1 : pthread_mutex_init(&l->peek_mu, NULL);
        int crc = prc ? -1 : pthread_mutex_init(&l->cand_mu, NULL);
        if (crc != 0) {
            if (prc == 0)
                pthread_mutex_destroy(&l->peek_mu);
            if (vrc == 0)
                pthread_rwlock_destroy(&l->view_rw);
            pthread_rwlockattr_destroy(&ra);
            pthread_rwlock_destroy(&l->writers);
            pthread_cond_destroy(&l->compact_cv);
            pthread_cond_destroy(&l->cv);
            pthread_mutex_destroy(&l->mu);
            free(kv); free(l); return NULL;
        }
        pthread_rwlockattr_destroy(&ra);
    }
    if (manifest_load(l) != EFS_OK) {
        lsm_destroy(l);
        free(kv);
        return NULL;
    }
    if (inspect) {
        /* A closed view must never repair a log, rewrite the MANIFEST,
         * collect orphan files, or start either background writer. */
        static const struct efs_kv_ops reads = {
            .get = lsm_get, .scan = lsm_scan, .scan_prefix = lsm_scan_prefix,
            .scan_from = lsm_scan_from, .destroy = lsm_destroy,
        };
        if (!(l->durable_reader & EFS_KV_READER_WAL_NUMBERED) ||
            (inspect == 2 && !l->n_l0 && !l->n_l1) ||
            kv_wal_read_only(dir, inspect == 2, replay_item, l) != EFS_OK ||
            kv_mtab_merge(&l->mt, &l->pending_mt) != EFS_OK) {
            lsm_destroy(l);
            free(kv);
            return NULL;
        }
        kv->ops = &reads;
        kv->ctx = l;
        return kv;
    }
    if(query_checkpoint_load(l)!=EFS_OK)memset(l->query_lineage,0,sizeof(l->query_lineage));
    gc_orphans(l);
    /* Replayed records rebuild the memtable and stay in the log until a flush
     * makes them a durable segment. A file reserves a memtable and a quarter. */
    uint64_t mmax = l->cfg.memtable_max ? l->cfg.memtable_max : KV_LSM_MEM_DEFAULT;
    /* The requirement is durable before the first record, so a build without the numbered log refuses the store
     * instead of seeing it empty. */
    if (durable_format(l) != EFS_OK ||
        kv_wal_open(l->dir, l->cfg.sync_mode, mmax + mmax / 4, replay_item, l, &l->wal) != EFS_OK ||
        kv_mtab_merge(&l->mt, &l->pending_mt) != EFS_OK) {
        lsm_destroy(l);
        free(kv);
        return NULL;
    }
    kv->ops = &lsm_ops;
    kv->ctx = l;
    if (kv_flusher_start(l) != EFS_OK || kv_compactor_start(l) != EFS_OK) {
        lsm_destroy(l);
        free(kv);
        return NULL;
    }
    return kv;
}

struct efs_kv *efs_kv_lsm_open(const char *dir, const struct efs_kv_lsm_cfg *cfg)
{
    return lsm_open_store(dir, cfg, 0);
}

struct efs_kv *efs_kv_lsm_inspect(const char *dir)
{
    return lsm_open_store(dir, NULL, 1);
}

struct efs_kv *efs_kv_lsm_inspect_bulk(const char *dir)
{
    return lsm_open_store(dir, NULL, 2);
}

void efs_kv_lsm_close(struct efs_kv *kv)
{
    if (!kv)
        return;
    efs_kv_destroy(kv);
    free(kv);
}

/* wait: every record applied before the call is in a durable segment on return. Without it the call only
 * freezes: BUSY while an earlier memtable is still being written and this one has rows, or L0 is at its cap. */
static int lsm_flush(struct efs_kv *kv, int wait)
{
    struct kv_lsm *l;
    int rc = EFS_OK;

    if (!kv || !kv->ctx)
        return EFS_ERR_INVAL;
    l = kv->ctx;
    lsm_lock(l);
    if (l->io_failed) {
        lsm_unlock(l);
        return EFS_ERR_IO;
    }
    if (!wait) {
        /* The pump must not wait: freeze or refuse. A pinned view reads the frozen memtable. */
        if (l->mt.n || l->pending_mt.n)
            rc = kv_freeze_locked(l);
        lsm_unlock(l);
        return rc;
    }
    const uint64_t want = l->freeze_gen + (l->mt.n || l->pending_mt.n ? 1 : 0);
    while (l->done_gen < want && !l->io_failed) {
        if (!l->imm) {
            if (kv_l0_bytes(l) >= kv_l0_cap(l) && !l->compact_started) {
                rc = kv_compact_locked(l, 0);
                if (rc != EFS_OK)
                    break;
            }
            rc = kv_freeze_locked(l);
            if (rc == EFS_OK)
                continue;
            if (rc != EFS_ERR_BUSY)
                break;
            rc = EFS_OK; /* L0 at its cap: the compactor was kicked */
        }
        lsm_cond_wait(l, &l->cv);
    }
    if (rc == EFS_OK && l->io_failed)
        rc = l->flush_rc ? l->flush_rc : EFS_ERR_IO;
    lsm_unlock(l);
    return rc;
}

/* Maintenance work pages count merged keys, including deleted winners.
 * An inclusive cursor is returned only for a work-bound stop; callback stops
 * keep the caller's callback cursor. No deletion is inferred from a partial scan. */
int efs_kv_lsm_scan_work(struct efs_kv *kv,const uint8_t *prefix,uint32_t plen,
    const uint8_t *start,uint32_t slen,uint32_t max_keys,
    int (*cb)(void *,const uint8_t *,uint32_t,const uint8_t *,uint32_t),void *user,
    uint8_t resume[EFS_KV_KEY_MAX],uint32_t *resume_len)
{
    if (!kv || !resume || !resume_len || max_keys<2 || !cb ||
        (plen && !prefix) || (slen && !start)) return EFS_ERR_INVAL;
    *resume_len=0;
    if (kv->ops != &lsm_ops)
        return efs_kv_scan_from(kv,prefix,plen,start,slen,cb,user);
    struct scan_work_bound bound={.max_keys=max_keys};
    struct kv_lsm *l=kv->ctx;
    int shared=lsm_rlock(l);
    int rc=merge_scan(l,0,prefix,plen,start,slen,cb,user,&bound);
    lsm_runlock(l,shared);
    if (rc==1 && bound.consumed==max_keys && bound.last_len) {
        memcpy(resume,bound.last,bound.last_len);*resume_len=bound.last_len;
    }
    return rc;
}

struct yielding_scan {
    int (*cb)(void *, const uint8_t *, uint32_t, const uint8_t *, uint32_t);
    void *user;
    uint8_t skip[EFS_KV_KEY_MAX];
    uint32_t skip_len;
};
static int yielding_scan_cb(void *user, const uint8_t *key, uint32_t klen,
                            const uint8_t *val, uint32_t vlen)
{
    struct yielding_scan *scan = user;
    if (scan->skip_len && klen == scan->skip_len && !memcmp(key, scan->skip, klen)) return 0;
    return scan->cb(scan->user, key, klen, val, vlen);
}
int efs_kv_lsm_scan_yield(struct efs_kv *kv, const uint8_t *prefix, uint32_t plen,
    uint32_t max_keys,
    int (*cb)(void *, const uint8_t *, uint32_t, const uint8_t *, uint32_t), void *user)
{
    if (!cb) return EFS_ERR_INVAL;
    struct yielding_scan scan = {.cb=cb, .user=user};
    for (;;) {
        uint8_t resume[EFS_KV_KEY_MAX];
        uint32_t len = 0;
        int rc = efs_kv_lsm_scan_work(kv, prefix, plen,
            scan.skip_len ? scan.skip : NULL, scan.skip_len, max_keys,
            yielding_scan_cb, &scan, resume, &len);
        if (rc != 1 || !len) return rc;
        memcpy(scan.skip, resume, len); scan.skip_len = len;
        /* No KV lock is held here. In particular, let the Raft apply
         * writer make progress before another page takes the read lock. */
        usleep(1000);
    }
}

int efs_kv_lsm_flush(struct efs_kv *kv)
{
    return lsm_flush(kv, 1);
}

int efs_kv_lsm_flush_nowait(struct efs_kv *kv)
{
    return lsm_flush(kv, 0);
}

int efs_kv_lsm_overlap(struct efs_kv *kv, uint32_t nth, struct efs_kv_lsm_overlap *out)
{
    const uint8_t *k;
    uint32_t n, a, b;

    if (!kv || kv->ops != &lsm_ops || !out)
        return EFS_ERR_INVAL;
    struct kv_lsm *l = kv->ctx;
    int shared = lsm_rlock(l), rc = EFS_ERR_NOT_FOUND;
    if (kv_l1_pair(l, nth, &a, &b) && kv_seg_first_key(l->l1[b].seg, &k, &n) == EFS_OK) {
        out->a = l->l1[a].seq;
        out->b = l->l1[b].seq;
        memcpy(out->lo, k, out->lo_len = n);
        /* the shared range ends at the nearer of the two last keys; both were read by kv_l1_pair */
        const uint8_t *k2;
        uint32_t n2;
        if (kv_seg_last_key(l->l1[a].seg, &k, &n) == EFS_OK) {
            if (kv_seg_last_key(l->l1[b].seg, &k2, &n2) == EFS_OK && kv_key_cmp(k2, n2, k, n) < 0)
                k = k2, n = n2;
            memcpy(out->hi, k, out->hi_len = n);
            rc = EFS_OK;
        }
    }
    lsm_runlock(l, shared);
    return rc;
}

int efs_kv_lsm_damaged(struct efs_kv *kv)
{
    struct efs_kv_lsm_overlap o;
    return efs_kv_lsm_overlap(kv, 0, &o) == EFS_OK;
}

int efs_kv_lsm_compact(struct efs_kv *kv)
{
    struct kv_lsm *l;
    int rc;

    if (!kv || !kv->ctx)
        return EFS_ERR_INVAL;
    l = kv->ctx;
    lsm_lock(l);
    while (l->compact_busy)
        lsm_cond_wait(l, &l->cv);
    l->compact_busy = 1;
    rc = kv_compact_locked(l, 0);
    l->compact_busy = 0;
    pthread_cond_broadcast(&l->cv);
    lsm_unlock(l);
    return rc;
}

int efs_kv_lsm_require_reader(struct efs_kv *kv,uint32_t required)
{
    if(!kv || !required || (required & ~EFS_KV_READER_SUPPORTED))
        return EFS_ERR_INVAL;
    /* An in-memory store (tests, simulator) has no on-disk format to gate. */
    if(kv->ops!=&lsm_ops)return EFS_OK;
    if(!kv->ctx)return EFS_ERR_INVAL;
    struct kv_lsm *l=kv->ctx;
    /* The serialized apply owner already holds writers exclusively. This
     * barrier is deliberately durable even when its later KV batch aborts. */
    int owned=apply_scope.owner==l;
    if(!owned)pthread_rwlock_wrlock(&l->writers);
    lsm_lock(l);
    if((l->durable_reader & required)==required) {
        lsm_unlock(l);
        if(!owned)pthread_rwlock_unlock(&l->writers);
        return EFS_OK;
    }
    /* Only a store written without this capability (the bulk bench tool's) gets here. */
    l->required_reader|=required;
    /* Never roll back in-memory requirements on failure: rename may already
     * have succeeded. Retrying must re-establish, not infer, durability. */
    int rc=kv_manifest_publish(l,0);
    if(!rc)l->durable_reader=l->required_reader;
    lsm_unlock(l);
    if(!owned)pthread_rwlock_unlock(&l->writers);
    return rc;
}

int efs_kv_lsm_l0_hot(struct efs_kv *kv)
{
    struct kv_lsm *l;
    int hot;

    if (!kv || !kv->ctx)
        return 0;
    l = kv->ctx;
    lsm_peek_lock(l);
    hot = kv_l0_bytes(l) >= kv_l0_cap(l);
    lsm_peek_unlock(l);
    return hot;
}

int efs_kv_lsm_seg_count(struct efs_kv *kv, uint32_t *l0, uint32_t *l1)
{
    struct kv_lsm *l;

    if (!kv || !kv->ctx)
        return EFS_ERR_INVAL;
    l = kv->ctx;
    lsm_peek_lock(l);
    if (l0)
        *l0 = l->n_l0;
    if (l1)
        *l1 = l->n_l1;
    lsm_peek_unlock(l);
    return EFS_OK;
}

int efs_kv_lsm_stats(struct efs_kv *kv, struct efs_kv_lsm_stats *out)
{
    struct kv_lsm *l;

    if (!kv || kv->ops != &lsm_ops || !kv->ctx || !out)
        return EFS_ERR_INVAL;
    l = kv->ctx;
    if (l->magic != KV_LSM_MAGIC)
        return EFS_ERR_INVAL;
    lsm_peek_lock(l);
    out->mt_bytes = kv_unflushed_bytes(l);
    out->l0_bytes = kv_l0_bytes(l);
    out->n_l0 = l->n_l0;
    out->n_l1 = l->n_l1;
    out->l0_cap = kv_l0_cap(l);
    out->mem_budget = l->mem_budget;
    out->apply_deferred = l->apply_deferred;
    out->flushes = __atomic_load_n(&l->flushes, __ATOMIC_RELAXED);
    out->compactions = __atomic_load_n(&l->compactions, __ATOMIC_RELAXED);
    lsm_peek_unlock(l);
    return EFS_OK;
}

uint64_t efs_kv_lsm_mem_budget(uint64_t l0_cap, uint32_t memtable_max)
{
    uint64_t mt = memtable_max ? memtable_max : KV_LSM_MEM_DEFAULT;
    uint64_t b = (l0_cap ? l0_cap : KV_LSM_L0_BYTES) / 8u;
    long pages = sysconf(_SC_PHYS_PAGES), psz = sysconf(_SC_PAGESIZE);

    if (pages > 0 && psz > 0) {
        uint64_t ram = (uint64_t)pages * (uint64_t)psz / 16u;
        if (ram < b) b = ram;
    }
    return b < 4u * mt ? 4u * mt : b;
}

int efs_kv_lsm_apply_room(struct efs_kv *kv, int admit)
{
    struct kv_lsm *l;
    uint64_t lim;
    int rc = EFS_OK;

    if (!kv || kv->ops != &lsm_ops || !kv->ctx)
        return EFS_OK; /* no engine bound: in-memory stores */
    l = kv->ctx;
    lim = admit ? l->mem_budget / 4u * 3u : l->mem_budget;
    lsm_peek_lock(l);
    int over = kv_unflushed_bytes(l) >= lim;
    int logged = l->room_logged;
    lsm_peek_unlock(l);
    if (!over && !admit && logged) {
        lsm_lock(l);
        if (l->room_logged && kv_unflushed_bytes(l) < lim) {
            efs_telemetry_log(0, "kv-bound: apply resumed mt_bytes=%llu deferred=%llu\n",
                    (unsigned long long)kv_unflushed_bytes(l),
                    (unsigned long long)l->apply_deferred);
            l->room_logged = 0;
        }
        lsm_unlock(l);
    }
    if (!over)
        return EFS_OK;
    if (admit)
        return EFS_ERR_BUSY;
    /* Flush now if L0 has room; otherwise this only kicks the compactor
     * (kv_maybe_flush_locked never waits on it). */
    lsm_lock(l);
    if (kv_unflushed_bytes(l) >= lim) {
        rc = kv_maybe_flush_locked(l);
        if (rc == EFS_OK && kv_unflushed_bytes(l) >= lim) {
            rc = EFS_ERR_BUSY;
            l->apply_deferred++;
            if (!l->room_logged) {
                efs_telemetry_log(0, "kv-bound: apply deferred mt_bytes=%llu budget=%llu "
                        "l0_bytes=%llu l0_cap=%llu\n",
                        (unsigned long long)kv_unflushed_bytes(l),
                        (unsigned long long)l->mem_budget,
                        (unsigned long long)kv_l0_bytes(l),
                        (unsigned long long)kv_l0_cap(l));
                l->room_logged = 1;
            }
        } else if (rc == EFS_OK && l->room_logged) {
            efs_telemetry_log(0, "kv-bound: apply resumed mt_bytes=%llu deferred=%llu\n",
                    (unsigned long long)kv_unflushed_bytes(l),
                    (unsigned long long)l->apply_deferred);
            l->room_logged = 0;
        }
    }
    lsm_unlock(l);
    return rc;
}

void efs_kv_lsm_set_apply_io_dwell(struct efs_kv *kv, uint32_t ms)
{
    if (kv && kv->ops == &lsm_ops && kv->ctx)
        ((struct kv_lsm *)kv->ctx)->apply_io_dwell_ms = ms;
}

int efs_kv_lsm_apply_begin(struct efs_kv *kv)
{
    if (!kv || kv->ops!=&lsm_ops || !kv->ctx) return EFS_ERR_INVAL;
    if (apply_scope.owner) return EFS_ERR_BUSY;
    struct kv_lsm *l=kv->ctx;
    pthread_rwlock_wrlock(&l->writers);
    apply_scope.owner=l; apply_scope.failed=0; apply_scope.committing=0;
    return EFS_OK;
}
int efs_kv_lsm_apply_end(struct efs_kv *kv,const struct efs_kv_item *cursor)
{
    if (!kv || kv->ops!=&lsm_ops || apply_scope.owner!=kv->ctx)
        return EFS_ERR_INVAL;
    struct kv_lsm *l=kv->ctx;
    int rc=apply_scope.failed;
    if (cursor && rc==EFS_OK) {
        uint32_t n=apply_scope.mt.n;
        struct efs_kv_item *items=calloc((size_t)n+1,sizeof(*items));
        uint8_t *cleanup=apply_scope.ncleanup?calloc((size_t)n+1,1):NULL;
        if (!items || (apply_scope.ncleanup && !cleanup)) rc=EFS_ERR_NOMEM;
        else {
            for (uint32_t i=0;i<n;i++) {
                struct kv_ent *e=apply_scope.mt.e[i];
                items[i]=(struct efs_kv_item){e->op,e->key,e->klen,e->val,e->vlen};
                if (cleanup) cleanup[i]=apply_cleanup_find(e->key,e->klen)>=0;
            }
            items[n]=*cursor;
            apply_scope.committing=1;
            lsm_commit_cleanup=cleanup;
            rc=lsm_batch(l,items,n+1);
            lsm_commit_cleanup=NULL;
        }
        free(items);free(cleanup);
    }
    apply_cleanup_clear();
    kv_mtab_clear(&apply_scope.mt);
    memset(&apply_scope,0,sizeof(apply_scope));
    pthread_rwlock_unlock(&l->writers);
    return rc;
}

int efs_kv_lsm_sync_hold(struct efs_kv *kv)
{
    struct kv_lsm *l;

    if (!kv || kv->ops != &lsm_ops || !kv->ctx)
        return EFS_OK;
    l = kv->ctx;
    if (l->magic != KV_LSM_MAGIC || !l->wal)
        return EFS_OK;
    return kv_wal_hold(l->wal,1);
}

int efs_kv_lsm_sync_release(struct efs_kv *kv)
{
    struct kv_lsm *l;

    if (!kv || kv->ops != &lsm_ops || !kv->ctx)
        return EFS_OK;
    l = kv->ctx;
    if (l->magic != KV_LSM_MAGIC || !l->wal)
        return EFS_OK;
    return kv_wal_hold(l->wal,0);
}

int efs_kv_lsm_sync_detach(struct efs_kv *kv,uint64_t *prefix)
{
    if(!prefix)return EFS_ERR_INVAL;
    *prefix=0;
    if(!kv || kv->ops!=&lsm_ops || !kv->ctx)return EFS_OK;
    struct kv_lsm *l=kv->ctx;
    return l->magic!=KV_LSM_MAGIC || !l->wal?EFS_OK:kv_wal_detach(l->wal,prefix);
}

int efs_kv_lsm_sync_prefix(struct efs_kv *kv,uint64_t prefix)
{
    if(!kv || kv->ops!=&lsm_ops || !kv->ctx)return EFS_OK;
    struct kv_lsm *l=kv->ctx;
    return l->magic!=KV_LSM_MAGIC || !l->wal?EFS_OK:kv_wal_sync_prefix(l->wal,prefix);
}

int efs_kv_lsm_sync_now(struct efs_kv *kv)
{
    if(!kv || kv->ops!=&lsm_ops || !kv->ctx)return EFS_OK;
    struct kv_lsm *l=kv->ctx;
    return l->magic!=KV_LSM_MAGIC || !l->wal?EFS_OK:kv_wal_sync_now(l->wal);
}

int efs_kv_lsm_store_bad(struct efs_kv *kv)
{
    if (!kv || kv->ops != &lsm_ops || !kv->ctx)
        return 0;
    struct kv_lsm *l = kv->ctx;
    return __atomic_load_n(&l->store_bad, __ATOMIC_ACQUIRE) || kv_wal_bad(l->wal);
}

int efs_kv_lsm_sync_covered(struct efs_kv *kv,uint64_t prefix,int *covered)
{
    if(!covered)return EFS_ERR_INVAL;
    *covered=1;
    if(!kv || kv->ops!=&lsm_ops || !kv->ctx)return EFS_OK;
    struct kv_lsm *l=kv->ctx;
    return l->magic!=KV_LSM_MAGIC || !l->wal?EFS_OK:
        kv_wal_sync_covered(l->wal,prefix,covered);
}

void kv_views_publish(struct kv_lsm *l, const struct seg_slot *neu, uint32_t nneu)
{
    struct efs_kv_lsm_view *v;

    while ((v = l->held)) {
        l->held = v->next;
        /* Room for KV_RANGE_N was allocated at the pin; newest first, like l0. */
        memmove(v->seg + nneu, v->seg, v->n * sizeof(*v->seg));
        for (uint32_t i = 0; i < nneu; i++) {
            v->seg[i] = neu[nneu - 1 - i].seg;
            kv_seg_pin(v->seg[i]);
        }
        v->n += nneu;
        kv_imm_unref(v->imm);
        __atomic_store_n(&v->imm, NULL, __ATOMIC_RELEASE);
    }
}

int efs_kv_lsm_view_pin(struct efs_kv *kv, struct efs_kv_lsm_view **out)
{
    struct kv_lsm *l;
    struct efs_kv_lsm_view *v;
    uint32_t i;

    if (!kv || kv->ops != &lsm_ops || !kv->ctx || !out)
        return EFS_ERR_INVAL;
    l = kv->ctx;
    v = calloc(1, sizeof(*v));
    if (!v)
        return EFS_ERR_NOMEM;
    lsm_lock(l);
    /* The view is every applied row. The live memtable joins it as imm; BUSY while the last one is still
     * being written, and the caller comes back. */
    if (l->mt.n || l->pending_mt.n) {
        int rc = kv_freeze_locked(l);
        if (rc != EFS_OK) {
            lsm_unlock(l);
            free(v);
            return rc;
        }
    }
    const int take_imm = l->imm && !l->imm->in_l0;
    v->seg = calloc((size_t)l->n_l0 + l->n_l1 + (take_imm ? KV_RANGE_N : 1),
                    sizeof(*v->seg));
    if (!v->seg) {
        lsm_unlock(l);
        free(v);
        return EFS_ERR_NOMEM;
    }
    v->l = l;
    v->gen = l->imm ? l->imm->gen : 0;
    if (take_imm) {
        v->imm = l->imm;
        __atomic_add_fetch(&v->imm->refs, 1, __ATOMIC_RELAXED);
        v->next = l->held;
        l->held = v;
    }
    for (i = 0; i < l->n_l0; i++) {
        v->seg[v->n] = l->l0[i].seg;
        kv_seg_pin(v->seg[v->n]);
        v->n++;
    }
    for (i = 0; i < l->n_l1; i++) {
        v->seg[v->n] = l->l1[i].seg;
        kv_seg_pin(v->seg[v->n]);
        v->n++;
    }
    lsm_unlock(l);
    *out = v;
    return EFS_OK;
}

static int view_get_locked(struct efs_kv_lsm_view *v, const uint8_t *key,
                           uint32_t klen, uint8_t *val, uint32_t *vlen)
{
    struct kv_buf b;
    uint32_t i;

    if (!v || !key || klen == 0 || !vlen)
        return EFS_ERR_INVAL;
    memset(&b, 0, sizeof(b));
    if (v->imm) {
        int found;
        uint32_t at = kv_mtab_pos(&v->imm->mt, key, klen, &found);
        if (found) {
            const struct kv_ent *e = v->imm->mt.e[at];
            if (e->op == KV_OP_DEL)
                return EFS_ERR_NOT_FOUND;
            if (*vlen < e->vlen || (e->vlen > 0 && !val)) {
                *vlen = e->vlen;
                return EFS_ERR_NOMEM;
            }
            if (e->vlen)
                memcpy(val, e->val, e->vlen);
            *vlen = e->vlen;
            return EFS_OK;
        }
    }
    for (i = 0; i < v->n; i++) {
        uint8_t op = 0;
        int rc = kv_seg_get(v->seg[i], key, klen, &b, &op);

        if (rc == EFS_ERR_NOT_FOUND)
            continue;
        if (rc != EFS_OK) {
            kv_buf_free(&b);
            return rc;
        }
        if (op == KV_OP_DEL) {
            kv_buf_free(&b);
            return EFS_ERR_NOT_FOUND;
        }
        if (*vlen < b.len || (b.len > 0 && !val)) {
            *vlen = b.len;
            kv_buf_free(&b);
            return EFS_ERR_NOMEM;
        }
        if (b.len)
            memcpy(val, b.p, b.len);
        *vlen = b.len;
        kv_buf_free(&b);
        return EFS_OK;
    }
    kv_buf_free(&b);
    return EFS_ERR_NOT_FOUND;
}

/* Shared lock: the flush thread swaps the memtable for segments under the exclusive one. */
int efs_kv_lsm_view_get(struct efs_kv_lsm_view *v, const uint8_t *key,
                        uint32_t klen, uint8_t *val, uint32_t *vlen)
{
    if (!v || !key || klen == 0 || !vlen)
        return EFS_ERR_INVAL;
    int taken = v->l ? lsm_rlock(v->l) : 0;
    int rc = view_get_locked(v, key, klen, val, vlen);
    if (v->l)
        lsm_runlock(v->l, taken);
    return rc;
}

void efs_kv_lsm_view_unpin(struct efs_kv_lsm_view *v)
{
    uint32_t i;

    if (!v)
        return;
    /* A view whose memtable reached L0, or whose store is closed, is on no list. */
    if (v->l && __atomic_load_n(&v->imm, __ATOMIC_ACQUIRE)) {
        lsm_lock(v->l);
        for (struct efs_kv_lsm_view **p = &v->l->held; *p; p = &(*p)->next)
            if (*p == v) {
                *p = v->next;
                break;
            }
        lsm_unlock(v->l);
    }
    for (i = 0; i < v->n; i++)
        kv_seg_unpin(v->seg[i]);
    kv_imm_unref(v->imm);
    free(v->seg);
    free(v);
}

/* Background readers need the memtable too. Keep the existing segment-only
 * API for Raft export/fence callers. Full snapshots share immutable segment
 * indexes and pinned fds; scan iterators bypass mutable live point caches. */
struct efs_kv_lsm_snapshot {
    struct kv_lsm input; /* merge_scan uses only mt, l0 and n_l0 */
    struct kv_seg **pinned;
    uint32_t npinned;
};
uint64_t efs_kv_lsm_snapshot_bytes(const struct efs_kv_lsm_snapshot *s)
{
    if(!s)return 0;
    uint64_t n=s->npinned?s->npinned:1;
    return sizeof(*s)+n*(sizeof(*s->pinned)+sizeof(*s->input.l0))+s->input.mt.bytes;
}

void efs_kv_lsm_snapshot_release(struct efs_kv_lsm_snapshot *s)
{
    if (!s) return;
    for (uint32_t i=0;i<s->npinned;i++)
        kv_seg_unpin(s->pinned[i]);
    kv_mtab_clear(&s->input.mt);
    free(s->input.l0);
    free(s->pinned);
    free(s);
}

static int snapshot_pin(struct efs_kv *kv, uint64_t mt_limit,
                        struct efs_kv_lsm_snapshot **out, int nowait)
{
    struct kv_lsm *l;
    struct efs_kv_lsm_snapshot *s;
    uint32_t count;
    int rc=EFS_OK;
    if (out) *out=NULL;
    if (!out || !kv || kv->ops!=&lsm_ops || !kv->ctx)
        return EFS_ERR_INVAL;
    l=kv->ctx;
    if(mt_limit<sizeof(*s))return EFS_ERR_BUSY;
    s=calloc(1,sizeof(*s));
    if (!s) return EFS_ERR_NOMEM;
    /* The nonblocking variant only reads the shared view. It never
     * calls back into the live KV or joins another reader or writer. */
    if (nowait) {
        if (pthread_rwlock_tryrdlock(&l->view_rw)) {
            free(s);
            return EFS_ERR_AGAIN;
        }
    } else {
        lsm_lock(l);
    }
    if (l->io_failed) { rc=EFS_ERR_IO; goto unlock; }
    /* The copied source includes segment metadata, not just live values.
     * Refuse before allocating/pinning if its complete retained footprint
     * cannot fit the caller's budget. Checked subtraction avoids overflow. */
    uint64_t slots=(uint64_t)l->n_l0+l->n_l1;
    uint64_t arrays=(slots?slots:1)*(sizeof(*s->pinned)+sizeof(*s->input.l0));
    if(slots>UINT32_MAX || sizeof(*s)>mt_limit || arrays>mt_limit-sizeof(*s) ||
       kv_unflushed_bytes(l)>mt_limit-sizeof(*s)-arrays){rc=EFS_ERR_BUSY;goto unlock;}
    if (!nowait) {
        rc=kv_mtab_merge(&l->mt,&l->pending_mt);
        if(rc!=EFS_OK)goto unlock;
    }
    count=l->n_l0+l->n_l1;
    s->pinned=calloc(count ? count : 1,sizeof(*s->pinned));
    s->input.l0=calloc(count ? count : 1,sizeof(*s->input.l0));
    if (!s->pinned || !s->input.l0) { rc=EFS_ERR_NOMEM; goto unlock; }
    for (uint32_t i=0;i<count;i++) {
        const struct seg_slot *slot = i<l->n_l0 ? &l->l0[i] : &l->l1[i-l->n_l0];
        s->pinned[i]=slot->seg;
        kv_seg_pin(s->pinned[i]);
        s->npinned++;
        if (nowait) s->input.l0[s->input.n_l0] = *slot;
        else seg_slot_set(&s->input.l0[s->input.n_l0], slot->seg);
        s->input.n_l0++;
    }
    const struct kv_mtab *older = l->imm ? &l->imm->mt : NULL;
    const uint32_t rows = l->pending_mt.n + l->mt.n + (older ? older->n : 0);
    if (rows) {
        s->input.mt.e=calloc(rows,sizeof(*s->input.mt.e));
        s->input.mt.pfx=malloc(rows*sizeof(*s->input.mt.pfx));
        if (!s->input.mt.e || !s->input.mt.pfx) {
            rc=EFS_ERR_NOMEM; goto unlock;
        }
        s->input.mt.cap=rows;
    }
    memcpy(s->input.query_revision,l->query_revision,sizeof(l->query_revision));
    memcpy(s->input.query_lineage,l->query_lineage,sizeof(l->query_lineage));
    s->input.transaction_revision=l->transaction_revision;
    memcpy(s->input.transaction_activity,l->transaction_activity,sizeof(l->transaction_activity));
    memcpy(s->input.metadata_revision,l->metadata_revision,
           sizeof(l->metadata_revision));
    /* Merge in key order, newest source first on ties. Inserting a
     * whole active table into an already copied immutable table can move
     * a quadratic number of pointers while an overlapping flush runs. */
    const struct kv_mtab *src[] = {&l->pending_mt, &l->mt, older};
    uint32_t at[3] = {0};
    for (;;) {
        const struct kv_ent *best = NULL;
        for (int j=0; j<3; j++) {
            if (!src[j] || at[j] == src[j]->n) continue;
            const struct kv_ent *e = src[j]->e[at[j]];
            if (!best || kv_key_cmp(e->key,e->klen,best->key,best->klen) < 0)
                best=e;
        }
        if (!best) break;
        rc=kv_mtab_set(&s->input.mt,best->op,best->key,best->klen,best->val,best->vlen);
        if (rc!=EFS_OK) break;
        for (int j=0; j<3; j++) {
            if (!src[j] || at[j] == src[j]->n) continue;
            const struct kv_ent *e = src[j]->e[at[j]];
            if (!kv_key_cmp(e->key,e->klen,best->key,best->klen)) at[j]++;
        }
    }
unlock:
    if (nowait) pthread_rwlock_unlock(&l->view_rw);
    else lsm_unlock(l);
    if (rc!=EFS_OK) { efs_kv_lsm_snapshot_release(s); return rc; }
    *out=s;
    return EFS_OK;
}

int efs_kv_lsm_snapshot_pin(struct efs_kv *kv, uint64_t mt_limit,
                            struct efs_kv_lsm_snapshot **out)
{
    return snapshot_pin(kv,mt_limit,out,0);
}

int efs_kv_lsm_snapshot_try_pin(struct efs_kv *kv, uint64_t mt_limit,
                                struct efs_kv_lsm_snapshot **out)
{
    return snapshot_pin(kv,mt_limit,out,1);
}

void efs_kv_lsm_query_tracking(struct efs_kv *kv,int enabled)
{
    if (!kv || kv->ops!=&lsm_ops || !kv->ctx) return;
    struct kv_lsm *l=kv->ctx;
    lsm_lock(l);
    l->query_tracking=enabled!=0;
    lsm_unlock(l);
}

uint64_t efs_kv_lsm_cleanup_deferred(struct efs_kv *kv)
{
    if(!kv || kv->ops!=&lsm_ops || !kv->ctx)return 0;
    struct kv_lsm *l=kv->ctx;
    lsm_peek_lock(l);uint64_t n=l->cleanup_deferred;lsm_peek_unlock(l);
    return n;
}

int efs_kv_lsm_metadata_revisions(struct efs_kv *kv, uint64_t *out, uint32_t n)
{
    if (!kv || kv->ops!=&lsm_ops || !kv->ctx || !out || n<4096)
        return EFS_ERR_INVAL;
    struct kv_lsm *l=kv->ctx;
#if EFS_FAULTS
    uint64_t counts[256][2],trace_ms=0;
#endif
    lsm_peek_lock(l);
    int rc=l->io_failed ? EFS_ERR_IO : EFS_OK;
    for(unsigned i=0;i<4096 && !rc;i++)if(l->metadata_revision[i]==UINT64_MAX)rc=EFS_ERR_OVERFLOW;
    if (rc==EFS_OK) memcpy(out,l->metadata_revision,sizeof(l->metadata_revision));
#if EFS_FAULTS
    if(l->dirty_trace_enabled && l->dirty_trace_records<512) {
        struct timespec ts;
        if(!clock_gettime(CLOCK_MONOTONIC,&ts)) {
            uint64_t now=(uint64_t)ts.tv_sec*1000+(uint64_t)ts.tv_nsec/1000000;
            if(now-l->dirty_trace_ms>=1000) {
                trace_ms=now;l->dirty_trace_ms=now;l->dirty_trace_records++;
                memcpy(counts,l->dirty_kind,sizeof(counts));
            }
        }
    }
#endif
    lsm_peek_unlock(l);
#if EFS_FAULTS
    /* Never print while holding the KV lock. No keys, names or values. */
    if(trace_ms)for(unsigned kind=0;kind<256;kind++)if(counts[kind][0] || counts[kind][1])
        efs_telemetry_log(0,"query-dirty: mono_ms=%llu kind=%u put=%llu del=%llu\n",
            (unsigned long long)trace_ms,kind,(unsigned long long)counts[kind][0],
            (unsigned long long)counts[kind][1]);
#endif
    return rc;
}
int efs_kv_lsm_snapshot_revisions(struct efs_kv_lsm_snapshot *s,
                                  uint64_t *out, uint32_t n)
{
    if (!s || !out || n<4096) return EFS_ERR_INVAL;
    for(unsigned i=0;i<4096;i++)if(s->input.metadata_revision[i]==UINT64_MAX)return EFS_ERR_OVERFLOW;
    memcpy(out,s->input.metadata_revision,sizeof(s->input.metadata_revision));
    return EFS_OK;
}

int efs_kv_lsm_snapshot_query_revisions(struct efs_kv_lsm_snapshot *s,
                                       uint64_t lineage[2],uint64_t revisions[4096])
{
    if(!s || !lineage || !revisions)return EFS_ERR_INVAL;
    if(!(s->input.query_lineage[0] || s->input.query_lineage[1]))return EFS_ERR_IO;
    for(unsigned i=0;i<4096;i++)if(s->input.query_revision[i]==UINT64_MAX)return EFS_ERR_OVERFLOW;
    memcpy(lineage,s->input.query_lineage,sizeof(s->input.query_lineage));
    memcpy(revisions,s->input.query_revision,sizeof(s->input.query_revision));return EFS_OK;
}
/* K269. A commit inserts into the memtable and bumps in one section that holds
 * peek_mu (lsm_batch_committed), so no get can see a change this value does
 * not yet count. 0: nothing may be reused (poisoned, or inside an apply scope
 * whose staged rows are visible before any bump). */
uint64_t efs_kv_lsm_ino_revision(struct efs_kv *kv, efs_ino_t ino)
{
    if (!kv || kv->ops!=&lsm_ops || !kv->ctx) return 0;
    struct kv_lsm *l=kv->ctx;
    if (apply_staging(l)) return 0;
    lsm_peek_lock(l);
    uint64_t v=l->io_failed ? 0 : l->ino_revision[ino_slot(ino)];
    lsm_peek_unlock(l);
    return v;
}

uint64_t efs_kv_lsm_dir_revision(struct efs_kv *kv, uint32_t shard)
{
    if (!kv || kv->ops != &lsm_ops || !kv->ctx || shard > EFS_KV_SHARD_MASK)
        return UINT64_MAX;
    struct kv_lsm *l = kv->ctx;
    if (apply_staging(l))
        return UINT64_MAX;
    /* metadata_dirty advances query_revision for both keys even when
     * transaction tracking is off. Saturation disables reuse. */
    lsm_peek_lock(l);
    uint64_t rev = l->io_failed ? UINT64_MAX : l->query_revision[shard];
    lsm_peek_unlock(l);
    return rev;
}

int efs_kv_lsm_transaction_revision(struct efs_kv *kv,uint64_t *out)
{
    if (!kv || kv->ops!=&lsm_ops || !kv->ctx || !out) return EFS_ERR_INVAL;
    struct kv_lsm *l=kv->ctx;
    lsm_peek_lock(l);
    int rc=l->io_failed ? EFS_ERR_IO : l->transaction_revision==UINT64_MAX ? EFS_ERR_BUSY : EFS_OK;
    *out=l->transaction_revision;
    lsm_peek_unlock(l);
    return rc;
}
int efs_kv_lsm_transaction_activity(struct efs_kv *kv,uint64_t out[8])
{
    if(!kv || kv->ops!=&lsm_ops || !kv->ctx || !out)return EFS_ERR_INVAL;
    struct kv_lsm *l=kv->ctx;lsm_peek_lock(l);
    int rc=l->io_failed?EFS_ERR_IO:EFS_OK;
    memcpy(out,l->transaction_activity,sizeof(l->transaction_activity));
    lsm_peek_unlock(l);return rc;
}
int efs_kv_lsm_snapshot_transaction_activity(struct efs_kv_lsm_snapshot *s,uint64_t out[8])
{
    if(!s || !out)return EFS_ERR_INVAL;
    memcpy(out,s->input.transaction_activity,sizeof(s->input.transaction_activity));return EFS_OK;
}

int efs_kv_lsm_snapshot_transaction_revision(struct efs_kv_lsm_snapshot *s,uint64_t *out)
{
    if (!s || !out) return EFS_ERR_INVAL;
    *out=s->input.transaction_revision;
    return *out==UINT64_MAX ? EFS_ERR_BUSY : EFS_OK;
}

int efs_kv_lsm_snapshot_scan(struct efs_kv_lsm_snapshot *s,
                             const uint8_t *prefix, uint32_t plen,
                             const uint8_t *start, uint32_t slen,
                             int (*cb)(void *, const uint8_t *, uint32_t,
                                       const uint8_t *, uint32_t), void *user)
{
    if (!s || !cb || (plen && !prefix) || (slen && !start))
        return EFS_ERR_INVAL;
    return merge_scan(&s->input,1,prefix,plen,start,slen,cb,user,NULL);
}

struct snapshot_get {
    uint32_t klen;
    uint8_t *val;
    uint32_t *vlen;
    int rc;
};
static int snapshot_capture(void *user, const uint8_t *key, uint32_t klen,
                             const uint8_t *val, uint32_t vlen)
{
    struct snapshot_get *g=user;
    (void)key;
    if (klen!=g->klen) return 1; /* longer prefix match is not this key */
    if (*g->vlen<vlen || (vlen && !g->val)) g->rc=EFS_ERR_INVAL;
    else {
        if (vlen) memcpy(g->val,val,vlen);
        g->rc=EFS_OK;
    }
    *g->vlen=vlen;
    return 1;
}
int efs_kv_lsm_snapshot_get(struct efs_kv_lsm_snapshot *s,
                            const uint8_t *key, uint32_t klen,
                            uint8_t *val, uint32_t *vlen)
{
    struct snapshot_get g={klen,val,vlen,EFS_ERR_NOT_FOUND};
    if (!s || !key || !klen || !vlen) return EFS_ERR_INVAL;
    /* Iterator-only reads bypass mutable live point caches, so concurrent
     * scans/gets and callback re-entry are safe without copying indexes. */
    int rc=efs_kv_lsm_snapshot_scan(s,key,klen,key,klen,snapshot_capture,&g);
    return rc==EFS_OK || rc==1 ? g.rc : rc;
}

/* Group export of a pinned view. Private segment opens: the live block
 * cache is not shared with the apply path. The caller flushed the
 * memtable before the pin, so the view is the whole state. Newest
 * segment wins; tombstones are dropped. File format matches
 * efs_kv_group_import (header, then PUT items; kv_lsm_internal.h). */


/* One write() per key was the top of efsd during posix: the export
 * walks the whole table on the GC thread, and each item was three
 * syscalls (header, key, value). 64 KiB absorbs those. */
#define VX_BUF (64u * 1024u)

struct vx_buf {
    int fd;
    uint8_t *p;
    size_t n;
};

static int vx_flush(struct vx_buf *b)
{
    size_t off = 0;

    while (off < b->n) {
        ssize_t w = write(b->fd, b->p + off, b->n - off);

        if (w < 0) {
            if (errno == EINTR)
                continue;
            return EFS_ERR_IO;
        }
        if (w == 0)
            return EFS_ERR_IO;
        off += (size_t)w;
    }
    b->n = 0;
    return EFS_OK;
}

static int vx_write(struct vx_buf *b, const void *p, size_t n)
{
    const uint8_t *s = p;

    if (n >= VX_BUF) {
        int rc = vx_flush(b);

        if (rc != EFS_OK)
            return rc;
        while (n) {
            ssize_t w = write(b->fd, s, n);

            if (w < 0) {
                if (errno == EINTR)
                    continue;
                return EFS_ERR_IO;
            }
            if (w == 0)
                return EFS_ERR_IO;
            s += (size_t)w;
            n -= (size_t)w;
        }
        return EFS_OK;
    }
    if (b->n + n > VX_BUF) {
        int rc = vx_flush(b);

        if (rc != EFS_OK)
            return rc;
    }
    if (n)
        memcpy(b->p + b->n, s, n);
    b->n += n;
    return EFS_OK;
}


struct vx_src {
    const struct kv_mtab *mt; /* a memtable source, else seg and it */
    uint32_t mi;
    const char *path; /* K503: the view's segment; seg and it stay NULL until the merge reaches key */
    struct kv_seg *seg;
    struct kv_seg_iter *it;
    const uint8_t *key;
    const uint8_t *val;
    uint32_t klen;
    uint32_t vlen;
    uint8_t op;
    int done;
};

static int vx_pull(struct vx_src *s)
{
    if (s->mt) {
        if (s->mi >= s->mt->n) {
            s->done = 1;
            return EFS_OK;
        }
        const struct kv_ent *e = s->mt->e[s->mi++];
        s->key = e->key;
        s->klen = e->klen;
        s->val = e->val;
        s->vlen = e->vlen;
        s->op = e->op;
        return EFS_OK;
    }
    int rc = kv_seg_iter_next(s->it, &s->key, &s->klen, &s->val, &s->vlen,
                              &s->op);

    if (rc == EFS_ERR_NOT_FOUND) {
        s->done = 1; /* a finished segment holds nothing to the end of the export */
        kv_seg_iter_close(s->it);
        kv_seg_close(s->seg);
        s->it = NULL;
        s->seg = NULL;
        return EFS_OK;
    }
    if (rc != EFS_OK && !s->mt)
        efs_telemetry_log(0, "kv-export: segment %s: rc=%d\n", s->path, rc);
    return rc;
}

/* A source at the top of the heap holds its first row from here on. The key is unchanged, so is the order. */
static int vx_open(struct vx_src *s)
{
    int rc;

    if (s->mt || s->it)
        return EFS_OK;
    rc = kv_seg_open(s->path, &s->seg);
    if (rc == EFS_OK)
        rc = kv_seg_iter_open(s->seg, &s->it);
    if (rc == EFS_OK)
        rc = kv_seg_merge_first(s->it, s->key, s->klen, &s->key, &s->klen, &s->val, &s->vlen, &s->op);
    if (rc != EFS_OK)
        efs_telemetry_log(0, "kv-export: segment %s: rc=%d\n", s->path, rc);
    return rc;
}

/* Min-heap of source indexes. Lowest index wins a tie: the view pins L0
 * newest-first, and the old linear scan used strict < so that source
 * supplied the value. A full scan per key was the cpu-clock top of efsd
 * during posix (memcmp inside this export, on the GC thread). */
static int vx_before(const struct vx_src *src, uint32_t a, uint32_t b)
{
    int c = kv_key_cmp(src[a].key, src[a].klen, src[b].key, src[b].klen);

    if (c != 0)
        return c < 0;
    return a < b;
}

static void vx_swap(uint32_t *h, uint32_t i, uint32_t j)
{
    uint32_t t = h[i];

    h[i] = h[j];
    h[j] = t;
}

static void vx_sift_up(uint32_t *h, const struct vx_src *src, uint32_t i)
{
    while (i > 0) {
        uint32_t p = (i - 1) / 2;

        if (!vx_before(src, h[i], h[p]))
            break;
        vx_swap(h, i, p);
        i = p;
    }
}

static void vx_sift_down(uint32_t *h, uint32_t n, const struct vx_src *src,
                         uint32_t i)
{
    for (;;) {
        uint32_t l = i * 2 + 1;
        uint32_t r = l + 1;
        uint32_t best = i;

        if (l < n && vx_before(src, h[l], h[best]))
            best = l;
        if (r < n && vx_before(src, h[r], h[best]))
            best = r;
        if (best == i)
            break;
        vx_swap(h, i, best);
        i = best;
    }
}

static void vx_push(uint32_t *h, uint32_t *n, const struct vx_src *src,
                    uint32_t idx)
{
    h[*n] = idx;
    vx_sift_up(h, src, *n);
    (*n)++;
}

static uint32_t vx_pop(uint32_t *h, uint32_t *n, const struct vx_src *src)
{
    uint32_t top = h[0];

    (*n)--;
    if (*n > 0) {
        h[0] = h[*n];
        vx_sift_down(h, *n, src, 0);
    }
    return top;
}

static int view_export(struct efs_kv_lsm_view *v, uint8_t group, const char *path,
                       uint64_t start, int (*stop)(void *), void *ctx)
{
    struct vx_src *src = NULL;
    uint32_t *heap = NULL;
    struct vx_buf outb;
    char tmp[4096];
    uint8_t *wkbuf;
    uint32_t nsrc = 0, i, hn = 0, cap;
    uint64_t nitems = start;
    uint32_t scanned = 0;
    int tmp_owned = 0;
    int fd = -1, rc = EFS_OK;

    memset(&outb, 0, sizeof(outb));
    outb.fd = -1;
    wkbuf = malloc(KV_LSM_KLEN_MAX);
    if (!wkbuf)
        return EFS_ERR_NOMEM;

    if (!v || !path || (group != 0 && group != 2)) {
        free(wkbuf);
        return EFS_ERR_INVAL;
    }
    /* Wait for the pinned generation before reading its segments. Raft
     * separately requires the durable KV cursor before cutting the log.
     * The sender can rebuild a missing image from applied state. */
    if (v->gen) { /* by then the flush has swapped the memtable out of the view */
        struct kv_lsm *l = v->l;
        lsm_lock(l);
        while (l->done_gen < v->gen && !l->io_failed)
            lsm_cond_wait(l, &l->cv);
        rc = l->done_gen >= v->gen ? EFS_OK : EFS_ERR_IO;
        lsm_unlock(l);
        if (rc != EFS_OK) {
            free(wkbuf);
            return rc;
        }
    }
    cap = v->n ? v->n : 1;
    src = calloc(cap, sizeof(*src));
    heap = calloc(cap, sizeof(*heap));
    if (!src || !heap) {
        free(src);
        free(heap);
        free(wkbuf);
        return EFS_ERR_NOMEM;
    }
    for (i = 0; i < v->n; i++) {
        const char *sp = kv_seg_filepath(v->seg[i]);

        if (!sp)
            continue;
        src[nsrc].path = sp;
        rc = kv_seg_first_key(v->seg[i], &src[nsrc].key, &src[nsrc].klen);
        if (rc == EFS_ERR_NOT_FOUND) {
            rc = EFS_OK; /* a segment with no block */
            continue;
        }
        if (rc != EFS_OK)
            goto out;
        nsrc++;
    }
    if (strlen(path) + 5 >= sizeof(tmp)) {
        rc = EFS_ERR_INVAL;
        goto out;
    }
    snprintf(tmp, sizeof(tmp), "%s.tmp", path);
    fd = open(tmp, O_CREAT | O_TRUNC | O_WRONLY, 0644);
    if (fd < 0) {
        rc = EFS_ERR_IO;
        goto out;
    }
    tmp_owned = 1;
    outb.fd = fd;
    outb.p = malloc(VX_BUF);
    if (!outb.p) {
        rc = EFS_ERR_NOMEM;
        goto out;
    }
    {
        uint8_t z[KV_IMG_HDR] = {0};
        rc = vx_write(&outb, z, sizeof(z));
        if (rc != EFS_OK)
            goto out;
    }
    for (i = 0; i < nsrc; i++) {
        if (!src[i].done)
            vx_push(heap, &hn, src, i);
    }
    while (hn > 0) {
        uint32_t win, wl;
        uint8_t hdr[9];

        /* Count input keys, even tombstones and keys of the other group.
         * The output count can stay at zero for most of a large scan. */
        if (stop && !(scanned++ & 1023u) && stop(ctx)) {
            rc = EFS_ERR_BUSY;
            goto out;
        }
        rc = vx_open(&src[heap[0]]);
        if (rc != EFS_OK)
            goto out;
        win = vx_pop(heap, &hn, src);

        if (src[win].op == KV_OP_PUT &&
            kv_key_in_group(src[win].key, src[win].klen, group)) {
            hdr[0] = KV_OP_PUT;
            efs_store_le32(hdr + 1, src[win].klen);
            efs_store_le32(hdr + 5, src[win].vlen);
            rc = vx_write(&outb, hdr, 9);
            if (rc == EFS_OK && src[win].klen)
                rc = vx_write(&outb, src[win].key, src[win].klen);
            if (rc == EFS_OK && src[win].vlen)
                rc = vx_write(&outb, src[win].val, src[win].vlen);
            if (rc != EFS_OK)
                goto out;
            nitems++;
        }
        wl = src[win].klen;
        if (wl > KV_LSM_KLEN_MAX) {
            rc = EFS_ERR_INVAL;
            goto out;
        }
        if (wl)
            memcpy(wkbuf, src[win].key, wl);
        /* Advance the winner after the other sources still sitting on
         * this key. Pushing it first would hide a second copy of the
         * same key inside that one segment. */
        rc = vx_pull(&src[win]);
        if (rc != EFS_OK)
            goto out;
        while (hn > 0 &&
               kv_key_cmp(src[heap[0]].key, src[heap[0]].klen, wkbuf, wl) == 0) {
            uint32_t j = heap[0];

            rc = vx_open(&src[j]);
            if (rc != EFS_OK)
                goto out;
            (void)vx_pop(heap, &hn, src);
            rc = vx_pull(&src[j]);
            if (rc != EFS_OK)
                goto out;
            if (!src[j].done)
                vx_push(heap, &hn, src, j);
        }
        if (!src[win].done)
            vx_push(heap, &hn, src, win);
    }
    /* Flush before the seek. A buffered tail written after lseek(0)
     * would overwrite the header. */
    rc = vx_flush(&outb);
    if (rc != EFS_OK)
        goto out;
    if (lseek(fd, 0, SEEK_SET) < 0) {
        rc = EFS_ERR_IO;
        goto out;
    }
    {
        uint8_t nb[KV_IMG_HDR];
        kv_img_hdr_put(nb, nitems);
        rc = vx_write(&outb, nb, sizeof(nb));
        if (rc == EFS_OK)
            rc = vx_flush(&outb);
        if (rc != EFS_OK)
            goto out;
    }
    /* Once publication starts, finish the normal durability sequence. */
    if (stop && stop(ctx)) {
        rc = EFS_ERR_BUSY;
        goto out;
    }
    if (fsync(fd) != 0) {
        rc = EFS_ERR_IO;
        goto out;
    }
    if (close(fd) != 0) {
        fd = -1;
        rc = EFS_ERR_IO;
        goto out;
    }
    fd = -1;
    if (rename(tmp, path) != 0) {
        rc = EFS_ERR_IO;
        goto out;
    }
    tmp_owned = 0;
    {
        char dir[4096];
        char *slash;

        snprintf(dir, sizeof(dir), "%s", path);
        slash = strrchr(dir, '/');
        if (slash) {
            *slash = 0;
            rc=kv_sync_dir(dir);
            if(rc!=EFS_OK)goto out;
        }
    }
    rc = EFS_OK;
out:
    free(outb.p);
    free(wkbuf);
    if (fd >= 0)
        close(fd);
    if (tmp_owned)
        unlink(tmp);
    for (i = 0; i < nsrc; i++) {
        if (src[i].mt)
            continue;
        kv_seg_iter_close(src[i].it);
        kv_seg_close(src[i].seg);
    }
    free(src);
    free(heap);
    return rc;
}

int efs_kv_lsm_view_export_from(struct efs_kv_lsm_view *v, uint8_t group,
                                const char *path, uint64_t start)
{
    return view_export(v, group, path, start, NULL, NULL);
}

int efs_kv_lsm_view_export_until_stop(struct efs_kv_lsm_view *v, uint8_t group,
                                     const char *path, int (*stop)(void *), void *ctx)
{
    return view_export(v, group, path, 0, stop, ctx);
}

int efs_kv_lsm_view_export(struct efs_kv_lsm_view *v, uint8_t group,
                           const char *path)
{
    return efs_kv_lsm_view_export_from(v, group, path, 0);
}

int efs_kv_lsm_quiesce(struct efs_kv *kv)
{
    struct kv_lsm *l;
    uint32_t l0max;

    if (!kv || kv->ops != &lsm_ops || !kv->ctx)
        return EFS_ERR_INVAL;
    l = kv->ctx;
    lsm_lock(l);
    l0max = l->cfg.l0_max ? l->cfg.l0_max : KV_LSM_L0_DEFAULT;
    l->compact_drains++;
    /* A single file per range can already exceed the global trigger.
     * Wait for legal merges, never for an impossible cross-range fold. */
    while (!l->io_failed && (l->imm || l->compact_busy ||
                              (!l->compact_idle && l->n_l0 >= l0max))) {
        if (l->imm) {
            lsm_cond_wait(l, &l->cv);
            continue;
        }
        if (!l->compact_started) {
            int rc = kv_compact_locked(l, 0);

            if (rc == EFS_ERR_BUSY && l->compact_idle)
                rc = EFS_OK;
            l->compact_drains--;
            lsm_unlock(l);
            return rc;
        }
        l->compact_req = 1;
        pthread_cond_signal(&l->compact_cv);
        lsm_cond_wait(l, &l->cv);
    }
    l->compact_drains--;
    lsm_unlock(l);
    return l->io_failed ? EFS_ERR_IO : EFS_OK;
}
