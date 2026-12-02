#!/usr/bin/env python3
"""K231: a file unlinked or renamed over while a descriptor is open stays a whole file through that descriptor until the
last close(): write() returns its count (past the old end too), fsync(fd) 0, fstat(fd).st_size is what this mount wrote,
read back is exact, close() 0, and the mount's other files are not held up by it (the member refused every REPORT that
carried the file's chunk records without a size record: EIO at close() of its descriptors and at the next create).

Usage: test_k231_open_unlinked.py [cases|rebind|driver|hardlink-driver]
  cases             one cluster start and one mount, four cases in turn (each failure names its case):
                    rename / unlink: open f, write 4 KiB, another thread renames a file over f (or unlink()s it), then
                    through the old descriptor write 4 KiB at offset 6000 (past the old end, inside the next chunk of 4 KiB
                    blocks), fsync, fstat, read back, close; the mount's log must name no refused REPORT (`efs_rc=-5`).
                    hardlink: the victim has two links a and b; a descriptor is open on the name a file is renamed over
                    (a, then b); hardlink-other: on the other link (b while a is renamed over, then a while b is). The
                    other link keeps the data, fstat(fd).st_nlink is 1, 64 KiB written past the old end through the
                    descriptor, fsync() 0 and a read of the other name give the exact bytes, close() 0; hardlink-other
                    also unlink()s one of two links and expects st_nlink 1 on the other
  rebind            one cluster start and two mounts: the rounds of case_rebind (A holds a descriptor, B renames or unlinks the
                    name; A truncates, writes, fsyncs, unlinks or renames over the name; st_nlink, bytes, no efs_rc=-5)
  hardlink-driver   scripts/evidence/k231/rename_open.py link one, 1 round: A writes 64 KiB through the other link while B
                    renames over the first name 100 times; no failed call, st_size 65536, exact read-back
  driver            scripts/evidence/k126/rename_open.py same with writes (100 renames, rdonly,wronly,trunc,creat): exit 0,
                    no open, read or write error
Run on a Linux host with FUSE; EFS_EVIDENCE_PORTS=lo-hi for the port range; TMPDIR on the host. Cluster setup as rename_open.py."""
import os, subprocess, sys, tempfile, threading
from pathlib import Path

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))
import k33_daemons as k  # noqa: E402

mode = sys.argv[1] if len(sys.argv) > 1 else 'cases'


def driver():
    env = dict(os.environ, K126_ROUNDS=os.environ.get('K231_DRIVER_ROUNDS', '100'), K131_WRITE='1', K131_MODES='rdonly,wronly,trunc,creat')
    r = subprocess.run([sys.executable, str(root / 'scripts/evidence/k126/rename_open.py'), 'same'], env=env,
                       capture_output=True, text=True)
    print(r.stdout[-600:], r.stderr[-600:])
    if 'NOTRUN' in r.stdout:
        print('NOTRUN: needs FUSE')
        return
    assert r.returncode == 0, 'the driver ended with an error (the renaming thread got EIO?)'
    line = [x for x in r.stdout.splitlines() if x.startswith('RENAME-OPEN ')][-1]
    import json
    j = json.loads(line[len('RENAME-OPEN '):])
    assert not j['other_open_errors'] and not j['read_errors'] and not j['write_errors'], j
    print('K231 driver: PASS')


def case_rename_unlink(d, kind):
    for rnd in range(int(os.environ.get('K231_ROUNDS', '10'))):
        f, other = d / 'f', d / 'other'
        f.write_bytes(b'o' * 100)
        fd = os.open(f, os.O_RDWR)
        first, second = bytes([65 + rnd % 26]) * 4096, bytes([97 + rnd % 26]) * 4096
        assert os.pwrite(fd, first, 0) == 4096
        if kind == 'rename':
            other.write_bytes(b'n' * 10)
            t = threading.Thread(target=os.rename, args=(other, f))
        else:
            t = threading.Thread(target=os.unlink, args=(f,))
        t.start()
        t.join()
        assert os.fstat(fd).st_nlink == 0, os.fstat(fd).st_nlink  # the open file has no name left
        assert os.pwrite(fd, second, 6000) == 4096  # past the old end of what was written
        os.fsync(fd)
        assert os.fstat(fd).st_size == 6000 + 4096
        got = os.pread(fd, 6000 + 4096, 0)
        assert got == first + b'\0' * (6000 - 4096) + second, 'read back differs'
        os.ftruncate(fd, 5000)  # ftruncate(fd) of the nameless file: 0, the size follows, the cut bytes are gone
        assert os.fstat(fd).st_size == 5000 and os.fstat(fd).st_nlink == 0
        assert os.pread(fd, 6000, 0) == (first + b'\0' * (6000 - 4096))[:5000], 'read back after ftruncate differs'
        os.close(fd)  # close() 0
        (d / 'g').write_bytes(b'x' * 64)  # an unrelated create beside it must not fail
        os.unlink(d / 'g')
        if kind == 'rename':
            os.unlink(f)


