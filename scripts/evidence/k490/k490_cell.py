#!/usr/bin/env python3
"""K490 red cell: a copy stored and lost within one run of a member still counts for a later fsync().

Ported from 4f9904870b (scripts/evidence/d166-c1b/k490_cell.py) to devel. Three members, member 3 stopped. Mount 1
writes and closes (two copies stored), one copy is removed from its member's store, a read() on mount 2 asks for it,
then mount 1 calls fsync(). RED (exit 1): fsync() returns 0 and the bytes cannot be read. PASS (exit 0): EIO.

Built tree, EFS_STORE_ROOT set to the run's directory on the data volume, on a host that may mount:
    python3 scripts/evidence/k490/k490_cell.py
"""
import errno, os, signal, sys, tempfile, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'tests'))
import k33_daemons as k  # noqa: E402

if not (Path(__file__).resolve().parents[3] / 'tests/faults/efsd').exists():
    print('K490 cell NOTRUN: build tests/faults/efsd first')
    sys.exit(77)
DATA = (bytes(range(1, 252)) * 523)[:128 * 1024]
work = Path(tempfile.mkdtemp(prefix='efs-k490-', dir=os.environ.get('TMPDIR')))
env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
c = k.Cluster(work, 'c', [1, 2, 3], env)


def fragments():
    return {p for i in (1, 2, 3) for p in (c.dir / f'n{i}').resolve().rglob('0.*.*')}


def call(f):
    try:
        return f()
    except OSError as e:
        return errno.errorcode[e.errno]


def fsync(path):
    fd = os.open(path, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)
    return '0'


def read(name):
    m = k.Mount(c, 2, f'r{time.monotonic_ns()}', env=env)
    try:
        return 'the written bytes' if (m.path / name).read_bytes() == DATA else 'OTHER BYTES'
    finally:
        m.close()


try:
    c.start(1)
    c.start(2, join=1)
    c.start(3, join=1)
    for i in (1, 2, 3):
        c.wait_log(i, r'raft-host: formed: 3 members')
    c.wait_members([1, 2, 3], 3)
    w = k.Mount(c, 1, 'w', env=env)
    c.stop(3, signal.SIGKILL)
    before = fragments()
    (w.path / 'f').write_bytes(DATA)
    new = {int(p.name.split('.')[1]): p for p in fragments() - before}
    assert len(new) == 2, f'expected two stored copies: {new}'
    fi = min(new)  # a data copy: a read asks for it
    new[fi].unlink()
    print(f'stored copies {sorted(new)}, removed {fi}')
    first = call(lambda: read('f'))
    time.sleep(3)
    synced = call(lambda: fsync(w.path / 'f'))
    after = call(lambda: read('f'))
    print(f'read before fsync: {first}\nfsync: {synced}\nread after fsync: {after}')
    # Member 3 back, all three running: its fragment was never stored, so one copy is left and nothing can rebuild.
    c.start(3, join=1)
    c.wait_members([1, 2, 3], 3)
    time.sleep(15)
    print(f'all members up, fragments stored: {sorted(int(p.name.split(".")[1]) for p in fragments() - before)}')
    print(f'all members up, fsync: {call(lambda: fsync(w.path / "f"))}')
    print(f'all members up, read: {call(lambda: read("f"))}')
    w.close()
    for line in (c.dir / 'w.log').read_text(errors='replace').splitlines():
        if any(x in line for x in ('fsync', 'degraded', 'proof', 'proven', 'need 2')):
            print('mount:', line[:200])
    if first != 'EIO' or after != 'EIO':
        print('K490 cell NOTRUN: the removed copy was still readable')
        sys.exit(77)
    red = synced == '0'
    print('K490 cell', 'RED: fsync() 0, the bytes cannot be read' if red else f'PASS: fsync() {synced}')
finally:
    c.stop_all()
    print(f'logs: {work}')
sys.exit(1 if red else 0)
