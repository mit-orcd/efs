#!/usr/bin/env python3
"""K225 on real daemons: after fsync() returns 0, a whole-chunk write() that was patched before it is stored. Three
members, loopback, two mounts. Every pwrite()/fsync()/close() must return 0; both mounts then read the expected bytes.

One mount's writes (the second mount writes where it says so):
  span      a stored chunk, a 4 KiB write (published as a span); whole chunk, 4 KiB patch of it, fsync()
  newfile   the same without the stored chunk
  peer      the 4 KiB write is the second mount's
  whole     controls: no patch (K130) ...
  synced    ... fsync() between the whole write and the patch ...
  nospan    ... no 4 KiB write first
Mount A's PUT held (tests/faults/fullwait-client), mount B writes 4 KiB ('small') or the whole chunk ('full'):
  after-*   A's whole write is stored while its patch waits, then B writes and fsync()s, then A fsync()s: B's bytes stay
            (a 'full' B may or may not lie under A's patch; none of A's whole write may come back)
  before-*  B writes while A's whole write is not yet stored: A's fsync() is the later store and its bytes win
  unlearned the patched image is copied while the answer to the whole write's REPORT is held; B then
            writes the whole chunk: B's bytes stay, with or without A's patch over them
Mount A's small write held in its PUT, B writes the whole chunk, then A does, its flush held before the copy:
  unreported the small write's record is refused while only the cache holds A's whole write: all of it is stored
Cases by name in argv, all without one. Skipped (NOTRUN) without FUSE.
"""
import errno, itertools, os, re, sys, tempfile, threading, time
from pathlib import Path
import k33_daemons
from k33_daemons import Cluster, Mount, fuse_ok

if not fuse_ok():
    print('K225 patched whole image: NOTRUN (FUSE unavailable)')
    raise SystemExit(0)
CS, SMALL, AT, FAR = 128 * 1024, 4096, 8192, 65536
# name -> (steps as (writer 0|1, byte, offset, length, fsync afterwards), a refused PUT must have been replayed)
PLAIN = {
    'span': ([(0, 'A', 0, CS, 1), (0, 'B', 0, SMALL, 1), (0, 'C', 0, CS, 0), (0, 'D', AT, SMALL, 1)], True),
    'newfile': ([(0, 'B', 0, SMALL, 1), (0, 'C', 0, CS, 0), (0, 'D', AT, SMALL, 1)], True),
    'peer': ([(0, 'A', 0, CS, 1), (1, 'B', 0, SMALL, 1), (0, 'C', 0, CS, 0), (0, 'D', AT, SMALL, 1)], True),
    'whole': ([(0, 'A', 0, CS, 1), (0, 'B', 0, SMALL, 1), (0, 'C', 0, CS, 1)], True),
    'synced': ([(0, 'A', 0, CS, 1), (0, 'B', 0, SMALL, 1), (0, 'C', 0, CS, 1), (0, 'D', AT, SMALL, 1)], False),
    'nospan': ([(0, 'A', 0, CS, 1), (0, 'C', 0, CS, 0), (0, 'D', AT, SMALL, 1)], False),
}
NATURAL = 'natural'  # by name only: not in the gate. Counts of rounds that set the shape up and of those that lost bytes.
HELD = ['after-small', 'after-full', 'before-small', 'before-full', 'unlearned', 'unreported', 'lost', 'partial']
CASES = sys.argv[1:] or list(PLAIN) + HELD
assert set(CASES) <= set(PLAIN) | set(HELD) | {NATURAL}, CASES
work = Path(tempfile.mkdtemp(prefix='efs-k225-', dir=os.environ.get('TMPDIR')))
env = {k: v for k, v in os.environ.items() if not k.startswith(('EFS_FAULT_', 'EFS_TEST_'))}
c = Cluster(work, 'k225', [1, 2, 3], dict(env, EFS_FAULT_REPORT_REFUSE_FILE=str(work / 'refuse')))


def runs(v):
    return ' '.join(f'{chr(b) if b else "NUL"}x{len(list(g))}' for b, g in itertools.groupby(v))


def call(fn, *args):
    try:
        fn(*args)
        return 'OK'
    except OSError as e:
        return errno.errorcode[e.errno]


