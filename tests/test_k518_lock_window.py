#!/usr/bin/env python3
"""K518 (record locks): F_SETLK, F_UNLCK, F_SETLKW and F_GETLK beside a full operation-number window.

Real text, sliced from the sources at run time:
  - ll_run.c: the LL_REQUEST macro and ll_setlk() (the request end and the scope the lock call runs under);
  - inode_rpc.c: efs_client_rpc_flock_ordered() (the lock RPC that takes a number with opid_begin(), or reads the
    identity for GETLK), rpc_status_to_efs(), and the operation-number section (opid_begin and its helpers).
Replaced (stand-ins), with the lines each one replaces:
  - efs_fuse_setlk_ino() in plock_init.c, down to efs_open_lock_call() and open_lock_call_locked() (open.c): the stand-in
    keeps only the op flags those functions pass (FCNTL|EX|NB for F_SETLK, FCNTL|UN for F_UNLCK) and calls the real
    efs_client_rpc_flock_ordered(). A blocking F_SETLKW (sleep) is not sent here: its wait loop (plock_grant) is not run,
    the stand-in only records whether a request end was given to it.
  - the transport: rpc_send_recv_admitted() and rpc_send_recv_owner() (the wire) return a scripted reply status.
  - efs_client_publication_id(), efs_kv_inode_shard(), plock_release_fault(), session fencing: fixed values.
Stepped clock (clock_gettime and pthread_cond_timedwait mapped to a clock the test moves).

Cases (P1-P6, see TAIL):
  P1 F_SETLK, free lock, window full until 7 s: granted at 7 s.                     red on the current code (BUSY at 1 s)
  P2 F_UNLCK, window full until 7 s: granted at 7 s.                                 red on the current code (BUSY at 1 s)
  P3 F_SETLK, a lock held by another (reply LOCKED), window free: EAGAIN at once.      green
  P4 F_SETLKW (sleep): no request end given to the lock call (its wait is unchanged).  green
  P5 F_SETLK killed (SIGKILL) while the window is full: ends at the kill.             red on the current code (no record)
  P6 F_GETLK (GETLK op into flock_ordered), window full: answered at once, no number.  green
Usage: test_k518_lock_window.py
"""
import os, re, subprocess, sys, tempfile
from pathlib import Path

import sanitize_env

root = Path(__file__).resolve().parents[1]
ino = (root / 'src/client/inode_rpc.c').read_text()
ll = (root / 'src/client/efs_fuse/ll_run.c').read_text()


def func(text, head):
    a = text.index(head)
    return text[a:text.index('\n}\n', a) + 3]


ino_lines = ino.splitlines()
opid_start = next(i for i, l in enumerate(ino_lines) if l.startswith('static pthread_mutex_t opid_mu'))
refresh_at = ino.index('static void opid_refresh_ack(struct efs_opid_req *q)')
OPID = ino[ino.index('static pthread_mutex_t opid_mu'):refresh_at]
OPID += ino[refresh_at:ino.index('\n}\n', refresh_at) + 3]
RPC_STATUS = func(ino, 'static int rpc_status_to_efs(uint8_t st)')
FLOCK = func(ino, 'int efs_client_rpc_flock_ordered(')
a = ll.index('struct ll_request {')
LLREQ = ll[a:ll.index('fuse_kill_watch()\n', a) + len('fuse_kill_watch()\n')]
# K398: the handler's first line; this harness's cluster is never replaced.
LLSETLK = '#define LL_REPLACED(req, ino) do { } while (0)\n' + func(ll, 'void ll_setlk(')

