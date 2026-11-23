#!/usr/bin/env python3
"""K151 reproduction of the busy-loop case (round 5 review): a pass that reads only keys it cannot keep.
Scope: a ring of YOUNG keys only (each file's mtime is set an hour ahead). It does not exercise leased (PK_OPEN)
or skipped or deleted keys: a first version that kept every file open packed them all, since open fds hold no
lease against the packer. The ring is about 1.6 times the skip budget; the CPU per lap grows with the ring size
(keys read per pass x passes per lap), so a ring of many times the budget costs proportionally more.

    TMPDIR=<work>/tmp python3 scripts/evidence/k151/young_ring.py OUT [FILES] [HOLD_S]

Three loopback members, production packer interval (1 s), a 3 s candidate epoch and a 3 s minimum age
(EFS_FAULT_PACK_*). FILES small files (default 40000, about 20000 per group, more than the 16384-key skip
budget) are created and each one's mtime is then set an hour ahead, so each candidate key is read, found
young (PK_YOUNG: mtime + min age is in the future, the key's epoch is old) and never kept, and no newer key exists
to supersede it. For HOLD_S seconds (default 90) the CPU of each member's `efs-packer` thread is sampled every
5 s and written to OUT/cpu.tsv (epoch s, member, process ticks, packer ticks; 100 ticks = 1 CPU second);
OUT/summary.txt has packer cores per member and the daemons' `packer:`/pass counts. A packer that spins on
the ring shows about one core; one wait per lap shows a few percent. Run it on a base and a branch build
alike (it only needs a built tree: make all efsd tests/faults/efsd, /dev/fuse and efs-fuse).
"""
import os, resource, shutil, sys, tempfile, threading, time
from pathlib import Path
root = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(root / 'tests'))
from k33_daemons import Cluster, Mount, mgmt  # noqa: E402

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
    c.start(1, quota='4G')
    for i in (2, 3):
        c.start(i, join=1, quota='4G')
    for i in ids:
        c.wait_log(i, r'raft-host: formed: 3 members', timeout=90)
    c.wait_members(ids, 3)
    m = Mount(c, 1, 'mnt')
    mounts.append(m)
    d = m.path / 'd'
    d.mkdir()
    t0 = time.time()

    future = time.time() + 3600

    def make(lo, hi):
        for n in range(lo, hi):
            p = d / f'f{n}'
            with open(p, 'wb') as fh:
                fh.write(b'x' * 1024)
            os.utime(p, (future, future))
    ts = [threading.Thread(target=make, args=(k * files // 8, (k + 1) * files // 8)) for k in range(8)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    t_made = time.time()
    time.sleep(8)                # past the 3 s age and epoch: every key is now readable and young
    (out / 'mgmt-start.txt').write_text(mgmt(c.env, 'pack-compact', c.ep(1), '0')[1])
    sample()
    end = time.time() + hold_s
    while time.time() < end:
        time.sleep(5)
        sample()
    (out / 'mgmt-end.txt').write_text(mgmt(c.env, 'pack-compact', c.ep(1), '0')[1])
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
    for mm in mounts:
        mm.close()
    c.stop_all()
    for i in ids:
        for p in work.rglob(f'n{i}.log'):
            shutil.copy(p, out / f'n{i}.log'); break
    shutil.rmtree(work, ignore_errors=True)
print(open(out / 'summary.txt').read())
sys.exit(rc)
