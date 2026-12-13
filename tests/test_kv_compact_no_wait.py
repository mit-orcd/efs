#!/usr/bin/env python3
"""K369: no call on the apply path waits for a running compaction.

The compactor is held inside a merge (a seam on its segment iterator, which only compaction opens) while the
calls the pump makes are timed: apply_room, apply_begin..apply_end, view_pin and the first require_reader.
"""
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
#include <assert.h>
#include <stdio.h>
#include <unistd.h>
#define HELD_MS 2000
static int held, released;
static pthread_mutex_t gate = PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t gate_cv = PTHREAD_COND_INITIALIZER;
int seam_iter_open(struct kv_seg *s, struct kv_seg_iter **out) {
    pthread_mutex_lock(&gate);
    held = 1;
    pthread_cond_broadcast(&gate_cv);
    while (!released) pthread_cond_wait(&gate_cv, &gate);
    pthread_mutex_unlock(&gate);
    return kv_seg_iter_open(s, out);
}
static void *releaser(void *arg) {
    (void)arg;
    usleep(HELD_MS * 1000);
    pthread_mutex_lock(&gate);
    released = 1;
    pthread_cond_broadcast(&gate_cv);
    pthread_mutex_unlock(&gate);
    return NULL;
}
static uint64_t ms_now(void) {
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return t.tv_sec * 1000ull + t.tv_nsec / 1000000;
}
static int slow;
#define TIMED(name, call) do { uint64_t t0 = ms_now(); int rc = (call); uint64_t ms = ms_now() - t0; \
    printf("%s ms=%llu rc=%d\n", name, (unsigned long long)ms, rc); assert(!rc); slow += ms >= HELD_MS / 2; } while (0)
static void put(struct efs_kv *kv, unsigned i) {
    uint8_t k[EFS_KV_KEY_MAX];
    uint32_t n = 0;
    uint64_t v = i;
    assert(!efs_kv_key_inode(1, 1000 + i, k, &n));
    assert(!efs_kv_put(kv, k, n, (uint8_t *)&v, 8));
}
int main(int argc, char **argv) {
    assert(argc == 2);
    struct efs_kv_lsm_cfg cfg = {.sync_mode = EFS_KV_LSM_SYNC, .memtable_max = 1u << 20, .l0_max = 4};
    struct efs_kv *kv = efs_kv_lsm_open(argv[1], &cfg);
    assert(kv);
    for (unsigned r = 0; r < 4; r++) {
        for (unsigned i = 0; i < 100; i++) put(kv, i);
        assert(!efs_kv_lsm_flush(kv));
    }
    pthread_mutex_lock(&gate);
    while (!held) pthread_cond_wait(&gate_cv, &gate);
    pthread_mutex_unlock(&gate);
    pthread_t t;
    assert(!pthread_create(&t, NULL, releaser, NULL));
    struct efs_kv_lsm_view *v = NULL;
    TIMED("apply_room", efs_kv_lsm_apply_room(kv, 0));
    TIMED("apply_begin", efs_kv_lsm_apply_begin(kv));
    put(kv, 7);
    TIMED("require_reader", efs_kv_lsm_require_reader(kv, EFS_KV_READER_SYMLINK));
    TIMED("apply_end", efs_kv_lsm_apply_end(kv, NULL));
    TIMED("view_pin", efs_kv_lsm_view_pin(kv, &v));
    assert(!pthread_join(t, NULL));
    efs_kv_lsm_view_unpin(v);
    efs_kv_lsm_close(kv);
    if (slow) { printf("%d call(s) waited for the compaction\n", slow); return 1; }
    return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-kv-compact-no-wait-') as td:
    d = Path(td)
    c = d / 'test.c'
    c.write_text(code)
    obj, binary = d / 'compact.o', d / 'test'
    flags = ['-std=gnu11', '-D_GNU_SOURCE', '-Wall', '-Wextra', '-Werror', '-I' + str(root / 'include'),
             '-I' + str(root / 'src/kv'), '-pthread', *extra]
    subprocess.run(cc + flags + ['-Dkv_seg_iter_open=seam_iter_open', '-c', str(root / 'src/kv/kv_compact.c'),
                                 '-o', str(obj)], check=True)
    subprocess.run(cc + flags + [str(c), str(obj), str(root / 'libefs.a'), '-lm', '-ldl', '-o', str(binary)],
                   check=True)
    subprocess.run([str(binary), str(d / 'store')], check=True, timeout=60)
print('KV compaction held: apply_room, apply, require_reader and view_pin do not wait for it PASS')
