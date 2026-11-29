#!/usr/bin/env python3
"""K201 mounted: while a lower chunk of a file is not stored, a second mount never sees the file's size pass it, and
overwrites and holes below the published size are published as before.

Three private daemons. The writing mount is tests/faults/fullwait-client, which holds one chunk's flush (chunk 0
unless said; EFS_FAULT_U1_HOLD, at most 8 s) until the test releases it; the other chunks are written meanwhile and
their PUTs land (waited for above the held chunk; one below it can queue behind the held one).
Every look happens inside the hold, after the writer logged those PUTs, wrote one byte past the end and logged the
REPORT that write() asked for.
- new: a new file. The second mount sees size 0, and all of it after the release and close(). Without the rule: size
  1 MiB with zeros below it.
- killed: the same, then the writer is killed. A fresh mount sees size 0.
- overwrite: the file was stored by another mount. The second mount sees the new chunks 1-7, the old chunk 0 and the
  same size (the published size comes from a server reply).
- hole: ftruncate() to 1 MiB first. Chunk 0 reads zeros, chunks 1-7 the new bytes (the published size comes from this
  mount's truncate).
- rewrite (K190's shape): O_TRUNC on a stored file, written front to back with chunk 3 held. The second mount sees at
  most 3 chunks, all new. Without the rule: 1 MiB with zeros at chunk 3.
Not covered: the cut of a chunk partly stored, the forced unmount (tests/test_k201_ordered_size.py and
scripts/evidence/k201/repro.py), a granted append, a file written by several mounts at once, and publication while the
writer makes no further call (it has none, with or without the rule: scripts/evidence/k201/repro.py late).
Arguments: the cases to run (default all). On a tree without the rule new, killed and rewrite fail and overwrite and
hole pass. Skipped (NOTRUN) without FUSE.
"""
import os, re, signal, sys, tempfile, time
from pathlib import Path

import k33_daemons
plain = k33_daemons.FUSE
from k33_daemons import Cluster, Mount, fuse_ok, payload

if not fuse_ok():
    print('K201 mounted: NOTRUN (FUSE unavailable)')
    raise SystemExit(0)
CASES = sys.argv[1:] or ['new', 'killed', 'overwrite', 'hole', 'rewrite']
assert set(CASES) <= {'new', 'killed', 'overwrite', 'hole', 'rewrite'}, CASES
BLK, N = 1 << 17, 8
SIZE, TAIL = N * BLK, b'x'
work = Path(tempfile.mkdtemp(prefix='efs-k201m-', dir=os.environ.get('TMPDIR')))
env = {k: v for k, v in os.environ.items() if not k.startswith('EFS_FAULT_')}
c = Cluster(work, 'k201m', [1, 2, 3], env)


def held_writer(name):
    hold, fifo = work / f'{name}.hold', work / f'{name}.release'
    os.mkfifo(fifo)
    release = os.open(fifo, os.O_RDWR | os.O_NONBLOCK)
    k33_daemons.FUSE = k33_daemons.root / 'tests/faults/fullwait-client'
    try:
        m = Mount(c, 1, name, env=dict(env, EFS_FAULT_U1_HOLD=str(hold), EFS_DCACHE_TRACE='1'))
    finally:
        k33_daemons.FUSE = plain
    return m, hold, fifo, release


def wait_flushed(m, fd, data, mark, lines):
    """Wait for every awaited line in the log after mark, 5 s in all; lines maps a chunk to the line its flush logs.
    The write-behind sweep can drop the kick of a full chunk stored while it walks (devel does so too). That chunk
    then waits for a later full-chunk write(), and each later kick flushes one chunk, the first in table order. So
    every 0.5 s the first chunk whose line is missing is written again; a put-record must then follow that write()."""
    since = dict.fromkeys(lines, mark)
    for attempt in range(10):
        try:
            return m.wait_log(r'(?s)\A' + ''.join(rf'(?=.{{{since[c]}}}.*{lines[c]})' for c in lines), 0.5)
        except AssertionError:
            if attempt == 9:
                raise
        log = m.text()
        ci = next((c for c in lines if not re.search(lines[c], log[since[c]:])), None)
        if ci is not None:
            if 'put-record' in lines[ci]:
                since[ci] = len(log)
            assert os.pwrite(fd, data[ci * BLK:(ci + 1) * BLK], ci * BLK) == BLK


