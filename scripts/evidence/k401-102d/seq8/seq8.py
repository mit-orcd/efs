#!/usr/bin/env python3
"""seq8 over TCP: which change of K401/K265 slows it (rule fixed on the page before the run).

seq8.py RUNDIR CTL tcp EPS      as netrate.py, but RUNDIR holds H, A, AB (measurement builds of efs-fuse) beside base/.
3 rounds, order rotated; a fresh mount per arm; two back-to-back SECS runs of 8 readers on it. The first run is the
figure; the second is reported. Counters are the mount's cumulative `diag-read` line, differenced per run."""
import json, os, re, statistics, subprocess, sys, tempfile, threading, time
from pathlib import Path

R, CTL, TRANSPORT = Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3]
EPS = [e.rsplit(':', 1) for e in sys.argv[4].split(',')]
sys.path.insert(0, str(R / 'base/tests'))
import k33_daemons as k  # noqa: E402

env = dict(os.environ, EFS_TRANSPORT=TRANSPORT, EFS_RDMA_DEV='mlx5_2')
BIG = int(os.environ.get('BIG_GIB', '16')) << 30
SECS, ROUNDS = int(os.environ.get('SECS', '10')), int(os.environ.get('ROUNDS', '6'))
RUN = '%s-%s' % (CTL.parent.name, TRANSPORT)  # members' directories: new ones for every launch
# name, cells.c mode, readers, sixth argument (block, or the stride); 0: none
CELLS = [('r128k1', 'rand', 1, 131072), ('r128k32', 'rand', 32, 131072), ('stride12', 'stride', 1, 12),
         ('seq64k1', 'seq', 1, 65536), ('seq32', 'seq', 32, 1048576), ('seq8', 'seq', 8, 1048576),
         ('r4k8', 'rand', 8, 4096)]
steps = [0, 0, 0]


def heartbeat():
    while True:
        (CTL / '.hb').write_text('%d\n' % time.time_ns())
        os.replace(CTL / '.hb', CTL / 'hb')
        time.sleep(5)


def step(i, text, limit=90):
    """the next numbered step for member i's agent; its ack"""
    steps[i] += 1
    my, n = CTL / ('m%d' % i), '%04d' % steps[i]
    (my / '.step').write_text(text + '\n')
    os.replace(my / '.step', my / ('step-' + n))
    end = time.monotonic() + limit
    while 'ack-' + n not in os.listdir(my):  # a listing: NFS may cache a name's absence
        assert time.monotonic() < end, 'no ack from member %d to %r' % (i, text)
        time.sleep(0.5)
    return (my / ('ack-' + n)).read_text().strip()


def drives():
    time.sleep(1.5)  # the watcher writes every second
    return [[int(x) for x in (CTL / ('m%d' % i) / 'drive').read_text().split()] for i in range(3)]


for i in range(3):
    (CTL / ('m%d' % i)).mkdir(parents=True, exist_ok=True)
threading.Thread(target=heartbeat, daemon=True).start()
k.EFSD, k.MGMT = R / 'base/efsd', R / 'base/efs-mgmt'
work = Path(tempfile.mkdtemp(prefix='net-', dir=os.environ['TMPDIR']))
c = k.Cluster(work, 'c', (1, 2, 3), env, hosts={i + 1: EPS[i][0] for i in range(3)})
for i in (1, 2, 3):
    c.ports[i] = int(EPS[i - 1][1])
c.node_id = lambda i: i  # members join one after another, so the ids are 1, 2, 3
want = {0: 1, 2: 1}


def answers(i):
    end = time.monotonic() + 120
    while 'role=' not in k.mgmt(env, 'raft-status', c.ep(i))[1]:
        assert time.monotonic() < end, 'member %d does not answer' % i
        time.sleep(1)


def leaders():
    return dict(c.leader_placement(1))


def gets():
    return sum(int(re.search(r'get_chunk\s+\w+=(\d+)', k.mgmt(env, 'io-stats', c.ep(i))[1])[1]) for i in (1, 2, 3))


def mount(tree, name):
    k.FUSE = R / tree / 'efs-fuse'
    return k.Mount(c, 1, name)


def unmount(m):
    subprocess.run(['fusermount3', '-u', str(m.path)], check=True)
    m.p.wait(timeout=60)


