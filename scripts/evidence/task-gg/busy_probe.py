#!/usr/bin/env python3
"""K106 round 3, item 2: log volume of the early-end line. Three loopback members, nodes 2 and 3 answer every fragment PUT
BUSY (EFS_FAULT_PUT_BUSY_FILE) for 5 s while 4 writers loop create, write, fsync, close. Prints the number of put-early-exit
lines and of all client log lines. Linux host with FUSE, from the repository root:  TMPDIR=<dir> python3 scripts/evidence/task-gg/busy_probe.py"""
import os, subprocess, sys, tempfile, threading, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'tests'))
import k33_daemons as k  # noqa: E402

work = Path(tempfile.mkdtemp(prefix='efs-gg-busy-', dir=os.environ.get('TMPDIR')))
env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
env['EFS_TRANSPORT'] = 'tcp'
busy = work / 'busy'
c = k.Cluster(work, 'c', (1, 2, 3), env)
try:
    c.start(1)
    for i in (2, 3):
        c.start(i, join=1, extra_env={'EFS_FAULT_PUT_BUSY_FILE': str(busy)})
    c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
    m = k.Mount(c, 1, 'mnt')
    root = m.path / 'p'; root.mkdir()
    data = os.urandom(256 * 1024)
    end = time.time() + 12
    def run(t):
        d = root / f't{t}'; d.mkdir(); n = 0
        while time.time() < end:
            n += 1
            try:
                fd = os.open(d / f'f{n}', os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
                os.write(fd, data); os.fsync(fd); os.close(fd)
            except OSError:
                pass
    ts = [threading.Thread(target=run, args=(i,)) for i in range(4)]
    [t.start() for t in ts]
    time.sleep(3); busy.write_text('x'); time.sleep(5); busy.unlink()
    [t.join() for t in ts]
    log = m.text()
    print(f'put-early-exit lines={log.count("put-early-exit")} client log lines={len(log.splitlines())}', flush=True)
finally:
    c.stop_all()
    subprocess.run(['rm', '-rf', str(work)])
