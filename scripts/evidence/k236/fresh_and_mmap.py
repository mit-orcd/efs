#!/usr/bin/env python3
"""K236 verification (D108), two checks between mounts. Three members, mounts A, B, C on members 1, 2, 3, release
daemons.

fresh  A file open O_RDWR on both mounts; the reading mount has stat()ed, fstat()ed and read it. The other mount's
       pwrite() returns. At once, with no fsync(), the reading mount's stat() and fstat() must show the writer's own
       size and mtime (as the writer's fstat() has them), the mtime later than before, and its pread() the new bytes.
       Cells: writer A or B; a write inside the file or one that grows it. Even runs stat() first, odd runs read first.
mmap   A maps the file MAP_SHARED, stores 4 KiB 'D' through the mapping and does not msync(). B then pwrite()s 'E' over
       that range and fsync()s. A then msync()s and closes, or unmaps and closes with no msync(). B's write() is the
       later one: A, B and a third mount that never touched the file must read 'E' there. Cells: B opens before A's
       store or after it; A msync()s or only closes.
       If mmap(MAP_SHARED) itself fails in every state tried, there is no mapped writer and the cells are not run.

Usage (tree built with `make all`, EFS_STORE_ROOT set): scripts/evidence/k185/gate_ports.py
    scripts/evidence/k236/fresh_and_mmap.py [N=20]
Exit 1 if any run is wrong."""
import errno, mmap, os, shutil, sys, tempfile, time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'tests'))
import k33_daemons
from k33_daemons import Cluster, Mount, root

k33_daemons.EFSD, k33_daemons.FUSE = root / 'efsd', root / 'efs-fuse'
CS, SMALL, AT = 128 * 1024, 4096, 8192
N = int(sys.argv[1]) if len(sys.argv) > 1 else 20


def fresh(writer, reader, name, grow, stat_first):
    """List of what was not current; empty when all of it was."""
    wfd = os.open(writer / name, os.O_RDWR | os.O_CREAT | os.O_EXCL, 0o644)
    assert os.pwrite(wfd, b'A' * CS, 0) == CS
    os.fsync(wfd)
    rfd = os.open(reader / name, os.O_RDWR)
    try:
        before = os.stat(reader / name)
        assert os.fstat(rfd).st_size == CS and os.pread(rfd, 2 * CS, 0) == b'A' * CS
        want = bytearray(b'A' * CS)
        at = CS if grow else AT
        want[at:at + SMALL] = b'D' * SMALL
        assert os.pwrite(wfd, b'D' * SMALL, at) == SMALL
        if stat_first:
            by_path, by_fd = os.stat(reader / name), os.fstat(rfd)
            data = os.pread(rfd, 2 * CS, 0)
        else:
            data = os.pread(rfd, 2 * CS, 0)
            by_path, by_fd = os.stat(reader / name), os.fstat(rfd)
        own = os.fstat(wfd)
    finally:
        os.close(rfd)
        os.close(wfd)
    bad = []
    if data != bytes(want):
        bad.append('read returned %d bytes, %s at %d' % (len(data), data[at:at + 1], at))
    for how, got in (('stat', by_path), ('fstat', by_fd)):
        if got.st_size != len(want) or own.st_size != len(want):
            bad.append('%s size %d, writer %d, want %d' % (how, got.st_size, own.st_size, len(want)))
        if got.st_mtime_ns != own.st_mtime_ns or got.st_mtime_ns <= before.st_mtime_ns:
            bad.append('%s mtime %d, writer %d, before %d' % (how, got.st_mtime_ns, own.st_mtime_ns,
                                                               before.st_mtime_ns))
    return bad


def try_map(a, b):
    """mmap(MAP_SHARED) in each sharing state: {state: 'ok' or the errno name}."""
    seen = {}

    def attempt(state, fd, prot):
        try:
            mmap.mmap(fd, CS, mmap.MAP_SHARED, prot).close()
            seen[state] = 'ok'
        except OSError as e:
            seen[state] = errno.errorcode.get(e.errno, str(e.errno))

    fa = os.open(a / 'probe', os.O_RDWR | os.O_CREAT | os.O_EXCL, 0o644)
    assert os.pwrite(fa, b'A' * CS, 0) == CS
    os.fsync(fa)
    attempt('creator-alone-rw', fa, mmap.PROT_READ | mmap.PROT_WRITE)
    os.close(fa)
    fa = os.open(a / 'probe', os.O_RDWR)
    for _ in range(3):
        os.pread(fa, 1, 0)   # a mount asks for cache rights at the third use
    attempt('reopened-alone-rw', fa, mmap.PROT_READ | mmap.PROT_WRITE)
    fb = os.open(b / 'probe', os.O_RDWR)
    attempt('both-open-rw', fa, mmap.PROT_READ | mmap.PROT_WRITE)
    attempt('both-open-readonly', fb, mmap.PROT_READ)
    os.close(fb)
    os.close(fa)
    return seen


