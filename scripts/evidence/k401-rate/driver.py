#!/usr/bin/env python3
"""On the mount host: paired reads, 1.0.1 (arm base) against the final commit (arm head), each arm its own three members.

driver.py RUNDIR SHARED TRANSPORT EPS_BASE EPS_HEAD RDMA_DEV     (EPS: ip:port,ip:port,ip:port)
RUNDIR holds {base,head}/{efs-fuse,efsd,efs-mgmt,tests} and cells. Members are started by agent.sh (one per member
host and arm) through numbered step files in SHARED/ctl-TRANSPORT-ARM. It prints lines only; judge.py decides.
BIG_GIB, SECS, ROUNDS: 16, 10, 3 (smaller only for a trial). Nothing is removed."""
import importlib.util, json, os, re, subprocess, sys, tempfile, threading, time
from pathlib import Path

R, S, TRANSPORT = Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3]
EPS = {a: [e.rsplit(':', 1) for e in sys.argv[n].split(',')] for a, n in (('base', 4), ('head', 5))}
DEV = sys.argv[6]
ARMS = ('base', 'head')
env = dict(os.environ, EFS_TRANSPORT=TRANSPORT, EFS_RDMA_DEV=DEV)
BIG = int(os.environ.get('BIG_GIB', '16')) << 30
SECS, ROUNDS = int(os.environ.get('SECS', '10')), int(os.environ.get('ROUNDS', '3'))
RUN = '%s-%s' % (R.name, TRANSPORT)
CELLS = [('seq8', 'seq', 8, 1048576), ('stride12', 'stride', 1, 12)]
WANT = {0: 1, 2: 1}  # both metadata leaders on member 1
SAYS = 'transport tcp (EFS_TRANSPORT=tcp)' if TRANSPORT == 'tcp' else 'transport rdma: rdma on ' + DEV
steps = {}


def fixture(arm):
    """the arm's own tests/k33_daemons.py, pointed at the arm's binaries"""
    sys.path.insert(0, str(R / arm / 'tests'))
    spec = importlib.util.spec_from_file_location('k33_' + arm, R / arm / 'tests/k33_daemons.py')
    k = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(k)
    sys.path.pop(0)
    k.EFSD, k.MGMT, k.FUSE = R / arm / 'efsd', R / arm / 'efs-mgmt', R / arm / 'efs-fuse'
    return k


def ctl(arm):
    return S / ('ctl-%s-%s' % (TRANSPORT, arm))


def heartbeat():
    while True:
        for a in ARMS:
            (ctl(a) / '.hb').write_text('%d\n' % time.time_ns())
            os.replace(ctl(a) / '.hb', ctl(a) / 'hb')
        time.sleep(5)


def step(arm, i, text, limit=90):
    """the next numbered step for the agent of this arm on member i; its ack"""
    steps[arm, i] = steps.get((arm, i), 0) + 1
    my, n = ctl(arm) / ('m%d' % i), '%04d' % steps[arm, i]
    (my / '.step').write_text(text + '\n')
    os.replace(my / '.step', my / ('step-' + n))
    end = time.monotonic() + limit
    while 'ack-' + n not in os.listdir(my):  # a listing: NFS may cache a name's absence
        assert time.monotonic() < end, 'no ack from member %d (%s) to %r' % (i, arm, text)
        time.sleep(0.5)
    return (my / ('ack-' + n)).read_text().strip()


def drives():
    time.sleep(1.5)  # the watcher writes every second
    return [[int(x) for x in (ctl('base') / ('m%d' % i) / 'drive').read_text().split()] for i in range(3)]


for a in ARMS:
    for i in range(3):
        (ctl(a) / ('m%d' % i)).mkdir(parents=True, exist_ok=True)
threading.Thread(target=heartbeat, daemon=True).start()
F = {a: fixture(a) for a in ARMS}
work = Path(tempfile.mkdtemp(prefix='net-', dir=os.environ['TMPDIR']))
C = {}
for a in ARMS:
    k = F[a]
    c = C[a] = k.Cluster(work, a[0], (1, 2, 3), env, hosts={i + 1: EPS[a][i][0] for i in range(3)})
    for i in (1, 2, 3):
        c.ports[i] = int(EPS[a][i - 1][1])
    c.node_id = lambda i: i  # members join one after another, so the ids are 1, 2, 3


def leaders(a):
    return dict(C[a].leader_placement(1))


