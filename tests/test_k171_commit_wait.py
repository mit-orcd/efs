#!/usr/bin/env python3
"""K171: the metadata proof of an fsync starts when every COMMIT has ended, B
after the last one answered (a refusal or a failure renews nothing), or at the
proof reserve before the real end, whichever comes first.

commit_group_wait of src/client/data_commit.c over the real progress.c with a
stopped clock. No daemon or mount.
"""
from pathlib import Path
import os,shlex,subprocess,tempfile
from sanitize_env import cflags, wrap
import linehooks
root=Path(__file__).resolve().parents[1]
source=Path(os.environ.get('EFS_COMMIT_WAIT_SOURCE',root/'src/client/data_commit.c')).read_text()
def part(head,end):
    a=source.index(head)
    return source[a:source.index(end,a)+len(end)]+'\n'
body=part('struct commit_group {','\n};')+part('static void commit_group_wait(','\n}')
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
'''+body+r'''
#define B EFS_WAIT_B_MS
#define LOAD(x) __atomic_load_n(&(x),__ATOMIC_ACQUIRE)
#define STORE(x,v) __atomic_store_n(&(x),v,__ATOMIC_RELEASE)
static struct commit_group g = { .mu = PTHREAD_MUTEX_INITIALIZER, .cv = EFS_CV_INIT };
struct waiter {
    pthread_t th;
    uint64_t end, outer_end; /* the proof's deadline; an enclosing scope's end, 0 none */
    unsigned n; /* COMMITs, 0 = 3 */
    int outer, done;
    uint64_t event_ms; /* what the enclosing operation heard */
};
static void *prove(void *arg) {
    struct waiter *w = arg;
    struct efs_wait_scope scope;
    if (w->outer) efs_wait_scope_enter(&scope, w->outer_end);
    commit_group_wait(&g, w->n ? w->n : 3, w->end);
    if (w->outer) {
        assert(efs_wait_current() == &scope); /* its own scope was left */
        w->event_ms = __atomic_load_n(&efs_wait_record()->event_ms, __ATOMIC_ACQUIRE);
        efs_wait_scope_leave(&scope);
    } else assert(!efs_wait_current());
    STORE(w->done, 1);
    return NULL;
}
static void fresh(void) { g.completed = 0; g.answered_ms = 0; }
static void start(struct waiter *w) {
    unsigned n = SLEPT();
    assert(!pthread_create(&w->th, NULL, prove, w));
    UNTIL(SLEPT() > n); assert(!LOAD(w->done));
}
static void clock_by(uint64_t ms, unsigned stay) { advance_line(&g.mu, &g.cv, ms, stay); }
/* A COMMIT ends, as commit_one ends it; the waiter has looked when this returns. */
static void commit_ends(int answered, unsigned stay) {
    pthread_mutex_lock(&g.mu);
    g.completed++;
    if (answered) g.answered_ms = efs_wait_now_ms();
    efs_cv_broadcast(&g.cv);
    unsigned n = SLEPT();
    pthread_mutex_unlock(&g.mu);
    UNTIL(SLEPT() >= n + stay);
}
static void ended(struct waiter *w) { UNTIL(LOAD(w->done)); assert(!pthread_join(w->th, NULL)); }
#define FAR (fake_now + 100 * B)

static void all_ended(void) {
    fresh();
    struct waiter w = { .end = FAR }; start(&w);
    commit_ends(1, 1); commit_ends(0, 1); assert(!LOAD(w.done));
    commit_ends(1, 0); ended(&w);
}
static void b_without_an_answer(void) {
    fresh();
    struct waiter w = { .end = FAR }; start(&w);
    clock_by(B - 1, 1); assert(!LOAD(w.done));
    clock_by(1, 0); ended(&w);
}
static void an_answer_renews(void) {
    fresh();
    struct waiter w = { .end = FAR }; start(&w);
    clock_by(4 * B / 5, 1); commit_ends(1, 1);
    clock_by(4 * B / 5, 1); commit_ends(1, 1); /* past B in all */
    clock_by(B - 1, 1); assert(!LOAD(w.done));
    clock_by(1, 0); ended(&w); /* B after the last answer; one still runs */
}
static void a_failure_renews_nothing(void) {
    fresh();
    struct waiter w = { .end = FAR }; start(&w);
    clock_by(4 * B / 5, 1); commit_ends(0, 1);
    clock_by(B / 5, 0); ended(&w);
}
/* Answers keep coming: the proof starts the reserve (a quarter of what was
 * left, at most 5 s) before the end all the same. */
static void reserve(uint64_t budget, uint64_t kept) {
    fresh();
    struct waiter w = { .end = fake_now + budget, .n = 1000 };
    uint64_t at = w.end - kept; start(&w);
    if (budget < B) assert(LOAD(slept_until) == at); /* it wakes itself there */
    while (at - fake_now > B / 2) { clock_by(B / 2, 1); commit_ends(1, 1); }
    clock_by(at - fake_now - 1, 1); assert(!LOAD(w.done));
    clock_by(1, 0); ended(&w);
}
static void enclosing_end_clips(void) {
    fresh();
    struct waiter w = { .end = FAR, .outer = 1, .outer_end = fake_now + 400 };
    start(&w);
    clock_by(299, 1); assert(!LOAD(w.done));
    clock_by(1, 0); ended(&w); /* its reserve is of what the enclosing end leaves */
}
static void enclosing_operation_hears_the_answers(void) {
    fresh();
    struct waiter w = { .end = FAR, .outer = 1 }; start(&w);
    clock_by(10, 1); commit_ends(1, 1);
    uint64_t first = fake_now;
    clock_by(10, 1); commit_ends(0, 1);
    clock_by(10, 1); commit_ends(0, 0); ended(&w);
    assert(w.event_ms == first); /* the failures stamped nothing */
}
static void already_over(void) {
    fresh();
    struct waiter w = { .end = fake_now };
    unsigned n = SLEPT();
    assert(!pthread_create(&w.th, NULL, prove, &w)); ended(&w); assert(SLEPT() == n);
}
int main(void) {
    fake_now = 1000000;
    all_ended();
    b_without_an_answer();
    an_answer_renews();
    a_failure_renews_nothing();
    reserve(800, 200);
    reserve(40 * B, 5000);
    enclosing_end_clips();
    enclosing_operation_hears_the_answers();
    already_over();
    puts("K171 COMMIT proof wait: all ended, B after the last answer, a failure renews nothing, the reserve before the real end PASS");
    return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-k171-commit-') as d:
    p=Path(d)/'test.c';p.write_text(code);exe=str(p.with_suffix(''))
    cmd=shlex.split(os.environ.get('CC','cc'))+cflags()+shlex.split(os.environ.get('EXTRA_CFLAGS',''))+['-std=gnu11','-D_GNU_SOURCE','-Wall','-Wextra','-Werror',
        '-Wno-unused-function','-pthread','-I'+str(root/'include'),'-I'+str(root/'src/client'),
        '-DEFS_WAIT_B_MS=1000u','-DEFS_WAIT_HOOKS',str(root/'src/client/progress.c')]
    subprocess.run(cmd+[str(p),'-o',exe],check=True,timeout=60)
    subprocess.run(wrap()+[exe],check=True,timeout=10)
