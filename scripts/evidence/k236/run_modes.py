#!/usr/bin/env python3
"""Where a low saturation run loses its time. stall.py ROOT MOUNTS THREADS WRITES [SECONDS=4] [QUOTA_GIB=4]
Fresh members and mounts as create_saturation.py. Prints files/s, completed files per 0.2 s slice (low slices),
the three longest calls (kind, ms, seconds into the run), and term= of every group on every member before/after."""
import os, re, shutil, sys, tempfile, threading, time
from pathlib import Path
root = Path(sys.argv[1]); M, T, W = int(sys.argv[2]), int(sys.argv[3]), int(sys.argv[4])
SEC = float(sys.argv[5]) if len(sys.argv) > 5 else 4; Q = sys.argv[6] if len(sys.argv) > 6 else '4'
sys.path.insert(0, str(root / 'tests')); os.chdir(root)
import k33_daemons as k
def terms(c):
    return [re.findall(r'term=(\d+)', k.mgmt(c.env, 'raft-status', c.ep(n))[1]) for n in (1, 2, 3)]
work = Path(tempfile.mkdtemp(prefix='efs-k236-stall-'))
env = {a: b for a, b in os.environ.items() if not a.startswith('EFS_FAULT_')}; env['EFS_TRANSPORT'] = 'tcp'
c = k.Cluster(work, 'c', (1, 2, 3), env)
try:
    for n in (1, 2, 3): c.start(n, join=None if n == 1 else 1, quota=f'{Q}G')
    c.wait_members([1, 2, 3], 3)
    mounts = [k.Mount(c, 1 + i % 3, f'm{i}') for i in range(M)]
    dirs = []
    for m, mt in enumerate(mounts):
        for t in range(T):
            d = mt.path / f'd-{m}-{t}'; os.mkdir(d); dirs.append(d)
    time.sleep(1)
    t0 = terms(c); start = time.monotonic(); until = start + SEC
    slices = [0] * (int(SEC / 0.2) + 50); longest = []; lock = threading.Lock(); total = [0]
    def run(d):
        n = 0; mine = []
        while True:
            a = time.monotonic()
            if a >= until: break
            fd = os.open(d / f'f{n}', os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644); b = time.monotonic()
            if W: os.pwrite(fd, b'd' * 4096, 0)
            e = time.monotonic(); os.close(fd); f = time.monotonic()
            mine += [(b - a, 'open', a - start), (e - b, 'pwrite', b - start), (f - e, 'close', e - start)]
            if len(mine) > 3000: mine = sorted(mine, reverse=True)[:5]
            slices[int((f - start) / 0.2)] += 1; n += 1
        with lock: longest.extend(sorted(mine, reverse=True)[:5]); total[0] += n
    ts = [threading.Thread(target=run, args=(d,)) for d in dirs]
    [t.start() for t in ts]; [t.join() for t in ts]
    took = time.monotonic() - start; t1 = terms(c)
    used = slices[:int(took / 0.2) + 1]; med = sorted(used)[len(used) // 2]
    low = [(round(i * 0.2, 1), v) for i, v in enumerate(used[:-1]) if v < med / 4]
    lead = re.findall(r'leaders (group0=node[0-9]+ group2=node[0-9]+)', k.mgmt(c.env, 'raft-status', c.ep(1))[1])
    print(f'files_per_s={round(total[0] / took)} median_slice={med} low_slices(at_s,files)={low} '
          f'longest={[(k_, round(d * 1000), round(at, 2)) for d, k_, at in sorted(longest, reverse=True)[:3]]} '
          f'terms_changed={t0 != t1} leaders={lead}', flush=True)
finally:
    c.stop_all()
shutil.rmtree(work, ignore_errors=True)
