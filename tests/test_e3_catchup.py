#!/usr/bin/env python3
"""E3 member catch-up on a loopback cluster with per-node stops.

Usage: test_e3_catchup.py [MEMBERS]   (3, 4 or 5; default 3). NOTRUN without FUSE.

A cluster of MEMBERS private daemons (loopback, free ports) and one mount on a surviving member. Rounds, one member
at a time: the group-0 leader, the group-2 leader (when another member), then every other member, each stopped with
SIGTERM, and last the then group-0 leader with SIGKILL. In each round three writers create files (payload, fsync,
close; acknowledged names recorded) across the whole round:

  1. the victim stops; if it led a group, a new leader (higher term, not the victim) must appear (TURNOVER_S);
  2. the writers keep going while it is down (DOWN_S), then it restarts from its store;
  3. while it catches up, a probe mount on the returning member reads the newest acknowledged files: every read
     must return the exact bytes or a documented transient error, never ENOENT or other bytes (spurious readiness);
  4. the returning member's applied index must reach the leader's commit seen at its restart (CATCHUP_S);
  5. the writers stop; `assert_replicas_identical` (one applied index on every hosting member, equal digests per
     key kind, as tests/test_k136_replica_digest.py) must hold for group 0 and group 2;
  6. exactly one LEADER per group, all hosting members agree on leader and term (no stale leader);
  7. every acknowledged file reads back exact through the survivor mount and the returning member's mount.
At the end every acknowledged file of every round is verified again on a fresh mount at the seed.
Client errors: none are tolerated in a SIGTERM round (the E3 gate's rule); in the SIGKILL round only EBUSY, EAGAIN
and ETIMEDOUT (transient, retryable). Anything else fails the test and is reported with its round."""
import errno, json, os, re, shutil, signal, sys, tempfile, threading, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import k33_daemons as k  # noqa: E402

if not k.fuse_ok():
    print('E3 catch-up: NOTRUN (FUSE unavailable)')
    raise SystemExit(0)
N = int(sys.argv[1]) if len(sys.argv) > 1 else 3
assert N in (3, 4, 5), N
TURNOVER_S, CATCHUP_S, DOWN_S, TAIL_S = 60, 180, 4.0, 3.0   # the e3-turnover gate's fixture values
KILL_OK = (errno.EBUSY, errno.EAGAIN, errno.ETIMEDOUT)
G2 = (1, 2, 3) if N == 3 else (2, 3, 4)       # voters of group 2 (voters_ok)
HOSTS = {0: (1, 2, 3), 2: G2}
GROUP_RE = re.compile(r'group (\d+) hosted=(\d+) role=(\S+) leader=(-?\d+) term=(\d+) commit=(\d+) applied=(\d+)'
                      r' voters=0x[0-9a-f]+ joint=\d+ retired=(\d+)')
work = Path(tempfile.mkdtemp(prefix='efs-e3c-', dir=os.environ.get('TMPDIR')))
env = {x: v for x, v in os.environ.items() if not x.startswith(('EFS_FAULT_', 'EFS_TEST_'))}
env['EFS_TRANSPORT'] = 'tcp'
c = k.Cluster(work, 'c', tuple(range(1, N + 1)), env)
passed = False
t_all = time.monotonic()


def rs(i):
    """{group: dict(role, leader, term, commit, applied)} of the groups member i serves; None if it does not answer."""
    rc, out = k.mgmt(env, 'raft-status', c.ep(i))
    if rc:
        return None
    return {int(g): dict(role=r, leader=int(ld), term=int(t), commit=int(cm), applied=int(ap))
            for g, h, r, ld, t, cm, ap, ret in GROUP_RE.findall(out) if h == '1' and ret == '0'}


def leaders(alive):
    """{group: (node, term)} of the highest-term LEADER among the answering members."""
    best = {}
    for i in alive:
        for g, s in (rs(i) or {}).items():
            if s['role'] == 'LEADER' and s['term'] > best.get(g, (0, 0))[1]:
                best[g] = (i, s['term'])
    return best


def wait_until(what, fn, timeout):
    end = time.monotonic() + timeout * k.SLOW
    while time.monotonic() < end:
        c.check_alive()
        if (v := fn()):
            return v
        threading.Event().wait(0.2)
    raise AssertionError(f'{what}: not reached in {timeout} s\n' + c.others(0))