def write_held(m, hold, fifo, fd, data, k=0):
    """Written front to back with chunk k's flush held, the others stored, then one byte past the end: a landed PUT asks
    for no REPORT, the write() does, and that REPORT is sent while chunk k is held."""
    ino = os.fstat(fd).st_ino
    hold.write_text(f'detached {k} {fifo}\n')
    mark = len(m.text())
    for ci in range(N):
        assert os.pwrite(fd, data[ci * BLK:(ci + 1) * BLK], ci * BLK) == BLK
        if ci == k:  # before any chunk above it exists: one the held thread had picked would wait with it
            wait_flushed(m, fd, data, mark, {k: rf'u1-held phase=detached ino={ino} ci={k}\n'})
    # every PUT above the held one landed (one below it can sit behind the held one in the writer's own queue)
    wait_flushed(m, fd, data, mark, {ci: f'dcache ino={ino} ci={ci} put-record' for ci in range(k + 1, N)})
    mark2 = len(m.text())
    assert os.pwrite(fd, TAIL, SIZE) == 1  # stays in the writer's cache until close()
    m.wait_log(rf'(?s)\A.{{{mark2}}}.*report-irec ino={ino} ', 5)
    assert 'u1-released' not in m.text()[mark:], 'the hold ended before the look'
    return ino


def see(mount, name):
    fd = os.open(mount.path / name, os.O_RDONLY)
    try:
        size = os.fstat(fd).st_size
        return size, os.pread(fd, SIZE + 2, 0)
    finally:
        os.close(fd)


def still_held(m):
    assert not re.search(r'u1-released phase=detached', m.text()), 'the hold ended during the look'


try:
    for i in (1, 2, 3):
        c.start(i, join=None if i == 1 else 1)
    c.wait_members([1, 2, 3], 3)
    other = Mount(c, 1, 'other', env=env)
    new = payload('new', SIZE)

    if 'new' in CASES:
        w, hold, fifo, release = held_writer('w-new')
        fd = os.open(w.path / 'new', os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
        write_held(w, hold, fifo, fd, new)
        got = see(other, 'new')
        still_held(w)
        assert got == (0, b''), ('new, held', got[0])
        os.write(release, b'R')
        os.close(fd)
        got = see(other, 'new')
        assert got == (SIZE + 1, new + TAIL), ('new, after close', got[0])
        os.close(release)
        w.close()

    if 'killed' in CASES:
        w, hold, fifo, release = held_writer('w-killed')
        fd = os.open(w.path / 'killed', os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
        write_held(w, hold, fifo, fd, new)
        w.p.send_signal(signal.SIGKILL)
        w.p.wait()
        try:
            os.close(fd)
        except OSError:
            pass  # the mount is gone
        os.close(release)
        w.close()
        fresh = Mount(c, 1, 'fresh', env=env)
        got = see(fresh, 'killed')
        assert got == (0, b''), ('killed', got[0])
        fresh.close()

    old = payload('old', SIZE)
    with open(other.path / 'overwrite', 'xb') as f:
        f.write(old)
    for name, want_first in (('overwrite', old[:BLK]), ('hole', bytes(BLK))):
        if name not in CASES:
            continue
        w, hold, fifo, release = held_writer(f'w-{name}')
        if name == 'hole':
            fd = os.open(w.path / name, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
            os.ftruncate(fd, SIZE)
        else:
            fd = os.open(w.path / name, os.O_WRONLY)
        write_held(w, hold, fifo, fd, new)
        got = see(other, name)
        still_held(w)
        assert got == (SIZE, want_first + new[BLK:]), (
            name, got[0], [got[1][i * BLK:(i + 1) * BLK] == new[i * BLK:(i + 1) * BLK] for i in range(N)])
        os.write(release, b'R')
        os.close(fd)
        assert see(other, name) == (SIZE + 1, new + TAIL), (name, 'after close')
        os.close(release)
        w.close()
    if 'rewrite' in CASES:
        # K190's shape: another mount reads while this one empties the file and writes it again, front to back
        with open(other.path / 'rewrite', 'xb') as f:
            f.write(old)
        w, hold, fifo, release = held_writer('w-rewrite')
        fd = os.open(w.path / 'rewrite', os.O_WRONLY | os.O_TRUNC)
        write_held(w, hold, fifo, fd, new, 3)
        got = see(other, 'rewrite')
        still_held(w)
        assert got[0] <= 3 * BLK and got[1] == new[:got[0]], (
            'rewrite', got[0], [got[1][i * BLK:(i + 1) * BLK] == new[i * BLK:(i + 1) * BLK] for i in range(N)])
        print(f'K201 rewrite: size {got[0]} while chunk 3 was held')
        os.write(release, b'R')
        os.close(fd)
        assert see(other, 'rewrite') == (SIZE + 1, new + TAIL), ('rewrite', 'after close')
        os.close(release)
        w.close()
    other.close()
    print('K201 mounted PASS:', ' '.join(CASES))
finally:
    c.stop_all()
