#!/usr/bin/env python3
"""K190 piece C: the unmount drain's wait (efs_client_drain_wait, src/client/write.c), compiled with the real progress.c.

After a REPORT that failed with nothing else in flight, the next call waits for an event or retry_ms before it asks the
caller for another REPORT: it does not return at once (the wait it starts has to see the slot release that came before
the call as old news). With a REPORT in flight it returns when the slot is released, not at the budget; it returns BUSY
when the files not stored have not gone down for the budget; OK when nothing is dirty and nothing is in flight."""
from pathlib import Path
import re, subprocess, sys, tempfile

root = Path(__file__).resolve().parents[1]
w = (root / 'src/client/write.c').read_text()


def func(name, text=w):
    m = re.search(r'^(?:static )?\w[\w ]*\*?\s*' + name + r'\(.*?^}\n', text, re.S | re.M)
    assert m, name
    return m.group(0)


body = func('report_unstored_locked') + func('efs_client_drain_wait')
assert 'w.cv_gen = pub_cv.gen;' in body
code = r'''
#include "client_internal.h"
#include <assert.h>
#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#define PUB_SLOTS 64
struct pub_slot { int used; uint64_t files; };
static struct pub_slot pub_slots[PUB_SLOTS];
static struct efs_cv pub_cv = EFS_CV_INIT;
static uint64_t g_idirty_n;
struct efs_client g_client;
uint64_t efs_net_deadline_ms(void) { return 0; }
''' + body + r'''
static void release(void)
{
    pthread_mutex_lock(&g_client.dirty_mu);
    memset(pub_slots, 0, sizeof(pub_slots));
    efs_cv_broadcast(&pub_cv);
    pthread_mutex_unlock(&g_client.dirty_mu);
}
static void *releaser(void *arg)
{
    struct timespec t = { 0, 300 * 1000000L };
    (void)arg;
    nanosleep(&t, NULL);
    release();
    return NULL;
}
int main(void)
{
    pthread_mutex_init(&g_client.dirty_mu, NULL);
    /* 1: failed REPORT, nothing in flight, three files still dirty: one REPORT per wake, not a spin. */
    g_idirty_n = 3;
    release(); /* the failed REPORT's own slot release: pub_cv.gen is above 0 */
    struct efs_drain_wait st = {0};
    int calls = 0, rc;
    uint64_t began = efs_wait_now_ms();
    do { rc = efs_client_drain_wait(&st, 0, 1, 1000, 100); calls++; } while (rc == EFS_ERR_AGAIN && calls < 5000);
    uint64_t took = efs_wait_now_ms() - began;
    printf("failed path: %d calls in %llu ms, rc=%d\n", calls, (unsigned long long)took, rc);
    assert(rc == EFS_ERR_BUSY && calls >= 5 && calls <= 15 && took >= 1000 && took < 1500);
    /* 2: a REPORT in flight: the call returns when its slot is released, long before the budget. */
    memset(&st, 0, sizeof(st));
    pub_slots[0].used = 1; pub_slots[0].files = 3;
    pthread_t t; pthread_create(&t, NULL, releaser, NULL);
    began = efs_wait_now_ms();
    rc = efs_client_drain_wait(&st, 0, 0, 5000, 100);
    took = efs_wait_now_ms() - began;
    pthread_join(t, NULL);
    printf("in flight: rc=%d after %llu ms\n", rc, (unsigned long long)took);
    assert(rc == EFS_ERR_AGAIN && took >= 250 && took < 1000);
    /* 3: in flight for ever, files not going down: BUSY at the budget. */
    memset(&st, 0, sizeof(st));
    pub_slots[0].used = 1; pub_slots[0].files = 3;
    began = efs_wait_now_ms();
    rc = efs_client_drain_wait(&st, 0, 0, 400, 100);
    took = efs_wait_now_ms() - began;
    printf("stuck: rc=%d after %llu ms\n", rc, (unsigned long long)took);
    assert(rc == EFS_ERR_BUSY && took >= 400 && took < 900);
    /* 4: nothing dirty, nothing in flight, the attempt did not fail: OK; a failed attempt is not. */
    memset(&st, 0, sizeof(st));
    release(); g_idirty_n = 0;
    assert(efs_client_drain_wait(&st, 0, 0, 400, 100) == EFS_OK);
    puts("drain wait PASS");
    return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-drain-wait-') as d:
    p = Path(d) / 't.c'
    p.write_text(code)
    subprocess.run(['cc', '-std=gnu11', '-D_GNU_SOURCE', '-Wall', '-Wextra', '-Werror', '-Wno-unused-function',
                    '-pthread', '-I' + str(root / 'include'), '-I' + str(root / 'src/client'), str(p),
                    str(root / 'src/client/progress.c'), '-o', str(p.with_suffix(''))], check=True)
    run = subprocess.run([str(p.with_suffix(''))], timeout=60, capture_output=True, text=True)
    print(run.stdout.strip())
    assert run.returncode == 0, run.stdout[-1500:] + run.stderr[-1500:]
print('K190 drain wait PASS')