def mapped(a, b, c, name, open_after, msync):
    fa = os.open(a / name, os.O_RDWR | os.O_CREAT | os.O_EXCL, 0o644)
    assert os.pwrite(fa, b'A' * CS, 0) == CS
    os.fsync(fa)
    fb = None if open_after else os.open(b / name, os.O_RDWR)
    view = mmap.mmap(fa, CS, mmap.MAP_SHARED, mmap.PROT_READ | mmap.PROT_WRITE)
    view[AT:AT + SMALL] = b'D' * SMALL
    if fb is None:
        fb = os.open(b / name, os.O_RDWR)
    assert os.pwrite(fb, b'E' * SMALL, AT) == SMALL
    os.fsync(fb)
    if msync:
        view.flush()
    view.close()
    os.close(fa)
    os.close(fb)
    time.sleep(0.3)   # no later flush may be pending when the mounts are read
    want = bytearray(b'A' * CS)
    want[AT:AT + SMALL] = b'E' * SMALL
    got = [(mount / name).read_bytes() for mount in (a, b, c)]
    return ['mount %s reads %s at %d' % (who, v[AT:AT + 1], AT) for who, v in zip('ABC', got) if v != bytes(want)]


def main():
    work = Path(tempfile.mkdtemp(prefix='efs-k236-fresh-', dir=os.environ.get('TMPDIR')))
    env = {k: v for k, v in os.environ.items() if not k.startswith(('EFS_FAULT_', 'EFS_TEST_'))}
    cluster = Cluster(work, 'k236f', [1, 2, 3], env)
    wrong = 0

    def cell(title, runs):
        nonlocal wrong
        lost = 0
        for i, bad in enumerate(runs):
            if bad:
                lost += 1
                print('WRONG %s run %d: %s' % (title, i, '; '.join(bad)), flush=True)
        wrong += lost
        logical = {cluster.node_id(i): i for i in cluster.ports}
        led = cluster.leader_placement(1)
        print('TOTAL %s: %d wrong of %d; leaders g0=m%d g2=m%d, mounts A=m1 B=m2 C=m3'
              % (title, lost, N, logical[led[0]], logical[led[2]]), flush=True)

    try:
        cluster.start(1)
        cluster.start(2, join=1)
        cluster.start(3, join=1)
        cluster.wait_members([1, 2, 3], 3)
        a, b, c = [Mount(cluster, i, 'mnt%d' % i).path for i in (1, 2, 3)]
        for writer, reader, who in ((a, b, 'A-writes'), (b, a, 'B-writes')):
            for grow in (False, True):
                kind = 'grow' if grow else 'overwrite'
                cell('fresh %s %s' % (who, kind),
                     (fresh(writer, reader, 'f-%s-%s-%d' % (who, kind, i), grow, i % 2 == 0) for i in range(N)))
        states = try_map(a, b)
        print('MMAP MAP_SHARED: ' + ' '.join('%s=%s' % kv for kv in states.items()), flush=True)
        if states['creator-alone-rw'] != 'ok' and states['reopened-alone-rw'] != 'ok' and states['both-open-rw'] != 'ok':
            print('MMAP writer cells NOTRUN: no writable MAP_SHARED mapping can be made', flush=True)
        else:
            for open_after in (False, True):
                for msync in (True, False):
                    title = 'mmap B-opens-%s A-%s' % ('after' if open_after else 'before', 'msync' if msync else 'close')
                    cell(title, (mapped(a, b, c, title.replace(' ', '-') + str(i), open_after, msync) for i in range(N)))
        print('RESULT: %s (%d wrong runs)' % ('FAIL' if wrong else 'PASS', wrong), flush=True)
    finally:
        cluster.stop_all()
        if sys.exc_info()[0] is None:
            shutil.rmtree(work, ignore_errors=True)
        else:
            print('kept', work)
    return 1 if wrong else 0


sys.exit(main())
