#!/usr/bin/env python3
"""K490 red cell: a copy stored and lost within one run of a member still counts for a later fsync().

Ported from 4f9904870b (scripts/evidence/d166-c1b/k490_cell.py) to devel. Three members, member 3 stopped. Mount 1
writes and closes (two copies stored), one copy is removed from its member's store, a read() on mount 2 asks for it,
then mount 1 calls fsync(). Then the range is written again, with member 3 down and
with it back (the way out of the EIO), and 4 KiB of another such file is overwritten. RED (exit 1): fsync() returns 0 and the bytes cannot be read. PASS (exit 0): EIO.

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
NEW = DATA[::-1]  # what a rewrite puts in the same range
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
        got = (m.path / name).read_bytes()
        return 'the written bytes' if got == DATA else 'the new bytes' if got == NEW else 'OTHER BYTES'
    finally:
        m.close()


def write_at(path, data):
    """pwrite over an existing file, then fsync; what each call returned."""
    fd = os.open(path, os.O_RDWR)
    try:
        wrote = call(lambda: os.pwrite(fd, data, 0))
        return f'write {wrote}, fsync {call(lambda: os.fsync(fd) or 0)}'
    finally:
        os.close(fd)


def degraded_lost(name):
    """Written with member 3 down, one stored data copy removed, and asked for by a read()."""
    before = fragments()
    (w.path / name).write_bytes(DATA)
    new = {int(p.name.split('.')[1]): p for p in fragments() - before}
    assert len(new) == 2, f'expected two stored copies: {new}'
    fi = min(new)  # a data copy: a read asks for it
    new[fi].unlink()
    print(f'{name}: stored copies {sorted(new)}, removed {fi}')
    return call(lambda: read(name))


try:
    c.start(1)
    c.start(2, join=1)
    c.start(3, join=1)
    for i in (1, 2, 3):
        c.wait_log(i, r'raft-host: formed: 3 members')
    c.wait_members([1, 2, 3], 3)
    w = k.Mount(c, 1, 'w', env=env)
    c.stop(3, signal.SIGKILL)
    first = degraded_lost('f')
    time.sleep(3)
    synced = call(lambda: fsync(w.path / 'f'))
    after = call(lambda: read('f'))
    print(f'read before fsync: {first}\nfsync: {synced}\nread after fsync: {after}')
    # The way out: the whole range written again, member 3 down. And 4 KiB of another such file, which needs old bytes.
    print(f'rewrite f, member 3 down: {write_at(w.path / "f", NEW)}; read {call(lambda: read("f"))}')
    degraded_lost('part')
    print(f'4 KiB into part, member 3 down: {write_at(w.path / "part", NEW[:4096])}; read {call(lambda: read("part"))}')
    degraded_lost('g')
    g_sync = call(lambda: fsync(w.path / 'g'))
    print(f'g, member 3 down, fsync: {g_sync}')
    # Member 3 back, all three running: the lost fragment's stripe has one copy left and nothing can rebuild it.
    c.start(3, join=1)
    c.wait_members([1, 2, 3], 3)
    time.sleep(15)
    print(f'all members up, g: fsync {call(lambda: fsync(w.path / "g"))}, read {call(lambda: read("g"))}')
    print(f'all members up, rewrite g: {write_at(w.path / "g", NEW)}; read {call(lambda: read("g"))}')
    print(f'all members up, f again: fsync {call(lambda: fsync(w.path / "f"))}, read {call(lambda: read("f"))}')
    w.close()
    for line in (c.dir / 'w.log').read_text(errors='replace').splitlines():
        if any(x in line for x in ('fsync', 'degraded', 'proof', 'proven', 'need 2', 'EIO', 'failed')):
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
