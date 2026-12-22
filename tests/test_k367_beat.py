#!/usr/bin/env python3
"""K367: the production publish / retract / take path of the heartbeat probe, raced under the harness sanitizer."""
from pathlib import Path
import os, re, shlex, subprocess, tempfile
import csrc
from sanitize_env import cflags, wrap, timeout
root = Path(__file__).resolve().parents[1]
s = csrc.module('raft_host')
core = (root / 'src/raft/raft.c').read_text()

# A role write outside these three would leave a published probe behind.
assert sorted(re.findall(r'r->role\s*=\s*(\w+)', core)) == [
    'EFS_RAFT_CANDIDATE', 'EFS_RAFT_FOLLOWER', 'EFS_RAFT_LEADER'], 'new role write in raft.c'


def fn(name):
    a = next(s.index(x) for x in (f'static void {name}(', f'static int {name}(') if x in s)
    return s[a:s.index('\n}', a) + 2]


def struct(name):
    a = s.index('struct ' + name + ' {')
    return s[a:s.index('\n};', a) + 3]


both = (root / 'src/server/read_proof_host.h').read_text() + s
defines = ''.join(re.search(rf'^#define {n}\s.*$', both, re.M).group() + '\n' for n in
                  ('HOST_TICK_US', 'HOST_HB_TICKS', 'HOST_ELECT_BASE', 'HOST_UNRESPONSIVE_TICKS', 'HOST_BEAT_US',
                   'HOST_OUTBOX_MAX', 'HOST_INBOX_MAX'))
