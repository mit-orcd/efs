#!/usr/bin/env python3
"""K587: efs_delegation_attach() of a create's grant, compiled from delegation.c with stubs, and the failed-stage
block of efs_fuse_create_at() compiled from namespace.c.
  quiet: no SURRENDER since the open step: the grant is taken, nothing is asked.
  moved / neighbour: a SURRENDER of the file, or of a file in its bucket: asked as any open, no grant.
  held: a drain keeps the file past the open's budget (or the caller is killed): asked as any open, no grant.
  stage: the create's stage failed and the count moved: the attach must not park the failed create."""
import os, re, subprocess, sys, tempfile
from pathlib import Path

root = Path(__file__).resolve().parents[1]
src = root / 'src/client/efs_fuse'
delegation = (src / 'delegation.c').read_text()
namespace = (src / 'namespace.c').read_text()


def cut(text, start, end):
    i = text.index(start)
    return text[i:text.index(end, i) + len(end)]


attach = cut(delegation, 'uint64_t efs_delegation_surrenders(', '\n}\n') + cut(delegation, 'int efs_delegation_attach(', '\n}\n')
begin = cut(delegation, 'void efs_open_call_begin(', '\n}\n')
stage = cut(namespace, '            if(stage_rc!=EFS_OK) {', '\n            }\n')

code = r'''
#include <assert.h>
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <time.h>
#include <unistd.h>
#include <fcntl.h>
typedef uint64_t efs_ino_t;
enum { EFS_OK, EFS_ERR_IO, EFS_ERR_INVAL, EFS_ERR_NOMEM, EFS_ERR_BUSY };
#define EFS_FAULTS 0
#define DELEG_BUCKETS 257u
struct fuse_file_info { int flags; };
struct efs_file_delegation { pthread_mutex_t transition; int flush_cookie, closed_unknown, handles, references, mirror_due;
    uint64_t exclusive_revision, grant; };
struct efs_file_handle { struct efs_file_delegation *delegation; };
struct open_call { void *pending; };
static struct { int delegation_grant; } g_client;
static pthread_mutex_t mu = PTHREAD_MUTEX_INITIALIZER;
static uint64_t surrenders[DELEG_BUCKETS];
static __thread struct open_call *opening_call;
static struct efs_file_delegation file = {.transition = PTHREAD_MUTEX_INITIALIZER};
static struct efs_file_handle handle;
static uint64_t deadline, asked, released;
static int killed, file_grant;
static uint64_t ms(void) { struct timespec t; clock_gettime(CLOCK_MONOTONIC, &t); return (uint64_t)t.tv_sec * 1000 + t.tv_nsec / 1000000; }
static struct efs_file_handle *efs_file_handle(struct fuse_file_info *fi) { (void)fi; return &handle; }
static struct efs_file_delegation *file_get(efs_ino_t i, uint64_t g) { (void)i; (void)g; return &file; }
static void file_put(struct efs_file_delegation *f) { (void)f; }
static int start_callbacks(void) { return 1; }
static int schedule_callback(struct efs_file_delegation *f) { (void)f; return 1; }
static void set_mode(struct efs_file_delegation *f, int a, int b, int c) { (void)f; (void)a; (void)b; (void)c; }
static void transition_release(struct efs_file_delegation *f) { assert(!pthread_mutex_unlock(&f->transition)); }
static int wb_lock_budget(pthread_mutex_t *m)
{
    while (pthread_mutex_trylock(m)) {
        if (killed || ms() >= deadline) return EFS_ERR_BUSY;
        usleep(1000);
    }
    return EFS_OK;
}
/* As the real one: under a parkable call it leaves a pending open behind and answers OK. */
static int try_open_attach(struct efs_file_delegation *f, int ro) { (void)f; (void)ro; asked++; opening_call->pending = &file; return EFS_OK; }
static int reconcile(struct efs_file_delegation *f, int a, int b) { (void)f; (void)a; (void)b; asked++; return EFS_OK; }
''' + attach + begin + r'''
#define efs_open_attach_delegation(ino, fi) efs_delegation_attach(ino, 1, fi, 1, seen)
static int efs_fuse_release_ino(efs_ino_t i, struct fuse_file_info *fi) { (void)i; (void)fi; released++; return 0; }
static int fuse_open_step_errno(int rc, const char *a, efs_ino_t p, const char *n) { (void)a; (void)p; (void)n; return -rc; }
static int failed_stage(efs_ino_t ino, struct fuse_file_info *fi, uint64_t seen)
{
    int stage_rc = EFS_ERR_NOMEM;
    struct { efs_ino_t ino; } parent = {1};
    const char *name = "f";
''' + stage + r'''
    return 0;
}

static void run(const char *what, uint64_t moved_ino, int want_grant)
{
    struct fuse_file_info fi = {O_WRONLY};
    uint64_t seen = efs_delegation_surrenders(7), before = asked;
    file.grant = 0;
    if (moved_ino) surrenders[moved_ino % DELEG_BUCKETS]++;
    assert(efs_delegation_attach(7, 1, &fi, 1, seen) == EFS_OK);
    assert(file.grant == (uint64_t)want_grant && asked - before == (uint64_t)!want_grant);
    printf("PASS %s\n", what);
}

static void *hold(void *fds)
{
    int *p = fds; char c;
    assert(!pthread_mutex_lock(&file.transition));
    assert(write(p[1], "h", 1) == 1);
    assert(read(p[2], &c, 1) == 1);
    assert(!pthread_mutex_unlock(&file.transition));
    return NULL;
}

int main(void)
{
    deadline = ms() + 60000;
    run("quiet", 0, 1);
    run("moved", 7, 0);
    run("neighbour", 7 + DELEG_BUCKETS, 0);
    int a[2], b[2]; assert(!pipe(a) && !pipe(b));
    int fds[3] = {a[0], a[1], b[0]}; char c;
    pthread_t t; assert(!pthread_create(&t, NULL, hold, fds)); assert(read(a[0], &c, 1) == 1);
    alarm(5); /* a plain lock waits for the drain for ever */
    deadline = ms() + 200;
    uint64_t from = ms();
    run("held: budget", 0, 0);
    assert(ms() - from >= 200 && ms() - from < 2000);
    deadline = ms() + 60000; killed = 1; from = ms();
    run("held: killed", 0, 0);
    assert(ms() - from < 1000);
    assert(write(b[1], "g", 1) == 1); pthread_join(t, NULL); killed = 0;

    struct open_call call = {0};
    struct fuse_file_info fi = {O_WRONLY};
    uint64_t seen = efs_delegation_surrenders(7);
    surrenders[7]++;
    efs_open_call_begin(&call);
    assert(failed_stage(7, &fi, seen) == -EFS_ERR_NOMEM && released == 1);
    if (call.pending) { puts("FAIL stage: the failed create is parked"); return 1; }
    puts("PASS stage");
    return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-k587-') as d:
    c, exe = Path(d) / 't.c', Path(d) / 't'
    c.write_text(code)
    subprocess.run([os.environ.get('CC', 'cc'), '-std=gnu11', '-Wall', '-Wextra', '-Werror', '-Wno-unused-function',
                    '-pthread', str(c), '-o', str(exe)], check=True)
    sys.exit(subprocess.run([str(exe)]).returncode)
