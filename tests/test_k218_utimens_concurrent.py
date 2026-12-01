#!/usr/bin/env python3
"""K218: utimens() from eight processes on eight files through one mount returns 0 on a healthy cluster.

Three members on loopback (tests/k33_daemons.py), group 0 led by member 2 and group 2 by member 3, one mount on
member 1. Each process calls utime() on its own file for 5 s. Every call must succeed, and every file must hold the
last time its process set. Before the fix about one call in eight returned -1 EBUSY with the times unchanged: the
calls of one mount all rewrote one receipt window under an exclusive intent.

Skipped (NOTRUN, exit 0) without /dev/fuse, fusermount3 or efs-fuse.
"""
import collections, os, shutil, subprocess, sys, tempfile, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import k33_daemons as k  # noqa: E402

for binary in (k.EFSD, k.MGMT):
    if not binary.exists():
        sys.exit(f'{binary} missing: build it with make')
if not k.fuse_ok():
    print('K218 concurrent utimens: NOTRUN (no /dev/fuse, fusermount3 or efs-fuse)')
    sys.exit(0)

PROCESSES, SECONDS, BASE = 8, 5, 1700000000000000000
# argv: path, start (wall clock). Prints the calls made, the last value that returned 0, then the errnos.
WORKER = '''
import errno, os, sys, time
path, start = sys.argv[1], float(sys.argv[2])
time.sleep(max(0, start - time.time()))
calls, last, failed, end = 0, 0, [], time.monotonic() + %d
while time.monotonic() < end:
    value = %d + calls * 1000
    try:
        os.utime(path, ns=(value, value))
        last = value
    except OSError as e:
        failed.append(errno.errorcode.get(e.errno, str(e.errno)))
    calls += 1
print(calls, last, *failed)
''' % (SECONDS, BASE)

env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
env['EFS_TRANSPORT'] = k.run_transport(env)
work = Path(tempfile.mkdtemp(prefix='efs-k218-', dir=os.environ.get('TMPDIR')))
c = k.Cluster(work, 'k218', [1, 2, 3], env)
try:
    c.start(1)
    for i in (2, 3):
        c.start(i, join=1)
    for i in (1, 2, 3):
        c.wait_log(i, r'raft-host: formed: 3 members')
    k.place_leaders(c, 2, groups=(0,))
    k.place_leaders(c, 3, groups=(2,))
    m = k.Mount(c, 1, 'mnt')
    files = [m.path / f'f{w}' for w in range(PROCESSES)]
    for f in files:
        f.write_bytes(b'x')
    start = time.time() + 1.0
    workers = [subprocess.Popen([sys.executable, '-c', WORKER, str(f), str(start)], stdout=subprocess.PIPE, text=True)
               for f in files]
    said = [w.communicate(timeout=SECONDS + 60)[0].split() for w in workers]
    assert all(w.returncode == 0 for w in workers), said
    calls = [int(s[0]) for s in said]
    failed = collections.Counter(e for s in said for e in s[2:])
    print(f'K218: {sum(calls)} calls in {SECONDS} s, per process {calls}, failed {dict(failed)}', flush=True)
    assert all(calls), f'SETUP: a process made no call: {calls}'
    assert not failed, f'K218 FAIL: utimens() failed {sum(failed.values())} of {sum(calls)} calls: {dict(failed)}'
    for f, s in zip(files, said):
        st = os.stat(f)
        assert (st.st_atime_ns, st.st_mtime_ns) == (int(s[1]), int(s[1])), \
            f'K218 FAIL: {f.name} holds {st.st_atime_ns}/{st.st_mtime_ns}, the last call set {s[1]}'
    m.close()
finally:
    c.stop_all()
    shutil.rmtree(work, ignore_errors=True)
print('K218 concurrent utimens: PASS')
