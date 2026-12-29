#!/usr/bin/env python3
"""K121/K628 mounted cells: storm | late | coord | k628. One three-member loopback cluster per run; nothing is removed.

From the root of a tree built with `make EFS_FAULTS=1 efs-fuse efs-mgmt`, with EFS_STORE_ROOT, EFS_MOUNT_ROOT, TMPDIR
and EFS_EVIDENCE_PORTS set:
  storm   truncate() shrinking in a loop on one mount; unlink() and rename() over that one-link file on another.
          Counts refusals and the longest call. Base numbers to hold the repair against.
  late    mount A write()s without fsync(), mount B truncate()s, write()s the same range and fsync()s, A fsync()s.
          FAIL: A's bytes replaced B's. NOTRUN: A's bytes were published before the truncate() (the order is not made).
  coord   a publication set is PREPAREd and not decided, the member that runs it is killed, another mount shrinks.
          K121_KILL=follower (default) or leader. Head condition: the writer's fsync() returns 0 within 30 s.
  k628    stat() on a follower's mount while another mount write()s and truncate()s. Sizes must be the end of the last
          write or of the last truncate(). The hook that holds the state (EFS_FAULT_STAT_LANES_HOLD_FILE, between the
          inode row's read and the lanes' ReadIndex) does not exist before the repair: without it a clean run is NOTRUN.
Exit 0 PASS or BASE, 1 FAIL, 2 NOTRUN."""
import errno, multiprocessing, os, re, signal, sys, tempfile, threading, time
from pathlib import Path
sys.path.insert(0, str(Path.cwd() / 'tests'))
import k33_daemons as k  # noqa: E402

CS = 131072
HOOK = 'EFS_FAULT_STAT_LANES_HOLD_FILE'
ROUNDS = int(os.environ.get('K121_ROUNDS', '20'))


def lines(c, pattern):
    return sum(len(re.findall(pattern, c.last_run(i))) for i in (1, 2, 3))


def show(c, pattern, n=4):
    for i in (1, 2, 3):
        for line in [x for x in c.last_run(i).splitlines() if re.search(pattern, x)][:n]:
            print(f'n{i}| {line}', flush=True)


def put(path, offset, data):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT, 0o644)
    try:
        assert os.pwrite(fd, data, offset) == len(data)
        os.fsync(fd)
    finally:
        os.close(fd)


def get(path, offset, n):
    fd = os.open(path, os.O_RDONLY)
    try:
        return os.pread(fd, n, offset)
    finally:
        os.close(fd)


def shrinker(path, stop, out):
    """One process, one syscall loop: extend, then a real shrink. errno as the caller sees it."""
    n, errs, longest = 0, {}, 0.0
    while not stop.is_set():
        for size in (6 * CS, CS + 100):
            t = time.monotonic()
            try:
                os.truncate(path, size)
                n += size < 6 * CS
            except OSError as e:
                if e.errno != errno.ENOENT:
                    errs[errno.errorcode[e.errno]] = errs.get(errno.errorcode[e.errno], 0) + 1
            longest = max(longest, time.monotonic() - t)
    out.put((n, errs, round(longest, 2)))


