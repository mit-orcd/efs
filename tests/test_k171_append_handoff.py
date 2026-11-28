#!/usr/bin/env python3
"""K171: a reservation waits for the append publication of its file on the
publisher's progress, not by polling, and a publication that ends after its
open row is gone (or was made anew) leaves nothing behind and touches no other.

The publication block of efs_fuse/open.c over the real progress.c with a
stopped clock. No daemon or mount.
"""
from pathlib import Path
import os,shlex,subprocess,tempfile
from sanitize_env import cflags, wrap
import linehooks
root=Path(__file__).resolve().parents[1]
source=Path(os.environ.get('EFS_APPEND_HANDOFF_SOURCE',root/'src/client/efs_fuse/open.c')).read_text()
def part(head):
    a=source.index(head)
    return source[a:source.index('\n}',a)+2]+'\n'
# from the handoff look to the list link: the wait and the two publication ends
block=source[source.index('/* append.c\'s share of a row'):source.index('static void append_list_push(')]
body=(block+'static void append_list_push(struct efs_open_ref *r) { r->alisted = 1; }\n'
      +part('static int append_row_idle(')+part('int efs_open_append_burst_note(')
      +part('int efs_open_append_idle_begin(')+part('void efs_open_append_idle_done(')
      +part('void efs_open_append_burst_published('))
