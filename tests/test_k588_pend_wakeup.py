#!/usr/bin/env python3
"""K588: the CQ poller's pend_push must not lose the wakeup of an idle waiter.

Runs the real pend_push, efd_arm, efd_disarm, pend_pop and pend_drain_efd,
sliced from src/common/rdma.c with the struct's own ring fields.

default: one deterministic schedule over a model of the x86 store buffer
  (pr_head's store stays private until pend_push's fence). No threads.
stress SECONDS CPU_A CPU_B [faithful|tight]: Linux, the unchanged functions
  on two pinned threads, pushes in pairs A then B with B swept around the
  moment A is popped. faithful = the waiter's system calls of
  efs_conn_wait_request; tight = arm right after the pop. Counts misses
  (asleep in poll() for 1 s with head != tail).
"""
from pathlib import Path
import os, re, shlex, subprocess, sys, tempfile
from sanitize_env import cflags, wrap, timeout

root = Path(__file__).resolve().parents[1]
s = Path(os.environ.get('EFS_RDMA_SOURCE', root / 'src/common/rdma.c')).read_text()


def function(head):
    a = s.index(head)
    return s[a:s.index('\n}', a) + 2] + '\n'


def once(text, old, new):
    assert text.count(old) == 1, (old, text.count(old))
    return text.replace(old, new)


ring = re.search(r'^#define EFS_RDMA_PEND_RING\s+\d+', s, re.M).group(0)
a = s.index('    int efd;      /*')
b = s.index('int pr_tail;', a)
fields = s[a:s.index('\n', b) + 1]
push = function('static void pend_push(')
rest = ''.join(function(h) for h in (
    'static void efd_arm(', 'static inline void efd_disarm(',
    'static int pend_pop(', 'static void pend_drain_efd('))

common = r'''
#define _GNU_SOURCE
#include <errno.h>
#include <poll.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <fcntl.h>
''' + ring + '''
struct efs_rdma_conn {
''' + fields + '''    int broken, cur_buf;
    uint32_t cur_len;
};
'''

model = common + r'''
static int *sb_at, sb_val, wfd;
static void (*hook)(void);
static void sb_fence(void) {
    if (hook) { void (*h)(void) = hook; hook = NULL; h(); }
    if (sb_at) { __atomic_store_n(sb_at, sb_val, __ATOMIC_RELEASE); sb_at = NULL; }
    __atomic_thread_fence(__ATOMIC_SEQ_CST);
}
/* A pipe stands in for the eventfd: pend_push writes wfd, the waiter reads efd. */
#define write(fd, p, n) (write)(wfd, p, n)
''' + once(once(push, '__atomic_store_n(&rc->pr_head, next, __ATOMIC_RELEASE);',
                '{ sb_at = &rc->pr_head; sb_val = next; }'),
           '__atomic_thread_fence(__ATOMIC_SEQ_CST);', 'sb_fence();') + rest + r'''
static struct efs_rdma_conn c;
static int slept;
static int readable(void) { struct pollfd p = { .fd = c.efd, .events = POLLIN }; return poll(&p, 1, 0) == 1; }
/* The waiter, inside B's push: pop A, find the ring empty, arm, poll. */
static void waiter(void) {
    efd_disarm(&c);
    if (!pend_pop(&c) || c.cur_buf != 1) exit(2);
    if (c.pr_head == c.pr_tail) pend_drain_efd(&c);
    efd_arm(&c);
    slept = !readable();
}
int main(void) {
    int fd[2];
    if (pipe(fd) || fcntl(fd[0], F_SETFL, O_NONBLOCK) || fcntl(fd[1], F_SETFL, O_NONBLOCK)) return 2;
    c.efd = fd[0]; wfd = fd[1];
    pend_push(&c, 1, 10);
    hook = waiter;
    pend_push(&c, 2, 20);
    if (!slept || c.broken) { puts("FAIL: the waiter never reached its sleep; the window was not exercised"); return 2; }
    if (c.pr_head != c.pr_tail && !readable()) {
        puts("FAIL K588: B is in the ring, the waiter is armed and asleep, and no wake was written");
        return 1;
    }
    puts("K588 pend wakeup model: B pushed while the waiter pops A and arms; the waiter is woken PASS");
    return 0;
}
'''

