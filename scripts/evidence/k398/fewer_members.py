#!/usr/bin/env python3
"""K398: a mount left up while its cluster is re-formatted with FEWER members on the same addresses.

OLD members, mount A with a file open, then every member stops, the stores go, and three are formed again on the first
three addresses; mount B creates a file. Prints what A's calls return for 90 s (errno or value, how long each took) and
when, if ever, A prints its fence line. Usage: fewer_members.py OLD (4 or 6; needs make efsd efs-fuse efs-mgmt).
"""
import errno, os, shutil, sys, tempfile, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'tests'))
import k33_daemons as k  # noqa: E402

FENCED = 'Every call now fails EIO'
OLDN = int(sys.argv[1])
ids = list(range(1, OLDN + 1))
env = {n: v for n, v in os.environ.items() if not n.startswith('EFS_FAULT_')}
work = Path(tempfile.mkdtemp(prefix='efs-k398f-'))
c = k.Cluster(work, 'cluster', ids, env)


def form(n):
    for i in range(1, n + 1):
        c.start(i, join=None if i == 1 else 1, quota='1G')
    c.wait_members(list(range(1, n + 1)), n, timeout=180)


def put(path, data):
    fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    os.write(fd, data)
    os.fsync(fd)
    os.close(fd)


def reopen(path):
    fd = os.open(path, os.O_RDONLY)
    try:
        return os.read(fd, 4096)
    finally:
        os.close(fd)


seen = {}  # (label, result) -> [count, first s, last s, longest call s]
mounts = []
try:
    form(OLDN)
    a = k.Mount(c, 1, 'a')
    mounts.append(a)
    put(a.path / 'f', b'old cluster\n')
    reading = os.open(a.path / 'f', os.O_RDONLY)
    assert os.pread(reading, 4096, 0) == b'old cluster\n'
    for i in ids:
        c.stop(i)
    for i in ids:
        shutil.rmtree(c.dir / f'n{i}')
        (c.dir / f'n{i}.log').rename(c.dir / f'old-n{i}.log')
    form(3)
    t0 = time.monotonic()
    b = k.Mount(c, 2, 'b')
    mounts.append(b)
    put(b.path / 'other-file', b'NEW CLUSTER\n')
    fenced_at, n = None, 0
    while time.monotonic() - t0 < 90:
        calls = (('pread old descriptor', lambda: os.pread(reading, 4096, 0)),
                 ('fstat old descriptor', lambda: os.fstat(reading).st_size),
                 ('stat old name', lambda: os.stat(a.path / 'f').st_size),
                 ('open+read old name', lambda: reopen(a.path / 'f')),
                 ('open+read new name', lambda: reopen(a.path / 'other-file')),
                 ('listdir', lambda: tuple(sorted(os.listdir(a.path)))),
                 ('create+fsync', lambda: put(a.path / f'made-{n}', b'x') or 'ok'))
        for label, fn in calls:
            s = time.monotonic()
            try:
                got = fn()
            except OSError as e:
                got = errno.errorcode[e.errno]
            took = time.monotonic() - s
            if isinstance(got, tuple):
                got = tuple(x for x in got if not x.startswith('made-'))
            row = seen.setdefault((label, repr(got)), [0, s - t0, 0, 0])
            row[0] += 1
            row[2], row[3] = s - t0, max(row[3], took)
            if fenced_at is None and FENCED in a.text():
                fenced_at = time.monotonic() - t0
        n += 1
        time.sleep(1)
    print(f'old members {OLDN}, new 3, watched 90 s, {n} rounds; fence line: '
          f'{"never" if fenced_at is None else f"at {fenced_at:.1f} s"}')
    for (label, got), (count, first, last, longest) in sorted(seen.items()):
        print(f'  {label}: {got[:60]}  x{count}, {first:.1f}..{last:.1f} s, longest call {longest:.1f} s')
    lines = [x for x in a.text().splitlines() if 'cluster' in x.lower()]
    print(f'  A log lines naming a cluster: {len(lines)}')
    for x in lines[:5]:
        print('   ', x[:200])
    try:
        os.close(reading)
    except OSError:
        pass
finally:
    for m in mounts:
        m.close()
    c.stop_all()