code = r'''
#define _GNU_SOURCE
#include "efs/raft.h"
#include "efs/raft_frame.h"
#include "efs/wire.h"
#include <assert.h>
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define HOST_NGROUPS 2
''' + defines + r'''
static uint64_t now_stub = 1000000;
#define efs_batch_obs_now_us() __atomic_load_n(&now_stub, __ATOMIC_RELAXED)
static int raft_obs_on(void) { return 0; }
#define efs_telemetry_log(...) ((void)0)
static int leading = 1;
int efs_raft_beat(struct efs_raft *r, int to, struct efs_raft_msg *m)
{ (void)r; if (!leading || !to || to > 2) return 0; memset(m, 0, sizeof(*m)); m->to = to; return 1; }
int efs_wire_raft_encode(const struct efs_raft_msg *m, uint8_t *b, uint32_t cap, uint32_t *len)
{ memset(b, 0, cap); b[11] = (uint8_t)m->to; *len = cap; return EFS_OK; }
''' + struct('host_outbox_item') + '\n' + struct('host_outbox') + r'''
struct host_inbox_item { uint8_t *buf; uint32_t len; };
struct efs_raft_host {
    struct host_inbox_item inbox[HOST_INBOX_MAX];
    int inbox_n;
    struct { int hosted; struct efs_raft *r; } g[HOST_NGROUPS];
    struct host_outbox tx[EFS_RAFT_MAX_PEERS];
    pthread_mutex_t mu, outbox_mu;
    uint64_t pump_progress_us, pump_gap_max_us;
};
''' + fn('host_beat_publish') + fn('host_beat_retract') + fn('host_beat_progress') + fn('host_beat_take') + fn('host_inbox_coalesce') + r'''
static struct efs_raft_host h;
static int take(int peer)
{
    uint8_t *b[8]; uint32_t len[8];
    pthread_mutex_lock(&h.outbox_mu);
    int n = host_beat_take(&h, &h.tx[peer], b, len, 8, efs_batch_obs_now_us());
    pthread_mutex_unlock(&h.outbox_mu);
    for (int i = 0; i < n; i++) { assert(len[i] == EFS_WIRE_RAFT_HDR_LEN && b[i][11] == peer); free(b[i]); }
    return n;
}
static void step(uint64_t us) { __atomic_add_fetch(&now_stub, us, __ATOMIC_RELAXED); }
/* A frame as it sits on the wire: type, group, commit-probe mark, sender, term, read context. */
static void frame(uint8_t *b, int type, int group, int mark, int from, int term, int ctx)
{
    memset(b, 0, EFS_WIRE_RAFT_HDR_LEN);
    b[0] = (uint8_t)type; b[1] = (uint8_t)group; b[2] = (uint8_t)mark;
    b[7] = (uint8_t)from; b[19] = (uint8_t)term; b[35] = (uint8_t)ctx;
}
static uint8_t store[HOST_INBOX_MAX][EFS_WIRE_RAFT_HDR_LEN];
static int deliver(const uint8_t *p, uint32_t n)
{
    if (host_inbox_coalesce(&h, p, n))
        return 1;
    if (h.inbox_n == HOST_INBOX_MAX)
        return 0;
    memcpy(store[h.inbox_n], p, EFS_WIRE_RAFT_HDR_LEN);
    h.inbox[h.inbox_n] = (struct host_inbox_item){ .buf = store[h.inbox_n], .len = n };
    h.inbox_n++;
    return 1;
}
static void inbox_cell(void)
{
    uint8_t p[EFS_WIRE_RAFT_HDR_LEN], full[EFS_WIRE_RAFT_HDR_LEN];
    /* A stalled follower: a hundred probes per group and peer take one slot each. */
    for (int i = 0; i < 100; i++)
        for (int g = 1; g <= 2; g++)
            for (int from = 1; from <= 2; from++) {
                frame(p, EFS_RAFT_MSG_AE_REQ, g, 1, from, 5, 0);
                assert(deliver(p, sizeof(p)));
            }
    assert(h.inbox_n == 4);
    /* Fill with real replies, then: the duplicate costs nothing and touches no queued frame. */
    frame(full, EFS_RAFT_MSG_AE_REP, 1, 0, 1, 5, 0);
    while (h.inbox_n < HOST_INBOX_MAX)
        assert(deliver(full, sizeof(full)));
    frame(p, EFS_RAFT_MSG_AE_REQ, 1, 1, 1, 5, 0);
    p[67] = 9;                             /* a newer commit */
    assert(host_inbox_coalesce(&h, p, sizeof(p)) && h.inbox[0].buf[67] == 9);   /* K427: the slot holds the newer commit */
    h.inbox[0].buf[67] = 0;
    {   /* K427: second-acker probe (prev=E, commit=E) must not be dropped for the queued capped one (prev=E-1, commit=E) */
        uint8_t q[EFS_WIRE_RAFT_HDR_LEN];
        frame(q, EFS_RAFT_MSG_AE_REQ, 1, 1, 1, 5, 0);
        q[51] = 4; q[67] = 5; memcpy(h.inbox[0].buf, q, sizeof(q));
        q[51] = 5;
        assert(host_inbox_coalesce(&h, q, sizeof(q)) && h.inbox[0].buf[51] == 5 && h.inbox[0].buf[67] == 5);
        q[51] = 3;                                              /* weaker prefix: dropped, queued frame stays */
        assert(host_inbox_coalesce(&h, q, sizeof(q)) && h.inbox[0].buf[51] == 5);
        q[51] = 6; q[67] = 4;                                   /* longer prefix, lower commit: both must stay queued */
        assert(!host_inbox_coalesce(&h, q, sizeof(q)) && h.inbox[0].buf[51] == 5 && h.inbox[0].buf[67] == 5);
        frame(q, EFS_RAFT_MSG_AE_REQ, 1, 1, 1, 5, 0);
        memcpy(h.inbox[0].buf, q, sizeof(q));
        p[67] = 0;
    }
    for (int i = 4; i < HOST_INBOX_MAX; i++)
        assert(!memcmp(h.inbox[i].buf, full, sizeof(full)));
    assert(!host_inbox_coalesce(&h, full, sizeof(full)));          /* a real reply is never merged */
    assert(!host_inbox_coalesce(&h, p, sizeof(p) + 12));           /* nor entries */
    frame(p, EFS_RAFT_MSG_AE_REQ, 1, 1, 1, 6, 0);
    assert(!host_inbox_coalesce(&h, p, sizeof(p)));                /* nor another term */
    frame(p, EFS_RAFT_MSG_AE_REQ, 1, 1, 1, 5, 3);
    assert(!host_inbox_coalesce(&h, p, sizeof(p)));                /* nor a read round */
    h.inbox_n = 0;
}
static void *pump(void *arg)
{
    (void)arg;
    for (int i = 0; i < 20000; i++) {
        pthread_mutex_lock(&h.mu);
        host_beat_progress(&h);
        host_beat_publish(&h);
        if (i % 7 == 0)
            host_beat_retract(&h, EFS_RAFT_GROUP_SHARD);
        pthread_mutex_unlock(&h.mu);
        if (i % 3 == 0)
            __atomic_store_n(&h.pump_progress_us, 0, __ATOMIC_RELEASE);
        step(HOST_BEAT_US);
    }
    return NULL;
}
static void *sender(void *arg)
{
    for (int i = 0; i < 20000; i++) take((int)(intptr_t)arg);
    return NULL;
}
int main(void)
{
    pthread_mutex_init(&h.mu, NULL);
    pthread_mutex_init(&h.outbox_mu, NULL);
    inbox_cell();
    for (int i = 0; i < HOST_NGROUPS; i++) { h.g[i].hosted = 1; h.g[i].r = (void *)&h; }
    host_beat_publish(&h);
    assert(take(1) == 0);                  /* pump not in a pass: its own heartbeat covers it */
    host_beat_progress(&h);
    assert(take(1) == 2 && take(1) == 0);  /* one per group per interval */
    step(HOST_BEAT_US);
    assert(take(1) == 2);
    step((uint64_t)HOST_UNRESPONSIVE_TICKS * HOST_TICK_US);
    assert(take(1) == 0);                  /* a stuck pump stops being covered */
    host_beat_progress(&h);
    assert(take(1) == 2);
    step(HOST_BEAT_US);
    host_beat_retract(&h, EFS_RAFT_GROUP_SHARD);
    assert(take(1) == 1);
    step(HOST_BEAT_US);
    leading = 0;                           /* publish after a step-down clears the rest */
    host_beat_publish(&h);
    assert(take(1) == 0 && take(2) == 0);
    leading = 1;
    pthread_t p, a, b;
    pthread_create(&p, NULL, pump, NULL);
    pthread_create(&a, NULL, sender, (void *)(intptr_t)1);
    pthread_create(&b, NULL, sender, (void *)(intptr_t)2);
    pthread_join(p, NULL); pthread_join(a, NULL); pthread_join(b, NULL);
    puts("PASS k367 beat publish/take/retract, inbox slot");
    return 0;
}
'''
with tempfile.TemporaryDirectory() as d:
    src, exe = Path(d) / 't.c', Path(d) / 't'
    src.write_text(code)
    subprocess.run(shlex.split(os.environ.get('CC', 'cc')) + ['-std=c11', '-O1', '-g', '-pthread', f'-I{root}/include']
                   + cflags() + [str(src), '-o', str(exe)], check=True)
    subprocess.run(wrap() + [str(exe)], check=True, timeout=timeout(30))