try:
    for i in range(3):
        a = step(i, 'start %s A %s' % (RUN, TRANSPORT))
        assert a.startswith('started'), a
    for i in range(3):  # none answers until all three have joined
        answers(i + 1)
        r = step(i, 'report ' + RUN)
        print('member %d %s: %s' % (i + 1, EPS[i][0], r), flush=True)
        assert TRANSPORT in r.split('transport=', 1)[1].lower(), 'member %d: no %s transport line' % (i + 1, TRANSPORT)
    end = time.monotonic() + 180
    while not all(c.status(i) == {0: (1, 7), 2: (1, 7)} for i in (1, 2, 3)):
        assert time.monotonic() < end, 'voters never settled'
        time.sleep(1)
    print('leaders after formation', leaders(), flush=True)
    k.place_leaders(c, 1)
    print('leaders placed', leaders(), flush=True)
    formed = time.monotonic()
    m = mount('H', 'fill')
    subprocess.run([str(R / 'cells'), 'fill', str(m.path / 'big'), str(BIG)], check=True)
    unmount(m)
    time.sleep(max(0, 60 - (time.monotonic() - formed)))
    print('filled; cluster age %.0f s; %s' % (time.monotonic() - formed,
          next(l for l in (c.dir / 'fill.log').read_text().splitlines() if 'transport' in l)), flush=True)
    def counters(m):
        time.sleep(2)  # the releases that print the line come after close()
        lines = [l for l in m.logp.read_text(errors='replace').splitlines() if 'diag-read ' in l]
        assert lines, 'no diag-read line in %s' % m.logp
        return {k_: int(v) for k_, v in re.findall(r'(\w+)=(\d+)', lines[-1].split('diag-read ', 1)[1])}

    first, ARMS = {}, ('H', 'A', 'AB')
    MAXES = ('map_q_max_us', 'm1_get_max_us', 'm2_get_max_us', 'm3_get_max_us')  # since the mount
    for rnd in range(1, ROUNDS + 1):
        order = ARMS[(rnd - 1) % 3:] + ARMS[:(rnd - 1) % 3]
        for arm in order:
            if leaders() != want:
                k.place_leaders(c, 1)
            m = mount(arm, 'seq8-%d-%s' % (rnd, arm))
            prev = {}
            for run in (1, 2):
                at_start, g0, d0 = leaders(), gets(), drives()
                j = json.loads(subprocess.run([str(R / 'cells'), 'seq', str(m.path / 'big'), str(BIG), str(SECS), '8',
                                               '1048576'], check=True, capture_output=True, text=True).stdout)
                d1, g, at_end, now = drives(), gets() - g0, leaders(), counters(m)
                diag = {x: v if x in MAXES else v - prev.get(x, 0) for x, v in now.items()}
                prev = now
                for i in (1, 2, 3):  # Little: mean in flight = time in GETs / the run's time
                    diag['m%d_in_flight' % i] = round(diag['m%d_get_us' % i] / (SECS * 1e6), 2)
                    diag['m%d_get_ms' % i] = round(diag['m%d_get_us' % i] / 1e3 / max(diag['m%d_get_n' % i], 1), 3)
                if run == 1:
                    first.setdefault(arm, {})[rnd] = j['gib_s'] if at_start == want == at_end else None
                print(json.dumps(dict(round=rnd, arm=arm, run=run, gib_s=j['gib_s'], p50_ms=j['p50_ms'],
                                      p99_ms=j['p99_ms'], reads=j['reads'], leaders_start=at_start,
                                      leaders_end=at_end, get_bytes_per_byte=round(g * 65536 / j['bytes'], 3),
                                      drive_written_mib=[round((b[0] - a[0]) / 2048, 1) for a, b in zip(d0, d1)],
                                      efsd_on_host=[b[1] for b in d1], **diag)), flush=True)
            unmount(m)
    if all(first.get(a, {}).get(r) for a in ARMS for r in range(1, ROUNDS + 1)):
        med = {a: statistics.median(first[a].values()) for a in ARMS}
        print('SUM H median %.3f GiB/s (the slowdown shows below 6.1: %s)' % (med['H'], med['H'] < 6.1))
        for a in ARMS[1:]:
            ratios = [first[a][r] / first['H'][r] for r in range(1, ROUNDS + 1)]
            print('SUM %s median %.3f GiB/s over H median %.4f, rounds %s, passes %s' % (
                a, med[a], med[a] / med['H'], ' '.join('%.3f' % x for x in ratios),
                med[a] / med['H'] >= 1.12 and min(ratios) > 1))
    else:
        print('NOTRUN: a first run had a leader not on member 1')
    print('DONE-ok')
finally:
    for i in range(3):
        if steps[i]:
            try:
                print('member %d: %s' % (i + 1, step(i, 'stop ' + RUN)), flush=True)
                step(i, 'end')
            except AssertionError as e:
                print(e, flush=True)
