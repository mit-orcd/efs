#!/usr/bin/env python3
"""K344 cell: fsync() after each of two members went through 8 or more incarnations.

Usage: EFS_STORE_ROOT=DIR TMPDIR=DIR python3 incarnations.py [BUILT_TREE]
BUILT_TREE (default: this repository) supplies tests/k33_daemons.py and the
binaries (efsd fault build, efs-fuse, efs-mgmt). RESTARTS (default 9) is the
number of SIGKILL + restart cycles of members 2 and 3 each, one down at a time.

A writer holds one descriptor, writes 1 MiB with all three members up, then
writes on while members are killed and restarted. Then close(), open
O_WRONLY|O_APPEND, fsync(), and a read through a new mount. Exit 0 only when
fsync() returned 0 and the cold read is exact.
"""
import os, re, signal, sys, tempfile, time
from pathlib import Path
TREE = Path(sys.argv[1] if len(sys.argv) > 1 else Path(__file__).resolve().parents[3]).resolve()
sys.path.insert(0, str(TREE / 'tests'))
from k33_daemons import Cluster, Mount, fuse_ok, payload  # noqa: E402

RESTARTS = int(os.environ.get('RESTARTS', '9'))
BASE, PIECE = 1024 * 1024, 64 * 1024
assert fuse_ok(), 'no /dev/fuse, fusermount3 or efs-fuse'
work = Path(tempfile.mkdtemp(prefix='efs-k344-', dir=os.environ.get('TMPDIR')))
env = {k: v for k, v in os.environ.items() if not k.startswith('EFS_FAULT_')}
data = payload('F', BASE + 2 * 2 * RESTARTS * PIECE)


def frags(c, i):
    return [n for _, _, ns in os.walk(c.dir / f'n{i}' / 'data' / 'exports') for n in ns
            if re.match(r'^\d+\.\d+\.\d+$', n)]


def fsync_errno(path):
    fd = os.open(path, os.O_WRONLY | os.O_APPEND)
    try:
        os.fsync(fd)
        return 0
    except OSError as e:
        return e.errno
    finally:
        os.close(fd)


c = Cluster(work, 'k344', [1, 2, 3], env)
t0 = time.time()
try:
    c.start(1)
    c.start(2, join=1)
    c.start(3, join=1)
    for i in (1, 2, 3):
        c.wait_log(i, r'raft-host: formed: 3 members')
    a = Mount(c, 1, 'mnt-a')
    f = open(a.path / 'F', 'wb', buffering=0)
    off = f.write(data[:BASE])
    assert off == BASE
    end = time.time() + 30
    while not all(frags(c, i) for i in (1, 2, 3)):
        assert time.time() < end, 'the first 1 MiB never reached the three stores'
        time.sleep(0.2)
    time.sleep(2)  # the members' own barriers (200 ms window) record it under incarnation 1
    for r in range(RESTARTS):
        for m in (2, 3):
            c.stop(m, sig=signal.SIGKILL)
            off += f.write(data[off:off + PIECE])  # written while member m is down
            c.restart(m)
            c.wait_log(m, r'recovery: verified in \d+ ms', timeout=120)
            off += f.write(data[off:off + PIECE])
        print(f'round {r + 1}/{RESTARTS}: members 2 and 3 are at incarnation {r + 2} '
              f'[{time.time() - t0:.0f} s]', flush=True)
    assert off == len(data), (off, len(data))
    close_err = 0
    try:
        f.close()
    except OSError as e:
        close_err = e.errno
    first, second = fsync_errno(a.path / 'F'), fsync_errno(a.path / 'F')
    log = a.logp.read_text(errors='replace')
    a.close()
    b = Mount(c, 1, 'mnt-b')
    got = (b.path / 'F').read_bytes()
    for line in log.splitlines():
        if re.search(r'DATA_PROVE|barrier history|need 2|I/O error', line):
            print('  mount:', line)
    print(f'close() errno={close_err}; fsync() on a fresh descriptor errno={first}, again errno={second}; '
          f'cold read {len(got)} of {len(data)} bytes, {"exact" if got == data else "DIFFERS"} '
          f'[{time.time() - t0:.0f} s]')
    ok = close_err == 0 and first == 0 and second == 0 and got == data
    print('K344 incarnations:', 'PASS' if ok else 'FAIL')
    sys.exit(0 if ok else 1)
finally:
    c.stop_all()