def put(image, byte, off, n):
    image.extend(bytes(max(0, off + n - len(image))))
    image[off:off + n] = byte.encode() * n


def check(name, mounts, wants, note=''):
    got = [(m.path / name).read_bytes() for m in mounts]
    ok = got[0] == got[1] and any(got[0] == bytes(w) for w in wants)
    print(f'K225 {name}: {"ok" if ok else "WRONG"}{note}: second mount {runs(got[1])}'
          + ('' if got[0] == got[1] else f'; writer mount {runs(got[0])}')
          + ('' if ok else f'; POSIX: {runs(wants[0])}'), flush=True)
    if not ok:
        bad.append(name)


def replays(m, mark):
    return len(re.findall(r'report-stale: .* replayed=[1-9]', m.text()[mark:]))


def plain(name, a, b):
    steps, refused = PLAIN[name]
    fds, image, got, mark = {}, bytearray(), [], len(a.text())
    phases = {}
    ino = None
    for who, byte, off, n, sync in steps:
        if name == 'peer':
            observer = (a, b)[who]
            start_log = len(observer.text())
        if who not in fds:
            fds[who] = os.open((a, b)[who].path / name, os.O_RDWR | os.O_CREAT, 0o644)
            if not who:  # the mount keeps writes back only once it asked to, at its third use (K236)
                for _ in range(3):
                    os.pread(fds[who], 1, 0)
            if name == 'peer' and ino is None:
                ino = os.fstat(fds[who]).st_ino
        assert os.pwrite(fds[who], byte.encode() * n, off) == n, (name, byte)
        put(image, byte, off, n)
        if sync:
            got.append(call(os.fsync, fds[who]))
            if who:
                got.append(call(os.close, fds.pop(who)))
        if name == 'peer':
            phases[byte] = observer.text()[start_log:]
    got += [call(os.close, fd) for fd in fds.values()]
    assert set(got) == {'OK'}, (name, 'errors', got)
    n = replays(a, mark)
    check(name, (a, b), [image], f', {n} replayed REPORT round(s)')
    # without a refusal the span shapes show nothing
    if name == 'peer' and not n:
        shared_peer_history(ino, phases, a.text()[mark:])
    else:
        assert n or not refused, (name, 'no PUT was refused: the case did not reach the replay')


def shared_peer_history(ino, phases, owner_log):
    # Match the actual FileID through A's initial body, B's shared publication
    # and the C object that supplied D's base. Each phase is bounded by the
    # original caller's syscalls, so a later fsync cannot supply C's REPORT.
    initial = re.search(rf'dcache ino={ino} ci=0 put-record obj=([0-9a-f]+)', phases['A'])
    assert initial, 'initial A object missing'
    original = initial[1]
    row = rf'dcache ino={ino} ci=0 '
    report = rf'report ino={ino} ci=0 only={ino} sync=1 rc=0\n'
    shared = rf'delegation observe ino={ino} rev=(\d+) phase=0 owner=0 open=1'
    peer = re.search(shared, phases['B'])
    assert peer, ('B did not observe shared admission', ino)
    assert re.search(row + rf'put-record obj=\w+ .*?bg={original} .*?r=\[0,4096\)', phases['B'])
    assert re.search(report, phases['B']), 'B did not publish its span'
    whole = re.search(row + r'put-record obj=([0-9a-f]+) .*?r=[ \t]*$', phases['C'], re.M)
    assert whole and re.search(report, phases['C'][whole.end():]), 'C was not published before D'
    obj = whole[1]
    # A can learn the shared revision during B's close or at C admission.
    before_put = owner_log[:owner_log.index(whole[0])]
    assert re.search(rf'delegation observe ino={ino} rev={peer[1]} phase=0 owner=0', before_put)
    patch = re.search(row + rf'snap-copy .*?bg={obj} .*?r=\[8192,12288\)', phases['D'])
    assert patch and re.search(report, phases['D'][patch.end():]), 'D did not publish from C'
    print(f'K225 peer shared revision {peer[1]} inode {ino}: D used published C object {obj}')


