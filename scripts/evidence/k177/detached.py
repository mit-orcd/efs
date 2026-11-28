#!/usr/bin/env python3
"""K177: three loopback members, refused close, lazy detach, members gone.
Run from a built repository: TMPDIR=/data1/tmp python3 scripts/evidence/k177/detached.py EVIDENCE.
Keeps text evidence only; removes its private cluster stores.
"""
import errno
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT/'tests'))
sys.path.insert(0, str(ROOT/'scripts'))
from client_processes import endpoint, stop_record_path
from k33_daemons import Cluster, Mount, mgmt, payload

out = Path(sys.argv[1]).resolve()
out.mkdir(parents=True, exist_ok=True)
work = Path(tempfile.mkdtemp(prefix='t6-detached-'))
env = dict(os.environ, EFS_FAULT_PACK_MIN_AGE_MS='600000')
c = Cluster(work, 'k177', [1, 2, 3], env)
m = None
try:
    subprocess.run(['uptime'], check=True)
    c.start(1); c.start(2, join=1); c.start(3, join=1, quota='4M')
    for i in (1, 2, 3):
        c.wait_log(i, r'raft-host: formed: 3 members')
    m = Mount(c, 1, 'mnt')
    def used():
        rc, text = mgmt(env, 'gc-status', c.ep(3))
        match = re.search(r'\bdata_usage_bytes=(\d+)', text)
        assert rc == 0 and match, text
        return int(match[1])
    now, charge, fills = used(), 0, 0
    while not charge or (4 << 20)-now >= charge:
        fd = os.open(m.path/('fill-%d' % fills), os.O_WRONLY|os.O_CREAT|os.O_EXCL, 0o644)
        os.write(fd, payload(str(fills), 1 << 20)); os.fsync(fd); os.close(fd)
        after = used(); charge = max(charge, after-now); now = after; fills += 1
        assert fills < 16
    fd = os.open(m.path/'held', os.O_WRONLY|os.O_CREAT|os.O_EXCL, 0o644)
    assert os.write(fd, payload('held', 300000)) == 300000
    try:
        os.close(fd)
        raise AssertionError('close did not refuse')
    except OSError as exc:
        assert exc.errno == errno.ENOSPC, exc
    print('close=ENOSPC, 300000-byte unit has unpublished data', flush=True)
    m.closing = True
    start = time.monotonic()
    subprocess.run(['fusermount3', '-uz', str(m.path)], check=True)
    for i in list(c.procs):
        c.expect_exit(i)
        c.procs[i].kill()
    for i in list(c.procs):
        c.wait_exit(i)
    with (out/'stack.txt').open('w') as f:
        subprocess.run(['gdb', '-batch', '-ex', 'set pagination off', '-ex', 'thread apply all bt',
                        '-p', str(m.p.pid)], stdout=f, stderr=subprocess.STDOUT, timeout=30)
    for flags in ([], ['--force-discard']):
        r = subprocess.run(['bash', 'scripts/client.sh', 'stop', *flags, str(m.path)],
                           cwd=ROOT, env=env, capture_output=True, text=True, timeout=90)
        print('stop %s rc=%d alive=%s elapsed=%.3f\n%s%s' %
              (flags, r.returncode, m.p.poll() is None, time.monotonic()-start, r.stdout, r.stderr), flush=True)
    try:
        rc = m.p.wait(timeout=90)
        print('natural exit rc=%d elapsed=%.3f' % (rc, time.monotonic()-start), flush=True)
    except subprocess.TimeoutExpired:
        print('still alive after %.3f seconds; owned PID SIGTERM' % (time.monotonic()-start), flush=True)
        t = time.monotonic(); m.p.terminate()
        print('SIGTERM rc=%d duration=%.3f' % (m.p.wait(timeout=30), time.monotonic()-t), flush=True)
finally:
    if m and m.p.poll() is None:
        m.p.kill(); m.p.wait()
    if m:
        m.log.close()
        c.mounts.remove(m)
        # The abrupt SIGTERM path cannot remove its stop record itself.
        for path in (endpoint(str(m.path)), stop_record_path(str(m.path))):
            Path(path).unlink(missing_ok=True)
    c.stop_all()
    for log in c.dir.glob('*.log'):
        shutil.copy2(log, out/log.name)
    shutil.rmtree(work)
