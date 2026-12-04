/* Task U1: the PUT window through its owner interface (put_window.h).
 *
 * Links the real src/client/put_window.c and progress.c and nothing else of
 * the client; the symbols they take from elsewhere (the two deadline reads and
 * efs_buf_pressure_progress) are defined here as settable stubs. Each case
 * leaves every window closed. No case here has a wait scope: those are in
 * test_put_window_deadline.py.
 *
 * Cases: open then close leaves the window closed; two opens need two
 * closes; windows of other inodes do not block a wait; the wait returns at
 * once when nothing is open; a close wakes a blocked wait; the wait gives up
 * at its own bound and at the caller's RPC deadline and releases the mutex;
 * the reader wait ends at the RPC deadline; the reader's byte range: a later
 * window of a chunk in it holds it to its bound, a window outside it neither
 * holds nor renews it; windows of many inodes block no
 * other inode; a close without an open does nothing; threads opening and
 * closing concurrently end closed (TSan entry). */
#include "put_window.h"
#include <assert.h>
#include <pthread.h>
#include <sched.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

static uint64_t rpc_deadline; /* 0 = none */

/* put_win_close() notifies pressure waiters; none exist in this test. */
void efs_buf_pressure_progress(void) {}
uint64_t efs_client_rpc_deadline_ms(void) { return __atomic_load_n(&rpc_deadline, __ATOMIC_ACQUIRE); }
uint64_t efs_net_deadline_ms(void) { return efs_client_rpc_deadline_ms(); } /* progress.c */

static uint64_t now_ms(void)
{
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return (uint64_t)t.tv_sec * 1000 + (uint64_t)t.tv_nsec / 1000000;
}

static void test_open_close_closes(void)
{
    put_win_open(5, 0, 0);
    assert(put_win_wait(5, 20) == EFS_ERR_BUSY);
    put_win_close(5, 0);
    assert(put_win_wait(5, 20) == 0);
}

static void test_two_opens_need_two_closes(void)
{
    put_win_open(5, 0, 0);
    put_win_open(5, 0, 0);
    put_win_close(5, 0);
    assert(put_win_wait(5, 20) == EFS_ERR_BUSY);
    put_win_close(5, 0);
    assert(put_win_wait(5, 20) == 0);
}

static void test_other_inode_not_blocked(void)
{
    put_win_open(5, 0, 0);
    assert(put_win_wait(6, 20) == 0);
    put_win_close(5, 0);
}

static void test_wait_returns_at_once_when_closed(void)
{
    uint64_t t0 = now_ms();

    assert(put_win_wait(7, 8000) == 0);
    assert(efs_dcache_put_win_wait(7, 0, 0, 0) == 0);
    assert(now_ms() - t0 < 1000);
}

struct waiter {
    int rc;
    int started;
    uint64_t t0, t1;
};

static void *wait_thread(void *p)
{
    struct waiter *w = p;

    w->t0 = now_ms();
    __atomic_store_n(&w->started, 1, __ATOMIC_RELEASE);
    w->rc = put_win_wait(9, 5000);
    w->t1 = now_ms();
    return NULL;
}

static void test_close_wakes_wait(void)
{
    struct waiter w = {0};
    pthread_t t;

    put_win_open(9, 0, 0);
    assert(!pthread_create(&t, NULL, wait_thread, &w));
    while (!__atomic_load_n(&w.started, __ATOMIC_ACQUIRE))
        sched_yield();
    for (uint64_t s = now_ms(); now_ms() - s < 20;) /* let it block: busy-wait, no sleep */
        sched_yield();
    put_win_close(9, 0);
    assert(!pthread_join(t, NULL));
    /* 1: it blocked and the close ended the wait; 0: on a loaded host the close
     * came before the waiter took the mutex. Either way far below the 5 s bound. */
    assert(w.rc == 1 || w.rc == 0);
    assert(w.t1 - w.t0 < 4000);
}

static void test_wait_gives_up_at_its_bound(void)
{
    uint64_t t0 = now_ms(), dt;

    put_win_open(11, 0, 0);
    assert(put_win_wait(11, 40) == EFS_ERR_BUSY);
    dt = now_ms() - t0;
    assert(dt >= 40 && dt < 1000);
    /* the mutex was released: open and close from this thread do not block */
    put_win_open(12, 0, 0);
    put_win_close(12, 0);
    put_win_close(11, 0);
    assert(put_win_wait(11, 20) == 0);
}