def peer_replay(a, b, hold):
    """Same four writes and syncs as plain('peer'); hold C until D patches it."""
    name = 'peer-forced'
    image = bytearray()
    fd = os.open(a.path / name, os.O_RDWR | os.O_CREAT, 0o644)
    held = peerfd = None
    released = False
    try:
        ino = os.fstat(fd).st_ino
        assert os.pwrite(fd, b'A' * CS, 0) == CS
        put(image, 'A', 0, CS)
        os.fsync(fd)
        peerfd = os.open(b.path / name, os.O_RDWR | os.O_CREAT, 0o644)
        assert os.pwrite(peerfd, b'B' * SMALL, 0) == SMALL
        put(image, 'B', 0, SMALL)
        os.fsync(peerfd)
        mark = len(a.text())
        closing, peerfd = peerfd, None
        os.close(closing)
        a.wait_log(rf'(?s)\A.{{{mark}}}.*delegation observe ino={ino} .*?phase=2 owner=1', timeout=5)
        held = arm(hold, name+'-whole')
        assert os.pwrite(fd, b'C' * CS, 0) == CS
        put(image, 'C', 0, CS)
        reached(a, held)
        assert os.pwrite(fd, b'D' * SMALL, AT) == SMALL
        put(image, 'D', AT, SMALL)
        (work/'refuse').write_text(f'{ino} 0 once\n')
        release(held)
        released = True
        os.fsync(fd)
        assert not (work/'refuse').exists(), 'the target record did not consume the refusal'
        assert any(f'host-fault: report record ino={ino} ci=0 refused' in c.log(i) for i in (1,2,3))
        assert replays(a, mark), 'the patched image did not replay'
    finally:
        primary = sys.exc_info()[1]
        failures = []
        if held and not released:
            try:
                release(held)
            except OSError as exc:
                failures.append(exc)
        for owned in (held[1] if held else None, peerfd, fd):
            if owned is not None:
                try:
                    os.close(owned)
                except OSError as exc:
                    failures.append(exc)
        if failures:
            print(f'peer-forced cleanup errors: {failures}', file=sys.stderr)
            if primary is None:
                raise failures[0]
    check(name, (a,b), [image], 'forced stale after patching the held whole PUT')


def arm(hold, tag, phase='detached', ci=0):
    fifo = work / f'{tag}.release'
    os.mkfifo(fifo)
    fd = os.open(fifo, os.O_RDWR | os.O_NONBLOCK)
    hold.write_text(f'{phase} {ci} {fifo}\n')
    return fifo, fd


def until(a, what, ok):
    end = time.monotonic() + 5
    while not ok():
        assert time.monotonic() < end, (what, a.text()[-3000:])
        time.sleep(0.01)


def reached(a, held_at):
    until(a, f'{held_at[0].name}: the hold was not reached', Path(f'{held_at[0]}.ready').exists)


def release(held_at, how=b'R'):
    os.write(held_at[1], how)


def puts(a, mark, ci):
    return len(re.findall(rf' ci={ci} .*put-record', a.text()[mark:]))


def other(name, b, off, n):
    fd = os.open(b.path / name, os.O_RDWR)
    got = [call(os.pwrite, fd, b'E' * n, off), call(os.fsync, fd), call(os.close, fd)]
    assert got == ['OK'] * 3, (name, 'the second mount', got)


def start(name, a):
    fd = os.open(a.path / name, os.O_RDWR | os.O_CREAT, 0o644)
    assert os.pwrite(fd, b'A' * CS, 0) == CS
    os.fsync(fd)
    return fd, len(a.text()), []


def syncer(fd, done, closing=False):
    """fsync() in a thread; closing: close() of a second descriptor, which stores and reports the same way and, unlike
    fsync(), does not make the kernel hold up write()s of the file."""
    t = threading.Thread(target=lambda: done.append(call(os.close, os.dup(fd)) if closing else call(os.fsync, fd)))
    t.start()
    return t


def closes(a, stop):
    for _ in range(512):
        if stop.is_set():
            return
        os.close(os.open(a.path / 'g', os.O_RDONLY))


def reporter(a, stop):
    """Until stop: every 4096th close() of an unchanged file REPORTs every file, waiting for no PUT."""
    def run():
        while not stop.is_set():
            closes(a, stop)
    t = threading.Thread(target=run)
    t.start()
    return t


