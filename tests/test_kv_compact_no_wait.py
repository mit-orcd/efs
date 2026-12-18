#!/usr/bin/env python3
"""K369: no call on the apply path waits for a running compaction.

The compactor is held inside a merge (a seam on its segment iterator, which only compaction opens) while the
calls the pump makes are timed: apply_room, apply_begin..apply_end, view_pin and a require_reader that has to
raise a capability. A flush is also published while the merge is held, and the newer rows must win after it.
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
#include <assert.h>
#include <stdio.h>
#include <string.h>
#include <unistd.h>
#define HELD_MS 2000
static int held, released;
static pthread_mutex_t gate = PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t gate_cv = PTHREAD_COND_INITIALIZER;
int seam_iter_open(struct kv_seg *s, struct kv_seg_iter **out) {
    pthread_mutex_lock(&gate);
    held = 1;
    pthread_cond_broadcast(&gate_cv);
    while (!__atomic_load_n(&released, __ATOMIC_ACQUIRE)) pthread_cond_wait(&gate_cv, &gate);
    pthread_mutex_unlock(&gate);
    return kv_seg_iter_open(s, out);
}
static void *releaser(void *arg) {
    (void)arg;
    usleep(HELD_MS * 1000);
    pthread_mutex_lock(&gate);
    __atomic_store_n(&released, 1, __ATOMIC_RELEASE); /* also read without the gate */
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
static void put(struct efs_kv *kv, unsigned i, uint64_t v) {
    uint8_t k[EFS_KV_KEY_MAX];
    uint32_t n = 0;
    assert(!efs_kv_key_inode(1, 1000 + i, k, &n));
    assert(!efs_kv_put(kv, k, n, (uint8_t *)&v, 8));
}
static void verify(struct efs_kv *kv, uint64_t base) {
    for (unsigned i = 0; i < 100; i++) {
        uint8_t k[EFS_KV_KEY_MAX];
        uint32_t n = 0, vn = 8;
        uint64_t got = 0;
        assert(!efs_kv_key_inode(1, 1000 + i, k, &n));
        assert(!efs_kv_get(kv, k, n, (uint8_t *)&got, &vn) && got == base + i);
    }
}
/* A store written with the numbered log alone (the bulk bench tool's, before it wrote every capability): the
 * raise still has to work, and must not wait either. A build without that header keeps its own. */
static unsigned long long fnvb(unsigned long long h, const char *s, size_t n) {
    for (size_t i = 0; i < n; i++) h = (h ^ (unsigned char)s[i]) * 1099511628211ull;
    return h;
}
static void fewer_capabilities(const char *dir) {
    char path[4096], body[65536], first[128];
    snprintf(path, sizeof(path), "%s/MANIFEST", dir);
    FILE *f = fopen(path, "r");
    if (!f) return; /* a build that writes no MANIFEST until its first flush */
    assert(fgets(first, sizeof(first), f));
    size_t n = fread(body, 1, sizeof(body), f);
    assert(!fclose(f));
    unsigned long long seq;
    unsigned req = 0;
    if (sscanf(first, "KVLSM2 %llu %u", &seq, &req) != 2) return;
    /* K418: the end line hashes the header, so the rewrite keeps the rows and recomputes "END <rows> <hash>". */
    char nh[128], rows[65536];
    size_t m = 0;
    unsigned long long nrows = 0, h = 1469598103934665603ull;
    snprintf(nh, sizeof(nh), "KVLSM2 %llu 8\n", seq);
    h = fnvb(h, nh, strlen(nh));
    for (size_t p = 0; p < n;) {
        size_t len = 0;
        while (p + len < n && body[p + len] != '\n') len++;
        len = p + len < n ? len + 1 : len;
        if (!(len >= 4 && !memcmp(body + p, "END ", 4))) { memcpy(rows + m, body + p, len); m += len; nrows++; }
        p += len;
    }
    h = fnvb(h, rows, m);
    f = fopen(path, "w");
    assert(f && fputs(nh, f) >= 0 && fwrite(rows, 1, m, f) == m && fprintf(f, "END %llu %016llx\n", nrows, h) > 0 && !fclose(f));
}
int main(int argc, char **argv) {
    assert(argc == 2 || argc == 3); /* argv[2]: "die" in the held window, or "read" what that left */
    struct efs_kv_lsm_cfg cfg = {.sync_mode = EFS_KV_LSM_SYNC, .memtable_max = 1u << 20, .l0_max = 4};
    struct efs_kv *kv = efs_kv_lsm_open(argv[1], &cfg);
    assert(kv);
    if (argc == 3 && !strcmp(argv[2], "read")) {
        __atomic_store_n(&released, 1, __ATOMIC_RELEASE); /* nothing is held in this run */
        verify(kv, 5000);
        assert(!efs_kv_lsm_compact(kv));
        verify(kv, 5000);
        efs_kv_lsm_close(kv);
        return 0;
    }
    efs_kv_lsm_close(kv);
    fewer_capabilities(argv[1]);
    kv = efs_kv_lsm_open(argv[1], &cfg);
    assert(kv);
    for (unsigned r = 0; r < 4; r++) {
        for (unsigned i = 0; i < 100; i++) put(kv, i, i);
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
    put(kv, 7, 7);
    TIMED("require_reader", efs_kv_lsm_require_reader(kv, EFS_KV_READER_SYMLINK));
    TIMED("apply_end", efs_kv_lsm_apply_end(kv, NULL));
    TIMED("view_pin", efs_kv_lsm_view_pin(kv, &v));
    efs_kv_lsm_view_unpin(v);
    /* The merge is still held: publish a flush of newer values under it. */
    for (unsigned i = 0; i < 100; i++) put(kv, i, 5000 + i);
    assert(!efs_kv_lsm_flush(kv));
    assert(slow || !__atomic_load_n(&released, __ATOMIC_ACQUIRE)); /* published while still held */
    if (argc == 3) _exit(0); /* killed with the merge still open over the published flush */
    assert(!pthread_join(t, NULL));
    assert(!efs_kv_lsm_compact(kv));
    verify(kv, 5000);
    efs_kv_lsm_close(kv);
    kv = efs_kv_lsm_open(argv[1], &cfg);
    assert(kv);
    verify(kv, 5000);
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
    subprocess.run(cc + flags + [str(c), str(obj), libefs(), '-lm', '-ldl', '-o', str(binary)],
                   check=True)
    subprocess.run([str(binary), str(d / 'store')], check=True, timeout=60)
    subprocess.run([str(binary), str(d / 'killed'), 'die'], check=True, timeout=60)
    subprocess.run([str(binary), str(d / 'killed'), 'read'], check=True, timeout=60)
print('KV compaction held: apply_room, apply, require_reader, view_pin and a flush publication do not wait for it PASS')
