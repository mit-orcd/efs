#!/usr/bin/env python3
"""K191: a file with an unresolved reservation is held; an abandon that is not answered stays owed until it is.

append.c's real owed table and its worker over the real progress.c: the identity
is not ended before a verdict, every other answer is sent again under the same
bound per send, an abandon that cannot be delivered holds back no other, a waiter
is woken by the answer and gives up at its deadline or B, and destroy joins the
worker without ending what is owed. A writer's hold takes the file, counts as nothing owed, is not sent by the worker, and its release ends
the identity and wakes the waiter. The send gate is test_append_reserve_budget.py,
the CLOSE gate test_fuse_lease_retention.py. EFS_APPEND_SOURCE selects another
append.c (mutants: scripts/evidence/k171/pool_mutants.py "owed:"). No daemon."""
from pathlib import Path
import os, re, shlex, subprocess, tempfile
from sanitize_env import cflags, timeout, wrap
root = Path(__file__).resolve().parents[1]
s = Path(os.environ.get('EFS_APPEND_SOURCE') or root / 'src/client/efs_fuse/append.c').read_text()
table = s[s.index('/* K191: the files with an unresolved reservation'):s.index('static int append_holder_query(')]
bound = re.search(r'^#define EFS_APPEND_ABANDON_MS .*$', s, re.M)[0]
code = r'''
#include <assert.h>
#include <errno.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <pthread.h>
#include <unistd.h>
#include "client_internal.h"
#include "efs/busy_pace.h"
#include "progress.h"
void (*efs_client_leader_moved)(void); /* inode_rpc.c */
struct efs_client g_client;
static __thread uint64_t deadline;
uint64_t efs_net_deadline_ms(void) { return deadline; } /* progress.c */
uint64_t efs_client_rpc_deadline_ms(void) { return deadline; }
void efs_client_rpc_set_deadline_ms(uint64_t d) { deadline = d; }
/* The worker's pause for each attempt: the client's ladder, or, once
 * long_rung is set, an hour, so that only an event can bring the next send. */
static unsigned real_pace(unsigned attempt) { return EFS_BUSY_PACE_MS(attempt); }
static int long_rung, long_pauses;
static unsigned last_attempt;
static unsigned test_pace(unsigned attempt) {
    __atomic_store_n(&last_attempt, attempt, __ATOMIC_RELEASE);
    if (!__atomic_load_n(&long_rung, __ATOMIC_ACQUIRE)) return real_pace(attempt);
    __atomic_add_fetch(&long_pauses, 1, __ATOMIC_ACQ_REL);
    return 3600000u;
}
#undef EFS_BUSY_PACE_MS
#define EFS_BUSY_PACE_MS(attempt) test_pace(attempt)
/* A thread's own clock runs ahead by skew: a stub send that "ran to its bound". */
static __thread uint64_t skew;
static uint64_t stats_now_ms(void) { return efs_wait_now_ms() + skew; }
static int fenced;
int efs_client_session_fenced(void) { return __atomic_load_n(&fenced, __ATOMIC_ACQUIRE); }
/* Identities: a slot is ended once. */
static int ended[64];
static int ends(int slot) { return __atomic_load_n(&ended[slot], __ATOMIC_ACQUIRE); }
static void ending(int slot);
void efs_client_append_end(int slot) { ending(slot); assert(!__atomic_fetch_add(&ended[slot], 1, __ATOMIC_ACQ_REL)); }
/* The owner, per file: `refusals` answers of script[] in turn, then `verdict`. */
#define FILES 64
static pthread_mutex_t rpc_mu = PTHREAD_MUTEX_INITIALIZER;
static struct file { const int *script; int refusals, verdict, calls, slow; } files[FILES];
/* The file whose next send sees the leader move, noted by another thread
 * (kick_in_send) or by the sending one itself (own_in_send). */
static int kick_in_send, own_in_send;
static uint64_t sent_ms[8]; /* when file 55's first sends began; under rpc_mu */
static void *note_leader(void *unused) { (void)unused; efs_client_leader_moved(); return NULL; }
static int calls(efs_ino_t ino) { pthread_mutex_lock(&rpc_mu); int n = files[ino].calls; pthread_mutex_unlock(&rpc_mu); return n; }
static void answer(efs_ino_t ino, int verdict) {
    pthread_mutex_lock(&rpc_mu); files[ino] = (struct file){ .verdict = verdict }; pthread_mutex_unlock(&rpc_mu);
}
int efs_client_rpc_append_abandon(efs_export_id_t ex, efs_ino_t ino, uint64_t len,
                                  const struct efs_opid_req *q, int *retired) {
    (void)ex;
    /* the same identity and length, each send under its own bound */
    assert(len == 100 + ino && q->id.seq == 1000 + ino);
    uint64_t now = stats_now_ms();
    assert(deadline > now + 9000 && deadline <= now + 10000);
    pthread_mutex_lock(&rpc_mu);
    struct file *f = &files[ino];
    int rc = f->calls < f->refusals ? f->script[f->calls] : f->verdict;
    if (ino == 55 && f->calls < 8) sent_ms[f->calls] = efs_wait_now_ms();
    f->calls++;
    if (f->slow) skew += 10001;
    int kick = kick_in_send == (int)ino, own = own_in_send == (int)ino;
    if (kick) kick_in_send = 0;
    if (own) own_in_send = 0;
    pthread_mutex_unlock(&rpc_mu);
    if (own) efs_client_leader_moved();
    if (kick) {
        pthread_t other;
        assert(!(pthread_create)(&other, NULL, note_leader, NULL) && !pthread_join(other, NULL));
    }
    *retired = 0;
    return rc;
}
/* The worker's start, refused while fail_create is set. */
static int fail_create;
static int test_create(pthread_t *t, const pthread_attr_t *a, void *(*fn)(void *), void *arg) {
    if (fail_create) { fail_create--; return EAGAIN; }
    return pthread_create(t, a, fn, arg);
}
#define pthread_create test_create
''' + bound + '\n' + table + r'''
/* An owed identity is ended while its entry still holds the file (the caller
 * has mu): whoever finds the file free finds the identity ended. */
static void ending(int slot) {
    int held = 0;
    for (unsigned i = 0; i < EFS_OPID_REPLY_CACHE; i++)
        held |= g_owed.e[i].used && g_owed.e[i].slot == slot;
    assert(held);
}
static struct append_owed *hold(efs_ino_t ino, int slot) {
    struct efs_opid_req q = { .id = { .seq = 1000 + ino } };
    return append_hold(ino, 100 + ino, &q, slot);
}
static struct append_owed *owe(efs_ino_t ino, int slot) {
    struct append_owed *o = hold(ino, slot);
    append_owe(o);
    return o;
}
static int wait_ms(efs_ino_t ino, unsigned ms) {
    deadline = stats_now_ms() + ms;
    int rc = append_abandon_owed_wait(ino);
    deadline = 0;
    return rc;
}
static int woke;
static void *waiter(void *arg) {
    int rc = wait_ms((efs_ino_t)(uintptr_t)arg, 5000);
    __atomic_store_n(&woke, 1, __ATOMIC_RELEASE);
    return (void *)(uintptr_t)(rc == EFS_OK);
}
static void reaches(efs_ino_t ino, int n) {
    uint64_t end = stats_now_ms() + 5000;
    while (calls(ino) < n) { assert(stats_now_ms() < end); usleep(1000); }
}
/* The worker has begun its n-th hour-long pause. */
static void paused(int n) {
    uint64_t end = stats_now_ms() + 5000;
    while (__atomic_load_n(&long_pauses, __ATOMIC_ACQUIRE) < n) { assert(stats_now_ms() < end); usleep(1000); }
}
static int pauses_now(void) { return __atomic_load_n(&long_pauses, __ATOMIC_ACQUIRE); }
static unsigned attempt_now(void) { return __atomic_load_n(&last_attempt, __ATOMIC_ACQUIRE); }
int main(void) {
    /* A hold: the file is that writer's, and nothing is owed (a lease CLOSE and a
     * controlled stop do not wait for it). Another file is free. */
    struct append_owed *h = hold(1, 50);
    assert(append_file_taken(1) && !append_file_taken(2) && !append_abandon_owed(1) && !append_abandon_owed(0));
    append_owed_settle(hold(2, 52), 1);
    assert(ends(52) == 1 && append_file_taken(1) && !append_file_taken(2));
    /* A waiter gives up at its deadline while the file is held; the release ends
     * the identity and wakes the next one. */
    assert(wait_ms(1, 100) == EFS_ERR_BUSY && !ends(50));
    pthread_t t;
    void *ok;
    uint64_t t0 = stats_now_ms();
    assert(!pthread_create(&t, NULL, waiter, (void *)(uintptr_t)1));
    usleep(100000);
    assert(!__atomic_load_n(&woke, __ATOMIC_ACQUIRE));
    append_owed_settle(h, 1);
    assert(!pthread_join(t, &ok) && ok && stats_now_ms() - t0 < 4000);
    assert(!append_file_taken(1) && ends(50) == 1 && !g_owed.started && !calls(1));

    /* Owed from the registration; answered by the caller's own send: ended once, no worker. */
    struct append_owed *o = owe(1, 1);
    assert(append_abandon_owed(1) && append_abandon_owed(0) && !append_abandon_owed(2) && !ends(1));
    append_owed_settle(o, 1);
    assert(!append_abandon_owed(0) && ends(1) == 1 && !g_owed.started);

    /* A refused start leaves the file owed with no sender: the open retry
     * worker's pass starts one. With nothing owed (a hold counts as nothing) it
     * starts none. */
    h = hold(15, 15);
    append_abandon_pass();
    assert(!g_owed.started);
    append_owed_settle(h, 1);
    answer(14, EFS_OK);
    fail_create = 1;
    append_owed_settle(owe(14, 14), 0);
    assert(!fail_create && !g_owed.started && append_abandon_owed(14) && !calls(14));
    append_abandon_pass();
    assert(g_owed.started && wait_ms(14, 5000) == EFS_OK && calls(14) == 1 && ends(14) == 1);

    /* With no pass either (the open retry worker never started): a write that
     * waits for the file starts the sender. */
    append_abandon_stop();
    g_owed.stop = 0;
    answer(16, EFS_OK);
    fail_create = 1;
    append_owed_settle(owe(16, 16), 0);
    assert(!fail_create && !g_owed.started && !calls(16));
    assert(wait_ms(16, 5000) == EFS_OK && g_owed.started && calls(16) == 1 && ends(16) == 1);

    /* Unanswered: sent again whatever else comes back, until a verdict. */
    static const int again[] = { EFS_ERR_BUSY, EFS_ERR_NOT_PRIMARY, EFS_ERR_UNREGISTERED, EFS_ERR_NET };
    files[2] = (struct file){ .script = again, .refusals = 4, .verdict = EFS_OK };
    append_owed_settle(owe(2, 2), 0);
    assert(g_owed.started);
    t0 = stats_now_ms(); /* the answer wakes the waiter: not its deadline */
    assert(wait_ms(2, 5000) == EFS_OK && stats_now_ms() - t0 < 4000);
    assert(calls(2) == 5 && ends(2) == 1);

    /* Each verdict ends it at once. */
    static const int verdicts[] = { EFS_OK, EFS_ERR_FENCED, EFS_ERR_INVAL, EFS_ERR_PROTO, EFS_ERR_NOT_FOUND };
    for (int i = 0; i < 5; i++) {
        efs_ino_t ino = 3 + i;
        answer(ino, verdicts[i]);
        append_owed_settle(owe(ino, ino), 0);
        assert(wait_ms(ino, 5000) == EFS_OK && calls(ino) == 1 && ends(ino) == 1);
    }

    /* One that cannot be delivered holds back no other; its waiter gives up at
     * the deadline and nothing is ended. */
    answer(10, EFS_ERR_BUSY); answer(11, EFS_OK);
    append_owed_settle(owe(10, 10), 0);
    append_owed_settle(owe(11, 11), 0);
    assert(wait_ms(11, 5000) == EFS_OK && ends(11) == 1);
    t0 = stats_now_ms();
    assert(wait_ms(10, 200) == EFS_ERR_BUSY && stats_now_ms() - t0 >= 200);
    assert(append_abandon_owed(10) && !ends(10) && calls(10) > 1);
    /* In a wait scope without a deadline: B after the wait began. */
    struct efs_wait_scope scope;
    efs_wait_scope_enter(&scope, 0);
    t0 = stats_now_ms();
    assert(append_abandon_owed_wait(10) == EFS_ERR_BUSY && stats_now_ms() - t0 >= EFS_WAIT_B_MS);
    efs_wait_scope_leave(&scope);

    /* One its writer is still sending, as a reservation or as the first abandon,
     * is left to it. */
    answer(12, EFS_OK); answer(13, EFS_OK);
    o = owe(12, 12);
    h = hold(13, 13);
    int before = calls(10);
    reaches(10, before + 2); /* two more rounds of the worker */
    assert(!calls(12) && !ends(12) && append_abandon_owed(12));
    assert(!calls(13) && !ends(13) && !append_abandon_owed(13) && append_file_taken(13));
    append_owed_settle(o, 1);
    assert(ends(12) == 1);
    /* Given up and unanswered: the hold is the owed abandon, and the worker's. */
    append_owe(h);
    assert(append_abandon_owed(13));
    append_owed_settle(h, 0);
    assert(wait_ms(13, 5000) == EFS_OK && calls(13) == 1 && ends(13) == 1);

    /* A fenced session owes nothing more, and nothing is sent for it. */
    answer(10, EFS_ERR_BUSY);
    __atomic_store_n(&fenced, 1, __ATOMIC_RELEASE);
    assert(wait_ms(10, 5000) == EFS_OK && ends(10) == 1 && calls(10) <= 1);
    __atomic_store_n(&fenced, 0, __ATOMIC_RELEASE);

    /* As many as the identity window holds. */
    for (int i = 0; i < EFS_OPID_REPLY_CACHE; i++) {
        answer(20 + i, EFS_ERR_BUSY);
        append_owed_settle(owe(20 + i, 20 + i), 0);
    }
    for (int i = 0; i < EFS_OPID_REPLY_CACHE; i++) reaches(20 + i, 1);
    for (int i = 0; i < EFS_OPID_REPLY_CACHE; i++) answer(20 + i, EFS_OK);
    for (int i = 0; i < EFS_OPID_REPLY_CACHE; i++)
        assert(wait_ms(20 + i, 5000) == EFS_OK && ends(20 + i) == 1);

    /* After an answer without a verdict the worker paces on the client's BUSY
     * ladder: 50, 100, 200, 400, then 800 ms. Each send comes no sooner than its
     * rung after the one before (a lower bound: load cannot break it). */
    static const unsigned ladder[] = { 50, 100, 200, 400, 800, 800 };
    for (int i = 0; i < 6; i++) assert(real_pace(i) == ladder[i]);
    answer(55, EFS_ERR_BUSY);
    append_owed_settle(owe(55, 55), 0);
    reaches(55, 7);
    pthread_mutex_lock(&rpc_mu);
    for (int i = 0; i < 6; i++) assert(sent_ms[i + 1] - sent_ms[i] >= ladder[i]);
    pthread_mutex_unlock(&rpc_mu);
    /* From here every pause lasts an hour: a send inside this test's time is
     * brought by an event. A usleep before a count only gives a wrong send time
     * to appear. */
    __atomic_store_n(&long_rung, 1, __ATOMIC_RELEASE);
    paused(1);
    usleep(100000);
    int n = calls(55), m = pauses_now();
    unsigned rung = attempt_now();
    assert(rung >= 6);
    /* each event ends the pause. A new owed abandon: */
    answer(56, EFS_OK);
    append_owed_settle(owe(56, 56), 0);
    reaches(56, 1);
    reaches(55, n + 1);
    paused(m + 1);
    /* a new group leader; the ladder is not started again by it: */
    assert(attempt_now() == rung + 1 && efs_client_leader_moved);
    efs_client_leader_moved();
    reaches(55, n + 2);
    paused(m + 2);
    usleep(100000);
    assert(calls(55) == n + 2 && attempt_now() == rung + 2);
    /* one that arrives while a round is being sent: */
    pthread_mutex_lock(&rpc_mu); kick_in_send = 55; pthread_mutex_unlock(&rpc_mu);
    efs_client_leader_moved();
    reaches(55, n + 4);
    paused(m + 4);
    /* (a note the worker's own send makes ends no pause) */
    pthread_mutex_lock(&rpc_mu); own_in_send = 55; pthread_mutex_unlock(&rpc_mu);
    efs_client_leader_moved();
    reaches(55, n + 5);
    paused(m + 5);
    usleep(100000);
    assert(calls(55) == n + 5 && attempt_now() == rung + 5);
    /* and a waiter for the file: */
    pthread_mutex_lock(&rpc_mu); files[55].verdict = EFS_OK; pthread_mutex_unlock(&rpc_mu);
    assert(wait_ms(55, 5000) == EFS_OK && ends(55) == 1);

    /* A send that ran to its own bound has waited: the next follows at once. */
    answer(57, EFS_ERR_BUSY);
    pthread_mutex_lock(&rpc_mu); files[57].slow = 1; pthread_mutex_unlock(&rpc_mu);
    append_owed_settle(owe(57, 57), 0);
    reaches(57, 20);
    answer(57, EFS_OK);
    assert(wait_ms(57, 5000) == EFS_OK && ends(57) == 1);

    /* Destroy: the worker is joined out of its pause (else this test runs into
     * its bound); what is owed is not ended (never ACKed) and none starts again. */
    m = pauses_now();
    answer(40, EFS_ERR_BUSY);
    append_owed_settle(owe(40, 40), 0);
    reaches(40, 1);
    paused(m + 1);
    usleep(50000);
    append_abandon_stop();
    int before40 = calls(40);
    usleep(150000);
    assert(calls(40) == before40 && !ends(40) && append_abandon_owed(40) && !g_owed.started);
    answer(41, EFS_OK);
    append_owed_settle(owe(41, 41), 0);
    assert(!g_owed.started && append_abandon_owed(41) && !ends(41));
    puts("owed abandon: file hold, identity held to a verdict, resent otherwise, no starvation, waiters, fence, full window, pace and its wakes, stop PASS");
    return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-k191-owed-') as d:
    p = Path(d) / 't.c'
    p.write_text(code)
    cmd = shlex.split(os.environ.get('CC', 'cc')) + [
        '-std=gnu11', '-D_GNU_SOURCE', '-DEFS_WAIT_B_MS=300', '-Wall', '-Wextra', '-Werror', '-pthread',
        '-I' + str(root / 'include'), '-I' + str(root / 'src/client'), str(p),
        str(root / 'src/client/progress.c'), '-o', str(p.with_suffix(''))]
    cmd += cflags() + shlex.split(os.environ.get('EXTRA_CFLAGS', ''))
    subprocess.run(cmd, check=True)
    subprocess.run(wrap() + [str(p.with_suffix(''))], check=True, timeout=timeout(60))
