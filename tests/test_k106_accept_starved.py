#!/usr/bin/env python3
"""K106: a leader whose listener cannot take a new connection gives leadership to a follower that can take over.

Three loopback members (no mount); member 3 leads both groups and its accept() answers EMFILE while a flag file exists (an
LD_PRELOAD shim, as scripts/evidence/k106/emfile.py). A refused connection raises the member's accept-starved flag
(efsd.c); the Raft pump then hands each group it leads to a follower that answered the last round and is caught up
(efs_raft_transfer), else keeps leading and says so once.
 followers_down  members 1 and 2 stopped (SIGSTOP): member 3 stays leader of both groups, one `no follower can take over`
                 line per group, no hand-over; members resumed, the flag cleared: it never handed over (the resumed members' own
                 election timers may move leadership; that is not a step-down of ours);
 handover        a refused connection: both groups move to member 1 or 2 within 20 s (the election time), nobody is dialing it (the status port is refused too, so low_capacity=2 shows only in the log lines); the flag file removed: it clears by itself
                 (the listener's poll probe finds a descriptor), low_capacity returns to 0, and an operator transfer back to
                 member 3 succeeds, so it campaigns and leads again with no restart;
 toggle          the flag file toggles 100 times a second for 10 s under a stream of dials: at most one hand-over per group
                 (member 3 is not leader again while toggling), the terms rise by at most 2, both groups keep a leader.
Usage: test_k106_accept_starved.py followers_down|handover|toggle (one scenario each; no argument runs all). make test-long.
Needs a Linux host and cc (the shim); a shared host runs it under EFS_EVIDENCE_PORTS."""
import os, re, signal, socket, subprocess, sys, tempfile, threading, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import k33_daemons as k  # noqa: E402

SHIM = r'''#define _GNU_SOURCE
#include <dlfcn.h>
#include <errno.h>
#include <stdlib.h>
#include <sys/socket.h>
#include <unistd.h>
int accept(int s, struct sockaddr *a, socklen_t *l) {
    const char *f = getenv("K106_NOACCEPT");
    if (f && !access(f, F_OK)) { errno = EMFILE; return -1; }
    int (*real)(int, struct sockaddr *, socklen_t *) =
        (int (*)(int, struct sockaddr *, socklen_t *))dlsym(RTLD_NEXT, "accept");
    return real(s, a, l);
}
'''
if sys.platform != 'linux':
    print('K106 accept starved: NOTRUN (Linux only)')
    sys.exit(0)
for b in (k.EFSD, k.MGMT):
    if not b.exists():
        sys.exit(f'{b} missing: run make first')
which = sys.argv[1:] or ['followers_down', 'handover', 'toggle']

work = Path(tempfile.mkdtemp(prefix='efs-k106-starved-', dir=os.environ.get('TMPDIR')))
(work / 'noaccept.c').write_text(SHIM)
subprocess.run(['cc', '-shared', '-fPIC', '-O1', '-o', str(work / 'noaccept.so'), str(work / 'noaccept.c'), '-ldl'], check=True)
flag = work / 'noaccept'
env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
env.setdefault('EFS_TRANSPORT', 'tcp')
c = k.Cluster(work, 'c', (1, 2, 3), env)
ok = False


def poke(n=1, hold=0.0):
    """n connections to member 3: TCP completes in the backlog, accept() is called and refused."""
    socks = []
    for _ in range(n):
        s = socket.socket()
        s.settimeout(2)
        s.connect(('127.0.0.1', c.ports[3]))
        socks.append(s)
    time.sleep(hold)
    for s in socks:
        s.close()


def raft_status(i):
    rc, out = k.mgmt(c.env, 'raft-status', c.ep(i))
    assert rc == 0, out
    return {int(g): (role, int(term), int(lc)) for g, role, term, lc in re.findall(
        r'group (\d+) hosted=1 role=(\w+) leader=-?\d+ term=(\d+) .*?low_capacity=(\d+)', out)}


def log3(pat):
    return len(re.findall(pat, c.last_run(3)))


def wait(cond, what, timeout=20):
    end = time.time() + timeout * k.SLOW
    while time.time() < end:
        v = cond()
        if v:
            return v
        time.sleep(0.1)
    raise AssertionError(f'{what} did not happen in {timeout} s\n' + c.last_run(3)[-2500:])


def leaders():
    """{group: leader node id} as member 1 or 2 sees it (`efs-mgmt status` needs every member to answer, member 3 may refuse)."""
    rc, out = k.mgmt(c.env, 'raft-status', c.ep(1))
    assert rc == 0, out
    return {int(g): int(n) for g, n in re.findall(r' group(\d+)=node(\d+)', out) if int(n)}