HEAD = r'''
#include "client_internal.h"
#include "efs/protocol.h"
#include "efs/lock.h"
#include <assert.h>
#include <errno.h>
#include <fcntl.h>
#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>
#ifdef __APPLE__
#define pthread_condattr_setclock(a, c) 0
#endif

static uint64_t fake_ms;
static int fake_clock_gettime(clockid_t id, struct timespec *ts)
{
    (void)id;
    uint64_t v = __atomic_load_n(&fake_ms, __ATOMIC_ACQUIRE);
    ts->tv_sec = (time_t)(v / 1000);
    ts->tv_nsec = (long)(v % 1000) * 1000000L;
    return 0;
}
static int fake_cond_timedwait(pthread_cond_t *cv, pthread_mutex_t *mu, const struct timespec *abs)
{
    (void)abs;
    struct timespec real;
    clock_gettime(CLOCK_REALTIME, &real);
    real.tv_nsec += 1000000L;
    if (real.tv_nsec >= 1000000000L) { real.tv_sec++; real.tv_nsec -= 1000000000L; }
    return pthread_cond_timedwait(cv, mu, &real);
}
#define clock_gettime fake_clock_gettime
#define pthread_cond_timedwait fake_cond_timedwait
#include "PROGRESS_C"

struct efs_client g_client;
static __thread uint64_t dl;
uint64_t efs_net_deadline_ms(void) { return dl; }
uint64_t efs_client_rpc_deadline_ms(void) { return dl; }
void efs_client_rpc_set_deadline_ms(uint64_t d) { dl = d; }
int efs_client_rpc_past_deadline(void) { return dl && efs_wait_now_ms() >= dl; }
uint64_t stats_now_ms(void) { return __atomic_load_n(&fake_ms, __ATOMIC_ACQUIRE); }
/* the real mapping (namespace.c efs_rc_to_errno), for the codes these paths return: negative errno */
int efs_rc_to_errno(int rc)
{
    switch (rc) {
    case EFS_OK: return 0;
    case EFS_ERR_BUSY: return -EBUSY;
    case EFS_ERR_AGAIN: return -EAGAIN;
    case EFS_ERR_NOLCK: return -ENOLCK;
    case EFS_ERR_INVAL: return -EINVAL;
    default: return -EIO;
    }
}
int efs_client_busy_retry_take(void) { return 0; }
void efs_client_session_fence(int rc) { (void)rc; }
int efs_client_session_fenced(void) { return 0; }
static uint32_t efs_kv_inode_shard(efs_ino_t ino) { (void)ino; return 0; }
static int plock_release_fault(uint32_t op) { (void)op; return 0; }
static void collect_idle_edge(void) {}

/* The transport: the wire is replaced; the reply is scripted. */
static int transport_status;
static int transport_calls;
static int rpc_send_recv_admitted(uint32_t shard, const struct efs_opid *id, uint8_t type, const void *req,
                                  uint32_t req_len, uint8_t expect, void *reply, uint32_t reply_len,
                                  uint32_t copy_cap, uint32_t *copied)
{
    (void)shard; (void)id; (void)type; (void)req; (void)req_len; (void)expect; (void)copy_cap; (void)copied;
    transport_calls++;
    memset(reply, 0, reply_len);
    ((struct efs_msg_inode_reply *)reply)->status = (uint8_t)transport_status;
    return EFS_OK;
}
static int rpc_send_recv_owner(efs_ino_t ino, uint8_t type, const void *req, uint32_t req_len, uint8_t expect,
                               void *reply, uint32_t reply_len)
{
    (void)ino; (void)type; (void)req; (void)req_len; (void)expect;
    transport_calls++;
    memset(reply, 0, reply_len);
    ((struct efs_msg_inode_reply *)reply)->status = (uint8_t)transport_status;
    return EFS_OK;
}

/* The fuse side the sliced ll_setlk uses. */
typedef void *fuse_req_t;
typedef uint64_t fuse_ino_t;
struct fuse_file_info { uint64_t fh; uint64_t lock_owner; };
static __thread fuse_req_t t_req;
static uint64_t ll_t0;
static int fuse_interrupt_end(int x) { (void)x; return 0; }
static void fuse_kill_watch(void) {}
static int reply_value;
static uint64_t reply_at;
static int replied;
static void unit_reply_err(int err) { reply_value = err; reply_at = fake_ms; __atomic_store_n(&replied, 1, __ATOMIC_RELEASE); }
#define fuse_reply_err(req, err) unit_reply_err(err)
static int stand_in_seen_request_end;
static uint64_t call_t0;
static struct efs_progress *published;
static __thread int dummy;
static int setlk_ready;
'''

STAND_IN = r'''
/* STAND-IN for plock_init.c efs_fuse_setlk_ino -> plock_request -> plock_grant -> efs_open_lock_call ->
 * open_lock_call_locked. Only the op flags are kept (the lines of plock_grant and the unlock branch). */
static int efs_fuse_setlk_ino(fuse_ino_t ino, struct fuse_file_info *fi, struct flock *lock, int sleep)
{
    if (sleep && lock->l_type != F_UNLCK) {
        stand_in_seen_request_end = efs_request_end_ms() != 0; /* F_SETLKW: its wait is not run here */
        return 0;
    }
    uint32_t op = lock->l_type == F_UNLCK ? (EFS_FLOCK_UN | EFS_FLOCK_FCNTL)
                                          : (EFS_FLOCK_FCNTL | EFS_FLOCK_EX | EFS_FLOCK_NB);
    published = efs_wait_record();
    call_t0 = fake_ms;
    __atomic_store_n(&setlk_ready, 1, __ATOMIC_RELEASE);
    int rc = efs_client_rpc_flock_ordered(1, (efs_ino_t)ino, op, fi->lock_owner, 0, 0, NULL, NULL);
    if (lock->l_type == F_UNLCK)
        return efs_rc_to_errno(rc); /* the unlock branch of efs_fuse_setlk_ino: its BUSY is EBUSY */
    /* plock_grant (plock_init.c): a non-blocking BUSY or AGAIN is EAGAIN at once */
    if (rc == EFS_ERR_BUSY || rc == EFS_ERR_AGAIN)
        return -EAGAIN;
    return efs_rc_to_errno(rc);
}
'''

