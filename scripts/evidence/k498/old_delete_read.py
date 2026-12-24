#!/usr/bin/env python3
"""K398: what read() returns after an old cluster's leftover deletion has reached two members of a new cluster.

Old cluster of four. Files are unlinked while the members with node ids 1 and 4 are down; the other two (a majority
of both metadata groups) stop. A new cluster of three is formed with two of its members at those two addresses, and
files are written and fsync()ed. The old two start again. A fresh mount of the new cluster then reads the files.
CONTROL=1 skips the unlink, so the old pair has nothing to delete.

Run from a built tree with EFS_STORE_ROOT, EFS_MOUNT_ROOT and TMPDIR set:  python3 old_delete_read.py
An observation, not a test: it prints what it saw.
"""
import errno, os, sys, tempfile, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'tests'))
import k33_daemons as k

FILES, SIZE = 4, 1 << 20
control = os.environ.get('CONTROL') == '1'
env = {key: val for key, val in os.environ.items() if not key.startswith('EFS_FAULT_')}
work = Path(tempfile.mkdtemp(prefix='efs-k398-read-', dir=os.environ.get('TMPDIR')))
old = k.Cluster(work, 'old', [1, 2, 3, 4], env)
new = k.Cluster(work, 'new', [1, 2, 3], env)
mounts = []


def mount(c, i, name):
    m = k.Mount(c, i, name)
    mounts.append(m)
    return m


def unmount(m):
    m.close()
    mounts.remove(m)


def frags():
    return [k.fragments(new.dir / f'n{i}') for i in (1, 2, 3)]


def read_all(path):
    got, fd = b'', None
    try:
        fd = os.open(path, os.O_RDONLY)
        while True:
            chunk = os.read(fd, 65536)
            if not chunk:
                return f'{len(got)} bytes, ' + ('the bytes written' if got == b'n' * SIZE else 'OTHER BYTES')
            got += chunk
    except OSError as e:
        return f'{"open" if fd is None else "read"}() = -1 {errno.errorcode[e.errno]} after {len(got)} bytes'
    finally:
        if fd is not None:
            os.close(fd)


try:
    old.start(1)
    for i in (2, 3, 4):
        old.start(i, join=1)
    old.wait_members([1, 2, 3, 4], 4)
    table = old.members(1)
    start_of = {node: i for node, v in table.items() for i in (1, 2, 3, 4) if v[0] == old.ep(i)}
    down, up = [start_of[1], start_of[4]], [start_of[2], start_of[3]]
    m = mount(old, up[0], 'a')
    for n in range(FILES):
        with open(m.path / f'f{n}', 'xb') as f:
            f.write(b'o' * SIZE)
            f.flush()
            os.fsync(f.fileno())
    for i in down:
        old.stop(i)
    if not control:
        for n in range(FILES):
            os.unlink(m.path / f'f{n}')
    unmount(m)
    for i in up:
        old.stop(i)

    new.ports[1], new.ports[2] = old.ports[down[0]], old.ports[down[1]]
    new.start(1)
    new.start(2, join=1)
    new.start(3, join=1)
    new.wait_members([1, 2, 3], 3)
    m = mount(new, 3, 'w')
    for n in range(FILES):
        with open(m.path / f'f{n}', 'xb') as f:
            f.write(b'n' * SIZE)
            f.flush()
            os.fsync(f.fileno())
    unmount(m)
    before = frags()
    print(f'control={int(control)} fragments per new member before: {before}', flush=True)

    for i in up:
        old.start(i, extra_env={'EFS_GC_DBG': '1'})
    deadline = time.monotonic() + 90
    while time.monotonic() < deadline:
        time.sleep(1)
        now = frags()
        if sum(1 for a, b in zip(now, before) if a == 0 and b) >= 2:
            break
    print(f'fragments per new member after: {frags()}', flush=True)
    for i in up:
        print(f'old member start {i}: ' + '; '.join(sorted({ln.split('raft-host: ')[1] for ln in
              old.last_run(i).splitlines() if 'gc reclaim batch node=' in ln})), flush=True)
    m = mount(new, 3, 'r')
    for n in range(FILES):
        t = time.monotonic()
        print(f'f{n}: {read_all(m.path / f"f{n}")} ({time.monotonic() - t:.1f} s)', flush=True)
finally:
    for m in mounts:
        m.close()
    new.stop_all()
    old.stop_all()
