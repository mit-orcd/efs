#!/usr/bin/env python3
"""Copied for K209, otherwise unchanged, from branch claude/k208-fsync-beside-shrink at 7357c2ff8 (session K171).

K208 evidence only, never merged: make a built tree's member say why a shard refused a decided publication.

refuse_hooks.py TREE: rewrite TREE/src/meta/meta_apply/{pub_stage,append}.c, then build tests/faults/efsd. Every edit
anchors on exact text and fails if the anchor is not there exactly once. A member keeps its last 65,536 publication
events in memory and, at the first two STALE refusals of a stage at RESOLVE COMMIT, writes the last 8,000 of them to
stderr (its log) as `k208ev ms=<realtime> <what> ino= ci= ep= tx=`:
  P pin applied (ep: the publication's epoch)   S chunk stage applied          T shrink applied (ep: the new epoch)
  V RESOLVE applying (ci: shard, ep: 1000 * decision + stages found)           R TXN_RETIRE applying (ci: shard)
  C stage published at RESOLVE                  X stage refused at RESOLVE, then `k208ev refused ...` with the reason
    code (efs_meta_apply_publish_stale_why), the record's epoch and the inode row's.
"""
import sys
from pathlib import Path

RING = r'''
/* ---- K208 evidence only: never merged ---- */
#include <pthread.h>
#include <stdio.h>
#include <time.h>
#define K208_RING (1u << 16)
static struct k208ev { uint64_t ms, ino, epoch; uint32_t ci; char what; unsigned char tx[EFS_TXN_ID_LEN]; } k208ring[K208_RING];
static unsigned k208n, k208dumps;
static pthread_mutex_t k208mu = PTHREAD_MUTEX_INITIALIZER;
void k208ev_put(char what, uint64_t ino, uint32_t ci, uint64_t epoch, const struct efs_txid *t);
void k208ev_put(char what, uint64_t ino, uint32_t ci, uint64_t epoch, const struct efs_txid *t)
{
    struct timespec ts;
    clock_gettime(CLOCK_REALTIME, &ts);
    pthread_mutex_lock(&k208mu);
    struct k208ev *e = &k208ring[k208n++ % K208_RING];
    *e = (struct k208ev){(uint64_t)ts.tv_sec * 1000u + (uint64_t)ts.tv_nsec / 1000000u, ino, epoch, ci, what, {0}};
    if (t)
        memcpy(e->tx, t->bytes, EFS_TXN_ID_LEN);
    pthread_mutex_unlock(&k208mu);
}
static void k208ev_dump(void)
{
    pthread_mutex_lock(&k208mu);
    if (k208dumps++ < 2) {
        for (unsigned i = k208n > 8000u ? k208n - 8000u : 0; i < k208n; i++) {
            const struct k208ev *e = &k208ring[i % K208_RING];
            char hex[2 * EFS_TXN_ID_LEN + 1];
            for (unsigned j = 0; j < EFS_TXN_ID_LEN; j++)
                sprintf(hex + 2 * j, "%02x", e->tx[j]);
            fprintf(stderr, "k208ev ms=%llu %c ino=%llu ci=%u ep=%llu tx=%s\n", (unsigned long long)e->ms, e->what,
                    (unsigned long long)e->ino, e->ci, (unsigned long long)e->epoch, hex);
        }
        fflush(stderr);
    }
    pthread_mutex_unlock(&k208mu);
}
'''


def edit(path, pairs):
    text = path.read_text()
    for old, new in pairs:
        assert text.count(old) == 1, (path.name, old, text.count(old))
        text = text.replace(old, new)
    path.write_text(text)


base = Path(sys.argv[1]) / 'src/meta/meta_apply'
edit(base / 'pub_stage.c', [
    ('#include "publish.h"\n', '#include "publish.h"\n' + RING),
    # pin
    ('''    memcpy(val + head, pay, plen);
    return efs_kv_put(kv, pk, sizeof(pk), val, (uint32_t)head + plen);
''', '''    memcpy(val + head, pay, plen);
    k208ev_put('P', ino, 0, epoch, t);
    return efs_kv_put(kv, pk, sizeof(pk), val, (uint32_t)head + plen);
'''),
    # stage
    ('''    memcpy(val + head, pay, plen);
    return efs_kv_put(kv, sk, sizeof(sk), val, (uint32_t)head + plen);
''', '''    memcpy(val + head, pay, plen);
    k208ev_put('S', p.ino, p.chunk_index, p.content_epoch, t);
    return efs_kv_put(kv, sk, sizeof(sk), val, (uint32_t)head + plen);
'''),
    # commit of one stage
    ('''    rc = publish_inner_as(kv, &p, &del, &self);
    if (rc == EFS_OK) {''', '''    rc = publish_inner_as(kv, &p, &del, &self);
    k208ev_put(rc == EFS_OK ? 'C' : 'X', p.ino, p.chunk_index, p.content_epoch, t);
    if (rc != EFS_OK) {
        int why = efs_meta_apply_publish_stale_why();
        struct efs_meta_row seen;
        memset(&seen, 0, sizeof(seen));
        int grc = efs_meta_apply_get_inode(kv, p.ino, &seen);
        if (rc == EFS_ERR_STALE) /* BUSY refusals are ordinary and would use up the two dumps */
            k208ev_dump();
        fprintf(stderr, "k208ev refused ino=%llu ci=%u rc=%d why=%d lane_local=%d rec_epoch=%llu row_rc=%d "
                "row_epoch=%llu expected=%llu candidate=%llu span=%u\\n", (unsigned long long)p.ino, p.chunk_index, rc,
                why, (int)p.lane_local, (unsigned long long)p.content_epoch, grc,
                (unsigned long long)seen.content_epoch, (unsigned long long)p.expected_gen,
                (unsigned long long)p.candidate_gen, (unsigned)p.delta_len);
    }
    if (rc == EFS_OK) {'''),
    # RESOLVE
    ('''    a->t = *t;
    rc = pub_stage_scan(kv, shard & EFS_KV_SHARD_MASK, a);
''', '''    a->t = *t;
    rc = pub_stage_scan(kv, shard & EFS_KV_SHARD_MASK, a);
    k208ev_put('V', 0, shard, 1000u * (unsigned)decision + a->n, t);
'''),
    # RETIRE
    ('''    a->t = *t;
    a->pins = 1;
''', '''    k208ev_put('R', 0, coord_shard, 0, t);
    a->t = *t;
    a->pins = 1;
'''),
])
edit(base / 'append.c', [
    ('''    rc = meta_write_batch(kv, it, n);
    if (rc == EFS_OK) {
        *epoch_after = row.content_epoch;''', '''    rc = meta_write_batch(kv, it, n);
    if (rc == EFS_OK && shrink) {
        void k208ev_put(char, uint64_t, uint32_t, uint64_t, const struct efs_txid *);
        k208ev_put('T', t->ino, 0, row.content_epoch, NULL);
    }
    if (rc == EFS_OK) {
        *epoch_after = row.content_epoch;'''),
])
print('hooked', base)
