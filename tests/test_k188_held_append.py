#!/usr/bin/env python3
"""K188/K194 live: an O_APPEND write applied by a flush that was answered STALE and other clients of the file.

Mounts of one healthy cluster. A write()s one chunk with O_APPEND and fsync()s while a member fault
(EFS_FAULT_REPORT_STALE_FILE) answers that file's first publication STALE, as a stale record of another file in the same
flush would: every record applied. In "rewrite" and "cut" the fault also skips the host's completion step ("skip" in the
file), which leaves what a client that stops between apply and completion leaves: B still stat()s size 0. By case
(arguments; default all but "held-kept" and "lost-killed", one cluster):

  rewrite    A overwrites 4 KiB at offset 0 of X and fsyncs; B's O_APPEND write to X must return its full count. Then B
             cuts X to 0, A writes 4 KiB at 0 and fsyncs, and B must see 4 KiB: the completed append's end is not claimed.
  cut        A close()s X and the host completes the append. B cuts X to 0 and writes 100 KiB; A then writes 4 KiB at 0
             and fsyncs, and X must stay 100 KiB: the end A was granted is gone with its last close.
  open       A writes nothing more and keeps X open. Right after A's fsync() B must see the chunk, and B's O_APPEND
             write must return its full count.
  closed     as open, after A close()s X.
  stale-cut  A keeps X open. B cuts X to 0; A writes 4 KiB at 0 and fsyncs; B must see 4 KiB: the host completed the
             append, so the end A still owes is from before the cut and must not be taken.
  lost       no fault. A appends one chunk, then 4 KiB, and is stopped (SIGSTOP) before it publishes the second. B
             writes 4 KiB inside that second range and fsyncs: a third mount must not see the file as long as A's second
             append. A resumes and fsyncs: A's bytes read back. B cuts X, A writes 4 KiB at 0: 4 KiB.
  relen      as stale-cut, but B first pwrite()s 4 KiB inside A's append and fsyncs, then cuts.
  held       the member cannot complete the append (EFS_FAULT_APPEND_HOLD_FILE) in the STALE round: it answers BUSY, A's
             fsync() waits and resends; with the hold removed it returns 0 and B sees the append and appends at once.
  held-kept  (by name only) as held with the hold kept: prints what A's fsync() answers and after how long.
  lost-killed (by name only) lost with A killed instead of resumed: prints what others see of B's fsynced bytes, for
             35 s and then after the operator fences A's session. Judges nothing.

A "SETUP:" failure means that state was not made and says nothing about the product. Skipped (NOTRUN, exit 0) without
/dev/fuse, fusermount3 or efs-fuse.
"""
import errno, hashlib, os, re, shutil, signal, subprocess, sys, tempfile, threading, time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from k33_daemons import Cluster, Mount, EFSD, MGMT, FUSE, fuse_ok  # noqa: E402

for binary in (EFSD, MGMT, FUSE):
    if not binary.exists():
        sys.exit(f'{binary} missing: build it with make')
if not fuse_ok():
    print('K188 held append: NOTRUN (no /dev/fuse, fusermount3 or efs-fuse)')
    sys.exit(0)

CHUNK, SMALL, CUT, BOUND = 128 * 1024, 4 * 1024, 100 * 1024, 10.0
ALL = ['rewrite', 'cut', 'open', 'closed', 'stale-cut', 'lost', 'relen', 'held']
cases = sys.argv[1:] or ALL
assert set(cases) <= set(ALL + ['held-kept', 'lost-killed']), cases
work = Path(tempfile.mkdtemp(prefix='efs-k188h-', dir=os.environ.get('TMPDIR')))
stale, hold = work / 'stale', work / 'hold'
env = {k: v for k, v in os.environ.items() if not k.startswith('EFS_FAULT_')}
env.update(EFS_TRANSPORT='tcp', EFS_FAULT_REPORT_STALE_FILE=str(stale), EFS_FAULT_APPEND_HOLD_FILE=str(hold))


def content(seed, n):
    return hashlib.shake_256(seed.encode()).digest(n)


mounts = {}


def mount(c, name):
    """Mount a, b or c (member 1, 2 or 3), made once and used by every case: each case has its own file."""
    if name not in mounts:
        mounts[name] = Mount(c, 'abc'.index(name) + 1, name, env=dict(env, EFS_REPORT_DBG='1') if name == 'a' else None)
    return mounts[name]