static void test_rpc_deadline_caps_the_wait(void)
{
    uint64_t t0 = now_ms();

    put_win_open(13, 0, 0);
    __atomic_store_n(&rpc_deadline, t0 + 30, __ATOMIC_RELEASE);
    assert(put_win_wait(13, 8000) == EFS_ERR_BUSY);
    assert(now_ms() - t0 < 1000);
    __atomic_store_n(&rpc_deadline, now_ms(), __ATOMIC_RELEASE); /* already past */
    assert(put_win_wait(13, 8000) == EFS_ERR_BUSY);
    __atomic_store_n(&rpc_deadline, 0, __ATOMIC_RELEASE);
    put_win_close(13, 0);
    assert(put_win_wait(13, 8000) == 0);
}

static void test_reader_wait(void)
{
    uint64_t t0 = now_ms();

    assert(efs_dcache_put_win_wait(15, 0, 0, 0) == 0); /* none open anywhere */
    put_win_open(16, 0, 0);
    assert(efs_dcache_put_win_wait(15, 0, 0, 0) == 0); /* another inode's window */
    put_win_open(15, 0, 0);
    __atomic_store_n(&rpc_deadline, t0 + 30, __ATOMIC_RELEASE); /* the 8 s bound is capped */
    assert(efs_dcache_put_win_wait(15, 0, 0, 0) == EFS_ERR_BUSY);
    __atomic_store_n(&rpc_deadline, 0, __ATOMIC_RELEASE);
    put_win_close(15, 0);
    put_win_close(16, 0);
    assert(efs_dcache_put_win_wait(15, 0, 0, 0) == 0);
}

/* The reader's byte-range form (read.c passes cs, offset and size): chunks of
 * 100 bytes here. A second thread changes the windows while the reader waits. */
struct reader_step {
    efs_ino_t ino;
    uint32_t open_ci, close_ci, close2_ci; /* 0: none */
    int started;
};

static void *reader_step_thread(void *p)
{
    struct reader_step *s = p;

    while (!__atomic_load_n(&s->started, __ATOMIC_ACQUIRE))
        sched_yield();
    for (uint64_t t = now_ms(); now_ms() - t < 20;) /* let the reader block: busy-wait, no sleep */
        sched_yield();
    if (s->open_ci)
        put_win_open(s->ino, s->open_ci, 0);
    if (s->close_ci)
        put_win_close(s->ino, s->close_ci);
    if (s->close2_ci)
        put_win_close(s->ino, s->close2_ci);
    return NULL;
}

static void test_reader_range(void)
{
    struct reader_step s = {0};
    pthread_t t;
    uint64_t t0;
    int rc;

    /* K171 rule 1: a window of a chunk in the range that opens after the reader
     * began keeps it waiting, and does not renew its bound: bytes 150..249 are
     * chunks 1 and 2; chunk 1's window (open at entry) closes, chunk 2's opens. */
    put_win_open(20, 1, 0);
    s = (struct reader_step){.ino = 20, .open_ci = 2, .close_ci = 1};
    assert(!pthread_create(&t, NULL, reader_step_thread, &s));
    t0 = now_ms();
    __atomic_store_n(&rpc_deadline, t0 + 80, __ATOMIC_RELEASE);
    __atomic_store_n(&s.started, 1, __ATOMIC_RELEASE);
    rc = efs_dcache_put_win_wait(20, 100, 150, 100);
    assert(!pthread_join(t, NULL));
    assert(rc == EFS_ERR_BUSY);             /* chunk 2's later window held it */
    assert(now_ms() - t0 >= 80 && now_ms() - t0 < 1000); /* ended at its own bound */
    __atomic_store_n(&rpc_deadline, 0, __ATOMIC_RELEASE);
    put_win_close(20, 2);
    assert(efs_dcache_put_win_wait(20, 100, 150, 100) == 0);

    /* K171 rule 2: windows of chunks outside the range neither hold nor renew it. */
    put_win_open(21, 5, 0);
    assert(efs_dcache_put_win_wait(21, 100, 100, 50) == 0); /* chunk 1 only: at once */
    put_win_open(21, 1, 0);
    s = (struct reader_step){.ino = 21, .open_ci = 6, .close_ci = 1, .close2_ci = 5};
    assert(!pthread_create(&t, NULL, reader_step_thread, &s));
    t0 = now_ms();
    __atomic_store_n(&rpc_deadline, t0 + 4000, __ATOMIC_RELEASE);
    __atomic_store_n(&s.started, 1, __ATOMIC_RELEASE);
    rc = efs_dcache_put_win_wait(21, 100, 100, 50);
    assert(!pthread_join(t, NULL));
    /* 1: chunk 1's close ended it while chunk 6 (opened later) stayed open; 0: the
     * thread ran first. Never BUSY: chunk 6 is outside the range. */
    assert(rc == 1 || rc == 0);
    assert(now_ms() - t0 < 3000);
    __atomic_store_n(&rpc_deadline, 0, __ATOMIC_RELEASE);
    put_win_close(21, 6);
    assert(efs_dcache_put_win_wait(21, 0, 0, 0) == 0);
}

