#!/usr/bin/env python3
"""K188/K194 live: an O_APPEND write applied by a flush that was answered STALE and other clients of the file.

Mounts of one healthy cluster. A write()s one chunk with O_APPEND and fsync()s while a member fault
(EFS_FAULT_REPORT_STALE_FILE) answers that file's first publication STALE, as a stale record of another file in the same
flush would: every record applied. In "rewrite" and "cut" the fault also skips the host's completion step ("skip" in the
file), which leaves what a client that stops between apply and completion leaves: B still stat()s size 0. By case
(arguments; default the first eight, one cluster):

  rewrite    A overwrites 4 KiB at offset 0 of X and fsyncs; B's O_APPEND write to X must return its full count. Then B
             cuts X to 0, A writes 4 KiB at 0 and fsyncs, and B must see 4 KiB: the completed append's end is not claimed.
  cut        A close()s X and the host completes the append. B cuts X to 0 and writes 100 KiB; A then writes 4 KiB at 0
             and fsyncs, and X must stay 100 KiB: the end A was granted is gone with its last close.
  open       A writes nothing more and keeps X open. Right after A's fsync() B must see the chunk, and B's O_APPEND
             write must return its full count.
  closed     as open, after A close()s X.
  stale-cut  A keeps X open. B cuts X to 0; A writes 4 KiB at 0 and fsyncs; B must see 4 KiB: the host completed the
             append, so the end A still owes is from before the cut and must not be taken.
  lost       A appends one chunk, then 4 KiB, and fsync()s; the member holds that publication before dispatch
             (EFS_FAULT_HOLD_REQUEST_FILE). B attempts a later 4 KiB overwrite. D74 waits for recall, while an old
             owner may let B fsync before A is released. The held publication cannot extend the committed image.
             After release and both fsyncs a third mount must see B's bytes. B cuts X, A writes 4 KiB at 0: 4 KiB.
  relen      as stale-cut, but B first pwrite()s 4 KiB inside A's append and fsyncs, then cuts.
  held       the member cannot complete the append (EFS_FAULT_APPEND_HOLD_FILE) in the STALE round: it answers BUSY, A's
             fsync() waits and resends; with the hold removed it returns 0 and B sees the append and appends at once.
  held-kept  (by name only) as held with the hold kept: prints what A's fsync() answers and after how long.
  lost-parked (by name only) lost's hold kept: prints how long A's fsync() stays parked and what ends it.
  lost-killed (by name only) lost with A killed while parked: prints what another mount's O_APPEND write() and fsynced
             bytes get, before and after the operator fences A's session. Judges nothing.
  entries    (by name only) A killed holding an append; B pwrite()s the first 4 KiB of A's range and fsync()s 20 times:
             prints Raft entries per fsync. Judges nothing.

A "SETUP:" failure means that state was not made and says nothing about the product. Skipped (NOTRUN, exit 0) without
/dev/fuse, fusermount3 or efs-fuse.
"""
import errno, hashlib, os, re, select, shutil, subprocess, sys, tempfile, threading, time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from k33_daemons import Cluster, Mount, EFSD, MGMT, FUSE, fuse_ok, kv_position  # noqa: E402

for binary in (EFSD, MGMT, FUSE):
    if not binary.exists():
        sys.exit(f'{binary} missing: build it with make')
if not fuse_ok():
    print('K188 held append: NOTRUN (no /dev/fuse, fusermount3 or efs-fuse)')
    sys.exit(0)

CHUNK, SMALL, CUT, BOUND = 128 * 1024, 4 * 1024, 100 * 1024, 10.0
ALL = ['rewrite', 'cut', 'open', 'closed', 'stale-cut', 'lost', 'relen', 'held']
cases = sys.argv[1:] or ALL
assert set(cases) <= set(ALL + ['held-kept', 'lost-parked', 'lost-killed', 'entries']), cases
work = Path(tempfile.mkdtemp(prefix='efs-k188h-', dir=os.environ.get('TMPDIR')))
stale, hold, park, release = work / 'stale', work / 'hold', work / 'park', work / 'release'
os.mkfifo(release)
proto = (Path(__file__).resolve().parents[1] / 'include/efs/protocol.h').read_text()
REPORT = int(re.search(r'\bEFS_MSG_REPORT_CHUNKS = (\d+),', proto).group(1))
COUNT_AT = 4  # struct efs_msg_report_chunks: export_id, then count
env = {k: v for k, v in os.environ.items() if not k.startswith('EFS_FAULT_')}
env.update(EFS_TRANSPORT='tcp', EFS_FAULT_REPORT_STALE_FILE=str(stale), EFS_FAULT_APPEND_HOLD_FILE=str(hold),
           EFS_FAULT_HOLD_REQUEST_FILE=str(park))


