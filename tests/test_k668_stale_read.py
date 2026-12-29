#!/usr/bin/env python3
"""K668 cell: a read() on a mount that read a file under its exclusive right returns what another mount then stored.

Two mounts of one cluster, three loopback members (TCP). Per file:
  warm    mount A creates the file, writes it, fsync()s it and reads it. A's trace must show it holds the exclusive
          right (`phase=2 ... owner=1`, EFS_DCACHE_TRACE), so these reads are the ones a mount may answer from what it
          remembers, and the bytes are in A's cache.
  change  mount B changes the file and does NOT fsync(): a whole 128 KiB part, a small unaligned range, a write at the end,
          an O_APPEND write(), ftruncate() shorter or longer, truncate(path) shorter.
  read    phase "open": B still holds its descriptor, so A reads in shared mode.
          phase "regained": B has closed; A reads until it holds the right again, checking every read.
  chmod   B changes the mode only: A's fstat() shows it and A still reads the same bytes.
  own-*   A itself overwrites a part, shortens, lengthens or appends through its own descriptor, then reads, before and
          after fsync() (phase "own").
  twice   B writes with its descriptor open, A reads (shared mode), B writes again, A reads.
  rewrite B overwrites a part and closes; A takes the right back by writing one unchanged byte elsewhere, without any
          read(), fsync()s and reads B's part.
  running A keeps reading while the operator fences its session and B writes: no read() of A started more than 1 s after
          B's write() returned gives the old bytes. The longest such time is printed (REC).
  stopped A's process is stopped (SIGSTOP), B's write() waits, the operator fences A's session, B's write() returns, A is
          continued after more than 1 s: its next read() returns the new bytes or an error, never the old ones. Last,
          since A is fenced for the rest of its life.
In every case on B's side A's fstat() right after the change must give the new size.
Every read() on A that starts after B's call returned must give the new bytes and the new end of file.
Rule (docs/using/alpha-1.0-posix.md P21, D74, K236): a mount caches writes only while no other mount uses the file, so
B's write() and ftruncate() are stored when they return, without fsync().

Before B's change and in phase "regained" A's trace must show reads answered from the kept view ("read kept").
Wrong builds, one line each: ll_run.c `efs_client_read_right = rc == EFS_OK;` (right); read.c read_view_paired passes
k.opened in place of efs_client_map_open_stamp(ino) (open fence); EFS_IO_TIMEOUT_MS in place of
EFS_READ_KEPT_ATTR_MS in read.c (session age).
Case reask: reads over 5 s ask about once a second (the view's own age; red in tests/test_k668_view_kept.py).
Both phases run per file; a failed file is counted and the run goes on, so one run shows every case and phase.
usage: test_k668_stale_read.py [FILES_PER_CASE]   (default 5). K668_CASES limits the cases. Needs FUSE.
"""
import errno, os, re, shutil, signal, stat, subprocess, sys, tempfile, threading, time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import k33_daemons as k33
from k33_daemons import MGMT, NO_COPY, Cluster, Mount, fuse_ok

PART, SIZE = 128 * 1024, 512 * 1024
ALL = ('part', 'small', 'append', 'oappend', 'shrink', 'grow', 'shrink-path', 'chmod',
       'own-part', 'own-shrink', 'own-grow', 'own-append', 'twice', 'rewrite', 'reask', 'running', 'stopped')
CASES = tuple(os.environ.get('K668_CASES', ','.join(ALL)).split(','))
ROUNDS = int(sys.argv[1]) if len(sys.argv) > 1 else 5


def held(text, ino):
    lines = re.findall(rf'delegation \w+ ino={ino} rev=\d+ phase=\d+ [^\n]*', text)
    return bool(lines) and ' phase=2 ' in lines[-1] and 'owner=1' in lines[-1]


