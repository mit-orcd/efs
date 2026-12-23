#!/usr/bin/env python3
"""K398 rebase red, mounted: an fsync() that is running when the fence comes does not return 0.

Three members; a writer process writes and calls fsync(). Member 3 holds its COMMIT reply (EFS_FAULT_DEST_FILE, the
faults build). While it holds, members 1 and 2 are stopped and a new cluster is formed at their addresses, so two of
three refuse the mount and it is fenced. Then member 3 answers. fsync() must not return 0.

NOTRUN (rc 2) when the fsync() ended before the mount logged the fence.
Needs FUSE, tests/faults/efsd, efs-fuse and efs-mgmt; EFS_STORE_ROOT and EFS_MOUNT_ROOT set.
"""
import os, subprocess, sys, tempfile, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import k33_daemons as k

HOLD_S = 25
WRITER = r'''
import os, sys, time
fd = os.open(sys.argv[1], os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
os.write(fd, b'x' * 1048576)
print('written', flush=True)
while not os.path.exists(sys.argv[2]):
    time.sleep(0.05)
t = time.time()
try:
    os.fsync(fd)
    print('fsync 0 after %.1f s' % (time.time() - t), flush=True)
except OSError as e:
    print('fsync errno %d after %.1f s' % (e.errno, time.time() - t), flush=True)
'''
env = {key: val for key, val in os.environ.items() if not key.startswith('EFS_FAULT_')}
work = Path(tempfile.mkdtemp(prefix='efs-k398-fsync-', dir=os.environ.get('TMPDIR')))
fault, go, out = work / 'hold', work / 'go', work / 'writer.out'
old = k.Cluster(work, 'old', [1, 2, 3], env)
new = k.Cluster(work, 'new', [1, 2, 3], env)
m = w = None
try:
    old.start(1)
    old.start(2, join=1)
    old.start(3, join=1, extra_env={'EFS_FAULT_DEST_FILE': str(fault)})
    old.wait_members([1, 2, 3], 3)
    m = k.Mount(old, 1, 'w')
    with open(out, 'w') as sink:
        w = subprocess.Popen([sys.executable, '-c', WRITER, str(m.path / 'f'), str(go)], stdout=sink,
                             stderr=subprocess.STDOUT)
    end = time.time() + 60
    while 'written' not in out.read_text():
        assert time.time() < end and w.poll() is None, 'writer: ' + out.read_text()
        time.sleep(0.1)
    fault.write_text(f'slow:{HOLD_S * 1000} commit\n')
    go.touch()
    old.wait_log(3, r'fault: EFS_FAULT_DEST_FILE slow:\d+ commit')
    old.stop(1)
    old.stop(2)
    new.ports[1], new.ports[2] = old.ports[1], old.ports[2]
    new.start(1)
    new.start(2, join=1)
    new.start(3, join=1)
    m.wait_log(r'answer as another cluster', timeout=HOLD_S)
    running = w.poll() is None
    w.wait(timeout=90)
    got = out.read_text().split('\n')[1]
    if not running:
        print(f'K398: NOTRUN, fsync() ended before the fence was logged ({got})')
        sys.exit(2)
    print(f'K398: {got}; fence logged while it ran')
    assert not got.startswith('fsync 0'), 'fsync() returned 0 on a fenced mount:\n' + m.text()[-1500:]
    print('K398: a running fsync() does not return 0 once the mount is fenced PASS')
finally:
    if w and w.poll() is None:
        w.kill()
    if m:
        m.close()
    new.stop_all()
    old.stop_all()