def content(seed, n):
    return hashlib.shake_256(seed.encode()).digest(n)


mounts = {}


def mount(c, name):
    """Mount a, b or c (member 1, 2 or 3), made once and used by every case: each case has its own file."""
    if name not in mounts:
        options = dict(env, EFS_REPORT_DBG='1') if name == 'a' else None
        if name == 'b' and 'lost' in cases:
            options = dict(env, EFS_DCACHE_TRACE='1')
        mounts[name] = Mount(c, 'abc'.index(name) + 1, name, env=options)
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


def parked(c):
    return sum(c.log(i).count(f'EFS_FAULT_HOLD_REQUEST_FILE holds type={REPORT}') for i in (1, 2, 3))


def unpark():
    """Let the held request run, if a member holds one; drop an unused hold."""
    park.unlink(missing_ok=True)
    try:
        os.close(os.open(release, os.O_WRONLY | os.O_NONBLOCK))
    except OSError as e:
        assert e.errno == errno.ENXIO, e  # no member is waiting


def cached_open(path):
    """An appending descriptor whose mount may keep writes back: it asks for that at its third use (K236)."""
    fd = os.open(path, os.O_RDWR | os.O_APPEND)
    for _ in range(3):
        assert os.pread(fd, 1, 0) == b''
    return fd


def park_appends(c, case):
    """A write()s two appends to a new file and fsync()s them in a thread; the member that takes that REPORT (two chunk
    records) holds it before dispatch: stored by A, published by nobody, until unpark()."""
    A = mount(c, 'a')
    x = f'{case}-x'
    (A.path / x).touch()
    xfd = cached_open(A.path / x)
    one_, two = content('a-w1', CHUNK), content('a-w2', SMALL)
    ino = os.fstat(xfd).st_ino
    before = parked(c)
    park.write_text(f'{REPORT} {COUNT_AT} 2 {release}\n')
    assert os.write(xfd, one_) == CHUNK and os.write(xfd, two) == SMALL, 'short append'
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
    end = time.monotonic() + 20
    while parked(c) == before:
        assert time.monotonic() < end and not answer, f'no member holds A\'s REPORT; fsync() answered {answer}'
        time.sleep(0.01)
    return A, x, xfd, one_, two, th, answer, ino


def b_writes_inside(B, x):
    w = os.open(B.path / x, os.O_WRONLY)
    assert os.pwrite(w, content('b-x', SMALL), CHUNK) == SMALL, 'B write'
    os.fsync(w)
    os.close(w)