def finish(name, a, b, fd, mark, done, syncs, wants, holds):
    for t in syncs:
        t.join(30)
        assert not t.is_alive(), (name, 'fsync() did not return')
    got = done + [call(os.close, fd)]
    check(name, (a, b), wants, f', {replays(a, mark)} replayed REPORT round(s), fsync/close {"/".join(got)}')
    assert set(got) == {'OK'}, (name, 'errors', got)
    for h in holds:
        os.close(h[1])


def unlearned(name, a, b, hold):
    fd, mark, done = start(name, a)
    first = arm(hold, name + '-1')
    assert os.pwrite(fd, b'C' * CS, 0) == CS
    reached(a, first)
    assert os.pwrite(fd, b'D' * SMALL, AT) == SMALL  # no write() is taken once a REPORT of the file is out
    reply = arm(hold, name + '-reply', 'reply')
    release(first)
    stop = threading.Event()
    syncs = [reporter(a, stop)]
    reached(a, reply)  # the whole write is stored; A has not acted on the answer
    assert (b.path / name).read_bytes() == b'C' * CS, (name, 'the whole write is not the stored one')
    second = arm(hold, name + '-2')
    syncs.append(syncer(fd, done))
    reached(a, second)  # the patched image is copied, before the answer is acted on
    other(name, b, 0, CS)
    stop.set()
    release(second)
    release(reply)
    image = bytearray(b'E' * CS)
    put(image, 'D', AT, SMALL)
    finish(name, a, b, fd, mark, done, syncs, [image, bytearray(b'E' * CS)], [first, reply, second])


def answered(name, a, mark, ci, rc):
    """The held answer was let go as meant (rc 0: acted on; -1: lost), not by the hold's own deadline."""
    line = rf'u1-released phase=reply ino=\d+ ci={ci} rc={rc}\n'
    until(a, f'{name}: the answer held for chunk {ci} did not end with rc={rc}', lambda: re.search(line, a.text()[mark:]))
    print(f'K225 {name}: held answer for chunk {ci} ended rc={rc}', flush=True)


def lost(name, a, b, hold):
    """The whole write is stored, a background REPORT's answer is lost after the patched image replaced its object."""
    fd, mark, done = start(name, a)
    first = arm(hold, name + '-1')
    assert os.pwrite(fd, b'C' * CS, 0) == CS
    reached(a, first)
    assert os.pwrite(fd, b'D' * SMALL, AT) == SMALL
    reply = arm(hold, name + '-reply', 'reply')
    release(first)
    stop = threading.Event()
    syncs = [reporter(a, stop)]
    reached(a, reply)
    assert (b.path / name).read_bytes() == b'C' * CS, (name, 'the whole write is not the stored one')
    second = arm(hold, name + '-2')
    syncs.append(syncer(fd, done))
    reached(a, second)
    before = puts(a, mark, 0)
    release(second)
    until(a, 'the patched image was not PUT', lambda: puts(a, mark, 0) > before)
    other(name, b, 0, CS)  # B writes after it has read A's whole write
    stop.set()
    release(reply, b'L')
    answered(name, a, mark, 0, -1)
    image = bytearray(b'E' * CS)
    put(image, 'D', AT, SMALL)
    finish(name, a, b, fd, mark, done, syncs, [image, bytearray(b'E' * CS)], [first, reply, second])