code=r'''
#include "client_internal.h"
#include "progress.h"
#include <assert.h>
#include <stdio.h>
#include <string.h>
#include <time.h>
'''+linehooks.C+r'''
static __thread uint64_t deadline;
uint64_t efs_net_deadline_ms(void) { return deadline; } /* progress.c */
struct efs_open_ref {
    efs_ino_t ino; uint32_t append_burst; uint64_t append_burst_ms, append_handoff_ms, append_last_ms;
    uint32_t append_inflight; struct efs_watch *append_pub; int alisted;
};
static pthread_mutex_t g_open_mu = PTHREAD_MUTEX_INITIALIZER;
static struct efs_open_ref row;
static struct efs_open_ref *open_ref_find(efs_ino_t ino) { return row.ino == ino ? &row : NULL; }
'''+body+r'''
#define B EFS_WAIT_B_MS
#define LOAD(x) __atomic_load_n(&(x),__ATOMIC_ACQUIRE)
#define STORE(x,v) __atomic_store_n(&(x),v,__ATOMIC_RELEASE)
/* Starts a publication, stamps its record when told to, ends it when told to. */
struct publisher { pthread_t th; int idle, unscoped, rc, started, go, event, events; };
static void *publish(void *arg) {
    struct publisher *p = arg;
    struct efs_wait_scope scope;
    struct efs_watch pub = {0};
    if (!p->unscoped) efs_wait_scope_enter(&scope, 0);
    if (p->idle) assert(efs_open_append_idle_begin(42, 10000, &pub));
    else assert(efs_open_append_burst_note(42, 5000, &pub) == 1);
    STORE(p->started, 1);
    while (!LOAD(p->go)) {
        if (LOAD(p->event) > p->events) { efs_wait_event(); STORE(p->events, p->events + 1); }
        sched_yield();
    }
    if (p->idle) efs_open_append_idle_done(42, p->rc, 0, 11000, &pub);
    else efs_open_append_burst_published(42, p->rc, 11000, &pub);
    assert(!pub.rec);
    if (!p->unscoped) efs_wait_scope_leave(&scope); /* aborts if still watched */
    return NULL;
}
struct waiter { pthread_t th; uint64_t deadline; int rc, done; };
static void *wait_published(void *arg) {
    struct waiter *w = arg;
    struct efs_wait_scope scope;
    deadline = w->deadline;
    efs_wait_scope_enter(&scope, 0);
    w->rc = efs_open_append_published_wait(42);
    efs_wait_scope_leave(&scope);
    STORE(w->done, 1);
    return NULL;
}
static void fresh(void) { row = (struct efs_open_ref){ .ino = 42, .append_burst = 32, .append_last_ms = 1 }; }
static void start(struct publisher *p) { assert(!pthread_create(&p->th, NULL, publish, p)); UNTIL(LOAD(p->started)); }
static void block_on(struct waiter *w) { unsigned n = SLEPT(); assert(!pthread_create(&w->th, NULL, wait_published, w)); UNTIL(SLEPT() > n); assert(!LOAD(w->done)); }
static void progress(struct publisher *p) { int n = LOAD(p->events); STORE(p->event, n + 1); UNTIL(LOAD(p->events) > n); }
static void stop(struct publisher *p) { STORE(p->go, 1); assert(!pthread_join(p->th, NULL)); }
static void ended(struct waiter *w, int rc) { UNTIL(LOAD(w->done)); assert(w->rc == rc); assert(!pthread_join(w->th, NULL)); }
static void clock_by(uint64_t ms, unsigned stay) { advance_line(&g_open_mu, &g_append_pub_cv, ms, stay); }

static void follows_the_publisher(void) {
    fresh();
    struct publisher p = {0}; struct waiter w = {0};
    start(&p); block_on(&w);
    /* Past B in all, never B without its progress. */
    for (int i = 0; i < 4; i++) { clock_by(4 * B / 5, 1); progress(&p); }
    clock_by(4 * B / 5, 1); assert(!LOAD(w.done));
    clock_by(B / 5, 0); ended(&w, EFS_ERR_BUSY);
    stop(&p); assert(!row.append_pub && row.append_handoff_ms == 11100);
}
static void ends_with_the_publication(void) {
    fresh();
    struct publisher p = {0}; struct waiter a = {0}, b = {0};
    start(&p); block_on(&a); block_on(&b);
    stop(&p); ended(&a, EFS_OK); ended(&b, EFS_OK);
    /* none running: no wait at all */
    unsigned n = SLEPT(); assert(!efs_open_append_published_wait(42) && !efs_open_append_published_wait(7) && SLEPT() == n);
}
static void unscoped_publisher_and_thread_deadline(void) {
    fresh();
    struct publisher p = { .unscoped = 1 }; struct waiter w = {0};
    start(&p); block_on(&w);
    clock_by(B - 1, 1); assert(!LOAD(w.done));
    clock_by(1, 0); ended(&w, EFS_ERR_BUSY);
    struct waiter d = { .deadline = fake_now + B / 2 };
    block_on(&d);
    clock_by(B / 2, 0); ended(&d, EFS_ERR_BUSY);
    stop(&p);
}
static void row_gone_before_the_end(void) {
    fresh(); row.append_burst = 1;
    struct publisher p = { .idle = 1 }; start(&p);
    pthread_mutex_lock(&g_open_mu); row = (struct efs_open_ref){0}; pthread_mutex_unlock(&g_open_mu);
    stop(&p); /* its scope leaves: the watch is gone with no row to find */
}
static void row_made_anew_before_the_end(void) {
    fresh(); row.append_burst = 1;
    struct publisher old = { .idle = 1 }; start(&old);
    pthread_mutex_lock(&g_open_mu); fresh(); pthread_mutex_unlock(&g_open_mu);
    struct publisher next = {0}; start(&next);
    struct efs_watch *theirs = row.append_pub;
    struct waiter w = {0}; block_on(&w);
    unsigned n = SLEPT(); stop(&old); UNTIL(SLEPT() > n);
    assert(!LOAD(w.done) && row.append_pub == theirs && !row.append_handoff_ms);
    stop(&next); ended(&w, EFS_OK);
}
int main(void) {
    fake_now = 1000;
    follows_the_publisher();
    ends_with_the_publication();
    unscoped_publisher_and_thread_deadline();
    row_gone_before_the_end();
    row_made_anew_before_the_end();
    puts("K171 append publication wait: follows the publisher's progress, ends with it or B after it, thread deadline clips; a row gone or made anew PASS");
    return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-k171-handoff-') as d:
    p=Path(d)/'test.c';p.write_text(code);exe=str(p.with_suffix(''))
    cmd=shlex.split(os.environ.get('CC','cc'))+cflags()+shlex.split(os.environ.get('EXTRA_CFLAGS',''))+['-std=gnu11','-D_GNU_SOURCE','-Wall','-Wextra','-Werror',
        '-Wno-unused-function','-pthread','-I'+str(root/'include'),'-I'+str(root/'src/client'),
        '-DEFS_WAIT_B_MS=1000u','-DEFS_WAIT_HOOKS',str(root/'src/client/progress.c')]
    subprocess.run(cmd+[str(p),'-o',exe],check=True,timeout=60)
    subprocess.run(wrap()+[exe],check=True,timeout=10)