def case_hardlink(d, other_held):
    # (the name the descriptor holds, the name renamed over)
    for held, victim in ((('b', 'a'), ('a', 'b')) if other_held else (('a', 'a'), ('b', 'b'))):
        for p in ('a', 'b', 'o'):
            (d / p).unlink(missing_ok=True)
        (d / 'a').write_bytes(b'x' * 4096)
        os.link(d / 'a', d / 'b')
        fd = os.open(d / held, os.O_RDWR)
        blk = [('%04d' % j).encode() * 256 for j in range(64)]  # 64 blocks of 1 KiB: the first four inside the old size
        for j in range(8):
            assert os.pwrite(fd, blk[j], j * 1024) == 1024
        (d / 'o').write_bytes(b'n' * 10)
        os.rename(d / 'o', d / victim)  # the victim keeps its other link
        assert os.fstat(fd).st_nlink == 1, os.fstat(fd).st_nlink
        for j in range(8, 64):  # past the old end
            assert os.pwrite(fd, blk[j], j * 1024) == 1024
        os.fsync(fd)
        assert os.fstat(fd).st_size == 65536, os.fstat(fd).st_size
        want = b''.join(blk)
        assert os.pread(fd, 65536, 0) == want
        os.close(fd)
        other = 'b' if victim == 'a' else 'a'  # the surviving name of the old file
        assert (d / other).read_bytes() == want, 'the other link lost the data'
        assert os.stat(d / other).st_nlink == 1
        assert (d / victim).read_bytes() == b'n' * 10
    if other_held:  # unlink() of one of two links leaves the other with st_nlink 1 (no double decrement)
        for p in ('a', 'b'):
            (d / p).unlink(missing_ok=True)
        (d / 'a').write_bytes(b'u' * 10)
        os.link(d / 'a', d / 'b')
        os.unlink(d / 'a')
        assert os.stat(d / 'b').st_nlink == 1, os.stat(d / 'b').st_nlink


def case_last_link(d):
    # link(a, b); unlink(a): b is the file's last link, in another directory (another shard table: its dentry is not the
    # canonical row). A descriptor on b writes; a file is renamed over b: the nameless file stays whole through the
    # descriptor until its close (K231 piece 4). Every ordered pair of two directories, so the shard tables differ.
    dirs = [d / ('d%d' % i) for i in range(2)]
    for x in dirs:
        x.mkdir()
    blk = [('%04d' % j).encode() * 256 for j in range(64)]
    for da in dirs:
        for db in dirs:
            tag = '%s>%s' % (da.name, db.name)
            try:
                for p in (da / 'a', db / 'b', db / 'o'):
                    p.unlink(missing_ok=True)
                (da / 'a').write_bytes(b'x' * 4096)
                os.link(da / 'a', db / 'b')
                os.unlink(da / 'a')
                assert os.stat(db / 'b').st_nlink == 1
                fd = os.open(db / 'b', os.O_RDWR)
                for j in range(8):
                    assert os.pwrite(fd, blk[j], j * 1024) == 1024
                (db / 'o').write_bytes(b'n' * 10)
                os.rename(db / 'o', db / 'b')
                assert os.fstat(fd).st_nlink == 0, os.fstat(fd).st_nlink
                for j in range(8, 64):
                    assert os.pwrite(fd, blk[j], j * 1024) == 1024
                os.fsync(fd)
                assert os.fstat(fd).st_size == 65536, os.fstat(fd).st_size
                assert os.pread(fd, 65536, 0) == b''.join(blk)
                os.close(fd)
                assert (db / 'b').read_bytes() == b'n' * 10
            except (AssertionError, OSError) as e:
                raise AssertionError('directories %s: %r' % (tag, e)) from e


