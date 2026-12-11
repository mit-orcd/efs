"""K301: a parked lookup or stat is run again when this mount's release of the file ends, not at its 20 ms timer.

chmod() right after close() on one mount: the kernel's RELEASE is still giving the write rights back, so the LOOKUP
parks (park_attr) and, before the fix, only looked again 20 ms later. efs_metadata_begin, the park, the event worker
and transition_release are the production bodies; the metadata step is a stub that answers "wait" until the model's
release has happened. In every case but the end of `failed` the worker's timer is switched off, so a call that is
answered was woken. EFS_ATTR_WAKE_SOURCE selects another delegation.c (the old source must fail).

Included in K171's native and sanitizer gates. Alone: arguments are case names; none runs all."""
from pathlib import Path
import os
import subprocess
import sys
import tempfile
from sanitize_env import cflags, timeout, wrap

CASES = {
    'during-step': 'the release ends while the call is still asking, before it parks',
    'before-queue': 'the release ends after the park, before the call is queued',
    'queued': 'the release ends while the call sleeps in the queue',
    'during-retry': 'the release ends while the worker is asking again',
    'behind': 'a woken call behind one still waiting on another file runs',
    'failed': 'a release that did not free the file: one more look, then the timer',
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
''' + struct(client, 'efs_unknown_report') + struct(d, 'efs_file_delegation') + struct(d, 'barrier_cleanup') + \
    struct(d, 'pending_attr') + struct(attr, 'attr_call') + r'''
#define DELEG_BUCKETS 257u
enum { METADATA_WAIT = 1, METADATA_RECHECK = 2, METADATA_LOCAL = 3 };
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
static int metadata_step(struct efs_metadata_barrier *b, int reading, struct recall_wait *seen,
                         struct efs_wait *w, uint64_t *last)
{
    (void)reading; (void)seen; (void)w; (void)last;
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
static int efs_client_session_admit(unsigned shard, const struct efs_opid *id) { (void)shard; (void)id; return EFS_OK; }
static void *efs_buf_metadata_alloc(size_t n) { return calloc(1, n); }
static void efs_buf_metadata_free(void *p, size_t n) { (void)n; free(p); }
static int start_callbacks(void) { return 1; }
static void cleanup_add(struct barrier_cleanup *c) { free(c); }
static int local_take(struct efs_metadata_barrier *b, const struct efs_inode *row) { (void)b; (void)row; return 0; }
static int local_usable(struct efs_metadata_barrier *b) { (void)b; return EFS_OK; }
void efs_delegation_leave(struct efs_delegation_use *use) { (void)use; }
static int ask_in_flight(efs_ino_t ino, uint64_t gen) { (void)ino; (void)gen; return 0; }
static int virt_kind(fuse_ino_t ino) { (void)ino; return 0; }
static int fuse_req_interrupted(fuse_req_t req) { (void)req; return 0; }
static void fuse_reply_err(fuse_req_t req, int error) { (void)req; (void)error; assert(0); }
static int fuse_stat_errno(int rc) { return rc; }
static void ll_lookup(fuse_req_t req, fuse_ino_t ino, const char *name)
{ (void)req; (void)name; __atomic_add_fetch(&replied[ino], 1, __ATOMIC_SEQ_CST); }
static void ll_getattr(fuse_req_t req, fuse_ino_t ino, void *fi) { (void)fi; ll_lookup(req, ino, NULL); }
''' + ''.join(func(s) for s in [
    'static struct efs_file_delegation *file_get(', 'static void file_put(', 'static void transition_release(',
    'static void abandon_attr(', 'int efs_attr_call_parked(',
    'static void run_attr_step(', 'static void *attr_events(', 'static int park_attr(', 'int efs_metadata_begin(']) + r'''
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
static void park(efs_ino_t ino)
{
    struct attr_call *call = &calls[ino];
    *call = (struct attr_call){.req = call, .ino = ino, .name = "f"};
    attr_call = call;
    t_req = call->req;
    struct efs_metadata_barrier b = {0};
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
        usleep(10000);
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
    } else
        assert(0);
    pthread_mutex_lock(&mu);
    stopping = 1;
    pthread_cond_broadcast(&attr_ready);
    pthread_mutex_unlock(&mu);
    assert(!pthread_join(attr_thread, NULL));
    EXPECT(!live, "a parked call kept its file");
    return 0;
}
''').replace('pthread_cond_timedwait(&attr_ready, &mu, &end)', '((void)end, test_timedwait(&attr_ready, &mu))')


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
    print('K301 attr wake: a release wakes the parked call; a failed one falls to the timer PASS')