def stale_append(c, case):
    """Mounts A and B, and X with one append of A applied by a publication answered STALE."""
    A, B = mount(c, 'a'), mount(c, 'b')
    told = r'report-stale: chunks=1 runs=1 committed=1 replayed=0 retained=0'
    before = len(re.findall(told, A.text()))
    x = f'{case}-x'
    (A.path / x).touch()
    xfd = os.open(A.path / x, os.O_WRONLY | os.O_APPEND)
    skip = ' skip' if case in ('rewrite', 'cut') else ''
    stale.write_text(f'{os.fstat(xfd).st_ino}{skip}')
    assert os.write(xfd, content('a-x', CHUNK)) == CHUNK, 'short append'
    os.fsync(xfd)
    assert not stale.exists(), 'no member answered a publication of X STALE'
    end = time.monotonic() + 30
    while len(re.findall(told, A.text())) == before:
        assert time.monotonic() < end, f'{case}: A logged no STALE round that committed its record'
        time.sleep(0.05)
    if skip:
        assert (size := os.stat(B.path / x).st_size) == 0, f'the append is already complete: B sees size {size}'
    return A, B, x, xfd


def cut_after_close(c, case, A, B, x, xfd):
    """A closes X; the host completes the append; B cuts X and writes; A's later write must not lengthen it."""
    os.close(xfd)
    t = time.monotonic()
    end = t + 30
    while (size := os.stat(B.path / x).st_size) != CHUNK:
        assert time.monotonic() < end, f'SETUP: {case}: B sees size {size} 30 s after A closed, not the append'
        time.sleep(0.05)
    print(f'{case}: B sees the append {time.monotonic() - t:.2f} s after A closed', flush=True)
    t = time.monotonic()
    os.truncate(B.path / x, 0)
    w = os.open(B.path / x, os.O_WRONLY)
    assert os.pwrite(w, content('b-x', CUT), 0) == CUT, 'B write after its cut'
    os.fsync(w)
    os.close(w)
    print(f'{case}: B cut X and wrote {CUT} bytes in {time.monotonic() - t:.2f} s', flush=True)
    w = os.open(A.path / x, os.O_WRONLY)
    assert os.pwrite(w, content('a-x2', SMALL), 0) == SMALL, 'A write after the cut'
    os.fsync(w)
    size = os.stat(A.path / x).st_size
    os.close(w)
    other = os.stat(B.path / x).st_size
    data = (B.path / x).read_bytes()
    print(f'{case}: after A wrote {SMALL} bytes at 0 and fsynced: A stat size={size}, B stat size={other}', flush=True)
    want = content('a-x2', SMALL) + content('b-x', CUT)[SMALL:]
    if other != CUT or data != want:
        return f'{case}: size {other} read {len(data)}, want {CUT} bytes: A\'s write over B\'s file'
    return None


def small_at_zero_after_cut(case, A, B, C, x):
    """B cuts X to 0, A writes 4 KiB at 0 and fsyncs: C must see 4 KiB. Returns the failure or None."""
    t = time.monotonic()
    try:
        os.truncate(B.path / x, 0)
    except OSError as e:
        return f'{case}: B truncate failed {errno.errorcode.get(e.errno, e.errno)} after {time.monotonic() - t:.2f} s'
    print(f'{case}: B truncate returned after {time.monotonic() - t:.2f} s', flush=True)
    w = os.open(A.path / x, os.O_WRONLY)
    assert os.pwrite(w, content('a-x3', SMALL), 0) == SMALL, 'A write of X after the cut'
    os.fsync(w)
    os.close(w)
    end = time.monotonic() + BOUND
    while (size := os.stat(C.path / x).st_size) != SMALL and time.monotonic() < end:
        time.sleep(0.1)
    print(f'{case}: after B cut X and A wrote {SMALL} bytes: stat size={size}', flush=True)
    if size > SMALL:
        tail = (C.path / x).read_bytes()[SMALL:]
        print(f'{case}: read() returns {len(tail)} more bytes past {SMALL}, all zero: {not any(tail)}', flush=True)
    return None if size == SMALL else f'{case}: size {size} after the cut, want {SMALL}'


def lost(c, case):
    """B writes inside A's second append before A publishes it."""
    try:
        A, B, C = mount(c, 'a'), mount(c, 'b'), mount(c, 'c')
        x = f'{case}-x'
        (A.path / x).touch()
        xfd = os.open(A.path / x, os.O_WRONLY | os.O_APPEND)
        one_, two = content('a-w1', CHUNK), content('a-w2', SMALL)
        assert os.write(xfd, one_) == CHUNK and os.write(xfd, two) == SMALL, 'short append'
        os.kill(A.p.pid, signal.SIGSTOP)
        try:
            w = os.open(B.path / x, os.O_WRONLY)
            assert os.pwrite(w, content('b-x', SMALL), CHUNK) == SMALL, 'B write'
            os.fsync(w)
            os.close(w)
            seen = os.stat(C.path / x).st_size
        finally:
            os.kill(A.p.pid, signal.SIGCONT)
    except Exception as e:
        raise AssertionError(f'SETUP: {case}: {e!r}') from e
    print(f'{case}: with A stopped, after B wrote inside A\'s second append: size={seen}', flush=True)
    bad = []
    if seen > CHUNK:
        bad.append(f'{case}: size {seen}: A\'s append counted before A published it')
    os.fsync(xfd)
    size = os.stat(C.path / x).st_size
    data = (C.path / x).read_bytes()
    print(f'{case}: after A\'s fsync: size={size}', flush=True)
    if size != CHUNK + SMALL or data != one_ + two:
        bad.append(f'{case}: size {size} read {len(data)} after A\'s fsync, want A\'s {CHUNK + SMALL} bytes')
    after = small_at_zero_after_cut(case, A, B, C, x)
    if after:
        bad.append(after)
    os.close(xfd)
    return '; '.join(bad) or None