def case_rebind(d, bd):
    # K231 rebind: A holds a descriptor on f and B renames f to g (then unlinks g in the second round); A truncates through
    # its descriptor. The reply to the truncate names no binding and keeps A's: A's lookup of the old name is ENOENT and
    # of the new name is the inode, as before the truncate (the member decides, not the held name).
    for rnd in range(2):
        f, g = 'f%d' % rnd, 'g%d' % rnd
        (d / f).write_bytes(b'x' * 100)
        fd = os.open(d / f, os.O_RDWR)
        ino = os.fstat(fd).st_ino
        os.rename(bd / f, bd / g)
        if rnd:
            os.unlink(bd / g)
        os.ftruncate(fd, 10)
        assert os.fstat(fd).st_size == 10
        assert os.fstat(fd).st_nlink == (0 if rnd else 1), 'round %d: st_nlink %d' % (rnd, os.fstat(fd).st_nlink)
        try:
            os.stat(d / f)
            raise AssertionError('round %d: the old name %s still resolves' % (rnd, f))
        except FileNotFoundError:
            pass
        if rnd:
            try:
                os.stat(d / g)
                raise AssertionError('the unlinked name %s still resolves' % g)
            except FileNotFoundError:
                pass
        else:
            assert os.stat(d / g).st_ino == ino, 'the new name does not resolve to the inode'
        os.close(fd)
    # A writes through its descriptor after B moved or replaced the name, then acts on the name itself
    for var in range(2):
        f, g, x = 'wf%d' % var, 'wg%d' % var, 'wx%d' % var
        (d / f).write_bytes(b'a' * 64)
        fd = os.open(d / f, os.O_RDWR)
        os.rename(bd / f, bd / g)
        if var:
            (bd / f).write_bytes(b'y' * 8)          # Y takes the name
            yino = (bd / f).stat().st_ino
        os.pwrite(fd, b'B' * 64, 0)
        os.fsync(fd)
        assert os.pread(fd, 64, 0) == b'B' * 64
        assert os.fstat(fd).st_nlink == 1
        if var:
            assert (d / f).stat().st_ino == yino, 'the name does not resolve to Y'
            (d / x).write_bytes(b'x')
            os.rename(d / x, d / f)                  # replaces Y
            os.pwrite(fd, b'C' * 64, 0)
            os.fsync(fd)
            assert (d / f).read_bytes() == b'x'
        else:
            try:
                os.unlink(d / f)
                raise AssertionError('unlink of the moved name %s succeeded' % f)
            except FileNotFoundError:
                pass
        os.pwrite(fd, b'D' * 64, 0)
        os.fsync(fd)
        assert (bd / g).read_bytes() == b'D' * 64, 'the moved file lost the write'
        os.close(fd)


def cases(rebind=False):
    if not k.fuse_ok():
        print('NOTRUN: needs FUSE')
        return
    work = Path(tempfile.mkdtemp(prefix='efs-k231-', dir=os.environ.get('TMPDIR')))
    env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
    env.update(EFS_TRANSPORT='tcp')
    c = k.Cluster(work, 'c', (1, 2, 3), env)
    try:
        for i in (1, 2, 3):
            c.start(i, join=None if i == 1 else 1)
        c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
        k.place_leaders(c, 3, groups=(0, 2), timeout=30)
        a = k.Mount(c, 1, 'mntA')
        b = k.Mount(c, 2, 'mntB') if rebind else None
        for name, fn, arg in (('rename', case_rename_unlink, 'rename'), ('unlink', case_rename_unlink, 'unlink'),
                              ('hardlink', case_hardlink, False), ('hardlink-other', case_hardlink, True),
                              ('last-link', case_last_link, None)) if not rebind else (('rebind', case_rebind, b),):
            d = a.path / name
            d.mkdir()
            try:
                if fn is case_rebind:
                    (b.path / name).stat()
                    fn(d, b.path / name)
                else:
                    fn(d, arg) if arg is not None else fn(d)
                bad = [x for x in a.logp.read_text(errors='replace').splitlines()
                       if 'efs_rc=-5' in x or 'report-sync-fail' in x]
                assert not bad, bad[:3]
            except (AssertionError, OSError) as e:
                raise AssertionError('K231 case %s: %r' % (name, e)) from e
            print('K231 case %s: PASS' % name)
    finally:
        c.stop_all()
        subprocess.run(['rm', '-rf', str(work)])


def hardlink_driver():
    # the witness driver (scripts/evidence/k231/rename_open.py): the victim has a second link, thread A writes 64 blocks
    # through that link while thread B renames over the first name 100 times; fsync 0, st_size 65536, exact read-back
    # the driver needs a port range: the caller's, else 100 ports above a free one the kernel picks
    # shortcut: two tests may pick overlapping ranges; the driver skips a port in use, so only a race remains
    base = min(k.free_port(), 65435)
    ports = os.environ.get('EFS_EVIDENCE_PORTS', '%d-%d' % (base, base + 99))
    out = Path(tempfile.mkdtemp(prefix='efs-k231d-', dir=os.environ.get('TMPDIR'))) / 'out'
    r = subprocess.run([sys.executable, str(root / 'scripts/evidence/k231/rename_open.py'), 'run', str(root), str(out), 'link', 'one', '1'],
                       capture_output=True, text=True, env=dict(os.environ, EFS_EVIDENCE_PORTS=ports))
    print(r.stdout[-600:], r.stderr[-600:])
    if 'FUSE unavailable' in r.stderr:
        print('NOTRUN: needs FUSE')
        return
    assert r.returncode == 0, 'the driver ended with an error'
    import json
    bad = [x['fail'] for x in json.load(open(out / 'result.json'))['rounds'] if x['fail'] or x.get('hung')]
    assert not bad, bad
    print('K231 hardlink-driver: PASS')


{'driver': driver, 'cases': cases, 'rebind': lambda: cases(True), 'hardlink-driver': hardlink_driver}[mode]()
