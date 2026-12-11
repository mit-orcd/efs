#!/usr/bin/env python3
"""K261: four members on one host, one or sixteen writers, with the STATUS probe (status_probe.py).

usage: EFS_STORE_ROOT=/data1/efs/runs/<run> TMPDIR=<dir> [EFS_TRANSPORT=rdma EFS_RDMA_DEV=rxe0 K261_HOST=<ip>]
       status_run.py TREE MODE SHAPE
TREE   a probed, built tree (efsd, efs-fuse, efs-mgmt)
MODE   base, or skip / follower / noguard joined with '+'
K261_ROOTS (optional) four comma-separated run directories on four disks, one per member.
SHAPE  one (1 GiB, one writer) | w16m1 (16 writers x 64 MiB, one mount) | w16m16 (16 writers, 16 mounts)
Writes are 1 MiB write() calls of random bytes, each file ends with fsync(); the bytes are then compared through a
fresh mount. On a shared host the counts are results; the times are only comparable within one session.
"""
import hashlib, os, re, shutil, sys, threading, time
from pathlib import Path

tree = Path(sys.argv[1]).resolve(); mode = sys.argv[2]; shape = sys.argv[3]
sys.path.insert(0, str(tree / 'tests'))
import k33_daemons as k
k.EFSD, k.MGMT, k.FUSE = tree / 'efsd', tree / 'efs-mgmt', tree / 'efs-fuse'
from k33_daemons import Cluster, Mount

env = dict(os.environ)
menv = {f'EFS_K261_{m.upper()}': '1' for m in mode.split('+') if m != 'base'}
work = Path(os.environ['TMPDIR']) / f'k261s-{os.getpid()}'
work.mkdir(parents=True)
ids = [1, 2, 3, 4]
c = Cluster(work, 'c', ids, env, hosts={i: os.environ.get('K261_HOST', '127.0.0.1') for i in ids})
nw, per, nm = {'one': (1, 1024, 1), 'w16m1': (16, 64, 1), 'w16m16': (16, 64, 16)}[shape]
blocks = [os.urandom(1 << 20) for _ in range(16)]


def digest(w):
    h = hashlib.sha256()
    for j in range(per):
        h.update(blocks[(w + j) % 16])
    return h.hexdigest()


def write(path, w, out):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
    for j in range(per):
        b = blocks[(w + j) % 16]
        assert os.write(fd, b) == len(b)
    os.fsync(fd); os.close(fd)
    out[w] = digest   # computed after the clock stops: hashing must not be in the timed loop


ok = False
for i, root in zip(ids, filter(None, os.environ.get('K261_ROOTS', '').split(','))):
    os.mkdir(f'{root}/n{i}-{os.getpid()}')   # one disk per member
    os.symlink(f'{root}/n{i}-{os.getpid()}', c.dir / f'n{i}')
try:
    c.start(1, quota='30G', extra_env=menv)
    for i in ids[1:]:
        c.start(i, join=1, quota='30G', extra_env=menv)
    for i in ids:
        c.wait_log(i, r'raft-host: formed: 4 members', timeout=90)
    c.wait_members(ids, 4)
    lead = c.leader_placement(1)
    mounts = [Mount(c, 1 + i % 4 if nm > 1 else 1, f'm{i}') for i in range(nm)]
    load0 = os.getloadavg()[0]
    sums = {}
    t0 = time.time()
    ts = [threading.Thread(target=write, args=(mounts[w % nm].path / f'f{w}', w, sums)) for w in range(nw)]
    for t in ts: t.start()
    for t in ts: t.join()
    secs = time.time() - t0
    assert len(sums) == nw, 'a writer failed'
    after = c.leader_placement(1)
    for m in mounts: m.close()
    m = Mount(c, 2, 'check')
    wrong = 0
    for w in range(nw):
        h = hashlib.sha256()
        with open(m.path / f'f{w}', 'rb') as f:
            while b := f.read(1 << 20):
                h.update(b)
        wrong += h.hexdigest() != sums[w](w)
    m.close()
    ok = True
finally:
    c.stop_all()
    # The transport each process says it used, read before the logs are deleted.
    logs = [c.dir / f'n{i}.log' for i in ids] + c.mount_logs[:1]
    for p in logs:
        hit = re.search(r'(?:efsd|efs-fuse): transport .*', p.read_text(errors='replace')) if p.exists() else None
        print(f'TRANSPORT {p.name}: {hit.group(0) if hit else "no line"}')
    tot = {}
    for i in ids:
        for line in re.findall(r'K261P (.*)$', c.log(i), re.M)[-1:]:
            print(f'member {i}: {line}')
            for name, n, us in re.findall(r'(\w+)=(\d+)/([\d.]+)', line):
                a = tot.setdefault(name, [0, 0.0]); a[0] += int(n); a[1] += int(n) * float(us)
    if ok:
        print('ALL', ' '.join(f'{n}={a[0]}/{a[1] / max(a[0], 1):.1f}' for n, a in tot.items()))
        print(f'RESULT mode={mode} shape={shape} MiB={nw * per} secs={secs:.2f} MB/s={nw * per * 1.048576 / secs:.0f} '
              f'wrong_files={wrong} leaders={lead} leaders_after={after} mounts_on={"node1" if nm == 1 else "nodes1-4"} load={load0:.1f}')
        # This run's own stores: removed once read.
        for i in ids:
            shutil.rmtree((c.dir / f'n{i}').resolve(), ignore_errors=True)
        shutil.rmtree(c.dir.resolve(), ignore_errors=True)
        shutil.rmtree(work, ignore_errors=True)
    else:
        print('FAILED, stores and logs kept:', c.dir.resolve(), work)
