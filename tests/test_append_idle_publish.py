#!/usr/bin/env python3
"""K129: the idle publication pass (append_publish_idle) on the real source.

Rows come from a stub of efs_open_append_idle_take (the bound itself is tested in
test_open_interface.c). The pass must publish a due row once, skip a row with
nothing unpublished, leave a row whose stripe a write holds (more=1), report a
failed flush, visit at most 8 rows and keep the caller's deadline; and the lease
retry worker must call it each pass.
"""
from pathlib import Path
import re, subprocess, tempfile
import csrc
s = csrc.module('efs_fuse')
def fn(name):
    m = re.search(r'^(?:static )?(?:int|void|uint64_t) ' + name + r'\([^;]+?\)\n\{', s, re.M)
    return s[m.start():s.index('\n}', m.end()) + 2]
worker = s[s.index('static void *efs_open_retry_worker'):][:400]
assert 'append_publish_idle();' in worker.split('\n}')[0], 'the retry worker must run the idle publication'
code = r'''
#include <assert.h>
#include <errno.h>
#include <stdint.h>
#include <stdio.h>
#include <pthread.h>
#define EFS_OK 0
#define EFS_ERR_IO -2
typedef uint64_t efs_ino_t;
static pthread_mutex_t stripe = PTHREAD_MUTEX_INITIALIZER;
static pthread_mutex_t *append_mu(efs_ino_t ino) { (void)ino; return &stripe; }
static uint64_t now = 5000, deadline = 77;
static uint64_t stats_now_ms(void) { return now; }
static uint64_t efs_client_rpc_deadline_ms(void) { return deadline; }
static void efs_client_rpc_set_deadline_ms(uint64_t ms) { deadline = ms; }
static int efs_client_rpc_past_deadline(void) { return deadline && now >= deadline; }
static unsigned due, takes, flushes, dones, unpublished, flush_rc, done_more, done_rc;
static efs_ino_t last_flushed, last_done;
static int efs_open_append_idle_take(uint64_t t, efs_ino_t *ino) {
    assert(t == 5000);
    if (!due) return 0;
    due--; takes++; *ino = 40 + takes; return 1;
}
static void efs_open_append_idle_done(efs_ino_t ino, int rc, int more, uint64_t ms) {
    assert(ms == 5000);
    dones++; last_done = ino; done_rc = (unsigned)rc; done_more = (unsigned)more;
}
static int efs_ino_has_unpublished(efs_ino_t ino) { (void)ino; return unpublished; }
static int pressure_flush_locked(efs_ino_t ino) {
    assert(pthread_mutex_trylock(&stripe) == EBUSY); /* : the pass holds the stripe */
    flushes++; last_flushed = ino; return (int)flush_rc;
}
'''
code += fn('append_publish_idle') + r'''
static void reset(void) { due = takes = flushes = dones = unpublished = flush_rc = done_more = done_rc = 0; deadline = 77; }
int main(void) {
    reset(); append_publish_idle();
    assert(!takes && !flushes && !dones && deadline == 77);            /* nothing due */
    reset(); due = 1; unpublished = 1; append_publish_idle();
    assert(flushes == 1 && last_flushed == 41 && dones == 1 && last_done == 41 && !done_rc && !done_more && deadline == 77);
    reset(); due = 1; unpublished = 0; append_publish_idle();
    assert(!flushes && dones == 1 && !done_rc && !done_more);          /* nothing unpublished: no flush, burst ends */
    reset(); due = 1; unpublished = 1; assert(!pthread_mutex_lock(&stripe)); append_publish_idle(); pthread_mutex_unlock(&stripe);
    assert(!flushes && dones == 1 && done_more == 1 && !done_rc);      /* a write holds the stripe */
    reset(); due = 1; unpublished = 1; flush_rc = (unsigned)EFS_ERR_IO; append_publish_idle();
    assert(flushes == 1 && dones == 1 && (int)done_rc == EFS_ERR_IO && !done_more);
    reset(); due = 20; unpublished = 1; append_publish_idle();
    assert(flushes == 8 && dones == 8 && due == 12);                   /* at most 8 rows per pass */
    reset(); due = 3; unpublished = 1; deadline = 5000; append_publish_idle();
    assert(flushes == 3 && deadline == 5000);                          /* caller's deadline restored */
    return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-append-idle-') as d:
    p = Path(d) / 't.c'; p.write_text(code)
    subprocess.run(['cc', '-std=gnu11', '-pthread', '-Wall', '-Wextra', '-Werror', str(p), '-o', str(p.with_suffix(''))], check=True)
    subprocess.run([str(p.with_suffix(''))], check=True, timeout=5)
print('append idle publication: due row published once, nothing-unpublished and busy-stripe rows left, failure reported, 8 rows per pass, worker wired PASS')