try:
    for i in (1, 2, 3):
        c.start(i, join=None if i == 1 else 1, quota='4G',
                extra_env={'LD_PRELOAD': str(work / 'noaccept.so'), 'K106_NOACCEPT': str(flag)} if i == 3 else None)
        if i == 3:
            c.wait_voters((1, 2, 3), lambda i, v: len(v) >= 2 and all(sv and m == 7 for sv, m in v.values()), timeout=120)
    nid3 = c.node_id(3)
    for s in which:
        flag.unlink(missing_ok=True)
        k.place_leaders(c, 3)
        if s == 'followers_down':
            for i in (1, 2):
                c.procs[i].send_signal(signal.SIGSTOP)
            handed0, nofol0 = log3(r'leadership handed'), log3(r'no follower can take over')
            time.sleep(6)  # longer than the 2 heartbeat intervals a transfer target must have answered within
            try:
                flag.touch()
                poke(3, 0.2)
                wait(lambda: log3(r'accept-starved: no follower can take over') - nofol0 >= 2, 'the no-follower lines')
                time.sleep(2)
                assert log3(r'leadership handed') == handed0, 'it stepped down with no follower able to take over'
                assert log3(r'no follower can take over') - nofol0 == 2, 'said once per group'
            finally:
                flag.unlink(missing_ok=True)
                try:  # cleared first: resumed followers answer at once and would take a hand-over of a still-starved leader
                    wait(lambda: log3(r'accept-starved: cleared') >= 1, 'the flag clearing', timeout=10)
                finally:
                    for i in (1, 2):
                        c.procs[i].send_signal(signal.SIGCONT)
            assert log3(r'leadership handed') == handed0 and len(leaders()) == 2, leaders()  # resumed members may re-elect: not ours
        elif s == 'handover':
            h0 = log3(r'leadership handed to member')
            t0 = time.time()
            flag.touch()
            poke(3, 0.3)
            wait(lambda: nid3 not in leaders().values(), 'the hand-over')
            took = time.time() - t0
            assert log3(r'leadership handed to member') - h0 == 2, 'one hand-over per group'
            flag.unlink()  # nobody dials member 3 from here on
            wait(lambda: log3(r'accept-starved: cleared') >= 1, 'the flag clearing without traffic', timeout=5)
            wait(lambda: {v[2] for v in raft_status(3).values()} == {0}, 'low_capacity back to 0', timeout=5)
            for g in (0, 2):
                lead = leaders()[g]
                by = {c.node_id(i): i for i in c.ports}
                rc, out = k.mgmt(c.env, 'raft-step-down', c.ep(by[lead]), str(g), str(c.node_id(3)))
                assert rc == 0, out
            wait(lambda: set(leaders().values()) == {nid3}, 'member 3 leading again with no restart')
            print(f'K106 accept starved: handed over in {took:.1f} s, cleared without traffic, led again PASS', flush=True)
        elif s == 'toggle':
            before = {g: v[1] for g, v in raft_status(1).items()}
            handed0 = log3(r'leadership handed to member')
            stop = threading.Event()

            def dial():
                while not stop.is_set():
                    try:
                        poke(1)
                    except OSError:
                        pass
            ts = [threading.Thread(target=dial) for _ in range(4)]
            [t.start() for t in ts]
            end = time.time() + 10
            while time.time() < end:
                flag.touch()
                time.sleep(0.005)
                flag.unlink(missing_ok=True)
                time.sleep(0.005)
            stop.set()
            [t.join() for t in ts]
            flag.unlink(missing_ok=True)
            wait(lambda: len(leaders()) == 2, 'both groups with a leader')
            nid3 = c.node_id(3)
            after = {g: v[1] for g, v in raft_status(1).items()}
            handed = log3(r'leadership handed to member') - handed0
            assert handed <= 2, f'{handed} hand-overs for 2 groups'
            for g in before:
                assert after[g] - before[g] <= 2, ('term churn', before, after)
            print(f'K106 accept starved: toggling 100 Hz for 10 s: {handed} hand-overs, terms {before} -> {after} PASS', flush=True)
    ok = True
finally:
    flag.unlink(missing_ok=True)
    for p in c.procs.values():
        if p.poll() is None:
            p.send_signal(signal.SIGCONT)
    c.stop_all()
    if ok and not os.environ.get('K106_KEEP'):
        subprocess.run(['rm', '-rf', str(work)])
    else:
        print('kept', work)
print('K106 accept starved: ' + ' '.join(which) + (' PASS' if ok else ' FAIL'))
sys.exit(0 if ok else 1)