def held(c, case):
    """The completion step fails in the STALE round: BUSY, and the client's resend of the same request completes it."""
    try:
        A, B = mount(c, 'a'), mount(c, 'b')
        x = f'{case}-x'
        (A.path / x).touch()
        xfd = os.open(A.path / x, os.O_WRONLY | os.O_APPEND)
        ino = os.fstat(xfd).st_ino
        hold.write_text(f'{ino}')
        stale.write_text(f'{ino}')
        assert os.write(xfd, content('a-x', CHUNK)) == CHUNK, 'short append'
        before = len(A.text())
        answer = []

        def sync():
            t = time.monotonic()
            try:
                os.fsync(xfd)
                answer.append((0, time.monotonic() - t))
            except OSError as e:
                answer.append((errno.errorcode.get(e.errno, e.errno), time.monotonic() - t))
        th = threading.Thread(target=sync, daemon=True)
        th.start()
        told = rf'report resolve ino={ino} rc=-?\d+ why=fault-hold'
        end = time.monotonic() + 30
        while not (seen := any(re.search(told, c.log(i)) for i in (1, 2, 3))) and not answer:
            assert time.monotonic() < end, 'no completion attempt for X and no fsync() answer in 30 s'
            time.sleep(0.05)
        assert not stale.exists(), 'no member answered a publication of X STALE'
        early = list(answer)
    except Exception as e:
        raise AssertionError(f'SETUP: {case}: {e!r}') from e
    size = os.stat(B.path / x).st_size
    print(f'{case}: completion attempted and failed: {seen}; B sees size={size}, A fsync() returned: {early}',
          flush=True)
    if not seen or (early and early[0][0] == 0):
        hold.unlink(missing_ok=True)
        th.join(90)
        os.close(xfd)
        return f'{case}: A fsync() returned {early} with the append not completed (attempted: {seen}), B size {size}'
    if case == 'held':
        hold.unlink()
    th.join(90)
    assert answer, f'{case}: A fsync() did not return in 90 s'
    rc, waited = answer[0]
    for line in A.text()[before:].split('\n'):
        if re.search(r'report-resolve .*outcome=|report-sync-fail', line):
            print(f'{case}: A log: {line.strip()[:200]}', flush=True)
    print(f'{case}: A fsync() answered {rc} after {waited:.2f} s', flush=True)
    if case == 'held-kept':
        print(f'{case}: B sees size={os.stat(B.path / x).st_size}', flush=True)
        hold.unlink()
        os.close(xfd)
        return None
    bad = None
    if rc != 0:
        bad = f'{case}: A fsync() answered {rc} after {waited:.2f} s'
    elif (size := os.stat(B.path / x).st_size) != CHUNK:
        bad = f'{case}: B sees size {size} after A\'s fsync, want {CHUNK}'
    else:
        w = os.open(B.path / x, os.O_WRONLY | os.O_APPEND)
        t = time.monotonic()
        got = os.write(w, content('b-x', SMALL))
        os.close(w)
        print(f'{case}: B O_APPEND write() returned {got} after {time.monotonic() - t:.2f} s', flush=True)
        if got != SMALL or (B.path / x).read_bytes() != content('a-x', CHUNK) + content('b-x', SMALL):
            bad = f'{case}: B\'s append after A\'s chunk reads wrong'
    os.close(xfd)
    return bad