def partial(name, a, b, hold):
    """One REPORT stores chunk 0 and is answered STALE for chunk 1; the second mount writes chunk 0 before the first
    mount reads the chunk map again. No answer is lost. A landed chunk is reported at once, so the two may leave in two
    REPORTs: such an attempt shows nothing and is repeated on a new file."""
    for attempt in range(8):
        f = f'{name}-{attempt}'
        fd = os.open(a.path / f, os.O_RDWR | os.O_CREAT, 0o644)
        assert os.pwrite(fd, b'A' * 2 * CS, 0) == 2 * CS
        os.fsync(fd)
        mark, done = len(a.text()), []
        ino = os.fstat(fd).st_ino
        (work / 'refuse').write_text(f'{ino} 1 once\n')
        reply = arm(hold, f + '-reply', 'reply')
        assert os.pwrite(fd, b'C' * CS, 0) == CS
        assert os.pwrite(fd, b'F' * CS, CS) == CS
        syncs = [syncer(fd, done)]
        reached(a, reply)
        forced = not (work / 'refuse').exists() and (b.path / f).read_bytes()[:CS] == b'C' * CS
        if forced:
            other(f, b, 0, CS)
        release(reply)
        answered(name, a, mark, 0, 0)
        syncs[0].join(30)
        if forced and re.search(r'report-stale: chunks=2 ', a.text()[mark:]):
            print(f'K225 {name}: the shape was set up at attempt {attempt + 1}', flush=True)
            assert any(f'host-fault: report record ino={ino} ci=1 refused' in c.log(i) for i in (1, 2, 3)), (name, 'no refusal')
            finish(f, a, b, fd, mark, done, syncs, [bytearray(b'E' * CS + b'F' * CS)], [reply])
            return
        assert not syncs[0].is_alive(), (name, 'fsync() did not return')
        os.close(fd)
        os.close(reply[1])
        (work / 'refuse').unlink(missing_ok=True)
    raise AssertionError((name, 'one REPORT never carried both chunks'))


def natural(name, a, b, hold, rounds=int(os.environ.get('K225_ROUNDS', '10'))):
    """The partial case with no refusal injected. Chunk 1 holds another mount's span; this mount's 4 KiB write over it
    is refused by the member for that. Its REPORT also carries the whole chunk 0, which is stored. The hold only delays
    the answer. The mount B reads chunk 0 before it writes it: a round is set up when it did, and the member's answer
    was STALE for two chunks."""
    setup = wrong = 0
    for n in range(rounds):
        f = f'{name}-{n}'
        fd = os.open(a.path / f, os.O_RDWR | os.O_CREAT, 0o644)
        assert os.pwrite(fd, b'A' * 2 * CS, 0) == 2 * CS
        os.fsync(fd)
        other(f, b, CS, SMALL)  # B's span on chunk 1, stored
        mark, done = len(a.text()), []
        reply = arm(hold, f + '-reply', 'reply')
        assert os.pwrite(fd, b'C' * CS, 0) == CS
        assert os.pwrite(fd, b'G' * SMALL, CS) == SMALL
        syncs = [syncer(fd, done)]
        reached(a, reply)
        read_c = (b.path / f).read_bytes()[:CS] == b'C' * CS
        if read_c:
            other(f, b, 0, CS)
        release(reply)
        answered(name, a, mark, 0, 0)
        syncs[0].join(30)
        assert not syncs[0].is_alive(), (name, 'fsync() did not return')
        two = bool(re.search(r'report-stale: chunks=2 ', a.text()[mark:]))
        got = done + [call(os.close, fd)]
        image = bytearray(b'E' * CS + b'G' * SMALL + b'A' * (CS - SMALL))
        before = len(bad)
        check(f, (a, b), [image], f', fsync/close {"/".join(got)}; read C {read_c}; one REPORT for both chunks {two}')
        assert set(got) == {'OK'}, (name, 'errors', got)
        os.close(reply[1])
        if read_c and two:
            setup += 1
            wrong += len(bad) > before
        else:
            del bad[before:]  # not the shape: it may only be right or wrong for its own reasons
    print(f'K225 {name}: {rounds} rounds, {setup} set up, {wrong} wrong', flush=True)
    assert setup, (name, 'no round set the shape up')
    if wrong:
        bad.append(name)


def unreported(name, a, b, hold):
    fd, mark, done = start(name, a)
    first = arm(hold, name + '-1')
    assert os.pwrite(fd, b'B' * SMALL, 0) == SMALL
    syncs = [syncer(fd, done, closing=True)]
    reached(a, first)  # the small write is in its PUT
    other(name, b, 0, CS)  # the small write's record will be refused
    second = arm(hold, name + '-2', 'take')
    assert os.pwrite(fd, b'C' * CS, 0) == CS
    reached(a, second)  # the whole write is cached; no flush has copied it
    release(first)
    until(a, 'no REPORT was replayed', lambda: replays(a, mark))
    release(second)
    finish(name, a, b, fd, mark, done, syncs, [bytearray(b'C' * CS)], [first, second])


