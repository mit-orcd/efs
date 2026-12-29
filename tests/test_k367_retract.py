#!/usr/bin/env python3
"""K367: a real Raft core ends a leadership or drops a peer, and the host side then has no heartbeat probe to send.

Three cores (src/raft/raft.c) wired to the production host_beat_* functions exactly as attach_replica wires them.
Nothing publishes between the event and the check, so only the retraction can empty the probes. A probe left behind
keeps followers from electing for up to HOST_UNRESPONSIVE_TICKS. The same cell is then built against mutants that skip
a retraction and must fail on each. Needs libefs.a.
"""
from sanitize_env import libefs  # K416: the libefs.a this harness links
from pathlib import Path
import os, re, shlex, subprocess, tempfile
import csrc
from sanitize_env import cflags, wrap, timeout
root = Path(__file__).resolve().parents[1]
s = csrc.module('raft_host')
core = (root / 'src/raft/raft.c').read_text()
assert 'cfg.retract = host_beat_retract;' in s and 'cfg.net = h;' in s, 'attach_replica no longer wires the retraction'
# the snap-cut units set cfg.snap_barrier themselves and the core takes NULL as no barrier: only this sees it go
assert 'cfg.snap_barrier = host_snap_barrier;' in s, 'attach_replica no longer wires the snapshot barrier'


def fn(name):
    a = next(s.index(x) for x in (f'static void {name}(', f'static int {name}(') if x in s)
    return s[a:s.index('\n}', a) + 2] + '\n'


def struct(name):
    a = s.index('struct ' + name + ' {')
    return s[a:s.index('\n};', a) + 3] + '\n'


both = (root / 'src/server/read_proof_host.h').read_text() + s
defines = ''.join(re.search(rf'^#define {n}\s.*$', both, re.M).group() + '\n' for n in
                  ('HOST_TICK_US', 'HOST_HB_TICKS', 'HOST_ELECT_BASE', 'HOST_UNRESPONSIVE_TICKS', 'HOST_BEAT_US',
                   'HOST_OUTBOX_MAX'))
driver = r'''
#define _GNU_SOURCE
#include "efs/raft.h"
#include "efs/raft_frame.h"
#include "efs/wire.h"
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define HOST_NGROUPS 2
''' + defines + r'''
static uint64_t now_stub = 1000000;
#define efs_batch_obs_now_us() now_stub
static int raft_obs_on(void) { return 0; }
#define efs_telemetry_log(...) ((void)0)
''' + struct('host_outbox_item') + struct('host_outbox') + r'''
struct efs_raft_host {
    struct { int hosted; struct efs_raft *r; } g[HOST_NGROUPS];
    struct host_outbox tx[EFS_RAFT_MAX_PEERS];
    pthread_mutex_t outbox_mu;
    uint64_t pump_progress_us, pump_gap_max_us;
};
''' + fn('host_beat_publish') + fn('host_beat_retract') + fn('host_beat_progress') + fn('host_beat_take') + r'''
#define CHECK(c) do { if (!(c)) { fprintf(stderr, "setup failed line %d: %s\n", __LINE__, #c); exit(2); } } while (0)
static struct efs_raft_host H[3];
static int gi;
static struct efs_raft *R(int i) { return H[i].g[gi].r; }
static int deliver(void *net, const struct efs_raft_msg *m) { (void)net; return efs_raft_recv(R(m->to), m); }
static int apply(void *app, uint64_t index, uint64_t term, const uint8_t *cmd, uint32_t clen)
{ (void)app; (void)index; (void)term; (void)cmd; (void)clen; return EFS_OK; }
/* Probes the sender threads would put on the wire now, for every peer of the leader. */
static int probes(void)
{
    int total = 0;
    now_stub += HOST_BEAT_US;
    for (int peer = 0; peer < EFS_RAFT_MAX_PEERS; peer++) {
        uint8_t *b[HOST_NGROUPS];
        uint32_t len[HOST_NGROUPS];
        pthread_mutex_lock(&H[0].outbox_mu);
        int n = host_beat_take(&H[0], &H[0].tx[peer], b, len, HOST_NGROUPS, now_stub);
        pthread_mutex_unlock(&H[0].outbox_mu);
        for (int i = 0; i < n; i++)
            free(b[i]);
        total += n;
    }
    return total;
}
int main(int argc, char **argv)
{
    CHECK(argc == 2);
    gi = efs_raft_frame_group(EFS_RAFT_GROUP_SHARD);
    CHECK(gi >= 0);
    for (int i = 0; i < 3; i++) {
        struct efs_raft_store *st = efs_raft_mem_create();
        struct efs_raft_cfg cfg = {0};
        pthread_mutex_init(&H[i].outbox_mu, NULL);
        cfg.n = 3; cfg.voters = 7; cfg.id = i; cfg.boot_id = 1; cfg.group = EFS_RAFT_GROUP_SHARD;
        cfg.store = st; cfg.store_ctx = st; cfg.apply = apply;
        cfg.election_ticks = 4 + i * 4; cfg.heartbeat_ticks = 1;
        cfg.send = deliver; cfg.net = &H[i]; cfg.retract = host_beat_retract;
        H[i].g[gi].hosted = 1;
        H[i].g[gi].r = efs_raft_new(&cfg);
        CHECK(R(i));
    }
    for (int t = 0; t < 40 && efs_raft_role(R(0)) != EFS_RAFT_LEADER; t++)
        CHECK(efs_raft_tick(R(0)) == EFS_OK);
    CHECK(efs_raft_role(R(0)) == EFS_RAFT_LEADER);
    CHECK(efs_raft_tick(R(0)) == EFS_OK);
    host_beat_progress(&H[0]);
    host_beat_publish(&H[0]);
    CHECK(probes() == 2); /* armed: one per follower */
    if (!strcmp(argv[1], "step-down")) {
        CHECK(efs_raft_step_down(R(0)) == EFS_OK);
    } else if (!strcmp(argv[1], "newer-term")) {
        struct efs_raft_msg m = {0};
        m.type = EFS_RAFT_MSG_AE_REP; m.group = EFS_RAFT_GROUP_SHARD; m.from = 1; m.to = 0;
        m.term = efs_raft_term(R(0)) + 1; m.boot_id = 1;
        CHECK(efs_raft_recv(R(0), &m) == EFS_OK);
        CHECK(efs_raft_role(R(0)) == EFS_RAFT_FOLLOWER);
    } else {
        CHECK(!strcmp(argv[1], "peer-removed"));
        for (int t = 0; t < 40 && (efs_raft_voters(R(0)) != 3 || efs_raft_joint(R(0))); t++) {
            efs_raft_change(R(0), 3);
            CHECK(efs_raft_tick(R(0)) == EFS_OK);
        }
        CHECK(efs_raft_voters(R(0)) == 3 && !efs_raft_joint(R(0)) && efs_raft_role(R(0)) == EFS_RAFT_LEADER);
    }
    int left = probes();
    if (left)
        fprintf(stderr, "%s: %d probe(s) still queued\n", argv[1], left);
    return left != 0;
}
'''
CASES = ('step-down', 'newer-term', 'peer-removed')


