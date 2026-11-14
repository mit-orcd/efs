#!/usr/bin/env python3
"""K137 foreign-hold driver (from the review of round 1): mount A appends one record and is SIGSTOPped (its reservation stays OPEN);
T threads of mount B then append one record each to the same file. Reports per-call time/errno,
B's abandon count and rate. Run from a built tree root: python3 scripts/evidence/task-gh/k137_hold.py T
Prints the per-call times, B abandon lines (mount log), raft-status before/after and the store growth."""
import os, signal, sys, tempfile, threading, time, shutil
from pathlib import Path
sys.path.insert(0, str(Path.cwd() / 'tests'))
from k33_daemons import Cluster, Mount, fuse_ok, mgmt
import subprocess
HELPER = None
def snap(c):
    # the helper shell was started before any fd on the stopped mount existed
    HELPER.stdin.write(f"{MG} raft-status {c.ep(1)} 2>&1; echo DUSNAP; du -sb {c.dir}/n1 {c.dir}/n2 {c.dir}/n3 | cut -f1; echo ENDSNAP\n"); HELPER.stdin.flush()
    out = []
    for line in HELPER.stdout:
        if line.strip() == 'ENDSNAP': break
        out.append(line)
    t = ''.join(out); rs, du = t.split('DUSNAP')
    return rs, [int(x) for x in du.split()]
MG = str(Path.cwd() / 'efs-mgmt')
T = int(sys.argv[1]); REC = 4096
assert fuse_ok()
work = Path(tempfile.mkdtemp(prefix='efs-k137h-', dir=os.environ.get('TMPDIR')))
env = {k: v for k, v in os.environ.items() if not k.startswith('EFS_FAULT_')}
env['EFS_TRANSPORT'] = 'tcp'
c = Cluster(work, 'c', [1, 2, 3], env); A = B = None
try:
    c.start(1, quota='8G'); c.start(2, join=1, quota='8G'); c.start(3, join=1, quota='8G')
    for i in (1, 2, 3): c.wait_log(i, r'raft-host: formed: 3 members')
    c.wait_members([1, 2, 3], 3)
    A = Mount(c, 2, 'M0'); B = Mount(c, 3, 'N1')
    HELPER = subprocess.Popen(['bash'], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, env=env)
    fds = [os.open(A.path / f'C{i}', os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o644) for i in range(T)]
    for fd in fds: os.write(fd, b'a' * REC)
    os.kill(A.p.pid, signal.SIGSTOP)
    time.sleep(0.2)
    rs0, du0 = snap(c)
    res = []; t0 = time.time()
    def run(i):
        f = os.open(B.path / f'C{i}', os.O_WRONLY | os.O_APPEND)
        t = time.time()
        try: os.write(f, bytes([66]) * REC); e = 0
        except OSError as x: e = x.errno
        res.append((i, e, round(time.time() - t, 1)))
        os.close(f)
    ts = [threading.Thread(target=run, args=(i,)) for i in range(T)]
    for t in ts: t.start()
    samples = []
    while any(t.is_alive() for t in ts):
        time.sleep(1); samples.append(B.text().count('append-abandon ino='))
    for t in ts: t.join()
    wall = time.time() - t0
    rs1, du1 = snap(c)
    print('hold4: raft-status before:', rs0.strip()[:1500]); print('hold4: raft-status after:', rs1.strip()[:1500]); print(f'hold4: store bytes before {du0} after {du1} growth {[b - a for a, b in zip(du0, du1)]} in {wall:.1f} s', flush=True)
    ab = B.text().count('append-abandon ino=')
    per_s = [b - a for a, b in zip([0] + samples, samples)]
    errs = sorted(set(e for _, e, _ in res)); times = sorted(d for _, _, d in res)
    print('hold: call seconds sorted', times, flush=True)
    print(f'hold: T={T} wall {wall:.1f} s; errnos {errs} ok {sum(1 for _, e, _ in res if not e)}/{T}; call s min/max {times[0]}/{times[-1]}; B abandons {ab}; '
          f'abandons per second (1 s samples) max {max(per_s, default=0)} median {sorted(per_s)[len(per_s)//2] if per_s else 0}; B log bytes {len(B.text())}; '
          f'server abandon-retired lines {[c.log(i).count("append-abandon") for i in (1, 2, 3)]}', flush=True)
    tail = [l for l in B.text().splitlines() if 'append' in l or 'opid' in l][-3:]
    print('hold: B log tail', tail, flush=True)
finally:
    for m in (A, B):
        if m:
            try: os.kill(m.p.pid, signal.SIGCONT)
            except OSError: pass
    for m in (A, B):
        if m: m.close()
    if HELPER: HELPER.stdin.close()
    c.stop_all(); shutil.rmtree(work, ignore_errors=True)
