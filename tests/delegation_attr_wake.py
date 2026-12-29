"""K301: a parked lookup or stat is run again when this mount's release of the file ends, not at its 20 ms timer.

chmod() right after close() on one mount: the kernel's RELEASE is still giving the write rights back, so the LOOKUP
parks (park_attr) and, before the fix, only looked again 20 ms later. efs_metadata_begin, the park, the event worker
and transition_release are the production bodies; in the wake cases the metadata step is a stub that answers "wait"
until the model's release has happened. In every case but the end of `failed` the worker's timer is switched off, so a
call that is answered was woken.

Part 2: the LOOKUP waits for the mount's own close() to give the rights back before it sends a rights barrier. Those
cases run the production efs_delegation_detach and metadata_step against a model of the member's view, with the
close()'s drain held at a gate, and count the barriers and views sent and the lookups run afresh: after the close the
call is run again from its entry point, which sends one lookup and, with no rights out, nothing else. EFS_ATTR_WAKE_SOURCE selects another delegation.c (the old source must fail).

K472: a signal the program handles is no EINTR for a parked stat(), a parked open(), a failing stat() or the session
wait; a SIGKILL ends each.

Included in K171's native and sanitizer gates. Alone: arguments are case names; none runs all."""
from pathlib import Path
import os
import subprocess
import sys
import tempfile
from sanitize_env import cflags, timeout, wrap
import csrc
import k510_site as K

CASES = {
    'during-step': 'the release ends while the call is still asking, before it parks',
    'before-queue': 'the release ends after the park, before the call is queued',
    'queued': 'the release ends while the call sleeps in the queue',
    'during-retry': 'the release ends while the worker is asking again',
    'behind': 'a woken call behind one still waiting on another file runs',
    'failed': 'a release that did not free the file: one more look, then the timer',
    'own-release': 'a lookup during this mount\'s own close() sends nothing until it ends, then one lookup and no view',
    'own-release-fails': 'the close() could not give the rights back: the fresh lookup sends its barrier and parks',
    'own-release-taken': 'another mount took the rights as the close() ended: the fresh lookup recalls them and parks',
    'own-release-sync': 'a read that cannot park waits for the close() where it is, with no barrier',
    'close-not-seen': 'the lookup arrives before the RELEASE: it sends its barrier as before',
    'shared-close': 'a close() with no exclusive rights does not hold a lookup up',
    'signal-stat': 'a handled signal leaves a parked stat() waiting, and it is answered normally',
    'kill-stat': 'a SIGKILL after a handled signal ends a parked stat() with EINTR',
    'signal-open': 'a handled signal leaves a parked open() waiting, without a spin, and it opens',
    'kill-open': 'a SIGKILL ends a parked open() with EINTR',
    'signal-kill-open': 'a SIGKILL after a handled signal, with no second interrupt, ends a parked open()',
    'signal-errno': 'after a handled signal a failing stat() keeps its errno and the session wait goes on',
}