stress = common + r'''
#include <pthread.h>
#include <sched.h>
#include <sys/eventfd.h>
#include <sys/socket.h>
#include <time.h>
''' + push + rest + r'''
static struct efs_rdma_conn c __attribute__((aligned(64)));
static int tcp[2], tight, stop_now, cpu_waiter;
static uint64_t t_pop_a __attribute__((aligned(64)));
static int done_b __attribute__((aligned(64)));      /* B popped */
static int armed_pairs __attribute__((aligned(64))); /* polls slept since A's pop */
static unsigned long long misses, before_arm, woken;
static uint64_t now_ns(void) {
    struct timespec t; clock_gettime(CLOCK_MONOTONIC, &t);
    return (uint64_t)t.tv_sec * 1000000000u + (uint64_t)t.tv_nsec;
}
static void pin(int cpu) {
    cpu_set_t set; CPU_ZERO(&set); CPU_SET(cpu, &set);
    if (pthread_setaffinity_np(pthread_self(), sizeof(set), &set)) { perror("pin"); exit(2); }
}
static int take(void) {
    if (!pend_pop(&c)) return 0;
    if (c.cur_len == 1) { __atomic_store_n(&t_pop_a, now_ns(), __ATOMIC_RELAXED); armed_pairs = 0; }
    else {
        if (armed_pairs) woken++; else before_arm++;
        __atomic_store_n(&done_b, 1, __ATOMIC_RELEASE);
    }
    return 1;
}
static void *waiter(void *arg) {
    (void)arg; pin(cpu_waiter);
    while (!__atomic_load_n(&stop_now, __ATOMIC_ACQUIRE)) {
        /* efs_rdma_message_ready() */
        efd_disarm(&c);
        int got = take();
        if (__atomic_load_n(&c.pr_head, __ATOMIC_ACQUIRE) == c.pr_tail) pend_drain_efd(&c);
        if (!tight) { char x; if (recv(tcp[0], &x, 1, MSG_PEEK | MSG_DONTWAIT) > 0) exit(2); }
        if (got && !tight) continue;
        struct pollfd p = { .fd = tcp[0], .events = POLLIN };
        if (!tight && poll(&p, 1, 0) < 0) exit(2);
        struct pollfd pf[2] = { { .fd = tcp[0], .events = POLLIN }, { .fd = c.efd, .events = POLLIN } };
        efd_arm(&c);
        int br = poll(pf, 2, 1000);
        if (br == 0 && __atomic_load_n(&c.pr_head, __ATOMIC_ACQUIRE) != c.pr_tail) { misses++; armed_pairs = 1; }
        else if (br > 0) armed_pairs = 1;
    }
    return NULL;
}
int main(int argc, char **argv) {
    if (argc != 5) return 2;
    int seconds = atoi(argv[1]); cpu_waiter = atoi(argv[2]); tight = !strcmp(argv[4], "tight");
    c.efd = eventfd(0, EFD_NONBLOCK);
    if (c.efd < 0 || socketpair(AF_UNIX, SOCK_STREAM, 0, tcp)) return 2;
    pthread_t th; pthread_create(&th, NULL, waiter, NULL);
    pin(atoi(argv[3]));
    unsigned long long pairs = 0, window = 0; uint64_t end = now_ns() + (uint64_t)seconds * 1000000000u;
    uint64_t est = 2000, seed = 1;
    while (now_ns() < end) {
        __atomic_store_n(&t_pop_a, 0, __ATOMIC_RELAXED);
        __atomic_store_n(&done_b, 0, __ATOMIC_RELEASE);
        seed = seed * 6364136223846793005u + 1442695040888963407u;
        /* half the pairs: B at 0..400 ns after A; half: swept +-1 us around A's pop */
        uint64_t gap = (pairs & 1) ? (seed >> 33) % 400
                                   : (est > 1000 ? est - 1000 : 0) + (seed >> 33) % 2000;
        uint64_t t0 = now_ns();
        pend_push(&c, 1, 1);
        while (now_ns() - t0 < gap) ;
        uint64_t tb = now_ns();
        pend_push(&c, 2, 2);
        while (!__atomic_load_n(&done_b, __ATOMIC_ACQUIRE)) ;
        uint64_t ta = __atomic_load_n(&t_pop_a, __ATOMIC_RELAXED);
        if (ta > t0) est = (est * 15 + (ta - t0)) / 16;
        if (ta && (ta > tb ? ta - tb : tb - ta) < 1000) window++;
        pairs++;
        /* let the waiter go back to sleep */
        t0 = now_ns(); while (now_ns() - t0 < 3000 + (seed >> 40) % 3000) ;
    }
    __atomic_store_n(&stop_now, 1, __ATOMIC_RELEASE);
    uint64_t one = 1; if (write(c.efd, &one, 8) != 8) return 2;
    pthread_join(th, NULL);
    printf("%s cpus %s,%s: pairs %llu; B within 1 us of A's pop %llu; B popped before any sleep %llu, "
           "after a sleep %llu; misses %llu = %.3f per million pairs, %.3f per million in-window; broken %d\n",
           argv[4], argv[2], argv[3], pairs, window, before_arm, woken, misses,
           pairs ? misses * 1e6 / pairs : 0, window ? misses * 1e6 / window : 0, c.broken);
    return c.broken ? 2 : misses ? 1 : 0;
}
'''

is_stress = sys.argv[1:2] == ['stress']
with tempfile.TemporaryDirectory(prefix='efs-k588-') as d:
    src, exe = Path(d) / 't.c', Path(d) / 't'
    src.write_text(stress if is_stress else model)
    flags = cflags()
    if '-fsanitize=thread' in flags and 'clang' not in os.environ.get('CC', 'cc'):
        # gcc does not model fences under TSan (-Wtsan): accesses are checked, not the order.
        flags.append('-Wno-error=tsan')
    subprocess.run(shlex.split(os.environ.get('CC', 'cc')) + ['-std=gnu11', '-O2', '-Wall', '-Wextra', '-Werror',
                   '-pthread'] + flags + [str(src), '-o', str(exe)], check=True)
    if is_stress:
        seconds, cpu_a, cpu_b = sys.argv[2:5]
        mode = sys.argv[5] if len(sys.argv) > 5 else 'faithful'
        sys.exit(subprocess.run(wrap() + [str(exe), seconds, cpu_a, cpu_b, mode],
                                timeout=timeout(int(seconds) + 30)).returncode)
    sys.exit(subprocess.run(wrap() + [str(exe)], timeout=timeout(10)).returncode)
