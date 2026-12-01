#!/usr/bin/env python3
"""K231: a file unlinked or renamed over while a descriptor is open stays a whole file through that descriptor until the
last close(): write() returns its count (past the old end too), fsync(fd) 0, fstat(fd).st_size is what this mount wrote,
read back is exact, close() 0, and the mount's other files are not held up by it (the member refused every REPORT that
carried the file's chunk records without a size record: EIO at close() of its descriptors and at the next create).

Usage: test_k231_open_unlinked.py [rename|unlink|driver|hardlink]
  rename / unlink   one mount, three loopback members: open f, write 4 KiB, another thread renames a file over f (or
                    unlink()s it), then through the old descriptor write 4 KiB at offset 6000 (past the old end, inside
                    the next chunk of 4 KiB blocks), fsync, fstat, read back, close; the mount's log must name no
                    refused REPORT (`efs_rc=-5`)
  hardlink          the victim has two links a and b: with a descriptor open on b (then on a, the first name) a file is
                    renamed over that name; the other link keeps the data, fstat(fd).st_nlink is 1, a write past the end
                    through the descriptor, fsync() 0 and a read of the other name give the exact bytes, close() 0
  driver            scripts/evidence/k126/rename_open.py same with writes (500 renames, rdonly,wronly,trunc,creat): exit 0,
                    no open, read or write error
Run on a Linux host with FUSE; EFS_EVIDENCE_PORTS=lo-hi for the port range; TMPDIR on the host. Cluster setup as rename_open.py."""
import os, subprocess, sys, tempfile, threading
from pathlib import Path

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))
import k33_daemons as k  # noqa: E402

mode = sys.argv[1] if len(sys.argv) > 1 else 'rename'


def driver():
    env = dict(os.environ, K126_ROUNDS='500', K131_WRITE='1', K131_MODES='rdonly,wronly,trunc,creat')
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


def direct():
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
        d = a.path / 'd'
        d.mkdir()
        for rnd in range(20):
            f, other = d / 'f', d / 'other'
            f.write_bytes(b'o' * 100)
            fd = os.open(f, os.O_RDWR)
            first, second = bytes([65 + rnd % 26]) * 4096, bytes([97 + rnd % 26]) * 4096
            assert os.pwrite(fd, first, 0) == 4096
            if mode == 'rename':
                other.write_bytes(b'n' * 10)
                t = threading.Thread(target=os.rename, args=(other, f))
            else:
                t = threading.Thread(target=os.unlink, args=(f,))
            t.start()
            t.join()
            assert os.pwrite(fd, second, 6000) == 4096  # past the old end of what was written
            os.fsync(fd)
            assert os.fstat(fd).st_size == 6000 + 4096
            got = os.pread(fd, 6000 + 4096, 0)
            assert got == first + b'\0' * (6000 - 4096) + second, 'read back differs'
            os.close(fd)  # close() 0
            (d / 'g').write_bytes(b'x' * 64)  # an unrelated create beside it must not fail
            os.unlink(d / 'g')
            if mode == 'rename':
                os.unlink(f)
        bad = [x for x in a.logp.read_text(errors='replace').splitlines() if 'efs_rc=-5' in x or 'report-sync-fail' in x]
        assert not bad, bad[:3]
        print('K231 %s: PASS (20 rounds)' % mode)
    finally:
        c.stop_all()
        subprocess.run(['rm', '-rf', str(work)])


