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
  sizes   stat() in a loop on a follower's mount while another mount write()s and truncate()s: only sizes of a write()'s
          end or of a truncate().
  k628    fstat() held after its inode row's read (EFS_FAULT_STAT_LANES_HOLD_FILE) while that member stops applying the
          inode group and another mount truncate()s; pwrite() at the size returned; old bytes read on a fresh mount.
  append  write() with O_APPEND and fsync() on one mount beside truncate() on another; errno, bytes on two mounts,
          chunks the writer replayed per shrink.
Exit 0 PASS or BASE, 1 FAIL, 2 NOTRUN."""
import errno, multiprocessing, os, re, signal, sys, tempfile, threading, time
from pathlib import Path
sys.path.insert(0, str(Path.cwd() / 'tests'))
import k33_daemons as k  # noqa: E402

CS = 131072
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
    for call in ('unlink', 'rename', 'chmod', 'utimens'):
        errs, longest, shrinks, terrs, tlong = {}, 0.0, 0, {}, 0.0
        for r in range(ROUNDS):
            name = f'{call}{r}'
            put(a.path / name, 0, b'A' * (4 * CS))
            put(a.path / (name + '.new'), 0, b'B' * CS)
            stop, out = mp.Event(), mp.Queue()
            p = mp.Process(target=shrinker, args=(b.path / name, stop, out))
            p.start()
            time.sleep(0.3)
            for j in range(1 if call in ('unlink', 'rename') else 10):
                t = time.monotonic()
                try:
                    if call == 'unlink':
                        os.unlink(a.path / name)
                    elif call == 'rename':
                        os.rename(a.path / (name + '.new'), a.path / name)
                    elif call == 'chmod':
                        os.chmod(a.path / name, 0o600 if j & 1 else 0o644)
                    else:
                        os.utime(a.path / name, (1000 + j, 2000 + j))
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
    seen = [tuple(map(int, m)) for i in (1, 2, 3)
            for m in re.findall(r'stat-lane-above .*detections=(\d+) readindex=(\d+)', c.last_run(i))[-1:]]
    print(f'stat-lane-above: detections {sum(x for x, _ in seen)}, extra ReadIndex calls {sum(y for _, y in seen)} '
          f'(last line of each member; 0 also on a build without the line), report-repack {lines(c, "report-repack ")}')
    if bad:
        print('RESULT NOTRUN: no truncate() shrank')
        return 2
    print('RESULT NUMBERS: to compare with the base; an errno the base does not have is a stop')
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
    # K121_SHARED=1: mount b holds the file open for writing, so write() itself publishes (shared mode) and no recall
    # stands before b's truncate(). The held call is then write(), still running when truncate() is called.
    shared = os.environ.get('K121_SHARED') == '1'
    if shared:
        other = os.open(b.path / 'f', os.O_WRONLY)
    else:
        assert os.pwrite(fd, b'1' * (4 * CS), 4 * CS) == 4 * CS   # past the end: one set over both groups
    Path(hold).write_text('decide')
    res = {}

    def sync():
        t = time.monotonic()
        try:
            if shared:
                res['wrote'] = os.pwrite(fd, b'1' * (4 * CS), 4 * CS)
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
    # The survivors hold the writer's next report (EFS_MSG_REPORT_CHUNKS = 67) before dispatch: its resend
    # cannot run until the truncate() has returned.
    fifos = []
    for i in (1, 2, 3):
        if i != who:
            fifo = f'{hold}.fifo{i}'
            os.mkfifo(fifo)
            Path(f'{hold}.report{i}').write_text(f'67 -1 0 {fifo}\n')
            fifos.append((i, fifo))
    os.unlink(hold)
    mine = b.path / 'f'
    try:
        os.truncate(mine, 2 * CS + 100)
        print(f'truncate() returned 0 after {time.monotonic() - t0:.2f} s')
    except OSError as e:
        print(f'truncate() errno {errno.errorcode[e.errno]} after {time.monotonic() - t0:.2f} s')
    cut_at = time.monotonic()
    held = [i for i, _ in fifos if 'HOLD_REQUEST_FILE holds type=67' in c.last_run(i)]
    print(f'reports held at the truncate() return, by member: {held}', flush=True)
    for i, fifo in fifos:
        if os.path.exists(f'{hold}.report{i}'):
            os.unlink(f'{hold}.report{i}')      # never fired: disarm
        try:
            os.close(os.open(fifo, os.O_WRONLY | os.O_NONBLOCK))
        except OSError:
            pass                                # nobody is waiting on it
    th.join(120)
    if not th.is_alive():
        try:
            os.close(fd)        # or the dead member's mount cannot be unmounted
        except OSError:
            pass
    print(f'writer {"write()+" if shared else ""}fsync(): {res.get("rc", "still blocked")} after {res.get("s")} s')
    show(c, r'txn-recover|applied truncate-lazy [^\n]*kind=1|K208 DECIDE held|report-busy')
    if res.get('rc') is not None and res['end'] < cut_at:
        print('RESULT NOTRUN: fsync() returned before the truncate() did: its resend did not cross the shrink')
        return 2
    if not held:
        print('RESULT NOTRUN: no resend was held: the order was not made')
        return 2
    want = 2 * CS + 100     # write() returned before truncate() was called: its bytes past the cut are gone
    size, data = os.stat(mine).st_size, get(mine, 0, 8 * CS)
    cut = size == want and data == b'0' * want
    # a write() still running when truncate() was called may also be ordered after it
    after = shared and size == 8 * CS and data == b'0' * want + bytes(4 * CS - want) + b'1' * (4 * CS)
    print(f'second mount: size {size} (cut {want}), {"cut stands" if cut else "write after the cut" if after else "OTHER"}', flush=True)
    if shared:
        os.close(other)     # or mount b cannot be unmounted
    if res.get('rc') == 0 and res['s'] <= 30 and (cut or after):
        print(f'RESULT PASS: fsync() 0 within 30 s, {"the cut stands" if cut else "write() ordered after the cut"}')
        return 0
    print('RESULT FAIL: fsync() did not return 0 within 30 s, or the cut did not stand')
    return 1


def sizes(c, a, b):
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
    print('RESULT PASS: every stat() answered a size of before or after')
    return 0


def append(c, a, b, secs=20):
    """One mount appends with fsync() past chunk 64 while another truncate()s the same file back, on four files."""
    base, blk = 65 * CS + 1000, 8192
    names = [f'a{i}' for i in range(4)]
    for name in names:
        put(b.path / name, 64 * CS, b'x' * (CS + 1000))
    errs, done, stop = {}, {'appends': 0, 'shrinks': 0}, threading.Event()

    def note(e):
        errs[errno.errorcode.get(e.errno, e.errno)] = errs.get(errno.errorcode.get(e.errno, e.errno), 0) + 1

    def appender(name):
        fd = os.open(a.path / name, os.O_WRONLY | os.O_APPEND)
        while not stop.is_set():
            try:
                os.write(fd, b'a' * blk)
                os.fsync(fd)
                done['appends'] += 1
            except OSError as e:
                note(e)
        try:
            os.close(fd)
        except OSError as e:
            note(e)

    def shrinker():
        while not stop.is_set():
            for name in names:
                try:
                    os.truncate(b.path / name, base)
                    done['shrinks'] += 1
                except OSError as e:
                    note(e)
            time.sleep(0.05)

    ts = [threading.Thread(target=appender, args=(n,), daemon=True) for n in names]
    ts.append(threading.Thread(target=shrinker, daemon=True))
    for t in ts:
        t.start()
    time.sleep(secs)
    stop.set()
    for t in ts:
        t.join(120)
    hung = sum(t.is_alive() for t in ts)
    fresh = k.Mount(c, 2, 'fresh')
    bad = []
    for name in names:
        put_at = os.stat(b.path / name).st_size
        fd = os.open(a.path / name, os.O_WRONLY | os.O_APPEND)
        os.write(fd, b'M' * blk)
        os.fsync(fd)
        os.close(fd)
        one, two = get(b.path / name, 0, 1 << 27), get(fresh.path / name, 0, 1 << 27)
        if one != two or len(one) != put_at + blk or not one.endswith(b'M' * blk) or one[64 * CS:base] != b'x' * (CS + 1000):
            bad.append((name, put_at, len(one), len(two)))
    logs = (c.dir / 'a.log').read_text(errors='replace')
    replayed = sum(map(int, re.findall(r'report-stale: [^\n]*replayed=(\d+)', logs)))
    print(f'appends {done["appends"]}, truncate() shrinks {done["shrinks"]}, errno {errs}, threads still running {hung}')
    print(f'writer mount: chunks replayed {replayed}; per shrink {replayed / max(done["shrinks"], 1):.2f}, '
          f're-uploaded at most {replayed * CS} bytes; report-repack {lines(c, "report-repack ")}; '
          f'files that differ between mounts or lost bytes {bad}')
    if errs or bad or hung or not done['shrinks'] or not done['appends']:
        print('RESULT FAIL')
        return 1
    print('RESULT PASS: no error, both mounts read the same bytes and the last write stands')
    return 0


def release(fifo):
    for _ in range(100):
        try:
            os.close(os.open(fifo, os.O_WRONLY | os.O_NONBLOCK))
            break
        except OSError:
            time.sleep(0.05)
    os.unlink(fifo)


def both_groups_led(c, g0, g2):
    k.place_leaders(c, g0, groups=(0,), timeout=30)
    k.place_leaders(c, g2, groups=(2,), timeout=30)


def k628_after(c, a, b, hold, gfile):
    """The second arm: fstat() begun after truncate() has returned, on the follower, while it still has not applied the
    inode group: its ReadIndex of that group comes first, so it waits and answers the new size on either build."""
    for n, group in enumerate((0, 2)):
        name, ci = f'g{n}', 65
        cut = ci * CS + 1000
        put(b.path / name, 0, b'0' * 100)
        put(b.path / name, ci * CS, b'x' * CS)
        both_groups_led(c, 3, 3)
        fd = os.open(a.path / name, os.O_RDONLY)
        os.fstat(fd)
        both_groups_led(c, 2, 1)
        Path(gfile).write_text(str(group))
        os.truncate(b.path / name, cut)
        os.mkfifo(hold)  # the pause says whether member 3 served the call
        held = len(re.findall('STAT_LANES_HOLD_FILE held', c.last_run(3)))
        res = {}
        th = threading.Thread(target=lambda: res.update(size=os.fstat(fd).st_size), daemon=True)
        th.start()
        time.sleep(1.0)
        waited = th.is_alive()
        os.unlink(gfile)
        th.join(2)
        served = len(re.findall('STAT_LANES_HOLD_FILE held', c.last_run(3))) - held
        release(hold)
        th.join(60)
        os.close(fd)
        print(f'fstat() begun after truncate() returned, apply of group {group} held: waited {waited}, '
              f'answered {res.get("size")}; after {cut}; paused on member 3: {served}')
        if res.get('size') != cut:
            return False
    return True


def k628(c, a, b, hold, gfile):
    """fstat() is held after its inode row's read, on a follower; meanwhile that member stops applying the inode group
    and a truncate() on another mount stamps the lane. Then the program writes at the size fstat() returned. A mount
    sends GETATTR to the member that answered the last one, so both groups are on member 3 for the first fstat() and
    are moved off it before the held one."""
    if not k628_after(c, a, b, hold, gfile):
        print('RESULT FAIL: an fstat() begun after truncate() returned did not answer the new size')
        return 1
    for n, (ci, group) in enumerate((ci, g) for ci in (65, 66, 67, 68) for g in (0, 2)):
        # the cut is inside the tail chunk, above all the other lane holds: the tail's lane left out gives less than both
        name, old, cut = f'f{n}', (ci + 1) * CS, ci * CS + 1000
        want = b'0' * 100 + bytes(ci * CS - 100) + b'x' * 1000
        put(b.path / name, 0, b'0' * 100)
        put(b.path / name, ci * CS, b'x' * CS)
        both_groups_led(c, 3, 3)
        fd = os.open(a.path / name, os.O_RDONLY)
        assert os.fstat(fd).st_size == old
        both_groups_led(c, 2, 1)
        os.mkfifo(hold)
        res = {}
        th = threading.Thread(target=lambda: res.update(size=os.fstat(fd).st_size), daemon=True)
        held = len(re.findall('STAT_LANES_HOLD_FILE held', c.last_run(3)))
        th.start()
        end = time.monotonic() + 10
        while time.monotonic() < end and len(re.findall('STAT_LANES_HOLD_FILE held', c.last_run(3))) == held:
            time.sleep(0.05)
        Path(gfile).write_text(str(group))
        t = threading.Thread(target=os.truncate, args=(b.path / name, cut), daemon=True)
        t.start()
        t.join(10)
        time.sleep(1.0)
        before = len(re.findall('stat-lane-above', c.last_run(3)))
        release(hold)
        end = time.monotonic() + 3
        while time.monotonic() < end and th.is_alive() and \
                len(re.findall('stat-lane-above', c.last_run(3))) == before:
            time.sleep(0.05)
        met = len(re.findall('stat-lane-above', c.last_run(3))) > before
        os.unlink(gfile)
        th.join(60)
        t.join(60)
        print(f'  held {len(re.findall("STAT_LANES_HOLD_FILE held", c.last_run(3))) - held}, met {met}, '
              f'size {res.get("size")}')
        size = res.get('size')
        if not met and size in (old, cut):
            os.close(fd)
            continue
        print(f'tail chunk {ci}, apply of group {group} held: fstat() answered {size}; before {old}, after {cut}')
        show(c, 'stat-lane-above', 2)
        if size is None:
            print('RESULT FAIL: fstat() did not return')
            return 1
        os.close(fd)
        put(a.path / name, size, b'Z' * 10)
        fresh = k.Mount(c, 2, f'fresh{n}')
        got = get(fresh.path / name, 0, cut)
        print(f'bytes below the new size that changed: {sum(x != y for x, y in zip(got, want)) + cut - len(got)} of {cut}')
        if size not in (old, cut) or got != want:
            print('RESULT FAIL: fstat() answered neither size, and pwrite() at it replaced old bytes')
            return 1
        print('RESULT PASS: the state was met, the size is one of the two and the old bytes stand')
        return 0
    print('RESULT NOTRUN: no held fstat() met a lane above its row')
    return 2


def main():
    arm = sys.argv[1]
    assert arm in ('storm', 'late', 'coord', 'k628', 'sizes', 'append'), arm
    work = Path(tempfile.mkdtemp(prefix=f'k121-{arm}-', dir=os.environ['TMPDIR']))
    hold = str(work / 'h_decide')
    env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
    env.update(EFS_TRANSPORT='tcp', EFS_RAFT_DBG='1', EFS_FAULT_RESOLVE_HOLD_FILE=hold)
    stat_hold, group_hold = str(work / 'h_stat'), str(work / 'h_group')
    first = dict(EFS_FAULT_STAT_LANES_HOLD_FILE=stat_hold, EFS_FAULT_GROUP_APPLY_FILE=group_hold) if arm == 'k628' \
        else None
    leader = os.environ.get('K121_KILL') == 'leader'
    c = k.Cluster(work, 'c', (1, 2, 3), env)
    try:
        for i in (1, 2, 3):
            extra = first if i == 3 else None
            if arm == 'coord':
                extra = {'EFS_FAULT_HOLD_REQUEST_FILE': f'{hold}.report{i}'}
            c.start(i, join=None if i == 1 else 1, extra_env=extra)
        c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
        lead = 1 if arm == 'coord' and leader else 3
        # K628: a follower answers GETATTR itself only when no one member leads both groups
        split = arm in ('k628', 'sizes')
        placed = k.place_leaders(c, lead, groups=(0,) if split else (0, 2), timeout=30)
        if split:
            placed = (placed, k.place_leaders(c, 2, groups=(2,), timeout=30))
        print(f'arm {arm} work {work} leaders {placed} asked member {lead}')
        # storm: A node 1, B node 2. coord: the writer's mount is on node 1, the member that will be killed.
        a, b = k.Mount(c, 1, 'a'), k.Mount(c, 2, 'b')
        print('mount a on member 1, mount b on member 2', flush=True)
        if arm == 'storm':
            return storm(c, a, b)
        if arm == 'late':
            return late(c, a, b)
        if arm == 'coord':
            return coord(c, a, b, hold, leader)
        if arm == 'append':
            return append(c, a, b)
        return k628(c, a, b, stat_hold, group_hold) if arm == 'k628' else sizes(c, a, b)
    finally:
        if os.path.exists(hold):
            os.unlink(hold)
        c.stop_all()
        print(f'kept {work}', flush=True)


sys.exit(main())