def mutate(text, old, new, count):
    assert text.count(old) == count, ('mutation point moved', old)
    return text.replace(old, new)


# name -> (raft.c, driver, the cases that must then fail)
MUTANTS = {
    'leaving leadership does not retract': (mutate(core, '        beat_retract(r);\n    r->role', '        (void)0;\n    r->role', 1),
                                            driver, ('step-down', 'newer-term')),
    'peer-set change does not retract': (mutate(core, 'beat_retract(r); /* K367: the peer set', '(void)0; /* K367: the peer set', 2),
                                         driver, ('peer-removed',)),
    'host hook does nothing': (core, mutate(driver, 'h->tx[peer].beat_on[gi] = 0;', ';', 1), CASES),
}

with tempfile.TemporaryDirectory() as d:
    def build(name, raft_c, main_c):
        src, rc, exe = Path(d) / f'{name}.c', Path(d) / f'{name}_raft.c', Path(d) / name
        src.write_text(main_c)
        rc.write_text(raft_c)
        subprocess.run(shlex.split(os.environ.get('CC', 'cc')) + ['-std=gnu11', '-O1', '-g', '-pthread', f'-I{root}/include',
                       f'-I{root}/src/raft', f'-I{root}/src/common'] + cflags() + [str(src), str(rc), libefs(),
                       '-lm', '-ldl', '-o', str(exe)], check=True)
        return exe

    def run(exe, case):
        return subprocess.run(wrap() + [str(exe), case], timeout=timeout(30), capture_output=True, text=True)

    exe = build('clean', core, driver)
    for case in CASES:
        got = run(exe, case)
        assert got.returncode == 0, (case, got.returncode, got.stderr)
    for i, (name, (raft_c, main_c, red)) in enumerate(MUTANTS.items()):
        exe = build(f'mutant{i}', raft_c, main_c)
        for case in red:
            got = run(exe, case)
            assert got.returncode == 1 and 'still queued' in got.stderr, (name, case, got.returncode, got.stderr)
            print(f'red as expected: {name}: {got.stderr.strip()}')
print('PASS k367 retract: step-down, newer term and peer removal leave no probe')
