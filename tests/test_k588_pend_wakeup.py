#!/usr/bin/env python3
"""K588: the CQ poller's pend_push must not lose the wakeup of an idle waiter.

Compiles the product's own wait loop (efs_conn_wait_request from protocol.c)
with efs_rdma_message_ready, message_progress, reply_fd, the ring and the
eventfd functions sliced from rdma.c; the verbs, message decoding and credit
calls are stubs.

default: one deterministic schedule over a model of the x86 store buffer
  (pr_head's store stays private until pend_push's fence).
stress SECONDS CPU_A CPU_B [faithful|tight|held-faithful|held-tight]: Linux,
  two pinned threads, pushes in pairs A then B with B swept around the moment
  A is popped. faithful = the product loop; tight = a hand-written waiter with
  nothing between pend_pop and efd_arm. held-* keeps pr_head's store private
  for 3 us before the fence, to show the miss counter can fire. A miss is 1 s
  asleep in poll() with a frame in the ring.
"""
from pathlib import Path
import os, re, shlex, subprocess, sys, tempfile
from sanitize_env import cflags, wrap, timeout

root = Path(__file__).resolve().parents[1]
s = Path(os.environ.get('EFS_RDMA_SOURCE', root / 'src/common/rdma.c')).read_text()


def function(head):
    a = re.search('^' + re.escape(head) + r'[^;{]*\{', s, re.M).start()  # the definition, not a prototype
    return s[a:s.index('\n}', a) + 2] + '\n'


def once(text, old, new):
    assert text.count(old) == 1, (old, text.count(old))
    return text.replace(old, new)


ring = re.search(r'^#define EFS_RDMA_PEND_RING\s+\d+', s, re.M).group(0)
owner = re.search(r'^#define OWNER_ADD\(.*\\\n.*', s, re.M).group(0)
a = s.index('    int efd;      /*')
b = s.index('int pr_tail;', a)
fields = s[a:s.index('\n', b) + 1]
push = function('static void pend_push(')
ringfn = ''.join(function(h) for h in (
    'static void efd_arm(', 'static inline void efd_disarm(',
    'static int pend_pop(', 'static void pend_drain_efd('))
waitfn = ''.join(function(h) for h in (
    'static int message_progress(', 'static int tcp_retired(', 'int efs_rdma_message_ready(',
    'int efs_rdma_message_poll_ms(', 'int efs_rdma_reply_fd('))
p = (root / 'src/common/protocol.c').read_text()
loop = ''.join(p[a:p.index('\n}', a) + 2] + '\n' for a in (
    p.index(h) for h in ('static int tcp_has_request(', 'static int wait_teardown(',
                         'int efs_conn_wait_request(')))