#define MANY 600 /* more than the 512 slots there used to be */

static void test_many_inodes_do_not_block_each_other(void)
{
    efs_ino_t i;

    for (i = 1000; i < 1000 + MANY; i++)
        assert(put_win_open(i, 0, 0) == EFS_OK);
    assert(put_win_wait(99999, 20) == 0);
    assert(put_win_wait(1000 + MANY - 1, 20) == EFS_ERR_BUSY);
    put_win_close(1000 + MANY - 1, 0);
    assert(put_win_wait(1000 + MANY - 1, 20) == 0);
    assert(put_win_wait(1000, 20) == EFS_ERR_BUSY);
    for (i = 1000; i < 1000 + MANY - 1; i++)
        put_win_close(i, 0);
    for (i = 1000; i < 1000 + MANY; i++)
        assert(put_win_wait(i, 20) == 0);
}

/* put_window.h: a close that matches no open window does nothing. */
static void test_stray_close_does_nothing(void)
{
    uint64_t t0;

    put_win_close(30, 0); /* nothing open: no underflow */
    assert(put_win_wait(30, 20) == 0);
    assert(put_win_open(31, 0, 0) == EFS_OK);
    put_win_close(32, 0);
    assert(put_win_wait(31, 20) == EFS_ERR_BUSY);
    t0 = now_ms();
    __atomic_store_n(&rpc_deadline, t0 + 30, __ATOMIC_RELEASE);
    assert(efs_dcache_put_win_wait(31, 0, 0, 0) == EFS_ERR_BUSY); /* readers still see it */
    __atomic_store_n(&rpc_deadline, 0, __ATOMIC_RELEASE);
    put_win_close(31, 0);
    assert(efs_dcache_put_win_wait(31, 0, 0, 0) == 0);
}

#define CHURN_THREADS 4
#define CHURN_ROUNDS 20000

static void *churn(void *arg)
{
    uintptr_t id = (uintptr_t)arg;

    for (int r = 0; r < CHURN_ROUNDS; r++) {
        efs_ino_t ino = 2000 + (efs_ino_t)((id + (uintptr_t)r) % 8);

        put_win_open(ino, 0, 0);
        if (r % 64 == 0)
            (void)put_win_wait(ino + 100, 1);
        put_win_close(ino, 0);
    }
    return NULL;
}

static void test_concurrent_open_close_ends_closed(void)
{
    pthread_t t[CHURN_THREADS];

    for (uintptr_t i = 0; i < CHURN_THREADS; i++)
        assert(!pthread_create(&t[i], NULL, churn, (void *)i));
    for (int i = 0; i < CHURN_THREADS; i++)
        assert(!pthread_join(t[i], NULL));
    for (efs_ino_t ino = 2000; ino < 2008; ino++)
        assert(put_win_wait(ino, 1000) == 0);
    assert(efs_dcache_put_win_wait(2000, 0, 0, 0) == 0);
}

static int g_argc, g_list;
static char **g_argv;
static char *g_used;

static int run_case(const char *name)
{
    int hit = g_argc == 1;

    if (g_list) {
        puts(name);
        return 0;
    }
    for (int i = 1; i < g_argc; i++)
        if (strstr(name, g_argv[i]))
            hit = g_used[i] = 1;
    return hit;
}
#define RUN(fn) do { if (run_case(#fn)) fn(); } while (0)

int main(int argc, char **argv)
{
    int bad = 0;

    g_argc = argc;
    g_argv = argv;
    g_list = argc == 2 && !strcmp(argv[1], "--list");
    g_used = calloc((size_t)argc, 1);
    if (!g_used)
        abort();
    RUN(test_open_close_closes);
    RUN(test_two_opens_need_two_closes);
    RUN(test_other_inode_not_blocked);
    RUN(test_wait_returns_at_once_when_closed);
    RUN(test_close_wakes_wait);
    RUN(test_wait_gives_up_at_its_bound);
    RUN(test_rpc_deadline_caps_the_wait);
    RUN(test_reader_wait);
    RUN(test_reader_range);
    RUN(test_many_inodes_do_not_block_each_other);
    RUN(test_stray_close_does_nothing);
    RUN(test_concurrent_open_close_ends_closed);
    if (g_list)
        return 0;
    for (int i = 1; i < argc; i++)
        if (!g_used[i]) {
            fprintf(stderr, "%s: no case matches '%s' (see --list)\n", argv[0], argv[i]);
            bad = 1;
        }
    if (bad)
        return 2;
    puts("put_window interface: open/close, counted opens, other inodes, immediate return, "
         "close wake, own bound, RPC deadline, reader wait, reader range, many inodes, stray close, concurrent churn PASS");
    return 0;
}
