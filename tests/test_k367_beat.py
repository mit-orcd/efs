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
                  ('HOST_TICK_US', 'HOST_HB_TICKS', 'HOST_ELECT_BASE', 'HOST_BEAT_US', 'HOST_BEAT_STALL_US', 'HOST_OUTBOX_MAX'))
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
struct efs_raft_host {
    struct { int hosted; struct efs_raft *r; } g[HOST_NGROUPS];
    struct host_outbox tx[EFS_RAFT_MAX_PEERS];
    pthread_mutex_t mu, outbox_mu;
    uint64_t pump_progress_us, pump_gap_max_us;
};
''' + fn('host_beat_publish') + fn('host_beat_retract') + fn('host_beat_progress') + fn('host_beat_take') + r'''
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
    for (int i = 0; i < HOST_NGROUPS; i++) { h.g[i].hosted = 1; h.g[i].r = (void *)&h; }
    host_beat_publish(&h);
    assert(take(1) == 0);                  /* pump not in a pass: its own heartbeat covers it */
    host_beat_progress(&h);
    assert(take(1) == 2 && take(1) == 0);  /* one per group per interval */
    step(HOST_BEAT_US);
    assert(take(1) == 2);
    step(HOST_BEAT_STALL_US);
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
    puts("PASS k367 beat publish/take/retract");
    return 0;
}
'''
with tempfile.TemporaryDirectory() as d:
    src, exe = Path(d) / 't.c', Path(d) / 't'
    src.write_text(code)
    subprocess.run(shlex.split(os.environ.get('CC', 'cc')) + ['-std=c11', '-O1', '-g', '-pthread', f'-I{root}/include']
                   + cflags() + [str(src), '-o', str(exe)], check=True)
    subprocess.run(wrap() + [str(exe)], check=True, timeout=timeout(30))