def hardlink():
    if not k.fuse_ok():
        print('NOTRUN: needs FUSE')
        return
    work = Path(tempfile.mkdtemp(prefix='efs-k231h-', dir=os.environ.get('TMPDIR')))
    env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
    env.update(EFS_TRANSPORT='tcp')
    c = k.Cluster(work, 'c', (1, 2, 3), env)
    try:
        for i in (1, 2, 3):
            c.start(i, join=None if i == 1 else 1)
        c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
        k.place_leaders(c, 3, groups=(0, 2), timeout=30)
        a = k.Mount(c, 1, 'mntA')
        d = a.path / 'd'
        d.mkdir()
        for held, victim in (('a', 'a'), ('b', 'b'), ('b', 'a'), ('a', 'b')):  # the name the descriptor holds, the name renamed over
            for p in ('a', 'b', 'o'):
                (d / p).unlink(missing_ok=True)
            (d / 'a').write_bytes(b'x' * 100)
            os.link(d / 'a', d / 'b')
            fd = os.open(d / held, os.O_RDWR)
            assert os.pwrite(fd, b'P' * 50, 0) == 50
            (d / 'o').write_bytes(b'n' * 10)
            os.rename(d / 'o', d / victim)  # the victim keeps its other link
            assert os.fstat(fd).st_nlink == 1, os.fstat(fd).st_nlink
            assert os.pwrite(fd, b'Q' * 200, 100) == 200  # past the old end
            os.fsync(fd)
            assert os.fstat(fd).st_size == 300
            want = b'P' * 50 + b'x' * 50 + b'Q' * 200
            assert os.pread(fd, 300, 0) == want
            os.close(fd)
            other = 'b' if victim == 'a' else 'a'  # the surviving name of the old file
            assert (d / other).read_bytes() == want, 'the other link lost the data'
            assert os.stat(d / other).st_nlink == 1
            assert (d / victim).read_bytes() == b'n' * 10
        # unlink() of one of two links leaves the other with st_nlink 1 (not 0: no double decrement)
        for p in ('a', 'b'):
            (d / p).unlink(missing_ok=True)
        (d / 'a').write_bytes(b'u' * 10)
        os.link(d / 'a', d / 'b')
        os.unlink(d / 'a')
        assert os.stat(d / 'b').st_nlink == 1, os.stat(d / 'b').st_nlink
        bad = [x for x in a.logp.read_text(errors='replace').splitlines() if 'efs_rc=-5' in x or 'report-sync-fail' in x]
        assert not bad, bad[:3]
        print('K231 %s: PASS (20 rounds)' % mode)
    finally:
        c.stop_all()
        subprocess.run(['rm', '-rf', str(work)])


def hardlink():
    if not k.fuse_ok():
        print('NOTRUN: needs FUSE')
        return
    work = Path(tempfile.mkdtemp(prefix='efs-k231h-', dir=os.environ.get('TMPDIR')))
    env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
    env.update(EFS_TRANSPORT='tcp')
    c = k.Cluster(work, 'c', (1, 2, 3), env)
    try:
        for i in (1, 2, 3):
            c.start(i, join=None if i == 1 else 1)
        c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
        k.place_leaders(c, 3, groups=(0, 2), timeout=30)
        a = k.Mount(c, 1, 'mntA')
        d = a.path / 'd'
        d.mkdir()
        for first_open in ('a', 'b'):  # a is the first name (the canonical row), b the link
            for p in ('a', 'b', 'o'):
                (d / p).unlink(missing_ok=True)
            (d / 'a').write_bytes(b'x' * 100)
            os.link(d / 'a', d / 'b')
            fd = os.open(d / first_open, os.O_RDWR)
            assert os.pwrite(fd, b'P' * 50, 0) == 50
            (d / 'o').write_bytes(b'n' * 10)
            os.rename(d / 'o', d / first_open)  # renames over the name the descriptor was opened by
            other = 'b' if first_open == 'a' else 'a'
            assert os.fstat(fd).st_nlink == 1, os.fstat(fd).st_nlink
            assert os.pwrite(fd, b'Q' * 200, 100) == 200  # past the old end
            os.fsync(fd)
            assert os.fstat(fd).st_size == 300
            want = b'P' * 50 + b'x' * 50 + b'Q' * 200
            assert os.pread(fd, 300, 0) == want
            os.close(fd)
            assert (d / other).read_bytes() == want, 'the other link lost the data'
            assert (d / first_open).read_bytes() == b'n' * 10
        bad = [x for x in a.logp.read_text(errors='replace').splitlines() if 'efs_rc=-5' in x or 'report-sync-fail' in x]
        assert not bad, bad[:3]
        print('K231 hardlink: PASS')
    finally:
        c.stop_all()
        subprocess.run(['rm', '-rf', str(work)])


{'driver': driver, 'rename': direct, 'unlink': direct, 'hardlink': hardlink}[mode]()