def form():
    c.start(1, quota='8G')
    for n in (2, 3):   # formation needs three members started together
        c.start(n, join=1, quota='8G')
    c.wait_voters((1, 2, 3), lambda i, v: k.voters_ok(c.node_id(i), v, 3), timeout=90)
    for n, via in ((4, 2), (5, 3)):
        if n > N:
            break
        c.start(n, join=via, quota='8G')
        c.wait_log(n, rf'raft-host: up raft_id={n - 1} n={n} formed', timeout=90)
        c.wait_voters(range(1, n + 1), lambda i, v, n=n: k.voters_ok(c.node_id(i), v, n), timeout=90)
    for i in c.ports:
        assert c.node_id(i) == i, (i, c.node_id(i))
    k.place_leaders(c, 3, groups=(0, 2), timeout=30)


def sz(name):
    return 4096 + (sum(name.encode()) * 7919) % (300 * 1024)


class Load:
    """Three writers on one mount: create, write, fsync, close; the acknowledged names are the manifest."""
    def __init__(self, mount, rnd):
        self.mount, self.rnd = mount, rnd
        self.acked, self.errors, self.stop = [], [], threading.Event()
        self.lock = threading.Lock()
        (mount.path / rnd).mkdir()
        self.th = [threading.Thread(target=self.run, args=(w,), daemon=True) for w in range(3)]
        [t.start() for t in self.th]

    def run(self, w):
        n = 0
        while not self.stop.is_set():
            name = f'{self.rnd}/w{w}-{n:05d}'
            n += 1
            try:
                with open(self.mount.path / name, 'xb') as f:
                    f.write(k.payload(name, sz(name)))
                    f.flush()
                    os.fsync(f.fileno())
                with self.lock:
                    self.acked.append(name)
            except OSError as e:
                with self.lock:
                    self.errors.append((time.monotonic(), e.errno, name))

    def done(self):
        self.stop.set()
        [t.join() for t in self.th]

    def newest(self, n=20):
        with self.lock:
            return self.acked[-n:]


def read_check(m, name):
    """None if exact; else the errno, 'mismatch'."""
    try:
        got = (m.path / name).read_bytes()
    except OSError as e:
        return e.errno
    want = k.payload(name, sz(name))
    if got == want:
        return None
    off = next((i for i, (a, b) in enumerate(zip(got, want)) if a != b), min(len(got), len(want)))
    return f'mismatch len={len(got)} want={len(want)} first_diff={off} got_zero={got[off:off + 16] == bytes(len(got[off:off + 16]))}'


def verify(m, names, what):
    bad = [(n, read_check(m, n)) for n in names]
    bad = [b for b in bad if b[1] is not None]
    assert not bad, f'{what}: {len(bad)} of {len(names)} acknowledged files wrong or missing, first {bad[:5]}'