def payload(n, length):
    return (b'R%07d.' % n * (length // 9 + 1))[:length]


def change(case, path, n, expect):
    """B's change. Returns (B's descriptor or None, the new file contents, the changed offset)."""
    new = bytearray(expect)
    if case == 'chmod':
        os.chmod(path, 0o600)
        return None, new, PART
    if case == 'shrink-path':
        os.truncate(path, PART + 100)
        return None, new[:PART + 100], PART + 100
    fd = os.open(path, os.O_RDWR | (os.O_APPEND if case == 'oappend' else 0))
    if case == 'oappend':
        at, data = SIZE, payload(1000 + n, 5000)
        assert os.write(fd, data) == len(data)
        new += data
    elif case in ('part', 'small', 'append'):
        at, ln = {'part': (PART, PART), 'small': (PART + 1000 + n, 3000), 'append': (SIZE, 5000)}[case]
        data = payload(1000 + n, ln)
        assert os.pwrite(fd, data, at) == ln
        new[at:at + ln] = data
    else:
        at = PART + 100 if case == 'shrink' else SIZE
        end = PART + 100 if case == 'shrink' else SIZE + PART
        os.ftruncate(fd, end)
        new = new[:end] + bytes(max(0, end - len(new)))
    return fd, new, at


def wrong(fd, expect, at):
    """Makes all its reads, each a use that brings the next ask nearer. None, or how the first wrong read differs: the changed range, across the end, a whole part, the whole file, the first 4 KiB."""
    size, first = len(expect), None
    # (0, 4096) ends inside every file here: the one read a shortened file can answer from the kept view
    for off, ln in ((max(0, at - 100), 4096), (max(0, size - 100), 4096), (PART, PART), (0, size + 4096), (0, 4096)):
        want = bytes(expect[off:off + ln])
        try:
            got = os.pread(fd, ln, off)
        except OSError as e:
            first = first or f'pread({ln}, {off}) errno {e.errno}'
            continue
        if got != want:
            bad = next((i for i, (x, y) in enumerate(zip(got, want)) if x != y), min(len(got), len(want)))
            first = first or f'pread({ln}, {off}): {len(got)} bytes for {len(want)}, first difference at {off + bad}'
    return first


def own_change(case, fd, n, expect):
    """A's own change through fd. Returns (the new file contents, the changed offset)."""
    new = bytearray(expect)
    if case in ('own-part', 'own-append'):
        at = PART if case == 'own-part' else SIZE
        data = payload(2000 + n, PART if case == 'own-part' else 5000)
        assert os.pwrite(fd, data, at) == len(data)
        new[at:at + len(data)] = data
        return new, at
    end = PART + 100 if case == 'own-shrink' else SIZE + PART
    os.ftruncate(fd, end)
    return new[:end] + bytes(max(0, end - len(new))), min(end, SIZE)


def kept(a, ino):
    return a.text().count(f'read kept ino={ino} ')


def twice(a, b, held_ok):
    expect = bytearray(payload(8, SIZE))
    fa = os.open(a.path / 'twice', os.O_RDWR | os.O_CREAT, 0o644)
    fb, bad = None, None
    try:
        assert os.pwrite(fa, expect, 0) == SIZE
        os.fsync(fa)
        held_ok(os.fstat(fa).st_ino, fa, expect, PART)
        fb = os.open(b.path / 'twice', os.O_RDWR)
        for n in (4000, 4001, 4002):
            data = payload(n, PART)
            assert os.pwrite(fb, data, PART) == PART
            expect[PART:2 * PART] = data
            bad = bad or wrong(fa, expect, PART)
    finally:
        for fd in (fa, fb):
            if fd is not None:
                os.close(fd)
    return bad


def rewrite(a, b, held_ok):
    expect = bytearray(payload(9, SIZE))
    fa = os.open(a.path / 'rewrite', os.O_RDWR | os.O_CREAT, 0o644)
    try:
        assert os.pwrite(fa, expect, 0) == SIZE
        os.fsync(fa)
        ino = os.fstat(fa).st_ino
        held_ok(ino, fa, expect, PART)
        fb = os.open(b.path / 'rewrite', os.O_RDWR)
        data = payload(5000, PART)
        assert os.pwrite(fb, data, PART) == PART
        os.close(fb)
        expect[PART:2 * PART] = data
        end = time.time() + 10
        while not held(a.text(), ino):
            assert os.pwrite(fa, bytes(expect[:1]), 0) == 1
            assert time.time() < end, f'mount A did not get the right back by writing ino {ino} in 10 s'
            time.sleep(0.05)
        os.fsync(fa)
        got = os.pread(fa, 4096, PART)
        return None if got == data[:4096] else 'pread of the part B wrote gave other bytes'
    finally:
        os.close(fa)


def reask(a, b, held_ok):
    """A file read for longer than EFS_READ_KEPT_ATTR_MS, with no open and no own change, asks again about once per that
    time, else answers from the kept view. An ask is a read() with no "read kept" line in A's trace. Without the view's age
    limit: 0 or 1. The wrong answer itself (K664, a member importing an image) cannot be produced on a mount."""
    expect = bytearray(payload(10, SIZE))
    fa = os.open(a.path / 'reask', os.O_RDWR | os.O_CREAT, 0o644)
    try:
        assert os.pwrite(fa, expect, 0) == SIZE
        os.fsync(fa)
        ino = os.fstat(fa).st_ino
        held_ok(ino, fa, expect, PART)
        before, n, end = kept(a, ino), 0, time.monotonic() + 5.0
        while time.monotonic() < end:
            assert os.pread(fa, 4096, PART) == bytes(expect[PART:PART + 4096])
            n += 1
            time.sleep(0.05)
        asked = n - (kept(a, ino) - before)
        print(f'REC: reask: {n} read()s over 5 s, {asked} asked for the attributes', flush=True)
        return None if 4 <= asked <= 7 else f'{asked} of {n} read()s over 5 s asked for the attributes (want 4 to 7)'
    finally:
        os.close(fa)


def running(c, a, b, held_ok):
    """None, or how mount A, fenced while it runs, served old bytes more than 1 s after mount B's write() returned."""
    expect = bytearray(payload(6, SIZE))
    fence = subprocess.Popen(['sh', '-c', 'read u && exec "$0" raft-session "$1" fence "$u"', str(MGMT), c.ep(2)],
                             stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, **NO_COPY)
    fa = os.open(a.path / 'running', os.O_RDWR | os.O_CREAT, 0o644)
    assert os.pwrite(fa, expect, 0) == SIZE
    os.fsync(fa)
    ino = os.fstat(fa).st_ino
    held_ok(ino, fa, expect, PART)
    uuid = re.search(r'session uuid=([0-9a-f]{32})', a.text()).group(1)
    old, data, reads, stop = bytes(expect[PART:PART + 4096]), payload(6000, PART), [], threading.Event()

    def read():
        while not stop.is_set():
            at = time.monotonic()
            try:
                reads.append((at, 'old' if os.pread(fa, 4096, PART) == old else 'new'))
            except OSError as e:
                reads.append((at, errno.errorcode.get(e.errno, str(e.errno))))
            time.sleep(0.01)
    t = threading.Thread(target=read, daemon=True)
    t.start()
    fb = None
    try:
        out = fence.communicate(uuid + '\n', timeout=120)[0]
        assert fence.returncode == 0, out
        fb = os.open(b.path / 'running', os.O_RDWR)
        assert os.pwrite(fb, data, PART) == PART
        written = time.monotonic()
        time.sleep(4)
    finally:
        stop.set()
        t.join(60)
        if fb is not None:
            os.close(fb)
    os.close(fa)
    late = [at - written for at, what in reads if what == 'old' and at > written]
    after = sorted({what for at, what in reads if at > written})
    longest = max(late, default=0.0)
    print(f'REC: running holder: longest old read() started {longest:.3f} s after the write() returned; '
          f'reads after it: {after}', flush=True)
    return None if longest <= 1.0 else f'old bytes {longest:.3f} s after mount B stored new ones'


def stopped(c, a, b, work):
    """None, or how mount A, stopped across the fence of its session, then served bytes mount B had replaced."""
    expect = bytearray(payload(7, SIZE))
    # Started before this process holds a file of mount A: closing an inherited descriptor in a new child asks the
    # stopped mount (flush) and never returns.
    fence = subprocess.Popen(['sh', '-c', 'read u && exec "$0" raft-session "$1" fence "$u"', str(MGMT), c.ep(2)],
                             stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, **NO_COPY)
    fa = os.open(a.path / 'stopped', os.O_RDWR | os.O_CREAT, 0o644)
    assert os.pwrite(fa, expect, 0) == SIZE
    os.fsync(fa)
    ino = os.fstat(fa).st_ino
    end = time.time() + 10
    while not held(a.text(), ino):
        wrong(fa, expect, PART)
        assert time.time() < end, f'mount A did not get the exclusive right to ino {ino} in 10 s'
        time.sleep(0.01)
    for _ in range(3):
        assert not wrong(fa, expect, PART)
    uuid = re.search(r'session uuid=([0-9a-f]{32})', a.text()).group(1)
    data, done = payload(3000, PART), []

    def write():
        fb = os.open(b.path / 'stopped', os.O_RDWR)
        try:
            done.append(os.pwrite(fb, data, PART))
        finally:
            os.close(fb)
    os.kill(a.p.pid, signal.SIGSTOP)
    try:
        t = threading.Thread(target=write, daemon=True)
        t.start()
        t.join(2)
        early = not t.is_alive()
        out = fence.communicate(uuid + '\n', timeout=120)[0]
        assert fence.returncode == 0, out
        t.join(60)
        assert done == [PART], f"mount B's write() did not return in 60 s after the fence: {done}"
        time.sleep(1.5)
    finally:
        os.kill(a.p.pid, signal.SIGCONT)
    assert not early, "mount B's write() returned while the holder was stopped and not fenced"
    try:
        got = os.pread(fa, 4096, PART)
    except OSError as e:
        print(f'REC: stopped holder: read() after SIGCONT: {errno.errorcode.get(e.errno)}', flush=True)
        return None
    finally:
        os.close(fa)
    print(f'REC: stopped holder: read() after SIGCONT: {"new" if got == data[:4096] else "other"} bytes', flush=True)
    return None if got == data[:4096] else 'read() after SIGCONT did not give what mount B stored'


def main():
    if not fuse_ok():
        print('NOTRUN: K668 stale-read cell needs FUSE')
        return 0
    work = Path(tempfile.mkdtemp(prefix='efs-k668-', dir=os.environ.get('TMPDIR')))
    stores = Path(tempfile.mkdtemp(prefix='efs-k668-n-', dir=os.environ.get('EFS_STORE_ROOT') or work))
    env = dict(os.environ, EFS_TRANSPORT=os.environ.get('EFS_TRANSPORT') or 'tcp', EFS_DCACHE_TRACE='1')
    k33.HOST = env.get('EFS_TEST_HOST', k33.HOST)  # RDMA: that device's IPv4 address
    c = Cluster(work, 'c', [1, 2, 3], env)
    red = {}
    try:
        for i in (1, 2, 3):
            c.start(i, join=1 if i > 1 else None, store=str(stores / f'n{i}'))
        for i in (1, 2, 3):
            c.wait_log(i, r'raft-host: formed: 3 members')
        a, b = Mount(c, 1, 'a', env=env), Mount(c, 2, 'b', env=env)

        def await_held(ino, fd, expect, at):
            """Read until A holds the right, then once more under it. The first wrong read, or None; one made under
            the right is named so, since a wrong read before the right is back proves nothing about that phase."""
            end = time.time() + 10
            first = None
            while not held(a.text(), ino):
                first = first or wrong(fd, expect, at)
                assert time.time() < end, f'mount A did not get the exclusive right to ino {ino} in 10 s ({first})'
                time.sleep(0.01)
            bad = wrong(fd, expect, at)
            return f'under the right: {bad}' if bad else first

        for case in CASES:
            if case in ('twice', 'rewrite', 'reask', 'running', 'stopped'):
                continue
            for n in range(ROUNDS):
                name = f'{case}-{n}'
                expect = bytearray(payload(n, SIZE))
                fa = os.open(a.path / name, os.O_RDWR | os.O_CREAT, 0o644)
                fb = None
                try:
                    assert os.pwrite(fa, expect, 0) == SIZE
                    os.fsync(fa)
                    ino = os.fstat(fa).st_ino
                    bad = await_held(ino, fa, expect, PART)
                    bad = bad or wrong(fa, expect, PART) or wrong(fa, expect, PART)
                    assert not bad, f'{name}: wrong before any change: {bad}'
                    assert held(a.text(), ino), f'{name}: mount A lost the right before B changed anything'
                    assert kept(a, ino), f'{name}: no read() was answered from the kept view'
                    if case.startswith('own-'):
                        expect, at = own_change(case, fa, n, expect)
                        for sync in (False, True):
                            if sync:
                                os.fsync(fa)
                            size = os.fstat(fa).st_size
                            bad = f'fstat size {size} for {len(expect)}' if size != len(expect) else None
                            bad = bad or wrong(fa, expect, at) or wrong(fa, expect, at)
                            if sync and not bad: # under the right again, the new bytes come from the kept view too
                                before = kept(a, ino)
                                bad = await_held(ino, fa, expect, at) or wrong(fa, expect, at)
                                bad = bad or (None if kept(a, ino) > before else 'no read() answered from the kept view')
                            if bad:
                                red.setdefault((case, 'own'), []).append(f'{name}: {bad}')
                        continue
                    fb, expect, at = change(case, b.path / name, n, expect)
                    st = os.fstat(fa)
                    if st.st_size != len(expect) or (case == 'chmod' and stat.S_IMODE(st.st_mode) != 0o600):
                        red.setdefault((case, 'open'), []).append(f'{name}: fstat size {st.st_size} mode {st.st_mode:o}')
                    for phase in ('open', 'regained'):
                        if phase == 'regained':
                            if fb is not None:
                                os.close(fb)
                                fb = None
                            before = kept(a, ino)
                            bad = await_held(ino, fa, expect, at) or wrong(fa, expect, at)
                            bad = bad or (None if kept(a, ino) > before else 'no read() answered from the kept view')
                        else:
                            bad = wrong(fa, expect, at)
                        if bad:
                            red.setdefault((case, phase), []).append(f'{name}: {bad}')
                finally:
                    for fd in (fa, fb):
                        if fd is not None:
                            os.close(fd)
        def held_ok(ino, fd, expect, at):
            bad = await_held(ino, fd, expect, at) or wrong(fd, expect, at) or wrong(fd, expect, at)
            assert not bad, f'wrong before any change: {bad}'
            assert kept(a, ino), f'ino {ino}: no read() was answered from the kept view'

        for case, run in (('twice', twice), ('rewrite', rewrite), ('reask', reask)):
            if case in CASES:
                bad = run(a, b, held_ok)
                if bad:
                    red[(case, 'once')] = [bad]
        # Each of the two below fences mount A's session, which lasts for that mount's life.
        for case in ('running', 'stopped'):
            if case not in CASES:
                continue
            if case == 'running':
                bad = running(c, a, b, held_ok)
            else:
                if 'running' in CASES:
                    a = Mount(c, 1, 'a2', env=env)
                bad = stopped(c, a, b, work)
            if bad:
                red[(case, 'fenced')] = [bad]
    finally:
        c.stop_all()
    for case in CASES:
        single = case in ('twice', 'rewrite', 'reask', 'running', 'stopped')
        for phase in (('own',) if case.startswith('own-') else ('once',) if case in ('twice', 'rewrite', 'reask') else
                      ('fenced',) if single else ('open', 'regained')):
            got = red.get((case, phase), [])
            print(f'{"FAIL" if got else "PASS"}: {case} {phase} {len(got)}/{1 if single else ROUNDS} files wrong'
                  + (f' ({got[0]})' if got else ''), flush=True)
    if red:
        return 1
    shutil.rmtree(stores)
    print(f'PASS: {ROUNDS} files per case: no read() on mount A returned what mount B had replaced', flush=True)
    return 0


if __name__ == '__main__':
    sys.exit(main())