def gets(a):
    k, c = F[a], C[a]
    return sum(int(re.search(r'get_chunk\s+\w+=(\d+)', k.mgmt(env, 'io-stats', c.ep(i))[1])[1]) for i in (1, 2, 3))


def mount(a, name):
    """the arm's mount and its own transport line"""
    m = F[a].Mount(C[a], 1, name)
    said = [x for x in m.logp.read_text(errors='replace').splitlines() if 'transport' in x]
    return m, said[0] if said else 'none'


def unmount(m):
    subprocess.run(['fusermount3', '-u', str(m.path)], check=True)
    m.p.wait(timeout=60)


try:
    for a in ARMS:
        for i in range(3):
            r = step(a, i, 'start %s-%s A %s' % (RUN, a, TRANSPORT))
            assert r.startswith('started'), r
        k, c = F[a], C[a]
        for i in (1, 2, 3):  # none answers until all three have joined
            end = time.monotonic() + 120
            while 'role=' not in k.mgmt(env, 'raft-status', c.ep(i))[1]:
                assert time.monotonic() < end, 'member %d (%s) does not answer' % (i, a)
                time.sleep(1)
            print('MEMBER %s %d %s: %s' % (a, i, EPS[a][i - 1][0], step(a, i - 1, 'report %s-%s' % (RUN, a))),
                  flush=True)
        end = time.monotonic() + 180
        while not all(c.status(i) == {0: (1, 7), 2: (1, 7)} for i in (1, 2, 3)):
            assert time.monotonic() < end, 'voters never settled (%s)' % a
            time.sleep(1)
        k.place_leaders(c, 1)
        print('leaders placed', a, leaders(a), flush=True)
    formed = time.monotonic()
    for a in ARMS:
        m, said = mount(a, 'fill-' + a)
        subprocess.run([str(R / 'cells'), 'fill', str(m.path / 'big'), str(BIG)], check=True)
        unmount(m)
        print('filled', a, said, flush=True)
    time.sleep(max(0, 60 - (time.monotonic() - formed)))

    def arm(rnd, cell, a, again):
        name, mode, readers, block = cell
        if leaders(a) != WANT:
            F[a].place_leaders(C[a], 1)
        m, said = mount(a, '%s-%d-%s%s' % (name, rnd, a, again))
        at_start, g0, d0 = leaders(a), gets(a), drives()
        try:
            p = subprocess.run([str(R / 'cells'), mode, str(m.path / 'big'), str(BIG), str(SECS), str(readers),
                                str(block)], capture_output=True, text=True, timeout=300)
        except subprocess.TimeoutExpired:  # the mount is left as it is: unmounting a hung one can hang too
            print('READFAIL %s %s round %d no answer in 300 s' % (a, name, rnd), flush=True)
            raise SystemExit(1)
        if p.returncode:
            unmount(m)
            print('READFAIL %s %s round %d rc=%d %s' % (a, name, rnd, p.returncode, p.stderr.strip()[-300:]),
                  flush=True)
            raise SystemExit(1)
        j = json.loads(p.stdout)
        d1, g, at_end = drives(), gets(a) - g0, leaders(a)
        unmount(m)
        if os.environ.get('FAIL_ONCE') and rnd == 1 and name == 'seq8' and not again:
            at_end = {}  # trial only: see the check and the replacement work
        print(json.dumps(dict(transport=TRANSPORT, round=rnd, cell=name, tree=a, replacement=bool(again),
                              gib_s=j['gib_s'], get_bytes_per_byte=round(g * 65536 / j['bytes'], 3),
                              leaders_start=at_start, leaders_end=at_end, mount_transport=said,
                              drive_written_mib=[round((b[0] - x[0]) / 2048, 1) for x, b in zip(d0, d1)])),
              flush=True)
        return at_start == WANT and at_end == WANT

    for rnd in range(ROUNDS + 1):  # round 0 warms up and is not counted
        for cell in CELLS:
            for again in ('', '-again'):
                order = ARMS if rnd % 2 else ARMS[::-1]
                if all([arm(rnd, cell, a, again) for a in order]) or not rnd:
                    break
                print('REFUSED %s round %d%s: a leader was not on member 1' % (cell[0], rnd, again), flush=True)
    print('DONE-ok')
finally:
    for a in ARMS:
        for i in range(3):
            if steps.get((a, i)):
                try:
                    print('member %s %d: %s' % (a, i + 1, step(a, i, 'stop %s-%s' % (RUN, a))), flush=True)
                    step(a, i, 'end')
                except AssertionError as e:
                    print(e, flush=True)