common = r'''
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <time.h>
#include <unistd.h>
''' + ring + '\n' + owner + r'''
#define EFS_IO_TIMEOUT_MS 8000
#define EFS_RDMA_RECV_ALIGN 0 /* the frames are not read */
#define EFS_CONN_TCP 0
#define EFS_CONN_RDMA 1
#define EFS_RMSG_DATA 1u
#define EFS_RMSG_CREDIT 2u
#define EFS_RMSG_RETURN 2u
#define EFS_RMSG_FINAL 1u
struct efs_rmsg_header { unsigned kind, id, total, flags, returned_low; };
struct credits { unsigned capacity; };
struct messages { int active, ready; size_t used; };
struct efs_rdma_conn {
''' + fields + r'''    int broken, cur_buf, tcp_fd; struct credits credits;
    uint32_t cur_len, max_frame;
    int64_t assembly_end_us;
    uint64_t reposted_data, advertised_data, rx_frames, rx_bytes, ctrl_rx, app_rx, logical_rx,
             assembly_peak, tcp_app_rx;
    struct messages messages;
    uint8_t *recv_bufs[EFS_RDMA_PEND_RING];
};
struct efs_conn { int fd; struct efs_rdma_conn *rc; };
static uint8_t frame[256];
static void popped(uint32_t len);
static int my_poll(struct pollfd *, nfds_t, int);
static int64_t now_us(void) {
    struct timespec t; clock_gettime(CLOCK_MONOTONIC, &t);
    return t.tv_sec * 1000000LL + t.tv_nsec / 1000;
}
static int reap_or_dead(struct efs_rdma_conn *rc) { (void)rc; return 0; }
static int efs_rmsg_decode(struct efs_rmsg_header *h, const void *p, uint32_t n) {
    (void)p; (void)n; h->kind = EFS_RMSG_DATA; h->id = 0; h->total = 1; h->flags = EFS_RMSG_FINAL; h->returned_low = 0; return 0;
}
static int efs_rmsg_credit_low(struct credits *c, unsigned v) { (void)c; (void)v; return -1; }
static int efs_rmsg_credit_return(struct credits *c, unsigned id) { (void)c; (void)id; return 0; }
static int efs_rmsg_rx_feed(struct messages *m, const void *p, uint32_t n) { (void)p; (void)n; m->ready = 1; return 1; }
static void *efs_rmsg_rx_peek(struct messages *m) { return m->ready ? m : NULL; }
static int efs_rdma_recv_repost(struct efs_rdma_conn *rc) { popped(rc->cur_len); return 0; }
static int send_credit(struct efs_rdma_conn *rc) { rc->advertised_data = rc->reposted_data; return 0; }
static int efs_rdma_trace_on(void) { return 0; }
static void efs_telemetry_log(int l, const char *f, ...) { (void)l; (void)f; }
static unsigned efs_rdma_qpn(struct efs_rdma_conn *rc) { (void)rc; return 0; }
static void efs_rdma_tcp_violation(struct efs_rdma_conn *rc) { rc->broken = 1; }
static struct efs_rdma_conn c __attribute__((aligned(64)));
static struct efs_conn conn = { .rc = &c };
static void setup(void) {
    int tcp[2];
    if (socketpair(AF_UNIX, SOCK_STREAM, 0, tcp)) exit(2);
    conn.fd = c.tcp_fd = tcp[0];
    c.max_frame = sizeof(frame) - EFS_RDMA_RECV_ALIGN;
    for (int i = 0; i < EFS_RDMA_PEND_RING; i++) c.recv_bufs[i] = frame;
}
#define poll my_poll
'''
real_poll = r'''
#undef poll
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
           '__atomic_thread_fence(__ATOMIC_SEQ_CST);', 'sb_fence();') + ringfn + waitfn + loop + real_poll + r'''
