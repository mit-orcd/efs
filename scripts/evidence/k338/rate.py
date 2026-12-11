"""Single-writer write rates on a private 3-member cluster. Run from the tree under test."""
import os, shutil, sys, tempfile, time, json
from pathlib import Path
sys.path.insert(0, str(Path.cwd() / 'tests'))
from k33_daemons import Cluster, Mount, cached  # noqa: E402

CS = 128 * 1024
N = 200


def loop(fd, append=False, n=N):
    data = os.urandom(CS)
    t = time.monotonic()
    for i in range(n):
        assert (os.write(fd, data) if append else os.pwrite(fd, data, i * CS)) == CS
        os.fsync(fd)
    return round(n / (time.monotonic() - t), 1)


work = Path(tempfile.mkdtemp(prefix='efs-rate-', dir=os.environ['TMPDIR']))
env = dict(os.environ, EFS_TRANSPORT='tcp')
c = Cluster(work, 'c', [1, 2, 3], env)
try:
    c.start(1); c.start(2, join=1); c.start(3, join=1)
    for i in (1, 2, 3):
        c.wait_log(i, r'raft-host: formed: 3 members')
    c.wait_members([1, 2, 3], 3)
    a, b = Mount(c, 1, 'A'), Mount(c, 2, 'B')
    out = {}
    # one writer, sole open: 256 x 1 MiB, one fsync
    fd = os.open(a.path / 'big', os.O_WRONLY | os.O_CREAT, 0o644)
    mib = os.urandom(1 << 20)
    t = time.monotonic()
    for i in range(256):
        os.write(fd, mib)
    os.fsync(fd)
    out['stream_MiBps'] = round(256 / (time.monotonic() - t), 1)
    os.close(fd)
    fd = os.open(a.path / 'solo', os.O_WRONLY | os.O_CREAT, 0o644)
    out['solo_extend_fsync_per_s'] = loop(fd)
    os.close(fd)
    # a second mount holds the file open: every pwrite() publishes before it returns
    fd = cached(os.open(a.path / 'shared', os.O_WRONLY | os.O_CREAT, 0o644))
    other = cached(os.open(b.path / 'shared', os.O_RDONLY))
    out['shared_extend_fsync_per_s'] = loop(fd)
    os.close(fd); os.close(other)
    fd = os.open(a.path / 'app', os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o644)
    out['append_fsync_per_s'] = loop(fd, True, 50)
    os.close(fd)
    pins = sum(c.log(i).count('K338-PIN') for i in (1, 2, 3))
    out['k338_pins'] = pins
    print('RATE ' + json.dumps(out), flush=True)
finally:
    c.stop_all()
    shutil.rmtree(work, ignore_errors=True)