def storm(c, a, b):
    mp = multiprocessing.get_context('fork')
    bad = False
    for call in ('unlink', 'rename'):
        errs, longest, shrinks, terrs, tlong = {}, 0.0, 0, {}, 0.0
        for r in range(ROUNDS):
            name = f'{call}{r}'
            put(a.path / name, 0, b'A' * (4 * CS))
            put(a.path / (name + '.new'), 0, b'B' * CS)
            stop, out = mp.Event(), mp.Queue()
            p = mp.Process(target=shrinker, args=(b.path / name, stop, out))
            p.start()
            time.sleep(0.3)
            t = time.monotonic()
            try:
                os.unlink(a.path / name) if call == 'unlink' else os.rename(a.path / (name + '.new'), a.path / name)
            except OSError as e:
                errs[errno.errorcode[e.errno]] = errs.get(errno.errorcode[e.errno], 0) + 1
            longest = max(longest, time.monotonic() - t)
            stop.set()
            n, te, tl = out.get(timeout=120)
            p.join()
            shrinks += n
            tlong = max(tlong, tl)
            for e, count in te.items():
                terrs[e] = terrs.get(e, 0) + count
        print(f'{call}: rounds {ROUNDS} errno {errs} longest {longest:.2f} s; truncate() shrinks {shrinks} errno {terrs} '
              f'longest {tlong} s', flush=True)
        bad |= not shrinks
    applied = max(len(re.findall(r'applied truncate-lazy [^\n]*kind=1 rc=0', c.last_run(i))) for i in (1, 2, 3))  # each applies it
    refused = lines(c, 'truncate refused: state moved')
    victims = lines(c, 'victim refused: moved since')
    print(f'server: shrinks applied {applied}, truncate looks refused {refused}, unlink/rename looks refused {victims}')
    print('detections n/a, extra ReadIndex calls n/a: the repair is to count them (no counter on this build)')
    if bad:
        print('RESULT NOTRUN: no truncate() shrank')
        return 2
    print('RESULT BASE: numbers only; on the repair an EBUSY the base does not have is a stop')
    return 0


def late(c, a, b):
    one, two = b'1' * (4 * CS), b'2' * (4 * CS)
    put(a.path / 'f', 0, b'0' * (8 * CS))
    fd = os.open(a.path / 'f', os.O_WRONLY)
    assert os.pwrite(fd, one, 0) == len(one)          # write 1: not fsync()ed
    os.truncate(b.path / 'f', 6 * CS + 100)           # every written chunk stays below the cut
    if get(b.path / 'f', 0, len(one)) != b'0' * len(one):
        os.close(fd)
        print('RESULT NOTRUN: write 1 was published before the truncate() returned')
        return 2
    put(b.path / 'f', 0, two)                          # write 2
    rc = 0
    try:
        os.fsync(fd)
        os.close(fd)
    except OSError as e:
        rc = errno.errorcode[e.errno]
    r = k.Mount(c, 1, 'fresh')
    got = get(r.path / 'f', 0, len(one))
    chunks = ''.join(got[i * CS:i * CS + 1].decode(errors='replace') for i in range(4))
    print(f'write 1 fsync: {rc}; chunks 0-3 on a fresh mount: {chunks}')
    show(c, r'STALE why=|report pub ')
    if got == two:
        print('RESULT PASS: write 2 stands')
        return 0
    print('RESULT FAIL: write 1, written before the truncate() and write 2, replaced write 2')
    return 1


def coord(c, a, b, hold, leader):
    put(a.path / 'f', 0, b'0' * (4 * CS))
    fd = os.open(a.path / 'f', os.O_WRONLY)
    assert os.pwrite(fd, b'1' * (4 * CS), 4 * CS) == 4 * CS   # past the end: one set over both groups
    Path(hold).write_text('decide')
    res = {}

    def sync():
        t = time.monotonic()
        try:
            os.fsync(fd)
            res['rc'] = 0
        except OSError as e:
            res['rc'] = errno.errorcode[e.errno]
        res['end'] = time.monotonic()
        res['s'] = round(res['end'] - t, 2)
    th = threading.Thread(target=sync, daemon=True)
    th.start()
    end = time.monotonic() + 15
    who = None
    while time.monotonic() < end and who is None:
        who = next((i for i in (1, 2, 3) if 'K208 DECIDE held' in c.last_run(i)), None)
        time.sleep(0.05)
    if who is None:
        os.unlink(hold)
        print('RESULT NOTRUN: no DECIDE was held')
        return 2
    print(f'DECIDE held by member {who}; asked arm: {"leader" if leader else "follower"}', flush=True)
    t0 = time.monotonic()
    c.stop(who, signal.SIGKILL)
    os.unlink(hold)
    mine = b.path / 'f'
    try:
        os.truncate(mine, 2 * CS + 100)
        print(f'truncate() returned 0 after {time.monotonic() - t0:.2f} s')
    except OSError as e:
        print(f'truncate() errno {errno.errorcode[e.errno]} after {time.monotonic() - t0:.2f} s')
    cut_at = time.monotonic()
    th.join(120)
    if not th.is_alive():
        try:
            os.close(fd)        # or the dead member's mount cannot be unmounted
        except OSError:
            pass
    print(f'writer fsync(): {res.get("rc", "still blocked")} after {res.get("s")} s')
    show(c, r'txn-recover|applied truncate-lazy [^\n]*kind=1|K208 DECIDE held|report-busy')
    if res.get('rc') is not None and res['end'] < cut_at:
        print('RESULT NOTRUN: fsync() returned before the truncate() did: its resend did not cross the shrink')
        return 2
    if res.get('rc') == 0 and res['s'] <= 30:
        print('RESULT PASS: fsync() 0 within 30 s')
        return 0
    print('RESULT FAIL: fsync() did not return 0 within 30 s')
    return 1


