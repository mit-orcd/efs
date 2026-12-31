#!/usr/bin/env python3
"""Count point-lookup searches and check the view lock across a simulated segment read."""
from pathlib import Path
import os, shlex, subprocess, tempfile
from sanitize_env import cflags, timeout, wrap

root = Path(__file__).resolve().parents[1]
src = (root/'src/kv/kv_lsm.c').read_text()
wal = (root/'src/kv/kv_wal.c').read_text()
buffers = wal[wal.index('int kv_buf_set('):wal.index('struct kv_wal {')]
mt = src[src.index('static void ent_free('):src.index('/* --- live set ')]
lookup = src[src.index('#include "kv_candidates.h"'):src.index('int kv_seg_merge_first(')]
get = src[src.index('static int lsm_get_held('):src.index('static int lsm_del(')]
pair = src[src.index('int efs_kv_lsm_get_first('):src.index('void efs_kv_lsm_set_decode_error(')]

pre = r'''
#include "kv_lsm_internal.h"
#include <assert.h>
__thread struct lsm_owner lsm_owned[LSM_OWNER_SLOTS], lsm_reading[LSM_OWNER_SLOTS];
static struct kv_lsm db;
static struct kv_imm frozen;
static struct kv_buf scratch_buf;
static const uint8_t key = 'k', newer = 'n', older = 'o';
static unsigned searches, reads, pins, admissions;
static int cold, held, disk_hit;
static enum { QUIET, PUT, DEL, REPLACE } action;
'''

probe = r'''
/* A separate writer must be excluded at every table search. At the simulated
 * pread it can publish only if this is an outermost shared reader. */
static void *writer(void *allowed)
{
    int rc = pthread_rwlock_trywrlock(&db.view_rw);
    if (!allowed) { assert(rc == EBUSY); return NULL; }
    assert(!rc);
    assert(!pthread_rwlock_unlock(&db.view_rw));
    lsm_lock(&db);
    if (action == PUT || action == DEL)
        assert(!kv_mtab_set(&db.pending_mt, action == PUT ? KV_OP_PUT : KV_OP_DEL,
                            &key, 1, &newer, 1));
    if (action == REPLACE) {
        db.n_l0 = 0;
        kv_candidates_changed(&db);
    }
    lsm_unlock(&db);
    return NULL;
}
static void check_view(int allowed)
{
    pthread_t t;
    assert(!pthread_create(&t, NULL, writer, allowed ? &db : NULL));
    assert(!pthread_join(t, NULL));
}
static int read_block(void)
{
    assert(pins == 1);
    reads++;
    check_view(!held);
    return EFS_OK;
}
static int install(struct kv_buf *out, uint8_t *op)
{
    check_view(0);
    if (!disk_hit) return EFS_ERR_NOT_FOUND;
    *op = KV_OP_PUT;
    return kv_buf_set(out, &older, 1);
}
/* The fixture has one L0 slot and no L1. Keep the actual candidate walk,
 * locks, memtables, view invalidation, lookup and get. */
static struct { struct kv_mtab mt; } apply_scope;
#define get_buf() (&scratch_buf)
#define lsm_rlock(l) (admissions++, lsm_rlock(l))
#define apply_staging(l) 0
#define apply_read_failed(l, rc, key, klen) (rc)
#define kv_seg_apply_io_forget() ((void)0)
#define kv_mtab_pos(...) (check_view(0), searches++, kv_mtab_pos(__VA_ARGS__))
#define kv_seg_first_key(...) (abort(), EFS_ERR_NOT_FOUND)
#define kv_seg_get(...) (abort(), EFS_ERR_NOT_FOUND)
#define kv_seg_probe(s,k,n,v,o,need,io) \
    ((void)(s), (void)(io), *(need) = cold, cold ? EFS_OK : EFS_ERR_NOT_FOUND)
#define kv_seg_pin(s) (++pins)
#define kv_seg_unpin(s) (--pins)
#define kv_seg_read(io,blk) ((void)(blk), read_block())
#define kv_seg_install(s,io,blk,k,n,out,op) install(out,op)
'''

