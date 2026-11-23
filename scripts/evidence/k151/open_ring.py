#!/usr/bin/env python3
"""K151 reproduction of the busy-loop case (round 5 review): a pass that reads only keys it cannot keep.

    TMPDIR=<work>/tmp python3 scripts/evidence/k151/open_ring.py OUT [FILES] [HOLD_S]

Three loopback members, production packer interval (1 s), a 3 s candidate epoch and a 3 s minimum age
(EFS_FAULT_PACK_*). FILES small files (default 40000, about 20000 per group, more than the 16384-key skip
budget) are created and every one is left OPEN, so each candidate key is read, found leased (PK_OPEN) and
never kept. For HOLD_S seconds (default 90) the CPU of each member's `efs-packer` thread is sampled every
5 s and written to OUT/cpu.tsv (epoch s, member, process ticks, packer ticks; 100 ticks = 1 CPU second);
OUT/summary.txt has packer cores per member and the daemons' `packer:`/pass counts. A packer that spins on
the ring shows about one core; one wait per lap shows a few percent. Run it on a base and a branch build
alike (it only needs a built tree: make all efsd tests/faults/efsd, /dev/fuse and efs-fuse).
"""
import os, resource, shutil, sys, tempfile, threading, time
from pathlib import Path
root = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(root / 'tests'))
from k33_daemons import Cluster, Mount  # noqa: E402

out = Path(sys.argv[1]).resolve()
files = int(sys.argv[2]) if len(sys.argv) > 2 else 40000
hold_s = int(sys.argv[3]) if len(sys.argv) > 3 else 90
out.mkdir(parents=True, exist_ok=True)
soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
resource.setrlimit(resource.RLIMIT_NOFILE, (min(hard, files + 4096), hard))
work = Path(tempfile.mkdtemp(prefix='efs-k151-ring-', dir=os.environ.get('TMPDIR')))
env = {k: v for k, v in os.environ.items() if not k.startswith('EFS_FAULT_') and not k.startswith('EFS_TEST_')}
env.update(EFS_FAULT_PACK_MIN_AGE_MS='3000', EFS_FAULT_PACK_EPOCH_S='3')
ids = [1, 2, 3]
c = Cluster(work, 'ring', ids, env)
mounts, fds, rc = [], [], 1
rows = []


def ticks(path):
    f = open(path).read()
    x = f[f.rindex(')') + 2:].split()
    return int(x[11]) + int(x[12])


def sample():
    for i, p in list(c.procs.items()):
        try:
            pk = sum(ticks(f'/proc/{p.pid}/task/{t}/stat') for t in os.listdir(f'/proc/{p.pid}/task')
                     if open(f'/proc/{p.pid}/task/{t}/comm').read().strip() == 'efs-packer')
            rows.append((time.time(), i, ticks(f'/proc/{p.pid}/stat'), pk))
        except (OSError, ValueError):
            pass


try:
    c.start(1)
    for i in (2, 3):
        c.start(i, join=1)
    for i in ids:
        c.wait_log(i, r'raft-host: formed: 3 members', timeout=90)
    c.wait_members(ids, 3)
    m = Mount(c, 1, 'mnt')
    mounts.append(m)
    d = m.path / 'd'
    d.mkdir()
    t0 = time.time()

    def make(lo, hi):
        for n in range(lo, hi):
            fd = os.open(d / f'f{n}', os.O_WRONLY | os.O_CREAT, 0o644)
            os.write(fd, b'x' * 1024)
            fds.append(fd)       # left open: the file stays leased
    ts = [threading.Thread(target=make, args=(k * files // 8, (k + 1) * files // 8)) for k in range(8)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    t_made = time.time()
    time.sleep(8)                # past the 3 s age and epoch: every key is now readable and OPEN
    sample()
    end = time.time() + hold_s
    while time.time() < end:
        time.sleep(5)
        sample()
    rc = 0
finally:
    (out / 'uptime.txt').write_text(open('/proc/loadavg').read())
    (out / 'cpu.tsv').write_text(''.join(f'{t:.0f}\t{i}\t{a}\t{b}\n' for t, i, a, b in rows))
    summ = [f'files={files} created in {(t_made - t0) if rows else 0:.0f}s hold={hold_s}s']
    for i in ids:
        r = [x for x in rows if x[1] == i]
        if len(r) > 1:
            dt = r[-1][0] - r[0][0]
            summ.append(f'member {i}: packer {(r[-1][3] - r[0][3]) / 100 / dt:.3f} cores, efsd {(r[-1][2] - r[0][2]) / 100 / dt:.3f} cores over {dt:.0f}s')
    (out / 'summary.txt').write_text('\n'.join(summ) + '\n')
    for fd in fds:
        try: os.close(fd)
        except OSError: pass
    for mm in mounts:
        mm.close()
    c.stop_all()
    for i in ids:
        for p in work.rglob(f'n{i}.log'):
            shutil.copy(p, out / f'n{i}.log'); break
    shutil.rmtree(work, ignore_errors=True)
print(open(out / 'summary.txt').read())
sys.exit(rc)