def lost(c, case):
    """B writes inside A's second append before A's publication of it."""
    snapshot = None
    xfd = None
    peer = th = None
    join_end = None
    def join(worker):
        nonlocal join_end
        if join_end is None:
            join_end = time.monotonic() + 60
        worker.join(max(0, join_end-time.monotonic()))
    try:
        B, C = mount(c, 'b'), mount(c, 'c')
        image = work / 'lost-committed-image'
        if case == 'lost':
            helper = Path(__file__).resolve().parent / 'live/k201_committed_read'
            assert os.access(helper, os.X_OK), f'missing test prerequisite {helper}'
            snapshot = subprocess.Popen([helper, c.ep(1), image], stdin=subprocess.PIPE,
                                        stdout=subprocess.PIPE, text=True)
            assert select.select([snapshot.stdout], [], [], 20)[0]
            assert snapshot.stdout.readline() == 'observer ready\n'
        A, x, xfd, one_, two, th, answer, ino = park_appends(c, case)
        if case == 'lost-parked':
            join(th)
            print(f'{case}: A fsync() with its REPORT held answered {answer}; C sees size={os.stat(C.path / x).st_size}',
                  flush=True)
            unpark()
            return None
        done = threading.Event()
        failures = []
        def overwrite():
            try:
                b_writes_inside(B, x)
            except BaseException as exc:
                failures.append(exc)
            finally:
                done.set()
        mark = len(B.text())
        peer = threading.Thread(target=overwrite, daemon=True)
        peer.start()
        end = time.monotonic() + 20
        phase = rf'delegation (?:metadata ino={ino} .*phase=4 barrier=1|observe ino={ino} .*phase=3 owner=0 open=1)'
        while not done.is_set() and not re.search(phase, B.text()[mark:]):
            assert time.monotonic() < end and not answer, 'no recall wait or completed later write with A held'
            done.wait(min(0.01, max(0, end-time.monotonic())))
        if done.is_set():
            assert not failures, failures
            seen = os.stat(C.path / x).st_size
            history = 'B completed pwrite/fsync before release'
        else:
            assert peer.is_alive() and not answer
            print(ino, file=snapshot.stdin, flush=True)
            assert select.select([snapshot.stdout], [], [], max(0, end-time.monotonic()))[0]
            assert snapshot.stdout.readline() == 'read complete\n'
            seen = image.stat().st_size
            history = 'B waiting for recall before release'
        assert not answer, f'A\'s publication was not held: fsync() answered {answer}'
        print(f'{case}: with A\'s publication held, {history}: size={seen}', flush=True)
        bad = []
        if seen > CHUNK:
            bad.append(f'{case}: size {seen}: A\'s append counted before A published it')
        unpark()
        join(peer)
        assert not peer.is_alive() and not failures, failures
        join(th)
        assert answer and answer[0][0] == 0, f'{case}: A fsync() after the hold: {answer}'
        size = os.stat(C.path / x).st_size
        data = (C.path / x).read_bytes()
        print(f'{case}: after A\'s fsync: size={size}', flush=True)
        if size != CHUNK + SMALL or len(data) != size or data[:CHUNK] != one_:
            bad.append(f'{case}: size {size} read {len(data)} after A\'s fsync, want A\'s {CHUNK + SMALL} bytes')
        elif data[CHUNK:] != content('b-x', SMALL):
            bad.append(f'{case}: A restored its earlier append over B after B fsynced')
        after = small_at_zero_after_cut(case, A, B, C, x)
        if after:
            bad.append(after)
        return '; '.join(bad) or None
    finally:
        primary = sys.exc_info()[1]
        problems = []
        def cleanup(fn, *args):
            try: fn(*args)
            except BaseException as exc: problems.append(exc)
        cleanup(unpark)
        for worker in (peer, th):
            if worker is not None and worker.ident is not None:
                cleanup(join, worker)
                if worker.is_alive(): problems.append(RuntimeError('owned worker remained active'))
        if xfd is not None and not any(t and t.is_alive() for t in (peer, th)):
            cleanup(os.close, xfd)
        if snapshot:
            cleanup(snapshot.stdin.close)
            try: snapshot.wait(timeout=20)
            except subprocess.TimeoutExpired:
                cleanup(snapshot.kill)
                cleanup(snapshot.wait)
            except BaseException as exc: problems.append(exc)
            if snapshot.returncode != 0: problems.append(RuntimeError(f'observer exit {snapshot.returncode}'))
        if problems:
            print(f'{case}: cleanup {problems}', file=sys.stderr)
            if primary is None: raise RuntimeError(problems)


def held(c, case):
    """The completion step fails in the STALE round: BUSY, and the client's resend of the same request completes it."""
    try:
        A, B = mount(c, 'a'), mount(c, 'b')
        x = f'{case}-x'
        (A.path / x).touch()
        xfd = cached_open(A.path / x)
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
    # D74: A's write() returned, so B's stat() may wait for A's held publication but may not answer an older size.
    # It starts inside the hold and is answered after the release (D64: the wait is bounded by no progress).
    looks = []

    def look():
        try:
            looks.append(os.stat(B.path / x).st_size)
        except OSError as e:
            looks.append(errno.errorcode.get(e.errno, e.errno))
    peer = threading.Thread(target=look, daemon=True)
    peer.start()
    peer.join(1)
    early = list(answer)
    size = looks[0] if looks else 'waiting'
    print(f'{case}: completion attempted and failed: {seen}; B sees size={size}, A fsync() returned: {early}',
          flush=True)
    if looks and looks[0] != CHUNK:
        hold.unlink(missing_ok=True)
        th.join(90)
        os.close(xfd)
        return f'{case}: B stat() answered {looks[0]} after A\'s write() of {CHUNK} returned'
    if not seen or (early and early[0][0] == 0):
        hold.unlink(missing_ok=True)
        th.join(90)
        os.close(xfd)
        return f'{case}: A fsync() returned {early} with the append not completed (attempted: {seen}), B size {size}'
    if case == 'held':
        hold.unlink()
    th.join(90)
    assert answer, f'{case}: A fsync() did not return in 90 s'
    if case == 'held':
        peer.join(60)
        if looks != [CHUNK]:
            os.close(xfd)
            return f'{case}: B stat() begun in the hold answered {looks or "nothing in 60 s"}, want {CHUNK}'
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