TAIL = r'''
static void end_all(void)
{
    pthread_mutex_lock(&opid_mu);
    for (unsigned i = 0; i < EFS_OPID_INFLIGHT; i++) g_client.opid_inflight[i] = 0;
    g_client.opid_changes++;
    pthread_cond_broadcast(&opid_cv);
    pthread_mutex_unlock(&opid_mu);
}
static uint64_t oldest_seq(void)
{
    uint64_t best = 0;
    pthread_mutex_lock(&opid_mu);
    for (unsigned i = 0; i < EFS_OPID_INFLIGHT; i++) {
        uint64_t s = g_client.opid_inflight[i];
        if (s && (!best || s < best)) best = s;
    }
    pthread_mutex_unlock(&opid_mu);
    return best;
}
static void end_seq(uint64_t seq)
{
    pthread_mutex_lock(&opid_mu);
    for (unsigned i = 0; i < EFS_OPID_INFLIGHT; i++)
        if (g_client.opid_inflight[i] == seq) g_client.opid_inflight[i] = 0;
    g_client.opid_changes++;
    pthread_cond_broadcast(&opid_cv);
    pthread_mutex_unlock(&opid_mu);
}
static void fill_window(void)
{
    for (unsigned i = 0; i < EFS_OPID_REPLY_CACHE; i++) {
        struct efs_opid_req q;
        assert(opid_begin(&q) >= 0);
    }
}
static void reset(void)
{
    end_all();
    transport_calls = 0;
    transport_status = 0;
    replied = 0;
    setlk_ready = 0;
    published = NULL;
    stand_in_seen_request_end = 0;
}
static void step_to(uint64_t to)
{
    while (fake_ms < to) {
        __atomic_add_fetch(&fake_ms, 10, __ATOMIC_ACQ_REL);
        pthread_mutex_lock(&opid_mu);
        pthread_cond_broadcast(&opid_cv);
        pthread_mutex_unlock(&opid_mu);
        usleep(500);
    }
}

struct setlk_call { short type; int sleep; uint64_t owner; };
static void *run_setlk(void *arg)
{
    struct setlk_call *c = arg;
    struct flock lock;
    memset(&lock, 0, sizeof lock);
    lock.l_type = c->type;
    struct fuse_file_info fi = {.fh = 0, .lock_owner = c->owner};
    ll_setlk((fuse_req_t)&dummy, 1, &fi, &lock, c->sleep);
    return NULL;
}
/* Starts an F_SETLK or F_UNLCK; steps the clock, ending the oldest number at end_at when end_at is nonzero. */
static uint64_t drive(struct setlk_call *c, uint64_t end_at, uint64_t cap, pthread_t *out)
{
    pthread_create(out, NULL, run_setlk, c);
    while (!__atomic_load_n(&setlk_ready, __ATOMIC_ACQUIRE) && !__atomic_load_n(&replied, __ATOMIC_ACQUIRE))
        usleep(200);
    int ended = 0;
    uint64_t base = call_t0;
    while (!__atomic_load_n(&replied, __ATOMIC_ACQUIRE) && fake_ms < base + cap) {
        if (end_at && !ended && fake_ms >= base + end_at) {
            end_seq(oldest_seq());
            ended = 1;
        }
        step_to(fake_ms + 10);
    }
    pthread_join(*out, NULL);
    return base;
}

int main(void)
{
    struct setlk_call c;
    pthread_t t;
    int ok = 1, red = 0;

    /* P1 */
    reset(); fake_ms = 1000000; fill_window();
    c = (struct setlk_call){.type = F_WRLCK, .sleep = 0, .owner = 1};
    uint64_t base = drive(&c, 7000, 40000, &t);
    printf("P1 F_SETLK, free lock, window full until 7000: rc=%d after %llu ms\n", reply_value,
           (unsigned long long)(reply_at - base));
    if (!(reply_value == 0 && reply_at - base >= 7000 && reply_at - base <= 7050)) { red |= 1; ok = 0; }

    /* P2 */
    reset(); fill_window();
    c = (struct setlk_call){.type = F_UNLCK, .sleep = 0, .owner = 1};
    base = drive(&c, 7000, 40000, &t);
    printf("P2 F_UNLCK, window full until 7000: rc=%d after %llu ms\n", reply_value,
           (unsigned long long)(reply_at - base));
    if (!(reply_value == 0 && reply_at - base >= 7000 && reply_at - base <= 7050)) { red |= 2; ok = 0; }

    /* P3 */
    reset(); transport_status = EFS_INODE_RPC_LOCKED;
    c = (struct setlk_call){.type = F_WRLCK, .sleep = 0, .owner = 1};
    base = drive(&c, 0, 10000, &t);
    printf("P3 F_SETLK, held by another, window free: rc=%d after %llu ms (transport calls %d)\n", reply_value,
           (unsigned long long)(reply_at - base), transport_calls);
    if (!(reply_value == EAGAIN && reply_at - base <= 10 && transport_calls == 1)) ok = 0; /* the reply is a positive errno */

    /* P4 */
    reset();
    c = (struct setlk_call){.type = F_WRLCK, .sleep = 1, .owner = 1};
    base = drive(&c, 0, 10000, &t);
    printf("P4 F_SETLKW: request end given to the lock call: %s\n", stand_in_seen_request_end ? "yes" : "no");
    if (stand_in_seen_request_end) ok = 0;

    /* P5: a SIGKILL while the window is full ends the wait at the kill */
    reset(); fill_window();
    c = (struct setlk_call){.type = F_WRLCK, .sleep = 0, .owner = 1};
    pthread_create(&t, NULL, run_setlk, &c);
    while (!__atomic_load_n(&setlk_ready, __ATOMIC_ACQUIRE)) usleep(200);
    base = call_t0;
    while (fake_ms < base + 300) step_to(fake_ms + 10);
    if (published) efs_wait_cancel(published); /* a pending SIGKILL */
    uint64_t killed = fake_ms;
    while (!__atomic_load_n(&replied, __ATOMIC_ACQUIRE) && fake_ms < base + 40000) step_to(fake_ms + 10);
    pthread_join(t, NULL);
    printf("P5 F_SETLK killed at 300 ms: %s; reply %llu ms after the kill (rc=%d)\n",
           published ? "record present" : "no record: cannot be cancelled",
           (unsigned long long)(reply_at - killed), reply_value);
    if (!published || reply_at - killed > 10) { red |= 4; ok = 0; }

    /* P6: F_GETLK reads its identity from the publication, not the window */
    reset(); fill_window(); transport_status = 0;
    struct efs_msg_inode_reply rr;
    uint64_t t6 = fake_ms;
    int rc6 = efs_client_rpc_flock_ordered(1, 1, EFS_FLOCK_GETLK | EFS_FLOCK_FCNTL, 1, 0, 0, NULL, &rr);
    printf("P6 F_GETLK, window full: rc=%d after %llu ms (transport calls %d)\n", rc6,
           (unsigned long long)(fake_ms - t6), transport_calls);
    if (rc6 != EFS_OK || transport_calls != 1 || fake_ms != t6) ok = 0;
    end_all();

    if (!ok) {
        printf("RED K518 locks: F_SETLK/F_UNLCK wait for a number 1 s (mask %d: 1 P1, 2 P2, 4 P5)\n", red);
        return 1;
    }
    printf("K518 record locks: F_SETLK and F_UNLCK wait for an operation number as the request does; F_GETLK, a lock held by another and F_SETLKW are as before PASS\n");
    return 0;
}
'''


