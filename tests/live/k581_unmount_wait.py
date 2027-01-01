#!/usr/bin/env python3
"""K581: how long the mount process stays after umount while two of three servers are stopped.

Three servers, one mount. Write 2 parts of 128 KiB without fsync(), stop two servers (own processes, by id),
run umount (scripts/client.sh stop), measure the seconds until the mount process has ended, print them.
No assertion on the time. The mount log is printed afterwards so that its lines can be read.
"""
import os, signal, subprocess, sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import k33_daemons  # noqa: E402
from k33_daemons import Cluster, Mount  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
k33_daemons.EFSD = ROOT / 'efsd'  # the production daemon
PART = 128 * 1024
work = Path(os.environ['K581_WORK']) if os.environ.get('K581_WORK') else Path(os.environ.get('TMPDIR', '/tmp'))
env = {k: v for k, v in os.environ.items() if not k.startswith('EFS_TEST_')}
c = Cluster(work, 'k581', [1, 2, 3], env)
m = None
try:
    c.start(1)
    c.start(2, join=1)
    c.start(3, join=1)
    c.wait_members((1, 2, 3), 3)
    c.wait_voters((1, 2, 3), lambda n, v: True)
    m = Mount(c, 1, 'k581-mnt')
    fd = os.open(m.path / 'k581-two-parts', os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
    body = bytes(range(256)) * (2 * PART // 256)
    written = 0
    while written < len(body):
        written += os.write(fd, body[written:])
    print(f'K581 wrote {written} bytes (2 parts of {PART}) without fsync', flush=True)
    for v in (2, 3):
        pid = c.procs[v].pid
        c.stop(v, signal.SIGKILL)
        print(f'K581 stopped server {v} pid {pid}', flush=True)
    t0 = time.monotonic()
    st = subprocess.run([str(ROOT / 'scripts/client.sh'), 'stop', str(m.path)],
                        capture_output=True, text=True, timeout=900)
    try:
        rc = m.p.wait(timeout=900)
    except subprocess.TimeoutExpired:
        rc = None
    secs = time.monotonic() - t0
    print(f'K581 umount rc={st.returncode} mount exit={rc} seconds until the mount process ended: {secs:.1f}', flush=True)
    print(st.stdout, st.stderr, flush=True)
    os.close(fd)
finally:
    if m is not None:
        m.log.close()
        print('==== mount log ====')
        print(Path(m.logp).read_text(errors='replace'), flush=True)
    c.stop_all()
    print('K581 fixture', work, flush=True)