def kill_parked(c, case):
    """A dies holding two appends it never published."""
    A, x, xfd, _, _, th, _, _ = park_appends(c, case)
    A.closing = True
    A.p.kill()
    A.p.wait()
    th.join(30)
    return x, xfd


def drop_a(xfd):
    try:
        os.close(xfd)
    except OSError:
        pass
    mounts.pop('a').close()


def mgmt(*a):
    return subprocess.run([str(MGMT), *a], env=env, capture_output=True, text=True, timeout=60)


def lost_killed(c, case):
    B, C = mount(c, 'b'), mount(c, 'c')
    x, xfd = kill_parked(c, case)
    ino = os.stat(B.path / x).st_ino
    b_writes_inside(B, x)

    def look(when):
        data = (C.path / x).read_bytes()
        print(f'{case}: {when}: stat size B={os.stat(B.path / x).st_size} C={os.stat(C.path / x).st_size}, read '
              f'{len(data)}, B\'s bytes at {CHUNK}: {data[CHUNK:CHUNK + SMALL] == content("b-x", SMALL)}, zeros below: '
              f'{len(data) >= CHUNK and not any(data[:CHUNK])}', flush=True)
    look('after B fsync() returned 0, A killed')
    w = os.open(B.path / x, os.O_WRONLY | os.O_APPEND)
    t = time.monotonic()
    try:
        how = f'returned {os.write(w, content("b-ap", SMALL))}'
    except OSError as e:
        how = f'failed {errno.errorcode.get(e.errno, e.errno)}'
    print(f'{case}: B O_APPEND write() {how} after {time.monotonic() - t:.2f} s', flush=True)
    try:
        os.close(w)
    except OSError as e:
        print(f'{case}: B close: {e}', flush=True)
    time.sleep(10)  # the observation: nothing releases a killed appender's reservation by itself
    look('later, unfenced')
    q = mgmt('raft-append-holders', c.ep(1), str(ino))
    print(f'{case}: raft-append-holders rc={q.returncode}: {q.stdout.strip()}', flush=True)
    if h := re.search(r'holder uuid=([0-9a-f]{32})', q.stdout):
        f = mgmt('raft-session', c.ep(1), 'fence', h.group(1))
        print(f'{case}: operator fence rc={f.returncode}', flush=True)
        look('after the fence')
    unpark()  # the dead client's held REPORT runs now
    look('after the held REPORT ran')
    drop_a(xfd)
    return None


def entries(c, case):
    """Raft entries per fsync() of a mount with no open append, on a file where another session holds one."""
    B = mount(c, 'b')
    x, xfd = kill_parked(c, case)
    ino = os.stat(B.path / x).st_ino
    w = os.open(B.path / x, os.O_WRONLY)

    def commit():
        return sum((kv_position(c, 1, g) or (0, 0))[1] for g in (0, 2))

    def syncs(n):
        for k in range(n):
            assert os.pwrite(w, content(f'b-{k}', SMALL), 0) == SMALL  # inside A's range: past it is refused
            os.fsync(w)
    syncs(2)  # allocation and the first publication of that chunk
    a = commit()
    syncs(20)
    b = commit()
    time.sleep(2)  # what the cluster logs with nobody writing, over a comparable time
    idle = commit() - b
    q = mgmt('raft-append-holders', c.ep(1), str(ino))
    print(f'{case}: 20 fsyncs: +{b - a} Raft entries ({(b - a) / 20:.2f} per fsync); idle 2 s: +{idle}; '
          f'{q.stdout.strip().splitlines()[0]}', flush=True)
    os.close(w)
    unpark()
    drop_a(xfd)
    return None


def one(c, case):
    if case == 'lost-killed':
        return lost_killed(c, case)
    if case == 'entries':
        return entries(c, case)
    if case in ('lost', 'lost-parked'):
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
    unpark()  # a member must not be stopped with a thread parked on the hold
    c.stop_all()
    shutil.rmtree(work, ignore_errors=True)
assert not bad, 'K188 held append FAIL:\n' + '\n'.join(bad)
print(f'K188 held append: PASS ({" ".join(cases)})')