def lost_killed(c, case):
    A, B, C = mount(c, 'a'), mount(c, 'b'), mount(c, 'c')
    x = f'{case}-x'
    (A.path / x).touch()
    xfd = os.open(A.path / x, os.O_WRONLY | os.O_APPEND)
    assert os.write(xfd, content('a-w1', CHUNK)) == CHUNK and os.write(xfd, content('a-w2', SMALL)) == SMALL
    ino = os.stat(B.path / x).st_ino
    A.closing = True
    A.p.kill()
    A.p.wait()
    w = os.open(B.path / x, os.O_WRONLY)
    assert os.pwrite(w, content('b-x', SMALL), CHUNK) == SMALL, 'B write'
    os.fsync(w)
    os.close(w)

    def look(when):
        data = (C.path / x).read_bytes()
        print(f'{case}: {when}: stat size B={os.stat(B.path / x).st_size} C={os.stat(C.path / x).st_size}, read '
              f'{len(data)}, B\'s bytes there: {data[CHUNK:CHUNK + SMALL] == content("b-x", SMALL)}', flush=True)
    look('after B fsync() returned 0, A killed')
    time.sleep(35)  # the observation: does anything release a killed appender's reservation by itself?
    look('35 s later')
    mgmt = lambda *a: subprocess.run([str(MGMT), *a], env=env, capture_output=True, text=True, timeout=60)
    q = mgmt('raft-append-holders', c.ep(1), str(ino))
    print(f'{case}: raft-append-holders rc={q.returncode}: {q.stdout.strip()}', flush=True)
    if h := re.search(r'holder uuid=([0-9a-f]{32})', q.stdout):
        f = mgmt('raft-session', c.ep(1), 'fence', h.group(1))
        print(f'{case}: operator fence rc={f.returncode}', flush=True)
        look('after the fence')
    try:
        os.close(xfd)
    except OSError:
        pass
    mounts.pop('a').close()
    return None


def one(c, case):
    if case == 'lost-killed':
        return lost_killed(c, case)
    if case == 'lost':
        return lost(c, case)
    if case in ('held', 'held-kept'):
        return held(c, case)
    try:
        A, B, x, xfd = stale_append(c, case)
    except Exception as e:
        raise AssertionError(f'SETUP: {case}: {e!r}') from e
    if case == 'cut':
        return cut_after_close(c, case, A, B, x, xfd)
    want = CHUNK
    if case != 'rewrite':
        size = os.stat(B.path / x).st_size
        print(f'{case}: right after A\'s fsync B sees size={size}', flush=True)
    if case == 'relen':
        w = os.open(B.path / x, os.O_WRONLY)
        assert os.pwrite(w, content('b-in', SMALL), CHUNK - SMALL) == SMALL, 'B write inside A\'s append'
        os.fsync(w)
        os.close(w)
    if case in ('stale-cut', 'relen'):
        bad = small_at_zero_after_cut(case, A, B, B, x)
        os.close(xfd)
        return bad or (None if size == CHUNK else f'{case}: size {size} right after A\'s fsync, want {CHUNK}')
    if case == 'rewrite':
        w = os.open(A.path / x, os.O_WRONLY)
        assert os.pwrite(w, content('a-x2', SMALL), 0) == SMALL, 'A overwrite of X'
        os.fsync(w)
        os.close(w)
    elif case == 'closed':
        os.close(xfd)
        xfd = -1
    bfd = os.open(B.path / x, os.O_WRONLY | os.O_APPEND)
    t = time.monotonic()
    try:
        got = os.write(bfd, content('b-x', SMALL))
        how = f'returned {got}'
    except OSError as e:
        got, how = -1, f'failed {errno.errorcode.get(e.errno, e.errno)}'
    waited = time.monotonic() - t
    size = os.stat(B.path / x).st_size
    print(f'{case}: B O_APPEND write() {how} after {waited:.2f} s; B stat size={size}', flush=True)
    bad = None
    if not (got == SMALL and waited < BOUND and size == want + SMALL):
        bad = f'{case}: B append {how} after {waited:.2f} s, size={size}'
    if case != 'rewrite' and not bad:
        data = (B.path / x).read_bytes()
        if data != content('a-x', CHUNK) + content('b-x', SMALL):
            bad = f'{case}: read {len(data)} bytes that are not A\'s chunk then B\'s append'
    if case == 'rewrite' and not bad:
        os.close(bfd)
        bfd = -1
        bad = small_at_zero_after_cut(case, A, B, B, x)
    for fd in (bfd, xfd):
        if fd >= 0:
            try:
                os.close(fd)
            except OSError as e:
                print(f'{case}: close: {e}', flush=True)
    return bad


c = Cluster(work, 'k188h', [1, 2, 3], env)
bad = []
try:
    try:
        c.start(1)
        for i in (2, 3):
            c.start(i, join=1)
        for i in (1, 2, 3):
            c.wait_log(i, r'raft-host: formed: 3 members')
    except Exception as e:
        raise AssertionError(f'SETUP: cluster: {e!r}') from e
    bad = [b for b in (one(c, case) for case in cases) if b]
    for m in reversed(list(mounts.values())):
        m.close()
finally:
    c.stop_all()
    shutil.rmtree(work, ignore_errors=True)
assert not bad, 'K188 held append FAIL:\n' + '\n'.join(bad)
print(f'K188 held append: PASS ({" ".join(cases)})')
