#!/usr/bin/env python3
"""The defect found beside K272, not fixed by it: a REPORT is refused after an unpublished O_APPEND write().

One mount: write() on O_APPEND descriptor B, then an extending pwrite() through A, then fsync(A) (`fsync-*`) or a
second write() on B and fsync(A) (`again-*`). Prints each call's errno, the bytes read afterwards and the time taken;
exit 1 if any case fails a call or reads other bytes. A refused case takes about 2 minutes. Run from a tree with
`make EFS_FAULTS=1 efs-fuse efs-mgmt tests/faults/efsd`: python3 scripts/evidence/k272/refused_report.py [case ...]
TMPDIR holds the cluster.
"""
import errno, os, shutil, sys, tempfile, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'tests'))
from k33_daemons import Cluster, Mount
from test_k272_append_second_fd import CS, TAIL, data, say

SHAPES = {'two-chunks': (100, 2 * CS), 'one-chunk': (100, 1000), 'far': (4 * CS, 1000)}


def run(path, then, shape):
    at, n = SHAPES[shape]
    a = os.open(path, os.O_RDWR | os.O_CREAT, 0o644)
    b = os.open(path, os.O_WRONLY | os.O_APPEND)
    start, said = time.monotonic(), []
    want = data(100) + bytes(at - 100) + data(n, at)
    try:
        os.write(b, data(100))
        os.pwrite(a, data(n, at), at)
        if then == 'again':
            os.write(b, TAIL)
            want += TAIL
        os.fsync(a)
    except OSError as e:
        said.append(errno.errorcode[e.errno])
    for fd in (a, b):
        try:
            os.close(fd)
        except OSError as e:
            said.append('close ' + errno.errorcode[e.errno])
    try:
        read = say(want, path.read_bytes())
    except OSError as e:
        read = 'read ' + errno.errorcode[e.errno]
    ok = not said and not read
    print(f'RESULT {then}-{shape}: {", ".join(said) or "calls ok"}; {read or "bytes right"}; '
          f'{time.monotonic() - start:.1f} s', flush=True)
    return ok


def main():
    cases = sys.argv[1:] or [f'{then}-{shape}' for then in ('fsync', 'again') for shape in SHAPES]
    work = Path(tempfile.mkdtemp(prefix='efs-k272r-', dir=os.environ.get('TMPDIR')))
    env = {k: v for k, v in os.environ.items() if not k.startswith(('EFS_FAULT_', 'EFS_TEST_'))}
    env.setdefault('EFS_TRANSPORT', 'tcp')
    c = Cluster(work, 'c', [1, 2, 3], env)
    bad = []
    try:
        c.start(1); c.start(2, join=1); c.start(3, join=1)
        for i in (1, 2, 3):
            c.wait_log(i, r'raft-host: formed: 3 members')
        c.wait_members([1, 2, 3], 3)
        mount = Mount(c, 1, 'a', env=env)
        for i, name in enumerate(cases):
            if not run(mount.path / f'{name}-{i}', *name.split('-', 1)):
                bad.append(name)
    finally:
        c.stop_all()
        shutil.rmtree(work, ignore_errors=True)
    print(f'refused REPORT: {"FAIL " + str(bad) if bad else "PASS"} ({len(cases)} cases)')
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main())
