#!/usr/bin/env python3
"""K293 owed cells: what the OTHER mount sees after rename(), rmdir() of a renamed directory, cross-directory and aborted renames.

Three TCP loopback members (tests/k33_daemons.py, the EFS_FAULTS efsd, both metadata groups led by node 3), mount A on
node 1, mount B on node 2. Cells, each ending with both mounts compared:
  rmdir:   A renames directory d/x to d/y. B: lstat(x) ENOENT, lstat(y) 0, rmdir(x) ENOENT, rmdir(y) 0; with a child in
           y, rmdir(y) is ENOTEMPTY until B unlinks the child. A then sees neither name.
  cross:   A renames file d1/f to d2/g and directory d1/s to d2/t. B: old names ENOENT, new names the same inode and bytes,
           listings and st_nlink of d1 and d2 as POSIX counts them (2 + subdirectories); a descriptor B opened on d1/f
           before the rename still reads the bytes. B renames d2/g back to d1/f and A sees it.
  aborted: A's rename() fails (missing source or parent ENOENT, directory into itself EINVAL, directory onto a file ENOTDIR,
           file onto a directory EISDIR, directory onto a non-empty directory ENOTEMPTY/EEXIST). B's view of both names
           (inode, mode, listing) is unchanged and B can still unlink or rmdir them. The last case is also held by
           EFS_FAULT_RENAME_HOLD_PRECHECK_FILE (after the destination capture, before the victim check): B's lstat of both
           names during the hold returns 0 for both (or waits for the release), and after the release B's rmdir() of the source returns 0.
PASS: every check holds. NOTRUN without FUSE. Needs make EFS_FAULTS=1 all tests/faults/efsd."""
import errno, os, shutil, stat, sys, tempfile, threading, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import k33_daemons as k  # noqa: E402

HOLD = 'EFS_FAULT_RENAME_HOLD_PRECHECK_FILE'
bad = []


def code(fn, *a):
    try:
        fn(*a)
        return 'ok'
    except OSError as e:
        return errno.errorcode.get(e.errno, str(e.errno))


def check(name, got, want):
    if got not in (want if isinstance(want, tuple) else (want,)):
        bad.append(f'{name}: got {got!r}, want {want!r}')
        print('FAIL', bad[-1], flush=True)


def view(m, *names):
    """What a mount reports for names: (inode, mode) or the errno, and the directory listings."""
    out = {}
    for n in names:
        try:
            st = os.lstat(m.path / n)
            out[n] = (st.st_ino, st.st_mode)
        except OSError as e:
            out[n] = errno.errorcode.get(e.errno, str(e.errno))
    out['ls'] = sorted(p for n in names for p in os.listdir(m.path / os.path.dirname(n)) if os.path.dirname(n))
    return out


def same(name, a, b, *names):
    va, vb = view(a, *names), view(b, *names)
    check(f'{name}: A and B agree', va, vb)
    return va


def cell_rmdir(a, b):
    for child in (False, True):
        t = f'rmdir-{int(child)}'
        os.mkdir(a.path / 'd' / f'{t}x')
        if child:
            (a.path / 'd' / f'{t}x' / 'f').write_bytes(b'c')
        st0 = os.lstat(a.path / 'd' / f'{t}x')
        os.rename(a.path / 'd' / f'{t}x', a.path / 'd' / f'{t}y')
        check(f'{t} B lstat(old)', code(os.lstat, b.path / 'd' / f'{t}x'), 'ENOENT')
        check(f'{t} B lstat(new) inode', os.lstat(b.path / 'd' / f'{t}y').st_ino, st0.st_ino)
        check(f'{t} B rmdir(old)', code(os.rmdir, b.path / 'd' / f'{t}x'), 'ENOENT')
        if child:
            check(f'{t} B rmdir(new) with a child', code(os.rmdir, b.path / 'd' / f'{t}y'), ('ENOTEMPTY', 'EEXIST'))
            check(f'{t} B unlink(child)', code(os.unlink, b.path / 'd' / f'{t}y' / 'f'), 'ok')
        check(f'{t} B rmdir(new)', code(os.rmdir, b.path / 'd' / f'{t}y'), 'ok')
        same(t, a, b, f'd/{t}x', f'd/{t}y')
        check(f'{t} A lstat(new)', code(os.lstat, a.path / 'd' / f'{t}y'), 'ENOENT')


def cell_cross(a, b):
    d1, d2 = 'd1', 'd2'
    for d in (d1, d2):
        os.mkdir(a.path / d)
    (a.path / d1 / 'f').write_bytes(b'payload')
    os.mkdir(a.path / d1 / 's')
    ino = os.lstat(a.path / d1 / 'f').st_ino
    sino = os.lstat(a.path / d1 / 's').st_ino
    fd = os.open(b.path / d1 / 'f', os.O_RDONLY)
    try:
        os.rename(a.path / d1 / 'f', a.path / d2 / 'g')
        os.rename(a.path / d1 / 's', a.path / d2 / 't')
        check('cross B lstat(old file)', code(os.lstat, b.path / d1 / 'f'), 'ENOENT')
        check('cross B lstat(old dir)', code(os.lstat, b.path / d1 / 's'), 'ENOENT')
        check('cross B file inode', os.lstat(b.path / d2 / 'g').st_ino, ino)
        check('cross B dir inode', os.lstat(b.path / d2 / 't').st_ino, sino)
        check('cross B bytes by path', (b.path / d2 / 'g').read_bytes(), b'payload')
        check('cross B bytes by open descriptor', os.pread(fd, 16, 0), b'payload')
    finally:
        os.close(fd)
    check('cross B ls d1', os.listdir(b.path / d1), [])
    check('cross B ls d2', sorted(os.listdir(b.path / d2)), ['g', 't'])
    # directory link counts: a directory has 2 plus one per subdirectory
    for m in (a, b):
        check(f'cross {m.path.name} st_nlink d1', os.lstat(m.path / d1).st_nlink, 2)
        check(f'cross {m.path.name} st_nlink d2', os.lstat(m.path / d2).st_nlink, 3)
    check('cross B rename back', code(os.rename, b.path / d2 / 'g', b.path / d1 / 'f'), 'ok')
    same('cross back', a, b, f'{d1}/f', f'{d2}/g')
    check('cross A lstat(back) inode', os.lstat(a.path / d1 / 'f').st_ino, ino)


