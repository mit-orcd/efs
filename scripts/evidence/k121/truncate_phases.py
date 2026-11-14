import os, re, sys, tempfile, statistics
from pathlib import Path
sys.path.insert(0, 'tests'); sys.path.insert(0, 'scripts/evidence/k121')  # run from the tree root
import k33_daemons as k
from utimens_cost import make_file
from truncate_cost import trunc_loop
LANES = int(sys.argv[1]) if len(sys.argv) > 1 else 8
work = Path(tempfile.mkdtemp(prefix='efs-tc-', dir=os.environ.get('TMPDIR')))
env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
env['EFS_TRANSPORT'] = 'tcp'
c = k.Cluster(work, 'c', (1, 2, 3), env)
try:
    for i in (1, 2, 3):
        c.start(i, join=None if i == 1 else 1)
    c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
    if len(sys.argv) > 2 and sys.argv[2] == 'split':
        k.place_leaders(c, 3, groups=(0,), timeout=15)
        k.place_leaders(c, 2, groups=(2,), timeout=15)
    else:
        k.place_leaders(c, 3, groups=(0, 2), timeout=15)
    m = k.Mount(c, 1, 'mnt1')
    d = m.path / 'd'; d.mkdir()
    want = int(sys.argv[3]) if len(sys.argv) > 3 else None
    f = make_file(d, LANES)
    j = 0
    while want is not None and os.stat(f).st_ino & 1 != want:
        j += 1
        f = make_file(d, LANES, 'p%d_' % j)
    print('inode parity', os.stat(f).st_ino & 1)
    trunc_loop(f, 4)
    gap = float(os.environ.get('GAP', '0'))
    if gap:
        import time
        fd = os.open(f, os.O_RDWR); size = os.fstat(fd).st_size; lat = []
        for i in range(100):
            time.sleep(gap)
            t0 = time.perf_counter_ns()
            os.ftruncate(fd, size - 1 if i % 2 == 0 else size)
            lat.append((time.perf_counter_ns() - t0) / 1e6)
        os.close(fd)
    else:
        lat = trunc_loop(f, 100)
    print('latency p50 ms', statistics.median(lat))
    for node in (1, 2, 3):
        ev = re.findall(r'tcost (\S+) (\d+)', c.last_run(node))
        if len(ev) > 100:
            ph = {}
            prev = None
            seq = 0
            for name, t in ev:
                t = int(t)
                if name == 'attempt': prev = (name, t); seq = 0; continue
                seq += 1
                if prev:
                    ph.setdefault('%02d %s->%s' % (seq, prev[0], name), []).append((t - prev[1]) / 1000)
                prev = (name, t)
            print('node', node, 'phases (ms, median):')
            for kx, v in ph.items():
                print(f'  {kx:32s} {statistics.median(v):7.2f}  n={len(v)}')
finally:
    c.stop_all()
