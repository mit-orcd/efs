#!/usr/bin/env python3
"""K262: a read() over several chunks sees no write() of its mount in part.

src/client/rw_span.c and progress.c are compiled as they are; the chunks, the write that fills them one at a time and
the read that takes them one at a time are the harness's. Cases: no write, one call of the read; a write of the same
chunks begins while it collects, it runs again; another file, other chunks or a read inside one chunk are not
affected; a read that keeps losing holds the next write until it ends; a write already running is waited for. Then
a slow writer: waited for while it is heard from, an error once it is silent for the
budget (500 ms in this build). Then
threads: through efs_rw_read no read is mixed, and the same reads without it are (the control).
Runs under -fsanitize=thread with EFS_TEST_TSAN=1 (sanitize_env).
"""
import os, subprocess, sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from sanitize_env import cflags, wrap  # noqa: E402

root = Path(__file__).resolve().parents[1]
code = r'''
#include <assert.h>
#include <pthread.h>
#include <sched.h>
#include <stdio.h>
#include <unistd.h>
#include "rw_span.h"

uint64_t efs_net_deadline_ms(void) { return 0; } /* common/network.c: the thread has no deadline here */

#define CS 4096u
#define N 8
static int chunk[N]; /* atomic: one chunk is stored and taken under its slot mutex in the client */
static int calls, mode, entered, done;
static pthread_t other;

static void put_chunk(int i, int v) { __atomic_store_n(&chunk[i], v, __ATOMIC_RELAXED); }
static int get_chunk(int i) { return __atomic_load_n(&chunk[i], __ATOMIC_RELAXED); }

static void store(efs_ino_t ino, uint32_t lo, uint32_t hi)
{
    struct efs_rw_span w;
    assert(efs_rw_write_begin(&w, ino, lo, hi) == EFS_OK);
    efs_rw_write_end(&w);
}

static void *late_writer(void *arg)
{
    struct efs_rw_span w;
    (void)arg;
    assert(efs_rw_write_begin(&w, 1, 0, 1) == EFS_OK);
    __atomic_store_n(&entered, 1, __ATOMIC_SEQ_CST);
    efs_rw_write_end(&w);
    return NULL;
}

static int probe(efs_ino_t ino, uint64_t off, size_t size, char *buf, size_t *got)
{
    (void)off; (void)buf;
    *got = size;
    calls++;
    if (mode == 1 && calls == 1) store(ino, 1, 1);          /* same chunks */
    if (mode == 2) { store(ino + 1, 0, 1); store(ino, 5, 9); } /* not this read's */
    if (mode == 3 && calls < 3) store(ino, 0, 0);           /* lost twice */
    if (mode == 3 && calls == 3) {
        assert(!pthread_create(&other, NULL, late_writer, NULL));
        usleep(50000);
        assert(!__atomic_load_n(&entered, __ATOMIC_SEQ_CST)); /* held until this read ends */
    }
    if (mode == 4) assert(__atomic_load_n(&done, __ATOMIC_SEQ_CST));
    return EFS_OK;
}

static int run(int m, uint64_t off, size_t size)
{
    char b[1];
    size_t got = 0;
    mode = m;
    calls = 0;
    assert(efs_rw_read(1, CS, off, size, b, &got, probe) == EFS_OK && got == size);
    return calls;
}

static struct efs_rw_span first;
static int up;
static void *running_writer(void *arg)
{
    (void)arg;
    struct efs_wait_scope scope; /* as efs_fuse_write: a waiter follows this record */
    efs_wait_scope_enter(&scope, 0);
    assert(efs_rw_write_begin(&first, 1, 0, 1) == EFS_OK);
    __atomic_store_n(&up, 1, __ATOMIC_SEQ_CST);
    usleep(50000);
    __atomic_store_n(&done, 1, __ATOMIC_SEQ_CST);
    efs_rw_write_end(&first);
    efs_wait_scope_leave(&scope);
    return NULL;
}

static int stop, mixed, raw;
static void *writer(void *arg)
{
    (void)arg;
    struct efs_wait_scope scope;
    efs_wait_scope_enter(&scope, 0);
    for (int v = 1; !__atomic_load_n(&stop, __ATOMIC_SEQ_CST); v++) {
        struct efs_rw_span w;
        assert(efs_rw_write_begin(&w, 7, 0, N - 1) == EFS_OK);
        for (int i = 0; i < N; i++) { put_chunk(i, v); sched_yield(); }
        efs_rw_write_end(&w);
    }
    efs_wait_scope_leave(&scope);
    return NULL;
}

static int collect(efs_ino_t ino, uint64_t off, size_t size, char *buf, size_t *got)
{
    (void)ino; (void)off;
    int *out = (int *)buf;
    for (int i = 0; i < N; i++) { out[i] = get_chunk(i); sched_yield(); }
    *got = size;
    return EFS_OK;
}

static void *reader(void *arg)
{
    (void)arg;
    for (int k = 0; k < 400; k++) {
        int v[N];
        size_t got;
        if (raw) collect(7, 0, N * CS, (char *)v, &got);
        else assert(efs_rw_read(7, CS, 0, N * CS, (char *)v, &got, collect) == EFS_OK);
        for (int i = 1; i < N; i++)
            if (v[i] != v[0]) { __atomic_add_fetch(&mixed, 1, __ATOMIC_SEQ_CST); break; }
    }
    return NULL;
}

/* The no-progress budget here is 500 ms. A writer that takes three of them, and is heard from, is waited for; one
 * that is silent that long ends the read() with an error. */
static int say, begun;
static void *slow_writer(void *arg)
{
    (void)arg;
    struct efs_wait_scope scope;
    struct efs_rw_span w;
    efs_wait_scope_enter(&scope, 0);
    assert(efs_rw_write_begin(&w, 1, 0, 1) == EFS_OK);
    __atomic_store_n(&begun, 1, __ATOMIC_SEQ_CST);
    for (int i = 0; i < 30; i++) { usleep(50000); if (say) efs_wait_event(); }
    efs_rw_write_end(&w);
    efs_wait_scope_leave(&scope);
    return NULL;
}

static int behind_slow(int heard)
{
    pthread_t t;
    char b[1];
    size_t got = 1;
    say = heard; begun = 0; mode = 0;
    assert(!pthread_create(&t, NULL, slow_writer, NULL));
    while (!__atomic_load_n(&begun, __ATOMIC_SEQ_CST)) sched_yield();
    int rc = efs_rw_read(1, CS, 0, 2 * CS, b, &got, probe);
    assert(rc == EFS_OK ? got == 2 * CS : got == 0);
    pthread_join(t, NULL);
    return rc;
}

static int storm(int without)
{
    pthread_t w, r[4];
    raw = without; stop = 0; mixed = 0;
    assert(!pthread_create(&w, NULL, writer, NULL));
    for (int i = 0; i < 4; i++) assert(!pthread_create(&r[i], NULL, reader, NULL));
    for (int i = 0; i < 4; i++) pthread_join(r[i], NULL);
    __atomic_store_n(&stop, 1, __ATOMIC_SEQ_CST);
    pthread_join(w, NULL);
    return mixed;
}

int main(void)
{
    assert(run(0, 0, 2 * CS) == 1);
    assert(run(1, 0, 2 * CS) == 2);
    assert(run(2, 0, 2 * CS) == 1);
    assert(run(1, 0, CS) == 1);           /* inside one chunk: nothing registered */
    assert(run(3, 0, 2 * CS) == 3);
    pthread_join(other, NULL);
    assert(entered);
    pthread_t t;
    assert(!pthread_create(&t, NULL, running_writer, NULL));
    while (!__atomic_load_n(&up, __ATOMIC_SEQ_CST)) sched_yield();
    assert(run(4, 0, 2 * CS) == 1);
    pthread_join(t, NULL);
    assert(behind_slow(1) == EFS_OK);
    assert(behind_slow(0) == EFS_ERR_NO_QUORUM);
    int with = storm(0), without = storm(1);
    printf("mixed reads: %d through efs_rw_read, %d without it (of 1600)\n", with, without);
    assert(with == 0 && without > 0);
    return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-k262-') as d:
    src, exe = Path(d) / 't.c', Path(d) / 't'
    src.write_text(code)
    subprocess.run([os.environ.get('CC', 'cc'), '-O1', '-g', '-Wall', '-Wextra', '-D_GNU_SOURCE', '-DEFS_WAIT_B_MS=500u', *cflags(),
                    '-I', str(root / 'include'), '-I', str(root / 'src/client'), '-o', str(exe), str(src),
                    str(root / 'src/client/rw_span.c'), str(root / 'src/client/progress.c'),
                    str(root / 'src/common/common.c'), str(root / 'src/common/settings.c'),
                    str(root / 'src/common/version.c'), '-lpthread'], check=True)
    subprocess.run([*wrap(), str(exe)], check=True, timeout=60)
print('test_k262_rw_span: ok')