def cell_aborted(c, a, b, gate):
    d = 'ab'
    os.mkdir(a.path / d)
    for n in ('file', 'file2'):
        (a.path / d / n).write_bytes(b'data')
    for n in ('dir', 'dir2', 'full'):
        os.mkdir(a.path / d / n)
    (a.path / d / 'full' / 'child').write_bytes(b'c')
    os.mkdir(a.path / d / 'dir' / 'inner')
    names = [f'{d}/{n}' for n in ('file', 'file2', 'dir', 'dir2', 'full', 'dir/inner')]
    cases = [  # label, source, destination, accepted errno
        ('missing source', 'nosuch', 'x', 'ENOENT'),
        ('missing target parent', 'file', 'nosuch/x', 'ENOENT'),
        ('through a file component', 'file', 'file2/x', 'ENOTDIR'),
        ('directory into itself', 'dir', 'dir/inner/x', 'EINVAL'),
        ('directory onto a file', 'dir2', 'file', 'ENOTDIR'),
        ('file onto a directory', 'file', 'dir2', 'EISDIR'),
        ('directory onto a non-empty directory', 'dir2', 'full', ('ENOTEMPTY', 'EEXIST')),
    ]
    for label, src, dst, want in cases:
        before = same(f'aborted {label} before', a, b, *names)
        check(f'aborted {label} rename', code(os.rename, a.path / d / src, a.path / d / dst), want)
        check(f'aborted {label}: B view unchanged', same(f'aborted {label} after', a, b, *names), before)
    check('aborted B bytes', (b.path / d / 'file').read_bytes(), b'data')
    # held abort: dir2 onto the non-empty directory while the destination's capture is taken and the check not yet made
    held0 = sum(c.last_run(n).count(f'{HOLD} held') for n in (1, 2, 3))
    os.mkfifo(gate)
    out = {}
    ren = threading.Thread(target=lambda: out.update(rename=code(os.rename, a.path / d / 'dir2', a.path / d / 'full')))
    ren.start()
    end = time.monotonic() + 20
    while sum(c.last_run(n).count(f'{HOLD} held') for n in (1, 2, 3)) <= held0:
        assert time.monotonic() < end and ren.is_alive(), ('rename never reached the hold', out)
        time.sleep(.01)
    # A's own lstat() would wait for the kernel's directory lock until rename() returns: only B looks in flight
    seen = {}
    peek = threading.Thread(target=lambda: seen.update(v=view(b, *names)))
    peek.start()
    peek.join(5)
    print('held abort: B in flight', 'still waiting' if peek.is_alive() else 'answered', flush=True)
    os.close(os.open(gate, os.O_WRONLY))
    gate.unlink()
    ren.join(60)
    check('held abort rename', out.get('rename'), ('ENOTEMPTY', 'EEXIST'))
    peek.join(30)
    check('held abort B in flight: both names exist', 'ENOENT' not in (seen['v'][f'{d}/dir2'], seen['v'][f'{d}/full']), True)
    before = seen['v']
    check('held abort: view unchanged', same('held abort after', a, b, *names), before)
    check('held abort B rmdir(source)', code(os.rmdir, b.path / d / 'dir2'), 'ok')
    check('held abort B unlink(child)', code(os.unlink, b.path / d / 'full' / 'child'), 'ok')
    check('held abort B rmdir(destination)', code(os.rmdir, b.path / d / 'full'), 'ok')
    same('held abort end', a, b, f'{d}/dir2', f'{d}/full')


def main():
    if not k.fuse_ok():
        print('NOTRUN: needs FUSE (fusermount3 and /dev/fuse)')
        return 0
    work = Path(tempfile.mkdtemp(prefix='efs-k293cells-', dir=os.environ.get('TMPDIR')))
    gate = work / 'hold'
    env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
    env.setdefault('EFS_TRANSPORT', 'tcp')
    env[HOLD] = str(gate)
    c = k.Cluster(work, 'c', (1, 2, 3), env)
    try:
        for i in (1, 2, 3):
            c.start(i, join=None if i == 1 else 1)
        c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
        k.place_leaders(c, 3)
        a, b = k.Mount(c, 1, 'a'), k.Mount(c, 2, 'b')
        os.mkdir(a.path / 'd')
        os.lstat(b.path / 'd')
        for name, fn in (('rmdir', lambda: cell_rmdir(a, b)), ('cross', lambda: cell_cross(a, b)),
                         ('aborted', lambda: cell_aborted(c, a, b, gate))):
            try:
                fn()
            except (OSError, AssertionError) as e:  # a raised call is a finding of this cell, the others still run
                bad.append(f'{name}: {type(e).__name__}: {e}')
                print('FAIL', bad[-1], flush=True)
            print(f'cell {name} done', flush=True)
    finally:
        if gate.exists():
            os.close(os.open(gate, os.O_RDWR))
        c.stop_all()
        shutil.rmtree(c.dir.resolve(), ignore_errors=True)
        shutil.rmtree(work, ignore_errors=True)
    print(f'FAIL: {len(bad)} checks' if bad else 'PASS')
    return 1 if bad else 0


sys.exit(main())
