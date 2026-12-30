#!/usr/bin/env python3
"""K171: the metadata proof of an fsync starts when every COMMIT has ended or, for
an operation with an end, at the proof reserve before it; never for lack of
progress: a COMMIT still running when the proof starts gets its fragments marked
degraded.

commit_group_wait of src/client/data_commit.c over the real progress.c with a
stopped clock; then the whole proof (test_data_commit.c's slow-member case)
against stub members with a small B. No daemon or mount.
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
/* The clock moves on; the waiter looks and still waits. */
static void stays(struct waiter *w, uint64_t ms) {
    unsigned n = SLEPT();
    clock_by(ms, 0); UNTIL(SLEPT() > n || LOAD(w->done)); assert(!LOAD(w->done));
}
/* 60 s for the COMMITs: two answer at once. With an end (no scope here) a
 * third that never answers leaves the proof its reserve, at 55 s. A plain
 * fsync runs in a scope with no end: no reserve, the third is waited for until
 * it answers, at 57 s too, or until its own end at 60 s. */
static void sixty(int outer, uint64_t third_at, int answered) {
    fresh();
    uint64_t from = fake_now;
    struct waiter w = { .end = from + 60000, .outer = outer }; start(&w);
    commit_ends(1, 1); commit_ends(1, 1);
    int reserved = !outer && !answered;
    if (reserved) { stays(&w, 54999); clock_by(1, 0); }
    else { stays(&w, third_at); commit_ends(answered, 0); }
    ended(&w);
    assert(fake_now - from == (reserved ? 55000 : third_at));
    assert(g.completed == (reserved ? 2u : 3u));
}
/* No COMMIT ends, or one does and then nothing: B passes several times and the
 * wait stays, to the reserve. Inside an enclosing scope with no end there is no
 * reserve: B and `deadline` pass and only the last COMMIT ends the wait. */
static void silence_ends_nothing(int outer, int some_answer) {
    fresh();
    struct waiter w = { .end = fake_now + 10 * B, .outer = outer };
    uint64_t at = w.end - 5 * B / 2; start(&w); /* the reserve: a quarter, under 5 s */
    if (some_answer) { commit_ends(1, 1); commit_ends(0, 1); }
    for (int i = 0; i < 6; i++) stays(&w, B);
    if (outer) {
        for (int i = 0; i < 6; i++) stays(&w, B);
        while (g.completed < 2) commit_ends(0, 1);
        commit_ends(0, 0);
    } else {
        clock_by(at - fake_now - 1, 1); assert(!LOAD(w.done));
        clock_by(1, 0);
    }
    ended(&w);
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
    for (int outer = 0; outer < 2; outer++)
        for (int some = 0; some < 2; some++)
            silence_ends_nothing(outer, some);
    sixty(0, 40000, 1);
    sixty(0, 0, 0);
    sixty(1, 35000, 1);
    sixty(1, 57000, 1);
    sixty(1, 60000, 0);
    reserve(800, 200);
    reserve(40 * B, 5000);
    enclosing_end_clips();
    enclosing_operation_hears_the_answers();
    already_over();
    puts("K171 COMMIT proof wait: all ended or the reserve before the real end; silence ends nothing earlier PASS");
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
    # The whole proof: the same data_commit.c, stub members, a 50 ms B.
    proof=root/'tests/test_data_commit.c'
    if 'EFS_COMMIT_WAIT_SOURCE' in os.environ:
        proof=Path(d)/'proof.c'
        proof.write_text((root/'tests/test_data_commit.c').read_text().replace(
            '#include "../src/client/data_commit.c"','#include "'+os.environ['EFS_COMMIT_WAIT_SOURCE']+'"'))
    slow=str(Path(d)/'slow')
    cmd=shlex.split(os.environ.get('CC','cc'))+cflags()+shlex.split(os.environ.get('EXTRA_CFLAGS',''))+['-std=gnu11','-D_GNU_SOURCE','-pthread',
        '-I'+str(root/'include'),'-I'+str(root/'src/client'),'-I'+str(root/'tests'),
        '-DEFS_WAIT_B_MS=50u','-DEFS_K171_SLOW_MEMBER',str(proof),str(root/'src/client/progress.c'),
        str(root/'src/client/degraded_reason.c')]
    subprocess.run(cmd+['-o',slow],check=True,timeout=60)
    subprocess.run(wrap()+[slow],check=True,timeout=10)