def k628(c, a, b):
    big = 66 * CS
    stop = threading.Event()

    def churn():
        i = 0
        while not stop.is_set():
            i += 1
            put(b.path / 'f', 65 * CS, b'x' * CS)
            os.truncate(b.path / 'f', 100 + 16 * i)
    put(b.path / 'f', 0, b'0' * 100)
    th = threading.Thread(target=churn, daemon=True)
    th.start()
    seen, bad, looks, was_big, last = 0, [], 0, False, 0
    end = time.monotonic() + float(os.environ.get('K121_SECONDS', '60'))
    while time.monotonic() < end:
        size = os.stat(a.path / 'f').st_size
        looks += 1
        if size == big:
            was_big = True
            continue
        # a small size is some truncate()'s; after a `big` one it must be a later truncate()'s
        if (size - 100) % 16 or size < last or (was_big and size <= last):
            bad.append((last, size))
        seen += was_big
        was_big, last = False, max(last, size)
    stop.set()
    th.join(60)
    print(f'stat() looks {looks}, shrinks seen {seen}, wrong sizes {len(bad)} {bad[:5]}')
    if bad:
        print('RESULT FAIL: stat() answered a size that was neither before nor after')
        return 1
    if not seen:
        print('RESULT NOTRUN: no shrink was observed')
        return 2
    if HOOK not in Path('src/server/raft_host.c').read_text():
        print(f'RESULT NOTRUN: this build has no {HOOK}; a clean loop does not show the state was met')
        return 2
    print('RESULT NOTRUN: the hook is in the build and this arm does not arm it yet')
    return 2


def main():
    arm = sys.argv[1]
    assert arm in ('storm', 'late', 'coord', 'k628'), arm
    work = Path(tempfile.mkdtemp(prefix=f'k121-{arm}-', dir=os.environ['TMPDIR']))
    hold = str(work / 'h_decide')
    env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
    env.update(EFS_TRANSPORT='tcp', EFS_RAFT_DBG='1', EFS_FAULT_RESOLVE_HOLD_FILE=hold)
    leader = os.environ.get('K121_KILL') == 'leader'
    c = k.Cluster(work, 'c', (1, 2, 3), env)
    try:
        for i in (1, 2, 3):
            c.start(i, join=None if i == 1 else 1)
        c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
        lead = 1 if arm == 'coord' and leader else 3
        print(f'arm {arm} work {work} leaders {k.place_leaders(c, lead, groups=(0, 2), timeout=30)} asked member {lead}')
        # storm: A node 1, B node 2. coord: the writer's mount is on node 1, the member that will be killed.
        a, b = k.Mount(c, 1, 'a'), k.Mount(c, 2, 'b')
        print('mount a on member 1, mount b on member 2', flush=True)
        if arm == 'storm':
            return storm(c, a, b)
        if arm == 'late':
            return late(c, a, b)
        if arm == 'coord':
            return coord(c, a, b, hold, leader)
        return k628(c, a, b)
    finally:
        if os.path.exists(hold):
            os.unlink(hold)
        c.stop_all()
        print(f'kept {work}', flush=True)


sys.exit(main())
