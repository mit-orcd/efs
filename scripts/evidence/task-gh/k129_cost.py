#!/usr/bin/env python3
"""K129 healthy-path cost: one workload on a fresh 3-member loopback cluster (TCP), one result line (JSON).

usage: k129_cost.py --tree TREE --workload pause|cont|shared [--seconds 30] [--label NAME] [--keep DIR]
TREE is a built efs tree (tests/faults/efsd, efs-fuse, efs-mgmt); the helpers come from TREE/tests/k33_daemons.py.
  pause   one mount, 4 threads, each appending 4 KiB records to its own O_APPEND file, a 50 ms pause every 100 records
  cont    as pause without the pause (the round 2 continuous 4-thread workload)
  shared  two mounts, one thread each, appending 4 KiB records to one shared O_APPEND file without a pause
Prints records, records_per_s, errors (OSError count with the errno set) and reports (the REPORT_CHUNKS count the mounts
print as RPC-PROF at exit, summed over the mounts; EFS_RPC_PROF=1).
"""
import argparse, json, os, re, sys, tempfile, threading, time, shutil
from pathlib import Path

ap = argparse.ArgumentParser()
ap.add_argument('--tree', required=True, type=Path)
ap.add_argument('--workload', required=True, choices=['pause', 'cont', 'shared'])
ap.add_argument('--seconds', type=int, default=30)
ap.add_argument('--label', default='')
ap.add_argument('--keep', type=Path, help='directory that receives the mount and daemon logs of this run (kept always; B2 diagnosis)')
args = ap.parse_args()
sys.path.insert(0, str(args.tree / 'tests'))
from k33_daemons import Cluster, Mount  # noqa: E402

REC = 4096
rec = (b'k129-cost-record-' * 300)[:REC]
work = Path(tempfile.mkdtemp(prefix='efs-k129cost-', dir=os.environ.get('TMPDIR')))
env = {k: v for k, v in os.environ.items() if not k.startswith('EFS_FAULT_')}
env.update(EFS_TRANSPORT='tcp', EFS_RPC_PROF='1')
c = Cluster(work, 'c', [1, 2, 3], env)
mounts, count, errs, slow = [], [], [], []
res = dict(label=args.label, tree=str(args.tree), workload=args.workload, seconds=args.seconds)


def writer(path, pause, stop):
    n, e, errnos, worst = 0, 0, set(), 0.0
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o644)
    while time.time() < stop:
        t = time.time()
        try:
            os.write(fd, rec); n += 1
        except OSError as x:
            e += 1; errnos.add(x.errno)
            print(f'ERR t={time.time():.3f} {path} errno={x.errno} after {time.time() - t:.3f}s', file=sys.stderr, flush=True)
        worst = max(worst, time.time() - t)
        if pause and n % 100 == 0:
            time.sleep(0.05)
    os.close(fd)
    count.append(n); errs.append((e, sorted(errnos))); slow.append(worst)


try:
    c.start(1); c.start(2, join=1); c.start(3, join=1)
    for i in (1, 2, 3):
        c.wait_log(i, r'raft-host: formed: 3 members')
    c.wait_members([1, 2, 3], 3)
    a = Mount(c, 1, 'A'); mounts.append(a)
    if args.workload == 'shared':
        b = Mount(c, 1, 'B'); mounts.append(b)
        (a.path / 'f').write_bytes(b'')
    stop = time.time() + args.seconds
    if args.workload in ('pause', 'cont'):
        ts = [threading.Thread(target=writer, args=(a.path / f'f{i}', args.workload == 'pause', stop)) for i in range(4)]
    else:
        ts = [threading.Thread(target=writer, args=(m.path / 'f', False, stop)) for m in (a, b)]
    t0 = time.time()
    for t in ts: t.start()
    for t in ts: t.join()
    wall = time.time() - t0
    res.update(records=sum(count), records_per_s=round(sum(count) / wall, 1), errors=sum(e for e, _ in errs),
               errnos=sorted({x for _, l in errs for x in l}), slowest_s=round(max(slow), 3))
finally:
    for m in mounts:
        m.close()
    rep = 0
    for m in mounts:
        for line in m.logp.read_text(errors='replace').splitlines():
            g = re.search(r'RPC-PROF .* report=(\d+)/', line)
            if g: rep += int(g.group(1))
    res['reports'] = rep
    c.stop_all()
    if args.keep:
        args.keep.mkdir(parents=True, exist_ok=True)
        for lg in work.rglob('*.log'):
            shutil.copy(lg, args.keep / f'{args.label}-{lg.name}')
    shutil.rmtree(work, ignore_errors=True)
print(json.dumps(res), flush=True)