def round_(r, victim, sig, label):
    rec = dict(round=r, victim=victim, signal=signal.Signals(sig).name, label=label)
    alive = [i for i in sorted(c.ports) if i != victim]
    before = leaders(sorted(c.ports))
    assert set(before) == {0, 2}, f'round {r}: leaders before: {before}'
    led = [g for g, (n, _) in before.items() if n == victim]
    rec['led'] = led
    surv = min(alive)
    ma = k.Mount(c, surv, f'ma{r}')
    load = Load(ma, f'r{r}')
    mv = probe = None
    try:
        wait_until('load acknowledged files', lambda: len(load.acked) >= 5, 60)
        t_stop = time.monotonic()
        p = c.procs[victim]
        if sig == signal.SIGKILL:
            c.expect_exit(victim)
        c.stop(victim, sig)
        rec['exit'] = p.returncode
        assert p.returncode == (0 if sig == signal.SIGTERM else -sig), f'round {r}: victim exit {p.returncode}'
        if led:   # turnover: a new leader at a higher term, not the victim
            def moved():
                now = leaders(alive)
                return all(g in now and now[g][0] != victim and now[g][1] > before[g][1] for g in led) and now
            now = wait_until(f'round {r}: turnover of groups {led}', moved, TURNOVER_S)
            rec['turnover_s'] = round(time.monotonic() - t_stop, 2)
        threading.Event().wait(DOWN_S)   # writers keep going while the member is down
        n_down = len(load.acked)
        rec['acked_while_down'] = n_down
        for i in alive:   # no stale leader on the survivors: nobody still names the victim (raft id victim-1)
            for g, s in (rs(i) or {}).items():
                assert s['leader'] != victim - 1, \
                    f'round {r}: node {i} group {g} still follows the stopped node {victim}'
        c.restart(victim, quota='8G')
        t_up = time.monotonic()
        c.wait_log(victim, r'raft-host: up', timeout=90)
        target = {g: s['commit'] for g, s in rs(min(alive)).items()}   # the leaders' commit at the restart
        probe = k.Mount(c, victim, f'mp{r}')
        stats = dict(ok=0, transient=0, bad=[])
        caught = threading.Event()

        def prober():   # spurious readiness: a lagging member must not answer ENOENT or other bytes
            while not caught.is_set():
                for name in load.newest(10) + load.acked[:5]:
                    e = read_check(probe, name)
                    if e is None:
                        stats['ok'] += 1
                    elif e in (errno.EBUSY, errno.EAGAIN, errno.ETIMEDOUT, errno.EIO):
                        stats['transient'] += 1
                    else:
                        # K144 diagnostic: member applied/commit now, the survivor's commit, and a second read of the same file
                        mine = {g: (v['applied'], v['commit']) for g, v in (rs(victim) or {}).items()}
                        lead = {g: v['commit'] for g, v in (rs(min(alive)) or {}).items()}
                        stats['bad'].append((name, e, round(time.monotonic() - t_up, 2),
                                             f'applied/commit={mine} leaders_commit={lead} again={read_check(probe, name)}'))
        pt = threading.Thread(target=prober, daemon=True)
        pt.start()

        def at_target():
            s = rs(victim)
            # a member that hosts no group (node 5 from five members) has nothing to apply: it must answer
            return s is not None and all(g in s and s[g]['applied'] >= target[g] for g in target if victim in HOSTS[g])
        try:
            wait_until(f'round {r}: member {victim} applied index reaches {target}', at_target, CATCHUP_S)
        finally:
            caught.set()
            pt.join()
        rec['catchup_s'] = round(time.monotonic() - t_up, 2)
        rec['probe'] = dict(ok=stats['ok'], transient=stats['transient'], bad=len(stats['bad']))
        assert not stats['bad'], f'round {r}: returning member {victim} served wrong reads: {stats["bad"][:5]}'
        threading.Event().wait(TAIL_S)   # the load goes on with the member back
        load.done()
        rec['acked'], rec['errors'] = len(load.acked), len(load.errors)
        bad = [(e, n) for _, e, n in load.errors if sig != signal.SIGKILL or e not in KILL_OK]
        assert not bad, f'round {r} ({rec["signal"]}): client errors {bad[:5]} of {len(load.errors)}'
        for g in (0, 2):
            k.assert_replicas_identical(c, nodes=HOSTS[g], groups=(g,), timeout=60)
        # exactly one leader, one term, one leader id among the hosting members
        for g, hosts in HOSTS.items():
            v = {i: rs(i)[g] for i in hosts}
            assert sum(s['role'] == 'LEADER' for s in v.values()) == 1, f'round {r}: group {g} leaders {v}'
            assert len({(s['term'], s['leader']) for s in v.values()}) == 1, f'round {r}: group {g} views {v}'
        verify(ma, load.acked, f'round {r} survivor mount')
        verify(probe, load.acked, f'round {r} returned member {victim} mount')
        return rec, load.acked
    finally:
        load.done()
        for m in (probe, ma):
            if m:
                m.close()


try:
    form()
    order = []
    led0 = leaders(sorted(c.ports))
    for g in (0, 2):
        if led0[g][0] not in order:
            order.append(led0[g][0])
    order += [i for i in sorted(c.ports) if i not in order]
    recs, all_acked = [], []
    for r, v in enumerate(order, 1):
        rec, acked = round_(r, v, signal.SIGTERM, 'orderly stop')
        recs.append(rec)
        all_acked += acked
        print('E3 catch-up round', json.dumps(rec), flush=True)
    r = len(order) + 1
    v = leaders(sorted(c.ports))[0][0]
    rec, acked = round_(r, v, signal.SIGKILL, 'SIGKILL of the group-0 leader')
    recs.append(rec)
    all_acked += acked
    print('E3 catch-up round', json.dumps(rec), flush=True)
    mf = k.Mount(c, 1, 'mfinal')
    try:
        verify(mf, all_acked, 'final verification')
    finally:
        mf.close()
    passed = True
    print(f'E3 catch-up {N} members: PASS ({time.monotonic() - t_all:.0f} s, {len(recs)} rounds, '
          f'{len(all_acked)} acknowledged files; max catch-up {max(x["catchup_s"] for x in recs)} s)')
finally:
    c.stop_all()
    if passed:
        shutil.rmtree(work, ignore_errors=True)
    else:
        print('kept', work)