def attr_wake_source(root):
    d = Path(os.environ.get('EFS_ATTR_WAKE_SOURCE', root / 'src/client/efs_fuse/delegation.c')).read_text()
    client = (root / 'src/client/client_internal.h').read_text()
    attr = (root / 'src/client/efs_fuse/attr_wait.h').read_text()

    def func(signature):
        a = d.index(signature)
        return d[a:d.index('\n}', a) + 2] + '\n'

    def struct(text, name):
        a = text.index('struct ' + name + ' {')
        return text[a:text.index('\n};', a) + 3] + '\n'

    def optional(signature):
        return func(signature) if signature in d else ''

    return (r'''
#include "delegation_wait.h"
#include "efs/protocol.h"
#include "efs_fuse/delegation.h"
#include <assert.h>
#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>
typedef void *fuse_req_t;
typedef uint64_t fuse_ino_t;
''' + struct(client, 'efs_unknown_report') + struct(client, 'efs_delegation_view') + struct(d, 'efs_file_delegation') + struct(d, 'barrier_cleanup') + \
    struct(d, 'pending_attr') + struct(attr, 'attr_call') + struct(d, 'open_drain_wait') + r'''
struct efs_file_handle { struct efs_file_delegation *delegation; };
struct fuse_file_info { struct efs_file_handle *handle; };
''' + struct(d, 'pending_open') + r'''
enum { OPEN_WAIT = 1 };
static struct pending_open *opens, **open_tail = &opens;
static unsigned open_handoffs;
#define DELEG_BUCKETS 257u
enum { METADATA_WAIT = 1, METADATA_RECHECK = 2, METADATA_LOCAL = 3, METADATA_AFRESH = 4 };
static struct efs_file_delegation *files[DELEG_BUCKETS];
static pthread_mutex_t mu = PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t work = PTHREAD_COND_INITIALIZER, attr_ready, open_ready = PTHREAD_COND_INITIALIZER;
static pthread_t attr_thread;
static unsigned attr_handoffs, live;
static int attr_started, open_started, stopping;
static struct pending_attr *attrs, **attr_tail = &attrs;
static __thread struct attr_call *attr_call;
static __thread struct pending_attr *resuming_attr;
static __thread fuse_req_t t_req;
__attribute__((unused)) static uint64_t attr_wakes[DELEG_BUCKETS];
enum { CLOSE_DESCRIPTION = 2 };
static struct efs_file_handle *efs_file_handle(struct fuse_file_info *fi) { return fi->handle; }

/* The worker's timed wait. Off: it ends only by a signal. On: 20 ms from now (the condition here is on the default
 * clock; macOS has no other, so the production start_events is not used). */
static int timer_on;
static int test_timedwait(pthread_cond_t *c, pthread_mutex_t *m)
{
    if (!__atomic_load_n(&timer_on, __ATOMIC_SEQ_CST))
        return pthread_cond_wait(c, m);
    struct timespec t;
    clock_gettime(CLOCK_REALTIME, &t);
    t.tv_nsec += 20000000L;
    if (t.tv_nsec >= 1000000000L) { t.tv_sec++; t.tv_nsec -= 1000000000L; }
    return pthread_cond_timedwait(c, m, &t);
}
static int start_events(pthread_cond_t *ready, pthread_t *thread, void *(*entry)(void *))
{ return !pthread_cond_init(ready, NULL) && !pthread_create(thread, NULL, entry, NULL); }

/* The model, by file: steps asked, whether the file is free, replies sent. */
enum { A = 1, B = 2 };
static int steps[3], freed[3], replied[3];
static int release_in_step; /* the step number during which the release ends */
static void release_file(efs_ino_t ino, int frees);
#define GET(x) __atomic_load_n(&(x), __ATOMIC_SEQ_CST)
#define SET(x, v) __atomic_store_n(&(x), (v), __ATOMIC_SEQ_CST)
static int real; /* part 2: the production step */
static int real_step(struct efs_metadata_barrier *b, int reading, struct recall_wait *seen,
                     struct efs_wait *w, uint64_t *last);
static int metadata_step(struct efs_metadata_barrier *b, int reading, struct recall_wait *seen,
                         struct efs_wait *w, uint64_t *last)
{
    if (real)
        return real_step(b, reading, seen, w, last);
    int n = __atomic_add_fetch(&steps[b->ino], 1, __ATOMIC_SEQ_CST);
    if (GET(freed[b->ino]))
        return EFS_OK;
    if (n == GET(release_in_step))
        release_file(b->ino, 1); /* after this answer was decided: only a later look sees it */
    return METADATA_WAIT;
}
uint64_t efs_net_deadline_ms(void) { return 0; }
static __thread uint64_t rpc_until;
static uint64_t efs_client_rpc_deadline_ms(void) { return rpc_until; }
static void efs_client_rpc_set_deadline_ms(uint64_t t) { rpc_until = t; }
static uint64_t recall_deadline(struct efs_wait *w)
{ uint64_t previous = rpc_until; rpc_until = efs_wait_until(w, NULL); return previous; }
static int identity(struct efs_opid *id) { memset(id, 0, sizeof(*id)); return EFS_OK; }
static int (*efs_client_session_stop)(void);
static int efs_client_session_admit(unsigned shard, const struct efs_opid *id)
{ (void)shard; (void)id; return efs_client_session_stop && efs_client_session_stop() ? EFS_ERR_BUSY : EFS_OK; }
static int admit_reading(unsigned shard, const struct efs_opid *id) { return efs_client_session_admit(shard, id); }
int efs_metadata_interrupted(void);
''' + func('static int admit_reading(').replace('admit_reading(', 'real_admit_reading(') + r'''
static void *efs_buf_metadata_alloc(size_t n) { return calloc(1, n); }
static void efs_buf_metadata_free(void *p, size_t n) { (void)n; free(p); }
static int start_callbacks(void) { return 1; }
static void cleanup_add(struct barrier_cleanup *c) { free(c); }
static int local_take(struct efs_metadata_barrier *b, const struct efs_inode *row) { (void)b; (void)row; return 0; }
static int local_usable(struct efs_metadata_barrier *b) { (void)b; return EFS_OK; }
void efs_delegation_leave(struct efs_delegation_use *use) { (void)use; }
static int ask_in_flight(efs_ino_t ino, uint64_t gen) { (void)ino; (void)gen; return 0; }
static int virt_kind(fuse_ino_t ino) { (void)ino; return 0; }
/* The request's caller: a signal interrupted it; only a SIGKILL makes it "killed" (write.c's fuse_req_killed). */
static int signalled, killed, reply_error;
static __attribute__((unused)) int fuse_req_interrupted(fuse_req_t req) { (void)req; return __atomic_load_n(&signalled, __ATOMIC_SEQ_CST); }
static __attribute__((unused)) int fuse_req_killed(fuse_req_t req)
{ return fuse_req_interrupted(req) && __atomic_load_n(&killed, __ATOMIC_SEQ_CST); }
static __attribute__((unused)) void fuse_kill_watch(void) {}
static __attribute__((unused)) int fuse_interrupt_end(int rc) { return rc; }
static void fuse_reply_err(fuse_req_t req, int error);
''' + K.reply_c(csrc.module('efs_fuse')) + r'''
static int fuse_stat_errno(int rc) { return rc; }
int efs_attr_call_parked(struct attr_call *call);
/* The member's side of the file, part 2: rights held by this mount, by another one, and a barrier on it. */
static int held, peer, barriered, views, begins, lookups;
/* The entry point. A fresh run (not the resume of a finished barrier) sends a lookup; with rights out it takes a
 * barrier, and may park again, as lookup_regular_barrier() does. */
static void ll_lookup(fuse_req_t req, fuse_ino_t ino, const char *name)
{
    if (real && !resuming_attr) {
        __atomic_add_fetch(&lookups, 1, __ATOMIC_SEQ_CST);
        if (GET(held) || GET(peer)) {
            struct attr_call call = {.req = req, .ino = ino, .name = name};
            attr_call = &call;
            t_req = req;
            struct efs_metadata_barrier b = {.allow_shared_observation = 1};
            struct efs_inode row = {.ino = ino, .generation = 1, .mode = S_IFREG | 0600};
            (void)efs_metadata_begin(&b, &row, 1);
            t_req = NULL;
            if (efs_attr_call_parked(&call))
                return;
        }
    }
    __atomic_add_fetch(&replied[ino], 1, __ATOMIC_SEQ_CST);
}
static void ll_getattr(fuse_req_t req, fuse_ino_t ino, void *fi) { (void)fi; ll_lookup(req, ino, NULL); }

/* The member's view of the file, and what this mount sent it. */
static int efs_dcache_trace_on(void) { return 0; }
static int efs_client_delegation_view(efs_ino_t ino, uint64_t gen, const struct efs_opid *id,
                                      struct efs_delegation_view *v)
{
    (void)ino; (void)gen; (void)id;
    __atomic_add_fetch(&views, 1, __ATOMIC_SEQ_CST);
    memset(v, 0, sizeof(*v));
    v->revision = 1;
    v->phase = EFS_DELEG_SHARED;
    if (GET(barriered)) {
        v->phase = GET(held) || GET(peer) ? EFS_DELEG_RECALL : EFS_DELEG_PAUSED; v->barrier = 1; v->grant = 1;
    } else if (GET(held)) {
        v->phase = EFS_DELEG_EXCLUSIVE; v->owner = 1; v->grant = 1;
    } else if (GET(peer)) {
        v->phase = EFS_DELEG_EXCLUSIVE; v->grant = 2;
    }
    return EFS_OK;
}
static int efs_client_delegation_read_attrs(efs_ino_t ino, uint64_t gen, const struct efs_opid *id,
                                            struct efs_inode *a)
{ (void)ino; (void)gen; (void)id; (void)a; assert(0); return EFS_ERR_IO; }
static int efs_client_delegation_apply(efs_ino_t ino, uint64_t gen, const struct efs_opid *id, unsigned op,
                                       uint64_t expected, uint64_t detail)
{
    (void)ino; (void)gen; (void)id; (void)expected; (void)detail;
    assert(op == EFS_DELEG_BARRIER_BEGIN);
    __atomic_add_fetch(&begins, 1, __ATOMIC_SEQ_CST);
    SET(barriered, 1); /* the barrier recalls the rights and holds once they are back */
    return EFS_OK;
}
/* The close()'s drain: one pass over the rights ends, then it stays until the gate opens. */
static int closing_now, gate, release_fails, release_taken;
static void transition_release(struct efs_file_delegation *f);
static int reconcile(struct efs_file_delegation *f, int opening, int closing)
{
    (void)opening; (void)closing;
    assert(!pthread_mutex_lock(&f->transition));
    transition_release(f);
    SET(closing_now, 1);
    while (!GET(gate))
        usleep(1000);
    if (GET(release_taken))
        SET(peer, 1);
    if (!GET(release_fails))
        SET(held, 0);
    return GET(release_fails) ? EFS_ERR_IO : EFS_OK;
}
''' + optional('static void wake_attrs(') + ''.join(func(s) for s in [
    'static struct efs_file_delegation *file_get(', 'static void file_put(', 'static void transition_release(',
    'static int election_in_progress(', 'static int uncached_view(', 'static int observable_view(',
    'static void abandon_attr(', 'int efs_attr_call_parked(', 'int efs_delegation_detach(',
    'int efs_metadata_interrupted(', 'static void run_attr_step(', 'static void *attr_events(', 'static int park_attr(', 'int efs_metadata_begin(']) + \
    optional('static int own_release(') + \
    func('static int metadata_step(').replace('static int metadata_step(', 'static int real_step(') + r'''
static void fuse_reply_err(fuse_req_t req, int error)
{
    SET(reply_error, error);
    __atomic_add_fetch(&replied[((struct attr_call *)req)->ino], 1, __ATOMIC_SEQ_CST);
}
/* K472: the parked open(), with the worker and the interrupt callback in production. */
static int open_free, open_steps, open_done, open_eintr;
static int open_step(struct pending_open *p, struct efs_wait *w)
{
    (void)w;
    __atomic_add_fetch(&open_steps, 1, __ATOMIC_SEQ_CST);
    p->busy = 1; /* parked on a held transition: only its release or its end wakes it */
    return GET(open_free) ? EFS_OK : OPEN_WAIT;
}
static void finish_pending_open(struct pending_open *p, int status, int interrupted)
{
    (void)status;
    SET(open_eintr, interrupted);
    SET(open_done, 1);
    free(p);
}
''' + func('static void queue_open(') + func('static void open_interrupted(') + \
    func('static void *open_events(') + r'''
static struct efs_file_delegation open_file;
static struct pending_open *parked_open;
static pthread_t opener;
static void park_open(void)
{
    parked_open = calloc(1, sizeof(*parked_open));
    assert(parked_open);
    parked_open->file = &open_file;
    parked_open->absolute = efs_wait_now_ms() + 30000;
    parked_open->from = parked_open->moved = efs_wait_now_ms();
    parked_open->busy = 1;
    parked_open->retry_at = parked_open->absolute;
    SET(timer_on, 1); /* the open cases run on the worker's due times, which the harness switches off otherwise */
    assert(!pthread_create(&opener, NULL, open_events, NULL));
    pthread_mutex_lock(&mu);
    queue_open(parked_open);
    pthread_mutex_unlock(&mu);
    usleep(20000);
}
static void interrupt_open(void) { SET(signalled, 1); open_interrupted(NULL, parked_open); }
static int open_finished(void)
{
    for (int i = 0; i < 1000 && !GET(open_done); ++i)
        usleep(1000);
    return GET(open_done);
}
static void stop_opener(void)
{
    pthread_mutex_lock(&mu);
    stopping = 1;
    pthread_cond_broadcast(&open_ready);
    pthread_mutex_unlock(&mu);
    assert(!pthread_join(opener, NULL));
}

/* What the RELEASE's thread does at the end of a pass over the file's rights. */
static void release_file(efs_ino_t ino, int frees)
{
    struct efs_file_delegation *f = file_get(ino, 1);
    assert(f && !pthread_mutex_lock(&f->transition));
    if (frees)
        SET(freed[ino], 1);
    transition_release(f);
    file_put(f);
}
static struct attr_call calls[3];
static struct efs_file_handle handle;
static struct fuse_file_info description = {&handle};
static void *release_thread(void *rc)
{
    *(int *)rc = efs_delegation_detach(&description);
    return NULL;
}
static void opened(int exclusive)
{
    real = 1;
    handle.delegation = file_get(A, 1);
    assert(handle.delegation);
    handle.delegation->handles = 1;
    handle.delegation->exclusive = exclusive;
    held = exclusive;
}
static int release_rc;
static pthread_t releaser;
static void start_release(void)
{
    assert(!pthread_create(&releaser, NULL, release_thread, &release_rc));
    while (!GET(closing_now))
        usleep(1000);
}
static void *cannot_park(void *done)
{
    struct efs_metadata_barrier b = {.allow_shared_observation = 1};
    struct efs_inode row = {.ino = A, .generation = 1, .mode = S_IFREG | 0600};
    int rc = efs_metadata_begin(&b, &row, 1);
    SET(*(int *)done, rc == EFS_OK && b.observing_shared ? 1 : -1);
    free(b.cleanup);
    return NULL;
}
/* A peer's recall ends with no wake on this mount: the timed retry finds it. */
static void freed_by_timer(void)
{
    SET(held, 0);
    SET(peer, 0);
    SET(timer_on, 1);
    pthread_mutex_lock(&mu);
    pthread_cond_broadcast(&attr_ready);
    pthread_mutex_unlock(&mu);
}
static void end_release(void)
{
    SET(gate, 1);
    assert(!pthread_join(releaser, NULL));
}
static void park(efs_ino_t ino)
{
    struct attr_call *call = &calls[ino];
    *call = (struct attr_call){.req = call, .ino = ino, .name = "f"};
    attr_call = call;
    t_req = call->req;
    struct efs_metadata_barrier b = {.allow_shared_observation = 1};
    struct efs_inode row = {.ino = ino, .generation = 1, .mode = S_IFREG | 0600};
    int rc = efs_metadata_begin(&b, &row, 1);
    assert(rc == EFS_ERR_AGAIN && call->pending);
}
static void queue(efs_ino_t ino) { assert(efs_attr_call_parked(&calls[ino])); }
static int answered(efs_ino_t ino)
{
    for (int i = 0; i < 2000 && !GET(replied[ino]); ++i)
        usleep(1000);
    return GET(replied[ino]);
}
#define EXPECT(x, what) do { if (!(x)) { fprintf(stderr, "FAIL: %s\n", what); exit(1); } } while (0)

int main(int argc, char **argv)
{
    assert(argc == 2);
    const char *c = argv[1];
    if (!strcmp(c, "during-step")) {
        SET(release_in_step, 1);
        park(A); queue(A);
        EXPECT(answered(A), "the release ended during the first look and the call waited for its timer");
    } else if (!strcmp(c, "before-queue")) {
        park(A);
        release_file(A, 1);
        queue(A);
        EXPECT(answered(A), "the release ended before the call was queued and the call waited for its timer");
    } else if (!strcmp(c, "queued")) {
        park(A); queue(A);
        usleep(10000);
        release_file(A, 1);
        EXPECT(answered(A), "the release ended and the parked call waited for its timer");
    } else if (!strcmp(c, "during-retry")) {
        SET(release_in_step, 2);
        park(A); queue(A);
        usleep(10000);
        release_file(A, 0); /* makes the worker ask again; the file frees during that look */
        EXPECT(answered(A), "the release ended during the worker's look and the call waited for its timer");
    } else if (!strcmp(c, "behind")) {
        park(A); queue(A);
        park(B); queue(B);
        usleep(30000); /* longer than the 20 ms retry: with the timer off B's release must still not run A */
        release_file(B, 1);
        EXPECT(answered(B), "a released file's call waited behind another file's");
        EXPECT(GET(steps[A]) == 1 && !GET(replied[A]), "another file's release ran a call that had nothing to see");
        release_file(A, 1);
        EXPECT(answered(A), "the first call was lost");
    } else if (!strcmp(c, "failed")) {
        park(A); queue(A);
        usleep(10000);
        release_file(A, 0); /* the surrender failed or the member answered BUSY */
        for (int i = 0; i < 2000 && GET(steps[A]) < 2; ++i)
            usleep(1000);
        usleep(60000);
        EXPECT(GET(steps[A]) == 2 && !GET(replied[A]), "a failed release must cause one more look, not none and not a spin");
        SET(freed[A], 1); /* freed with no wake, as by a peer */
        SET(timer_on, 1);
        pthread_mutex_lock(&mu);
        pthread_cond_broadcast(&attr_ready);
        pthread_mutex_unlock(&mu);
        EXPECT(answered(A), "the timed retry is gone");
    } else if (!strcmp(c, "own-release")) {
        opened(1);
        start_release();
        park(A); queue(A);
        usleep(10000);
        EXPECT(!GET(views) && !GET(begins), "the lookup asked the member while this mount's close() was running");
        end_release();
        EXPECT(answered(A), "the close() ended and the lookup waited for its timer");
        EXPECT(!GET(begins) && !GET(views) && GET(lookups) == 1 && release_rc == EFS_OK,
               "rights given back: one lookup, no view, no barrier");
    } else if (!strcmp(c, "own-release-fails") || !strcmp(c, "own-release-taken")) {
        int taken = !strcmp(c, "own-release-taken");
        opened(1);
        SET(release_fails, !taken);
        SET(release_taken, taken);
        start_release();
        park(A); queue(A);
        usleep(10000);
        EXPECT(!GET(begins), "a barrier was sent while this mount's close() was running");
        end_release();
        for (int i = 0; i < 2000 && !GET(begins); ++i)
            usleep(1000);
        EXPECT(GET(begins) == 1 && GET(lookups) == 1 && release_rc == (taken ? EFS_OK : EFS_ERR_IO),
               "rights still out: the close() ended, one fresh lookup and one barrier");
        usleep(10000);
        EXPECT(!GET(replied[A]), "the lookup was answered while the rights were out");
        freed_by_timer();
        EXPECT(answered(A), "the lookup parked again was not answered once the rights were back");
        EXPECT(GET(begins) == 1 && GET(lookups) == 1, "the parked-again lookup sent a second barrier or started over");
    } else if (!strcmp(c, "own-release-sync")) {
        opened(1);
        start_release();
        pthread_t reader;
        int done = 0;
        assert(!pthread_create(&reader, NULL, cannot_park, &done));
        usleep(60000);
        EXPECT(!GET(done) && !GET(views) && !GET(begins), "the read did not wait for this mount's close()");
        end_release();
        assert(!pthread_join(reader, NULL));
        EXPECT(done == 1 && GET(views) == 1 && !GET(begins), "after the close() it looks once and goes on");
        SET(replied[A], 1);
    } else if (!strcmp(c, "close-not-seen")) {
        opened(1);
        park(A); queue(A);
        EXPECT(GET(begins) == 1, "with the file open here the lookup sends its barrier");
        start_release();
        end_release();
        EXPECT(answered(A), "the close() ended and the lookup waited for its timer");
    } else if (!strcmp(c, "shared-close")) {
        opened(0);
        start_release();
        struct attr_call *call = &calls[A];
        *call = (struct attr_call){.req = call, .ino = A, .name = "f"};
        attr_call = call;
        t_req = call->req;
        struct efs_metadata_barrier b = {.allow_shared_observation = 1};
        struct efs_inode row = {.ino = A, .generation = 1, .mode = S_IFREG | 0600};
        EXPECT(efs_metadata_begin(&b, &row, 1) == EFS_OK && b.observing_shared && !call->pending,
               "a lookup waited for a close() that holds no exclusive rights");
        free(b.cleanup);
        end_release();
        SET(replied[A], 1);
    } else if (!strcmp(c, "signal-stat")) {
        park(A); queue(A);
        usleep(10000);
        SET(signalled, 1);
        release_file(A, 1);
        EXPECT(answered(A), "the parked stat() was lost");
        EXPECT(!GET(reply_error), "a handled signal ended a parked stat() with an error");
    } else if (!strcmp(c, "kill-stat")) {
        SET(timer_on, 1); /* before the queue: a worker already in its untimed wait would not see it */
        park(A); queue(A);
        SET(signalled, 1);
        usleep(20000);
        usleep(60000);
        EXPECT(!GET(replied[A]), "a handled signal ended a parked stat()");
        SET(killed, 1);
        EXPECT(answered(A), "a killed stat() stayed parked");
        EXPECT(GET(reply_error) == EINTR, "the killed stat() was not ended with EINTR");
    } else if (!strcmp(c, "signal-open")) {
        SET(timer_on, 1); /* the retry_at check is part of the case */
        park_open();
        interrupt_open();
        usleep(200000);
        EXPECT(!GET(open_done), "a handled signal ended a parked open()");
        EXPECT(GET(open_steps) >= 1 && GET(open_steps) <= 15, "the signalled open() spins or never looks again");
        SET(open_free, 1);
        EXPECT(open_finished() && !GET(open_eintr), "the open() did not finish after its wait");
        stop_opener();
        return 0;
    } else if (!strcmp(c, "kill-open") || !strcmp(c, "signal-kill-open")) {
        SET(timer_on, 1); /* the retry_at check is part of the case */
        park_open();
        if (!strcmp(c, "kill-open"))
            SET(killed, 1);
        interrupt_open();
        if (!strcmp(c, "signal-kill-open")) {
            usleep(100000);
            EXPECT(!GET(open_done), "a handled signal ended a parked open()");
            SET(killed, 1); /* the kernel sends no second interrupt */
        }
        EXPECT(open_finished() && GET(open_eintr), "a killed open() stayed parked");
        stop_opener();
        return 0;
    } else if (!strcmp(c, "signal-errno")) {
        struct efs_opid id = {0};
        t_req = &calls[A];
        SET(signalled, 1);
        EXPECT(!efs_metadata_interrupted() && real_admit_reading(0, &id) == EFS_OK,
               "a handled signal turns a stat() failure into EINTR or ends the session wait");
        SET(killed, 1);
        EXPECT(efs_metadata_interrupted() && real_admit_reading(0, &id) == EFS_ERR_NO_QUORUM,
               "a SIGKILL ends neither");
        t_req = NULL;
        return 0;
    } else
        assert(0);
    pthread_mutex_lock(&mu);
    stopping = 1;
    pthread_cond_broadcast(&attr_ready);
    pthread_mutex_unlock(&mu);
    if (attr_started)
        assert(!pthread_join(attr_thread, NULL));
    EXPECT(!live, "a parked call kept its file");
    return 0;
}
''').replace('pthread_cond_timedwait(&attr_ready, &mu, &end)', '((void)end, test_timedwait(&attr_ready, &mu))') \
     .replace('p->retry_at <= now', '(__atomic_load_n(&timer_on, __ATOMIC_SEQ_CST) && p->retry_at <= now)')


if __name__ == '__main__':
    root = Path(__file__).resolve().parents[1]
    failed = []
    with tempfile.TemporaryDirectory(prefix='efs-attr-wake-') as name:
        path = Path(name) / 'attr_wake.c'
        path.write_text(attr_wake_source(root))
        exe = path.with_suffix('')
        subprocess.run(['cc', '-std=gnu11', '-g', '-pthread', '-Wall', '-Wextra', '-Werror', *cflags(),
                        f'-I{root}/include', f'-I{root}/src/client', str(path),
                        str(root / 'src/client/progress.c'), '-o', str(exe)], check=True)
        for case in sys.argv[1:] or CASES:
            rc = subprocess.run(wrap() + [str(exe), case], timeout=timeout(10)).returncode
            print(f"{'FAIL' if rc else 'ok  '} {case}: {CASES[case]}", flush=True)
            failed += [case] if rc else []
    if failed:
        raise SystemExit(f'K301 attr wake: FAIL ({" ".join(failed)})')
    print('K301: a lookup waits for its own mount\'s close() and is woken by it PASS')
