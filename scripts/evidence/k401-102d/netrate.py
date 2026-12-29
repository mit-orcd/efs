#!/usr/bin/env python3
"""K401/K265 paired rates, one mount against three members on other hosts.

netrate.py RUNDIR CTL TRANSPORT IP0:PORT,IP1:PORT,IP2:PORT      RUNDIR on the mount host holds base/{efs-fuse,
efsd,efs-mgmt,tests}, head/efs-fuse and cells. Members are started by K594's agent.sh (one per member host) through
numbered step files in CTL; netwatch.sh reports each member's drive there. SECS, ROUNDS, BIG_GIB: see below.
The member stores are new directories; nothing is removed. FAIL_ONCE=1 (dry pass only) makes the first counted
r128k1 pair fail its leader check, to see the check and the replacement work."""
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
CELLS = [c for c in CELLS if c[0] in os.environ.get('CELLS', ' '.join(x[0] for x in CELLS)).split()]
assert CELLS, 'CELLS names none'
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
    m = mount('base', 'fill')
    subprocess.run([str(R / 'cells'), 'fill', str(m.path / 'big'), str(BIG)], check=True)
    unmount(m)
    time.sleep(max(0, 60 - (time.monotonic() - formed)))
    print('filled; cluster age %.0f s; %s' % (time.monotonic() - formed,
          next(l for l in (c.dir / 'fill.log').read_text().splitlines() if 'transport' in l)), flush=True)
    res = {}

    def pair(rnd, cell):
        name, mode, readers, block = cell
        got, ok = {}, True
        for t in (('base', 'head') if rnd % 2 else ('head', 'base')):
            if leaders() != want:
                k.place_leaders(c, 1)
            m = mount(t, '%s-%d-%s' % (name, rnd, t))
            at_start, g0, d0 = leaders(), gets(), drives()
            args = [str(R / 'cells'), mode, str(m.path / 'big'), str(BIG), str(SECS), str(readers)]
            j = json.loads(subprocess.run(args + ([str(block)] if block else []), check=True, capture_output=True,
                                          text=True).stdout)
            d1, g, at_end = drives(), gets() - g0, leaders()
            unmount(m)
            if os.environ.get('FAIL_ONCE') and rnd == 1 and name == 'r128k1':
                at_end = {}  # on purpose
            ok = ok and at_start == want and at_end == want
            got[t] = (j['gib_s'], g * 65536 / j['bytes'])
            print(json.dumps(dict(transport=TRANSPORT, round=rnd, cell=name, tree=t, gib_s=j['gib_s'],
                                  get_bytes_per_byte=round(got[t][1], 3), file_passes=round(j['bytes'] / BIG, 2),
                                  leaders_start=at_start, leaders_end=at_end,
                                  drive_written_mib=[round((b[0] - a[0]) / 2048, 1) for a, b in zip(d0, d1)],
                                  efsd_on_host=[b[1] for b in d1])), flush=True)
        if rnd and ok:
            res.setdefault(name, []).append(got)
        elif rnd:
            print('NOTRUN pair: %s round %d, a leader was not on member 1' % (name, rnd), flush=True)

    for rnd in range(ROUNDS + 1):
        for cell in CELLS:
            pair(rnd, cell)
    for cell in CELLS:  # replace each pair not counted, at most three a cell
        for rnd in range(ROUNDS + 1, ROUNDS + 4):
            if len(res.get(cell[0], [])) < ROUNDS:
                pair(rnd, cell)
    for name, *_ in CELLS:
        b, h = [p['base'] for p in res[name]], [p['head'] for p in res[name]]
        ratios = [y[0] / x[0] for x, y in zip(b, h)]
        print('SUM %s %-8s base %.3f head %.3f GiB/s median ratio %.4f above1 %d/%d min %.3f max %.3f '
              'GET-bytes base %.2f head %.2f' % (
                  TRANSPORT, name, statistics.median(x[0] for x in b), statistics.median(x[0] for x in h),
                  statistics.median(ratios), sum(r > 1 for r in ratios), len(ratios), min(ratios), max(ratios),
                  statistics.median(x[1] for x in b), statistics.median(x[1] for x in h)))
    print('DONE-ok')
finally:
    for i in range(3):
        if steps[i]:
            try:
                print('member %d: %s' % (i + 1, step(i, 'stop ' + RUN)), flush=True)
                step(i, 'end')
            except AssertionError as e:
                print(e, flush=True)