def main():
    d = Path(tempfile.mkdtemp(prefix='efs-k518-locks-'))
    progress = str(root / 'src/client/progress.c')
    head_cut = HEAD.index('#include "PROGRESS_C"')
    head_cut = HEAD.index('\n', head_cut) + 1
    src = (HEAD[:head_cut].replace('PROGRESS_C', progress) + '\n' + OPID + '\n' + RPC_STATUS + '\n' +
           HEAD[head_cut:] + '\n' + FLOCK + '\n' + LLREQ + '\n' + STAND_IN + '\n' + LLSETLK + '\n' + TAIL)
    t = d / 'test.c'
    t.write_text(src)
    exe = d / 'test'
    cc = os.environ.get('CC', 'cc').split()
    # TSan does not report a missing opid_mu here (tried end_seq, oldest_seq, end_all, step_to and the real opid_end): step_to() takes that mutex every tick and orders the threads.
    subprocess.run(cc + ['-std=gnu11', '-D_GNU_SOURCE', '-Wall', '-Wextra', '-Werror', '-Wno-unused-function', *sanitize_env.cflags(),
                         '-I' + str(root / 'src/client'), '-I' + str(root / 'src/client/efs_fuse'),
                         '-I' + str(root / 'include'), str(t), str(root / 'src/sim/opid.c'), '-lpthread', '-o', str(exe)], check=True)
    r = subprocess.run([*sanitize_env.wrap(), str(exe)], capture_output=True, text=True, timeout=sanitize_env.timeout(300))
    print(r.stdout, r.stderr[-600:], end='')
    return r.returncode


if __name__ == '__main__':
    sys.exit(main())
