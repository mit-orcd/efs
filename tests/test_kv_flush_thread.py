#!/usr/bin/env python3
"""K369: the flush thread. Writes and reads go on while a frozen memtable is written, a view pinned then exports
the same bytes as one pinned after publication and only once it is durable, the memory budget defers applies
instead of the writer waiting, and a process death at each publication step loses nothing.

Compiles the actual compactor with seams on segment finish, MANIFEST publication and old-log removal.
"""
from sanitize_env import libefs  # K416: the libefs.a this harness links
import os
from pathlib import Path
import shlex
import subprocess
import tempfile

root = Path(__file__).resolve().parents[1]
cc = shlex.split(os.environ.get('CC', 'cc'))
extra = ['-fsanitize=address,undefined', '-fno-omit-frame-pointer'] if os.environ.get('EFS_TEST_SANITIZE') == '1' else []
code = r'''
#include "kv_lsm_internal.h"
#include "efs/kv_snap.h"
#include <assert.h>
#include <fcntl.h>
#include <stdio.h>
#include <sys/resource.h>
#include <sys/stat.h>
#include <unistd.h>
#define ROWS 300
static const char *die_at = "";
static int hold, held;
static pthread_mutex_t gate = PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t gate_cv = PTHREAD_COND_INITIALIZER;
/* A running export parked at its first segment, and the bytes of memtables freed. */
static int export_hold, export_held;
static uint64_t cleared;
void seam_clear(struct kv_mtab *m) {
    __atomic_add_fetch(&cleared, m->bytes, __ATOMIC_RELAXED);
    kv_mtab_clear(m);
}
int seam_open(const char *path, struct kv_seg **out) {
    pthread_mutex_lock(&gate);
    while (export_hold) { export_held = 1; pthread_cond_broadcast(&gate_cv); pthread_cond_wait(&gate_cv, &gate); }
    pthread_mutex_unlock(&gate);
    return kv_seg_open(path, out);
}
static void die(const char *point) { if (!strcmp(die_at, point)) _exit(0); }
int seam_finish(struct kv_seg_w *w) {
    pthread_mutex_lock(&gate);
    while (hold) { held = 1; pthread_cond_broadcast(&gate_cv); pthread_cond_wait(&gate_cv, &gate); }
    pthread_mutex_unlock(&gate);
    die("segment");
    return kv_seg_w_finish(w);
}
int seam_publish(struct kv_lsm *l, int drop_mu) {
    die("before-manifest");
    int rc = kv_manifest_publish(l, drop_mu);
    die("after-manifest");
    return rc;
}
int seam_drop(struct kv_wal *w) {
    int rc = kv_wal_drop_old(w);
    die("after-drop");
    return rc;
}
static void hold_flush(void) { pthread_mutex_lock(&gate); hold = 1; held = 0; pthread_mutex_unlock(&gate); }
static void wait_held(void) { pthread_mutex_lock(&gate); while (!held) pthread_cond_wait(&gate_cv, &gate); pthread_mutex_unlock(&gate); }
static void release(void) { pthread_mutex_lock(&gate); hold = 0; pthread_cond_broadcast(&gate_cv); pthread_mutex_unlock(&gate); }

/* Keys of both groups, in several ranges. gen 1 writes all; gen 2 overwrites even ones and deletes every
 * seventh; gen 3 overwrites every third. */
static uint32_t key_of(unsigned i, uint8_t *k) {
    uint32_t n = 0;
    assert(!efs_kv_key_inode(i % 16 + (i % 2) * 2048, 1000 + i, k, &n));
    return n;
}
static void put_gen(struct efs_kv *kv, unsigned gen) {
    for (unsigned i = 0; i < ROWS; i++) {
        uint8_t k[EFS_KV_KEY_MAX];
        uint32_t n = key_of(i, k);
        uint64_t v = gen * 1000000ull + i;
        if (gen == 2 && i % 7 == 0) assert(!efs_kv_del(kv, k, n));
        else if (gen == 1 || (gen == 2 && i % 2 == 0) || (gen == 3 && i % 3 == 0))
            assert(!efs_kv_put(kv, k, n, (uint8_t *)&v, 8));
    }
}
static uint64_t want(unsigned i, unsigned gens) {
    uint64_t v = 1000000ull + i;
    if (gens >= 2) { if (i % 7 == 0) v = 0; else if (i % 2 == 0) v = 2000000ull + i; }
    if (gens >= 3 && i % 3 == 0) v = 3000000ull + i;
    return v;
}
static int count_cb(void *u, const uint8_t *k, uint32_t n, const uint8_t *v, uint32_t vn) {
    (void)k; (void)n; (void)v; (void)vn; (*(unsigned *)u)++; return 0;
}
static void verify(struct efs_kv *kv, unsigned gens) {
    unsigned live = 0, seen = 0;
    for (unsigned i = 0; i < ROWS; i++) {
        uint8_t k[EFS_KV_KEY_MAX];
        uint32_t n = key_of(i, k), vn = 8;
        uint64_t got = 0, w = want(i, gens);
        int rc = efs_kv_get(kv, k, n, (uint8_t *)&got, &vn);
        if (w) { live++; assert(!rc && vn == 8 && got == w); }
        else assert(rc == EFS_ERR_NOT_FOUND);
    }
    assert(!efs_kv_scan(kv, count_cb, &seen) && seen == live);
}
static char *slurp(const char *path, size_t *n) {
    FILE *f = fopen(path, "rb"); assert(f);
    struct stat st; assert(!fstat(fileno(f), &st));
    char *p = malloc(st.st_size + 1); assert(p && fread(p, 1, st.st_size, f) == (size_t)st.st_size);
    fclose(f); *n = st.st_size; return p;
}
struct export_job { struct efs_kv_lsm_view *v; char path[2][4096]; int done; };
static void *export_main(void *arg) {
    struct export_job *j = arg;
    assert(!efs_kv_lsm_view_export(j->v, 0, j->path[0]));
    assert(!efs_kv_lsm_view_export(j->v, 2, j->path[1]));
    __atomic_store_n(&j->done, 1, __ATOMIC_RELEASE);
    return NULL;
}
static void held_flush(struct efs_kv *kv, const char *dir) {
    put_gen(kv, 1);
    assert(!efs_kv_lsm_flush(kv));
    put_gen(kv, 2);
    hold_flush();
    assert(!efs_kv_lsm_flush_nowait(kv));
    wait_held();
    /* The frozen memtable still answers, with the segments under it. */
    verify(kv, 2);
    struct export_job early = {0}, late = {0};
    struct efs_kv_lsm_view *busy = NULL;
    assert(!efs_kv_lsm_view_pin(kv, &early.v)); /* nothing newer than imm: pinned while held */
    for (unsigned i = 0; i < ROWS; i += 7) { /* a deleted row stays deleted in the view */
        uint8_t k[EFS_KV_KEY_MAX]; uint32_t n = key_of(i, k), vn = 8; uint64_t got;
        assert(efs_kv_lsm_view_get(early.v, k, n, (uint8_t *)&got, &vn) == EFS_ERR_NOT_FOUND);
    }
    { uint8_t k[EFS_KV_KEY_MAX]; uint32_t n = key_of(2, k), vn = 8; uint64_t got = 0;
      assert(!efs_kv_lsm_view_get(early.v, k, n, (uint8_t *)&got, &vn) && got == want(2, 2)); }
    for (int g = 0; g < 2; g++) {
        snprintf(early.path[g], sizeof(early.path[g]), "%s.early%d", dir, g);
        snprintf(late.path[g], sizeof(late.path[g]), "%s.late%d", dir, g);
    }
    struct efs_kv_lsm_view *queued = NULL; /* the other group's view, pinned and waiting its turn */
    assert(!efs_kv_lsm_view_pin(kv, &queued));
    struct efs_kv_lsm_stats frozen;
    assert(!efs_kv_lsm_stats(kv, &frozen) && frozen.mt_bytes);
    pthread_mutex_lock(&gate); export_hold = 1; export_held = 0; pthread_mutex_unlock(&gate);
    __atomic_store_n(&cleared, 0, __ATOMIC_RELAXED);
    pthread_t t;
    assert(!pthread_create(&t, NULL, export_main, &early));
    usleep(200000);
    assert(!__atomic_load_n(&early.done, __ATOMIC_ACQUIRE)); /* not before the rows are durable */
    release();
    pthread_mutex_lock(&gate); while (!export_held) pthread_cond_wait(&gate_cv, &gate); pthread_mutex_unlock(&gate);
    /* The export is running, both views are still pinned: the frozen memtable goes when its flush ends. */
    for (int i = 0; i < 10000 && __atomic_load_n(&cleared, __ATOMIC_RELAXED) < frozen.mt_bytes; i++) usleep(1000);
    printf("frozen memtable %llu bytes, freed with the export still running %llu\n",
           (unsigned long long)frozen.mt_bytes, (unsigned long long)__atomic_load_n(&cleared, __ATOMIC_RELAXED));
    assert(__atomic_load_n(&cleared, __ATOMIC_RELAXED) >= frozen.mt_bytes);
    assert(!__atomic_load_n(&early.done, __ATOMIC_ACQUIRE));
    { uint8_t k[EFS_KV_KEY_MAX]; uint32_t n = key_of(2, k), vn = 8; uint64_t got = 0; /* the swapped view reads */
      assert(!efs_kv_lsm_view_get(queued, k, n, (uint8_t *)&got, &vn) && got == want(2, 2)); }
    pthread_mutex_lock(&gate); export_hold = 0; pthread_cond_broadcast(&gate_cv); pthread_mutex_unlock(&gate);
    assert(!pthread_join(t, NULL));
    efs_kv_lsm_view_unpin(queued);
    assert(!efs_kv_lsm_flush(kv));
    assert(!efs_kv_lsm_view_pin(kv, &late.v));
    export_main(&late);
    for (int g = 0; g < 2; g++) {
        size_t a, b;
        char *x = slurp(early.path[g], &a), *y = slurp(late.path[g], &b);
        assert(a > 4 && a == b && !memcmp(x, y, a));
        free(x); free(y); unlink(early.path[g]); unlink(late.path[g]);
    }
    efs_kv_lsm_view_unpin(early.v);
    efs_kv_lsm_view_unpin(late.v);
    /* While one flush is held, writes go on, a second freeze is refused, and at the budget applies are
     * deferred (the writer never waits). */
    /* A snapshot import waiting to land: one row the leader has and this store has not. */
    char in[4096], loc[4096], src_dir[4096];
    snprintf(in, sizeof(in), "%s.in", dir);
    snprintf(loc, sizeof(loc), "%s.loc", dir);
    snprintf(src_dir, sizeof(src_dir), "%s.src", dir);
    uint8_t extra[EFS_KV_KEY_MAX]; uint32_t extra_n = 0; uint64_t extra_v = 77;
    assert(!efs_kv_key_inode(3, 999999, extra, &extra_n));
    struct efs_kv_lsm_view *view = NULL;
    assert(!efs_kv_lsm_view_pin(kv, &view));
    assert(!efs_kv_lsm_view_export(view, 0, loc));
    efs_kv_lsm_view_unpin(view);
    struct efs_kv *src = efs_kv_lsm_open(src_dir, NULL);
    assert(src);
    assert(!efs_kv_lsm_view_pin(kv, &view));
    assert(!efs_kv_lsm_view_export(view, 0, in));
    efs_kv_lsm_view_unpin(view);
    /* src = those rows plus one */
    { struct efs_kv_import *fill = NULL; int done = 0; char empty[4096];
      snprintf(empty, sizeof(empty), "%s.empty", dir);
      assert(!efs_kv_lsm_view_pin(src, &view));
      assert(!efs_kv_lsm_view_export(view, 0, empty));
      efs_kv_lsm_view_unpin(view);
      assert(!efs_kv_import_open(src, 0, in, empty, &fill));
      while (!done) assert(!efs_kv_import_step(fill, &done));
      efs_kv_import_close(fill); unlink(empty); }
    assert(!efs_kv_put(src, extra, extra_n, (uint8_t *)&extra_v, 8));
    assert(!efs_kv_lsm_view_pin(src, &view));
    assert(!efs_kv_lsm_view_export(view, 0, in));
    efs_kv_lsm_view_unpin(view);
    efs_kv_lsm_close(src);
    struct efs_kv_import *im = NULL;
    assert(!efs_kv_import_open(kv, 0, in, loc, &im));
    put_gen(kv, 3); /* after the pins above, which flush the memtable */
    hold_flush();
    assert(!efs_kv_lsm_flush_nowait(kv));
    wait_held();
    static uint8_t big[64 * 1024];
    uint8_t k[8] = {200, 0, 0, 0};
    unsigned n = 0;
    struct efs_kv_lsm_stats st;
    uint64_t admit_at = 0; /* unflushed bytes when a new proposal is first refused */
    while (efs_kv_lsm_apply_room(kv, 0) == EFS_OK) {
        if (!admit_at && efs_kv_lsm_apply_room(kv, 1) == EFS_ERR_BUSY) {
            assert(!efs_kv_lsm_stats(kv, &st));
            admit_at = st.mt_bytes;
        }
        k[1] = n >> 8; k[2] = n;
        assert(!efs_kv_put(kv, k, 4, big, sizeof(big)));
        assert(++n < 4096);
    }
    assert(efs_kv_lsm_apply_room(kv, 0) == EFS_ERR_BUSY);
    assert(!efs_kv_lsm_stats(kv, &st) && st.mt_bytes >= st.mem_budget && st.apply_deferred >= 2);
    /* The bound: at most one row past the budget, and a caller that asks first adds nothing while BUSY. */
    uint64_t top = st.mt_bytes;
    assert(admit_at >= st.mem_budget / 4 * 3 && admit_at < st.mem_budget / 4 * 3 + sizeof(big) + 1024);
    assert(top < st.mem_budget + sizeof(big) + 1024);
    for (int i = 0; i < 100; i++)
        assert(efs_kv_lsm_apply_room(kv, 0) == EFS_ERR_BUSY && efs_kv_lsm_apply_room(kv, 1) == EFS_ERR_BUSY);
    assert(!efs_kv_lsm_stats(kv, &st) && st.mt_bytes == top);
    printf("flush held: budget=%llu new proposals refused at=%llu applies refused at=%llu, unchanged after 100 tries\n",
           (unsigned long long)st.mem_budget, (unsigned long long)admit_at, (unsigned long long)top);
    /* At the budget an import step is refused like any apply, and keeps its batch. */
    int imported = 0;
    for (int i = 0; i < 100; i++) assert(efs_kv_import_step(im, &imported) == EFS_ERR_BUSY && !imported);
    { uint64_t got; uint32_t vn = 8; assert(efs_kv_get(kv, extra, extra_n, (uint8_t *)&got, &vn) == EFS_ERR_NOT_FOUND); }
    assert(!efs_kv_lsm_stats(kv, &st) && st.mt_bytes == top);
    assert(efs_kv_lsm_flush_nowait(kv) == EFS_ERR_BUSY);
    assert(efs_kv_lsm_view_pin(kv, &busy) == EFS_ERR_BUSY && !busy);
    release();
    assert(!efs_kv_lsm_flush(kv));
    assert(efs_kv_lsm_apply_room(kv, 0) == EFS_OK);
    while (!imported) assert(!efs_kv_import_step(im, &imported));
    efs_kv_import_close(im);
    { uint64_t got = 0; uint32_t vn = 8;
      assert(!efs_kv_get(kv, extra, extra_n, (uint8_t *)&got, &vn) && got == extra_v); }
    assert(!efs_kv_del(kv, extra, extra_n));
    unlink(in); unlink(loc);
    for (unsigned i = 0; i < n; i++) {
        k[1] = i >> 8; k[2] = i;
        assert(!efs_kv_del(kv, k, 4));
    }
    verify(kv, 3);
}
int main(int argc, char **argv) {
    assert(argc == 3);
    struct rlimit core = {0, 0};
    assert(!setrlimit(RLIMIT_CORE, &core));
    struct efs_kv_lsm_cfg cfg = {.sync_mode = EFS_KV_LSM_SYNC, .memtable_max = 1u << 20, .l0_max = 512,
                                 .l0_bytes = 8u << 20};
    struct efs_kv *kv = efs_kv_lsm_open(argv[2], &cfg);
    assert(kv);
    if (!strcmp(argv[1], "read2") || !strcmp(argv[1], "read3")) {
        verify(kv, argv[1][4] - '0');
        /* and the store goes on: flush, reopen, same rows */
        assert(!efs_kv_lsm_flush(kv));
        efs_kv_lsm_close(kv);
        kv = efs_kv_lsm_open(argv[2], &cfg);
        assert(kv);
        verify(kv, argv[1][4] - '0');
    } else if (!strcmp(argv[1], "held")) {
        held_flush(kv, argv[2]);
    } else { /* die at argv[1] inside the second flush */
        put_gen(kv, 1);
        assert(!efs_kv_lsm_flush(kv));
        put_gen(kv, 2);
        die_at = argv[1];
        assert(!efs_kv_lsm_flush(kv));
        assert(!"the death point was not reached");
    }
    efs_kv_lsm_close(kv);
    return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-kv-flush-thread-') as td:
    d = Path(td)
    c = d / 'test.c'; c.write_text(code)
    obj, binary = d / 'compact.o', d / 'test'
    flags = ['-std=gnu11', '-D_GNU_SOURCE', '-Wall', '-Wextra', '-Werror', '-I'+str(root/'include'),
             '-I'+str(root/'src/kv'), '-pthread', *extra, *shlex.split(os.environ.get('FLUSH_TEST_CFLAGS', ''))]
    seams = ['-Dkv_seg_w_finish=seam_finish', '-Dkv_manifest_publish=seam_publish', '-Dkv_wal_drop_old=seam_drop',
             '-Dkv_mtab_clear=seam_clear']
    subprocess.run(cc + flags + seams + ['-c', str(root/'src/kv/kv_compact.c'), '-o', str(obj)], check=True)
    lsm = d / 'lsm.o'
    subprocess.run(cc + flags + ['-I'+str(root/'deps/blake3'), '-Wno-format-truncation', '-Dkv_seg_open=seam_open', '-c', str(root/'src/kv/kv_lsm.c'),
                                 '-o', str(lsm)], check=True)
    subprocess.run(cc + flags + [str(c), str(obj), str(lsm), libefs(), '-lm', '-ldl', '-o', str(binary)], check=True)
    subprocess.run([str(binary), 'held', str(d/'held')], check=True, timeout=120)
    subprocess.run([str(binary), 'read3', str(d/'held')], check=True, timeout=60)
    for point in ('segment', 'before-manifest', 'after-manifest', 'after-drop'):
        store = d / point
        subprocess.run([str(binary), point, str(store)], check=True, timeout=60)
        subprocess.run([str(binary), 'read2', str(store)], check=True, timeout=60)
print('KV flush thread: reads and writes during a held flush, early view exports the durable bytes, budget '
      'deferral, four death points replay exact PASS')