static int go[2], asleep[2], slept, got_b;
static void popped(uint32_t len) { if (len == 2) got_b = 1; }
static int my_poll(struct pollfd *pf, nfds_t n, int ms) {
    if (!ms) return poll(pf, n, 0);
    if (ms != -1) { puts("FAIL: the idle wait is bounded; the model assumes no limit"); exit(2); }
    slept = 1;
    if ((write)(asleep[1], "s", 1) != 1) exit(2);
    int r = poll(pf, n, 2000);
    if (!r) {
        puts("FAIL K588: B is in the ring, the waiter is armed and asleep, and no wake was written");
        exit(1);
    }
    return r;
}
static void *waiter(void *arg) {
    (void)arg;
    char x;
    if (read(go[0], &x, 1) != 1) exit(2);
    for (int i = 0; i < 2; i++) {
        if (efs_conn_wait_request(&conn) != EFS_CONN_RDMA) exit(2);
        c.messages.ready = 0; /* the handler releases the request */
    }
    return NULL;
}
/* Inside B's push: let the waiter take A and go to sleep. */
static void let_waiter_run(void) {
    char x;
    if ((write)(go[1], "g", 1) != 1 || read(asleep[0], &x, 1) != 1) exit(2);
}
int main(void) {
    int fd[2];
    if (pipe(fd) || pipe(go) || pipe(asleep) || fcntl(fd[0], F_SETFL, O_NONBLOCK) ||
        fcntl(fd[1], F_SETFL, O_NONBLOCK)) return 2;
    setup();
    c.efd = fd[0]; wfd = fd[1];
    pend_push(&c, 1, 1);
    pthread_t th; pthread_create(&th, NULL, waiter, NULL);
    hook = let_waiter_run;
    pend_push(&c, 2, 2);
    pthread_join(th, NULL);
    if (!slept || !got_b || c.broken) { puts("FAIL: the window was not exercised"); return 2; }
    puts("K588 pend wakeup model: the product wait loop sleeps during B's push and is woken PASS");
    return 0;
}
'''

stress = common + r'''
#include <sched.h>
#include <sys/eventfd.h>
''' + '/*PUSH*/' + ringfn + waitfn + loop + real_poll + r'''
static int tight, stop_now, cpu_waiter;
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
static void popped(uint32_t len) {
    if (len == 1) { __atomic_store_n(&t_pop_a, now_ns(), __ATOMIC_RELAXED); armed_pairs = 0; }
    else if (len == 2) {
        if (armed_pairs) woken++; else before_arm++;
        __atomic_store_n(&done_b, 1, __ATOMIC_RELEASE);
    }
}
static int my_poll(struct pollfd *pf, nfds_t n, int ms) {
    if (!ms) return poll(pf, n, 0);
    int r = poll(pf, n, 1000);
    if (!r && __atomic_load_n(&c.pr_head, __ATOMIC_ACQUIRE) != c.pr_tail) { misses++; armed_pairs = 1; }
    else if (r > 0) armed_pairs = 1;
    return r;
}
static void *waiter(void *arg) {
    (void)arg; pin(cpu_waiter);
    while (!__atomic_load_n(&stop_now, __ATOMIC_ACQUIRE)) {
        if (!tight) {
            if (efs_conn_wait_request(&conn) != EFS_CONN_RDMA) exit(2);
            c.messages.ready = 0;
            continue;
        }
        efd_disarm(&c);
        int got = pend_pop(&c);
        efd_arm(&c);
        if (got) popped(c.cur_len);
        struct pollfd pf = { .fd = c.efd, .events = POLLIN };
        my_poll(&pf, 1, -1);
        if (__atomic_load_n(&c.pr_head, __ATOMIC_ACQUIRE) == c.pr_tail) pend_drain_efd(&c);
    }
    return NULL;
}
int main(int argc, char **argv) {
    if (argc != 5) return 2;
    int seconds = atoi(argv[1]); cpu_waiter = atoi(argv[2]); tight = strstr(argv[4], "tight") != NULL;
    c.efd = eventfd(0, EFD_NONBLOCK);
    if (c.efd < 0) return 2;
    setup();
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
    pend_push(&c, 3, 3); /* lets the waiter return */
    uint64_t one = 1; if (write(c.efd, &one, 8) != 8) return 2;
    pthread_join(th, NULL);
    printf("%s cpus %s,%s: pairs %llu; B within 1 us of A's pop %llu; B popped before any poll %llu, "
           "after a poll %llu; misses %llu = %.3f per million pairs, %.3f per million in-window; broken %d\n",
           argv[4], argv[2], argv[3], pairs, window, before_arm, woken, misses,
           pairs ? misses * 1e6 / pairs : 0, window ? misses * 1e6 / window : 0, c.broken);
    return c.broken ? 2 : misses ? 1 : 0;
}
'''

held = r'''
static int *sb_at, sb_val;
static void sb_fence(void) {
    struct timespec t; clock_gettime(CLOCK_MONOTONIC, &t);
    long long end = t.tv_sec * 1000000000LL + t.tv_nsec + 3000;
    do clock_gettime(CLOCK_MONOTONIC, &t); while (t.tv_sec * 1000000000LL + t.tv_nsec < end);
    if (sb_at) { __atomic_store_n(sb_at, sb_val, __ATOMIC_RELEASE); sb_at = NULL; }
    __atomic_thread_fence(__ATOMIC_SEQ_CST);
}
'''
held_push = held + once(once(push, '__atomic_store_n(&rc->pr_head, next, __ATOMIC_RELEASE);',
                             '{ sb_at = &rc->pr_head; sb_val = next; }'),
                        '__atomic_thread_fence(__ATOMIC_SEQ_CST);', 'sb_fence();')

is_stress = sys.argv[1:2] == ['stress']
if is_stress:
    stress = once(stress, '/*PUSH*/', held_push if sys.argv[5:] and sys.argv[5].startswith('held-') else push)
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
