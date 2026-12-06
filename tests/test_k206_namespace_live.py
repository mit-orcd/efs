#!/usr/bin/env python3
"""K206: rename() and link() on a mount must not cut that mount's unflushed writes off the file.

Three loopback daemons (tests/k33_daemons.py), mounts a and b. Each cell: a new file with 128 KiB synced, then a
4 KiB pwrite() on a that is not flushed, one namespace call on a, then at once a pread() through the descriptor held
since before the call and stat() on a, fsync(), size and bytes on a and on b, close(), and b again; after rename() the
old name must be gone on both. Placements: the root, a subdirectory, across both; a live target; a stale name (a made
it, b removed or renamed it) for link() and, as a directory, for rename(); controls that the mount's table replays.
Cells where b changes the file meanwhile and a has nothing newer: b appends (a must see the longer file at once) or
b truncates (the file is b's length). Where b truncates before a writes its tail, the hole and acknowledged tail survive the rename.
Exit 0 on pass, 1 on a failed cell; NOTRUN (exit 0) without FUSE."""
import os, shutil, sys, tempfile, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import k33_daemons as k  # noqa: E402

BASE, TAIL = b'b' * 131072, b't' * 4096
# name: (directory of f, directory of g, call, state of g before the call, extra)
CELLS = {
    'rename-root': ('', '', os.rename, None, ''),
    'rename-root-over': ('', '', os.rename, 'live', ''),
    'rename-root-append': ('', '', os.rename, None, 'append'),
    'rename-dir-dir': ('d1', 'd2', os.rename, None, ''),
    'rename-root-dir': ('', 'd1', os.rename, None, ''),
    'rename-dir-root': ('d1', '', os.rename, None, ''),
    'rename-same-dir': ('d1', 'd1', os.rename, None, ''),
    'rename-stale-dir': ('d1', 'd1', os.rename, 'stale-dir', ''),
    'link-root-stale': ('', '', os.link, 'stale', ''),
    'link-root-stale-ren': ('', '', os.link, 'stale-ren', ''),
    'link-dir-stale': ('d1', 'd1', os.link, 'stale', ''),
    'link-root': ('', '', os.link, None, ''),
    'cut-rename-root': ('', '', os.rename, None, 'cut'),
    # A previously removed destination forces the same-directory fallback to merge inode fields.
    'cut-rename-same-dir': ('d1', 'd1', os.rename, 'stale-dir', 'cut'),
    'cut-synced-rename-root': ('', '', os.rename, None, 'cut-synced'),
    'grown-rename-root': ('', '', os.rename, None, 'grown'),
    'grown-rename-dir-dir': ('d1', 'd2', os.rename, None, 'grown'),
    'grown-link-root-stale': ('', '', os.link, 'stale', 'grown'),
}


def look(path):
    """(stat size, bytes read to end of file)"""
    with open(path, 'rb') as f:
        data = f.read()
    return os.stat(path).st_size, data


def cell(a, b, name, failed):
    df, dg, call, state, extra = CELLS[name]
    f, g = a / df / (name + '.f'), a / dg / (name + '.g')
    other = b / dg / g.name
    fd = os.open(f, os.O_RDWR | os.O_CREAT | os.O_EXCL | (os.O_APPEND if extra == 'append' else 0), 0o644)
    os.pwrite(fd, BASE, 0)
    os.fsync(fd)
    if state == 'live':
        os.close(os.open(g, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644))
    elif state:
        if state == 'stale-dir':
            os.mkdir(g)
        else:
            os.close(os.open(g, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644))
        os.stat(g)
        if state == 'stale-ren':
            os.rename(other, str(other) + '.away')
        elif state == 'stale-dir':
            os.rmdir(other)
        else:
            os.unlink(other)
        end = time.monotonic() + 20
        while os.path.lexists(g):  # until a's kernel asks again
            assert time.monotonic() < end, name + ': a still sees the removed name'
            time.sleep(0.05)
    want = BASE + TAIL
    if extra == 'cut':
        os.truncate(b / df / f.name, 4096)
        assert os.pwrite(fd, TAIL, len(BASE)) == len(TAIL)
        want = BASE[:4096] + bytes(len(BASE) - 4096) + TAIL
    elif extra == 'cut-synced':
        want = BASE[:4096]
    elif extra == 'grown':
        bfd = os.open(b / df / f.name, os.O_WRONLY)
        os.pwrite(bfd, TAIL, len(BASE))
        os.fsync(bfd)
        os.close(bfd)
    else:
        os.pwrite(fd, TAIL, len(BASE))
    if extra == 'cut-synced':
        os.truncate(b / df / f.name, 4096)
    call(f, g)
    now = g if call is os.rename else f
    seen = {}
    through = os.pread(fd, len(BASE) + len(TAIL), 0)
    seen['a open fd'] = (len(through), through)
    seen['a before fsync'] = look(now if call is os.rename else f)
    os.fsync(fd)
    seen['a after fsync'] = look(now)
    seen['b after fsync'] = look(b / now.relative_to(a))
    os.close(fd)
    seen['b after close'] = look(b / now.relative_to(a))
    if call is os.link:
        seen['a other name'] = look(g)
        seen['b other name'] = look(b / g.relative_to(a))
    bad = []
    if call is os.rename:
        bad += ['%s still has the old name' % who for who, old in (('a', f), ('b', b / df / f.name)) if os.path.lexists(old)]
    for where, (size, data) in seen.items():

        if size != len(want) or data != want:
            bad.append('%s: size %d, %d bytes read, %s' % (where, size, len(data),
                                                           'as written' if data == want[:len(data)] else 'differ'))
    print('%-24s %s want %d %s' % (name, 'FAIL' if bad else 'ok', len(want), '; '.join(bad)), flush=True)
    if bad:
        failed.append(name)


def main():
    if not k.fuse_ok():
        print('NOTRUN: needs FUSE (fusermount3 and /dev/fuse)')
        return 0
    work = Path(tempfile.mkdtemp(prefix='efs-k206-', dir=os.environ.get('TMPDIR')))
    env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
    env['EFS_TRANSPORT'] = 'tcp'
    c = k.Cluster(work, 'c', (1, 2, 3), env)
    failed = []
    try:
        for i in (1, 2, 3):
            c.start(i, join=None if i == 1 else 1)
        c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
        k.place_leaders(c, 3, groups=(0, 2), timeout=15)
        a, b = k.Mount(c, 1, 'mnta'), k.Mount(c, 2, 'mntb')
        (a.path / 'd1').mkdir()
        (a.path / 'd2').mkdir()
        for name in CELLS:
            cell(a.path, b.path, name, failed)
    finally:
        c.stop_all()
    if failed:
        print('FAIL: %d of %d cells: %s' % (len(failed), len(CELLS), ', '.join(failed)))
        print('work directory retained:', work)
        return 1
    shutil.rmtree(work)
    print('K206 namespace live PASS: %d cells keep the size and the bytes through rename() and link()' % len(CELLS))
    return 0


if __name__ == '__main__':
    sys.exit(main())