cases = r'''
static const struct efs_kv_ops lsm_ops = {.get=lsm_get};
''' + pair + r'''

static int wrapped_get(void *ctx, const uint8_t *k, uint32_t n, uint8_t *v, uint32_t *len)
{
    unsigned *calls = ctx;
    assert(n == 1 && *k == (*calls ? key : 'i') && v && *len == 1);
    return ++*calls == 1 ? EFS_ERR_NOT_FOUND : EFS_ERR_IO;
}

static void check_wrapper(void)
{
    struct efs_kv_ops ops = lsm_ops;
    unsigned calls = 0;
    struct efs_kv kv = {&ops, &calls};
    uint8_t first = 'i', intent = 0, value = 0;
    uint32_t ilen = 1, len = 1;
    int found;
    ops.get = wrapped_get;
    assert(efs_kv_lsm_get_first(&kv, &first, 1, &intent, &ilen, &key, 1, &value, &len,
                                &found) == EFS_ERR_IO && calls == 2);
}

static void expect_pair(int want_rc, int want_first, uint8_t expected, unsigned io)
{
    struct efs_kv kv = {&lsm_ops, &db};
    uint8_t first = 'i', intent = 0, value = 0;
    uint32_t ilen = want_rc == EFS_ERR_INVAL && want_first ? 0 : 1;
    uint32_t len = want_rc == EFS_ERR_INVAL && !want_first ? 0 : 1;
    int found = -1;
    admissions = reads = 0;
    int rc = efs_kv_lsm_get_first(&kv, &first, 1, &intent, &ilen, &key, 1, &value, &len, &found);
    assert(rc == want_rc && admissions == 1 && reads == io && !pins);
    assert(ilen == 1 && len == 1);
    if (rc == EFS_OK) assert(found == want_first);
    assert(intent == (want_first ? expected : 0) && value == (want_first ? 0 : expected));
    kv_mtab_clear(&db.pending_mt);
}

static void expect(int want, unsigned count)
{
    uint8_t value = 0;
    uint32_t len = 1;
    searches = reads = 0;
    int rc = lsm_get(&db, &key, 1, &value, &len);
    if (want) assert(rc == EFS_OK && len == 1 && value == want);
    else assert(rc == EFS_ERR_NOT_FOUND);
    assert(searches == count && reads == (unsigned)cold && !pins);
    kv_mtab_clear(&db.pending_mt);
}
int main(void)
{
    struct seg_slot slot = {.rlo=0, .rhi=KV_RANGE_N-1};
    assert(!pthread_rwlock_init(&db.view_rw, NULL));
    assert(!pthread_mutex_init(&db.mu, NULL));
    assert(!pthread_mutex_init(&db.peek_mu, NULL));
    assert(!pthread_mutex_init(&db.cand_mu, NULL));
    db.imm = &frozen;
    check_wrapper();
    expect(0, 3); /* pending, active and frozen once each */
    db.l0 = &slot; db.n_l0 = 1;
    expect(0, 3); /* segment miss without I/O */
    expect_pair(EFS_ERR_NOT_FOUND, 0, 0, 0);
    cold = 1;
    uint8_t first = 'i';
    assert(!kv_mtab_set(&db.mt, KV_OP_PUT, &first, 1, &newer, 1));
    expect_pair(EFS_OK, 1, newer, 0); /* no speculative second read */
    expect_pair(EFS_ERR_INVAL, 1, 0, 0);
    assert(!kv_mtab_set(&db.mt, KV_OP_DEL, &first, 1, NULL, 0));
    disk_hit = 1;
    expect_pair(EFS_OK, 0, older, 1); /* tombstoned intent, cold base */
    expect_pair(EFS_ERR_INVAL, 0, 0, 1);
    action = PUT;
    expect_pair(EFS_OK, 0, newer, 1); /* concurrent publication during second pread */
    action = DEL;
    expect_pair(EFS_ERR_NOT_FOUND, 0, 0, 1);
    action = QUIET;
    disk_hit = 0;
    expect(0, 6); /* exactly one more pass after pread */
    action = PUT;
    expect(newer, 4); /* newer pending hit beats a segment miss */
    disk_hit = 1;
    expect(newer, 4); /* and beats an older hit */
    action = DEL;
    expect(0, 4); /* a newer tombstone hides the older hit */
    action = QUIET; held = 1;
    int shared = lsm_rlock(&db);
    expect(older, 6); /* nested reader keeps its hold */
    expect_pair(EFS_OK, 0, older, 1);
    lsm_runlock(&db, shared);
    lsm_lock(&db);
    expect(older, 6); /* writer keeps its hold */
    expect_pair(EFS_OK, 0, older, 1);
    lsm_unlock(&db);
    kv_mtab_clear(&db.mt);
    held = 0; action = REPLACE;
    expect(0, 6); /* replaced segment forces a restart, ignoring stale data */
    free(db.candidate_bits);
    kv_buf_free(&scratch_buf);
    assert(!pthread_mutex_destroy(&db.cand_mu));
    assert(!pthread_mutex_destroy(&db.peek_mu));
    assert(!pthread_mutex_destroy(&db.mu));
    assert(!pthread_rwlock_destroy(&db.view_rw));
    puts("KV lookup: one search per table, post-read visibility and locks PASS");
}
'''
with tempfile.TemporaryDirectory(prefix='efs-kv-lookup-') as tmp:
    c, exe = Path(tmp)/'test.c', Path(tmp)/'test'
    c.write_text(pre + buffers + mt + probe + lookup + get + cases)
    subprocess.run(shlex.split(os.environ.get('CC', 'cc')) + cflags() + [
        '-std=gnu11', '-O2', '-Wall', '-Wextra', '-Werror', '-pthread',
        '-I'+str(root/'include'), '-I'+str(root/'src/kv'), str(c), '-o', str(exe)], check=True)
    subprocess.run(wrap() + [str(exe)], check=True, timeout=timeout(20))
