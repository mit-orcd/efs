#!/usr/bin/env python3
"""K160: a request thread must not read a hosted slot's replica pointer before `hosted` publishes it.

attach_replica stores `g->r` under the host mutex and then publishes it with a RELEASE store of `hosted`. host_hosts (and the two
voter lookups in host_fwd_leader_pick / host_peer_hosts) run on request threads without that mutex. This compiles the production text
of host_hosts, group_slot, host_group_incompatible and host_slot_raft with -fsanitize=thread, runs a reader over 256 slots while a
second thread attaches them the way attach_replica does, and requires: the production text reports nothing; the pre-fix read
(`s->r` bare, kept here as the mutant) is reported. A scoped source check requires that the lock-free functions read no slot `r` or `hosted` bare again."""
import os, re, shlex, subprocess, sys, tempfile
from pathlib import Path
root = Path(__file__).resolve().parents[1]
text = (root / 'src/server/raft_host.c').read_text()


def fn(sig):
    i = text.index(sig)
    return text[i:text.index('\n}', i) + 2]


funcs = '\n'.join(fn(s) for s in ('static struct host_group *group_slot(', 'static int host_group_incompatible(',
                                  'static struct efs_raft *host_slot_raft(', 'static int host_hosts('))
assert 'host_slot_raft(s)' in funcs
# no request-thread lookup of the replica may read the slot pointer bare: `s && s->r` was the pre-fix pattern
# Source check, scoped to the functions that read a slot's `r` or `hosted` without h->mu (request, GC and decode threads): after the
# h->mu critical sections are removed, no spelling of a bare slot read may remain (`s && s->r`, `g->r`, `h->g[i].r`, `s ? s->r : ..`,
# `g->hosted` outside an __atomic_load_n). The reads that hold mu (the pump, status, the membership thread) are not in the list.
SLOT = r'(?:\b[sg]|\bdg|\bg2|\bh->g\[[^\]]+\])'
BARE_R = re.compile(SLOT + r'\s*(?:->|\.)\s*r\b')
BARE_HOSTED = re.compile(r'(?<!&)' + SLOT + r'\s*(?:->|\.)\s*hosted\b')
LOCKFREE = ('static int host_hosts(', 'static struct efs_raft *group_raft(', 'static int host_fwd_leader_pick(',
            'static int host_peer_hosts(', 'static int host_pick_peer_from(', 'static int host_pick_peer(',
            'static int host_pick_probe(', 'static void host_stored_decode_error(', 'static int host_gc_expiry_groups(',
            'static void *host_gc_thread(')
for sig in LOCKFREE:
    body = fn(sig)
    body = re.sub(r'pthread_mutex_lock\(&h->mu\).*?pthread_mutex_unlock\(&h->mu\)', '', body, flags=re.S)
    for rx, what in ((BARE_R, 'r'), (BARE_HOSTED, 'hosted')):
        m = rx.search(body)
        assert not m, f'{sig.strip()} reads a slot `{what}` without mu and without the acquire on hosted: {m and m.group(0)!r}'
mutant = funcs.replace('struct efs_raft *r = host_slot_raft(s);', 'struct efs_raft *r = s ? s->r : NULL;')
assert mutant != funcs
C = r'''
#include <pthread.h>
#include <stdint.h>
#include <stdlib.h>
#define HOST_NGROUPS 256
struct efs_raft { uint32_t app_old; };
struct host_group { uint8_t group; int hosted, retired, incompatible, damaged_row; struct efs_raft *r; };
struct efs_raft_host { int raft_id; struct host_group g[HOST_NGROUPS]; };
static uint32_t efs_raft_voters(const struct efs_raft *r) { return r ? __atomic_load_n(&r->app_old, __ATOMIC_ACQUIRE) : 0; }
static int hosts_group(int id, uint32_t voters) { return (voters >> id) & 1; }
''' + '%s' + r'''
static struct efs_raft_host H;
static void *attacher(void *a)   /* attach_replica: r under the host mutex, then hosted with RELEASE */
{
    (void)a;
    for (int i = 0; i < HOST_NGROUPS; i++) {
        struct efs_raft *p = calloc(1, sizeof(*p));
        p->app_old = 7;
        H.g[i].r = p;
        __atomic_store_n(&H.g[i].hosted, 1, __ATOMIC_RELEASE);
    }
    return NULL;
}
int main(void)
{
    pthread_t t; int n = 0;
    for (int i = 0; i < HOST_NGROUPS; i++) H.g[i].group = (uint8_t)i;
    pthread_create(&t, NULL, attacher, NULL);
    for (int k = 0; k < 2000; k++)
        for (int i = 0; i < HOST_NGROUPS; i++) n += host_hosts(&H, (uint8_t)i);
    pthread_join(t, NULL);
    return n < 0;
}
'''


def run(src, d, name):
    p = d / (name + '.c')
    p.write_text(C % src)
    cc = shlex.split(os.environ.get('CC', 'cc')) + ['-std=gnu11', '-O1', '-g', '-pthread', '-fsanitize=thread', '-Wno-unused-function']
    b = subprocess.run(cc + [str(p), '-o', str(d / name)], capture_output=True, text=True)
    if b.returncode:
        return None
    r = subprocess.run([str(d / name)], capture_output=True, text=True, env=dict(os.environ, TSAN_OPTIONS='exitcode=66 report_signal_unsafe=0'))
    return r.returncode, 'ThreadSanitizer: data race' in r.stderr


with tempfile.TemporaryDirectory(prefix='efs-k160-') as d:
    d = Path(d)
    good, bad = run(funcs, d, 'good'), run(mutant, d, 'mutant')
    if good is None or bad is None:   # W138 (the gate's rule, as tests/test_apply_ring.py): it runs or fails, it never skips
        raise SystemExit('K160 hosted slot: FAIL, the ThreadSanitizer program did not build or run (runtime missing? this gate runs or fails, it never skips)')
    assert good == (0, False), f'production text reports a race: {good}'
    assert bad[1], f'the pre-fix bare read is not reported: {bad}'
print('K160 hosted slot: production host_hosts clean under TSan; the bare pre-fix read is reported PASS')