def held(name, a, b, hold):
    when, kind = name.split('-')
    off, n = (FAR, SMALL) if kind == 'small' else (0, CS)

    fd = os.open(a.path / name, os.O_RDWR | os.O_CREAT, 0o644)
    assert os.pwrite(fd, b'A' * CS, 0) == CS
    os.fsync(fd)
    mark = len(a.text())
    first = arm(hold, name + '-1')
    assert os.pwrite(fd, b'C' * CS, 0) == CS  # a whole chunk: write-behind stores it with no further call
    reached(a, first)
    assert os.pwrite(fd, b'D' * SMALL, AT) == SMALL
    image = bytearray(b'C' * CS)
    done = []
    sync = threading.Thread(target=lambda: done.append(call(os.fsync, fd)))
    if when == 'after':
        second = arm(hold, name + '-2')  # whatever next stores the chunk waits here
        release(first)
        end = time.monotonic() + 5
        while (b.path / name).read_bytes() != bytes(image):  # until the whole write is the stored one
            assert time.monotonic() < end, (name, 'the whole write was not stored while its patch waited')
            closes(a, threading.Event())  # every 4096th close() REPORTs every file, waiting for no PUT
        other(name, b, off, n)
        sync.start()
        reached(a, second)
        release(second)
        put(image, 'E', off, n)
        put(image, 'D', AT, SMALL)
        wants = [image]
        if kind == 'full':
            wants.append(bytearray(b'E' * CS))
    else:
        other(name, b, off, n)
        sync.start()
        release(first)
        put(image, 'D', AT, SMALL)
        wants = [image]
    sync.join(30)
    assert not sync.is_alive(), (name, 'fsync() did not return')
    got = done + [call(os.close, fd)]
    assert got == ['OK'] * 2, (name, 'errors', got)
    check(name, (a, b), wants, f', {replays(a, mark)} replayed REPORT round(s)')
    os.close(first[1])
    if when == 'after':
        os.close(second[1])


bad = []
t0 = time.time()
try:
    c.start(1); c.start(2, join=1); c.start(3, join=1)
    for i in (1, 2, 3):
        c.wait_log(i, r'raft-host: formed: 3 members')
    c.wait_members([1, 2, 3], 3)
    b = Mount(c, 2, 'mntb', env=dict(env, EFS_DCACHE_TRACE='1'))
    if set(CASES) & set(PLAIN):
        a = Mount(c, 1, 'mnt', env=dict(env, EFS_DCACHE_TRACE='1'))
        for name in [x for x in CASES if x in PLAIN]:
            plain(name, a, b)
            if name == 'peer':
                normal = k33_daemons.FUSE
                try:
                    k33_daemons.FUSE = k33_daemons.root / 'tests/faults/fullwait-client'
                    forced = Mount(c, 1, 'peer-forced-mount', env=dict(
                        env, EFS_DCACHE_TRACE='1', EFS_FAULT_U1_HOLD=str(work / 'peer-hold')))
                finally:
                    k33_daemons.FUSE = normal
                peer_replay(forced, b, work / 'peer-hold')
    if set(CASES) & (set(HELD) | {NATURAL}):
        hold = work / 'hold'
        normal = k33_daemons.FUSE
        k33_daemons.FUSE = k33_daemons.root / 'tests/faults/fullwait-client'
        a = Mount(c, 1, 'mnta', env=dict(env, EFS_DCACHE_TRACE='1', EFS_FAULT_U1_HOLD=str(hold)))
        k33_daemons.FUSE = normal
        (a.path / 'g').write_bytes(b'g')
        for name in [x for x in CASES if x in HELD or x == NATURAL]:
            {'unlearned': unlearned, 'unreported': unreported, 'lost': lost, 'partial': partial, 'natural': natural}.get(name, held)(name, a, b, hold)
    assert not bad, bad
    print(f'K225 patched whole image, {len(CASES)} cases: PASS ({time.time() - t0:.1f} s)')
finally:
    c.stop_all()
    if sys.exc_info()[0] is not None:
        print('kept', work)
    else:
        import shutil
        shutil.rmtree(work, ignore_errors=True)
