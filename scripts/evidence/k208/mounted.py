#!/usr/bin/env python3
"""K208 mounted cells: mount A writes, mount B truncates the same file, mount C reads. Three members on loopback, TCP.

Run from the root of a built tree (make, make tests/faults/efsd tests/faults/fullwait-client):
  EFS_STORE_ROOT=<dir> TMPDIR=<dir> python3 scripts/evidence/k208/mounted.py together|split [CELL ...]
together: one member leads both metadata groups; split: members 1 and 2 lead one each. Every per-chunk cell runs on a
chunk whose lane is in the inode's metadata group and on one whose lane is in the other (even and odd chunk index of
the file: lane = index % 64; which parity is the inode's group depends on the inode, both always run).
Cells: noncut held raced samelane storm1m stormfirst stormmixed large8m cutting signal pinned history restart killed. Prints one "ok|RED cell ..." line each; exit 1 on RED.
Assertions are on errnos, bytes, full counts and the I/O bound (D64); client replay rounds are recorded, not asserted.
"""
import ctypes, errno, hashlib, mmap, os, re, signal, sys, tempfile, threading, time, traceback
from pathlib import Path

sys.path.insert(0, str(Path.cwd() / 'tests'))
import k33_daemons as k  # noqa: E402
from k33_daemons import Cluster, Mount, fuse_ok, place_leaders  # noqa: E402

if not fuse_ok():
    sys.exit('NOTRUN: no /dev/fuse, fusermount3 or efs-fuse')
PLACE = sys.argv[1]
ONLY = sys.argv[2:]
CS, MIB, TOP = 1 << 17, 1 << 20, 1 << 30
STORM_S = float(os.environ.get('K208_STORM_S', 8))
CUT_STORM_S = float(os.environ.get('K208_CUT_STORM_S', 40))  # past the 30 s at which devel's fsync() returned EIO
reds = []
OPEN = []   # descriptors a cell opened through Wall.file(); run() closes what a failed cell left


def data(tag, n):
    return hashlib.shake_256(tag.encode()).digest(n)


def check(cond, what):
    if not cond:
        raise AssertionError(what)


class World:
    def __init__(self, c, work):
        self.c, self.work = c, work
        self.hold = work / 'u1-control'
        normal = k.FUSE
        k.FUSE = k.root / 'tests/faults/fullwait-client'
        try:
            self.a = Mount(c, 1, 'a', env=dict(c.env, EFS_REPORT_DBG='1', EFS_FAULT_U1_HOLD=str(self.hold)))
        finally:
            k.FUSE = normal
        self.b, self.cm = Mount(c, 2, 'b'), Mount(c, 3, 'c')
        self.n = 0

    def place(self):
        place_leaders(self.c, 1, (0,))
        place_leaders(self.c, 1 if PLACE == 'together' else 2, (2,))

    def file(self, size=TOP):
        """A new file open for writing on A and B (so both are in shared mode)."""
        self.n += 1
        name = f'f{self.n}'
        fd = os.open(self.a.path / name, os.O_RDWR | os.O_CREAT, 0o644)
        os.ftruncate(fd, size)
        os.fsync(fd)
        other = os.open(self.b.path / name, os.O_RDWR)
        OPEN.extend(((fd, str(self.a.path)), (other, str(self.b.path))))
        return name, fd, other

    def read(self, name, off, n):
        r = os.open(self.cm.path / name, os.O_RDONLY)
        try:
            return os.pread(r, n, off), os.fstat(r).st_size
        finally:
            os.close(r)

    def refused(self, since):
        return self.a.text()[since:].count('report-stale:')

    def daemon_logs(self):
        return ''.join(p.read_text(errors='replace') for p in self.c.dir.glob('n*.log'))


def writes(w, name, fd, ci, stop, out, size=CS):
    """pwrite()+fsync() of chunk ci until stop; records errnos, refused rounds and the bytes last acknowledged."""
    i = 0
    while not stop.is_set():
        i += 1
        d = data(f'{name}-{ci}-{i}', size)
        out['sent'].add(d)
        since = len(w.a.text())
        try:
            os.pwrite(fd, d, ci * CS)
            os.fsync(fd)
            out['last'] = d
            out['ok'] += 1
        except OSError as e:
            out['err'].append(errno.errorcode[e.errno])
        out['refused'] += w.refused(since)


def new_out():
    return {'ok': 0, 'err': [], 'refused': 0, 'last': None, 'sent': set()}


IO_BOUND = 30 * k.SLOW   # D64: a call that waits longer than this has failed the I/O budget


def replay_lines(text):
    """The client's report-stale replay rounds in a log slice: count, summed replay_ms, largest pull_ms."""
    rows = re.findall(r'report-stale: .*?pull_ms=(\d+) replay_ms=(\d+)', text)
    return {'rounds': len(rows), 'replay_ms': sum(int(r) for _, r in rows),
            'pull_ms_max': max([int(p) for p, _ in rows] or [0])}


def storm(w, name, other, seconds, shrink, during=None):
    """B runs shrink(other, i) back to back while during(stop) runs on this thread's helper."""
    stop, errs, count = threading.Event(), [], [0]
    t = threading.Thread(target=during, args=(stop,)) if during else None
    if t:
        t.start()
    end = time.monotonic() + seconds
    try:
        while time.monotonic() < end:
            try:
                shrink(other, count[0])
                count[0] += 1
            except OSError as e:
                errs.append(errno.errorcode[e.errno])
    finally:
        stop.set()
        if t:
            t.join()
    return count[0], errs


def far(other, i):
    os.ftruncate(other, TOP - 4096 * (i % 200000 + 1)) if i % 2 == 0 else os.ftruncate(other, TOP)


def nonmonotonic(other, i):
    os.ftruncate(other, TOP // 2 + (i * 7919 % 1000) * 4096)
    os.ftruncate(other, TOP)


def cell_noncut(w, ci, first_use, shape):
    """B's truncates never reach A's chunk: A's calls succeed, refused rounds at most the lanes first used."""
    name, fd, other = w.file()
    if not first_use:
        os.pwrite(fd, bytes(CS), ci * CS)
        os.fsync(fd)
    out, seen, bad = new_out(), [0], []
    retired = f'applied history-retire ino={os.fstat(fd).st_ino} '

    def during(stop):
        def reader():
            while not stop.is_set():
                got, size = w.read(name, ci * CS, CS)
                seen[0] += 1
                # D65: each read is one whole version A wrote (or the zeros before it); never a mix or a short chunk
                if not (got in out['sent'] or got == bytes(CS)):
                    bad.append((len(got), size))
        r = threading.Thread(target=reader)
        r.start()
        writes(w, name, fd, ci, stop, out)
        r.join()

    n, errs = storm(w, name, other, STORM_S, shape, during)
    got, _ = w.read(name, ci * CS, CS)
    print(f'  {n} truncates, {out["ok"]} writes, {out["refused"]} refused rounds, {seen[0]} third-mount reads, '
          f'errors A {out["err"][:3]} B {errs[:3]}, history retires {w.daemon_logs().count(retired)} lines', flush=True)
    check(not out['err'] and not errs, f'errors {out["err"][:3]} {errs[:3]}')
    check(got == out['last'], 'the third mount reads the last acknowledged bytes')
    check(not bad, f'a read that is no version A wrote: {bad[:3]}')
    check(out['refused'] <= (1 if first_use else 0), f'{out["refused"]} refused rounds')
    os.close(fd), os.close(other)


def with_held_send(w, name, fd, ci, off, payload, act):
    """A: pwrite()+fsync() of payload, held between its capture and its send; act() runs there. Returns refused rounds."""
    ino = os.fstat(fd).st_ino
    fifo = w.work / f'fifo{w.n}-{ci}'
    os.mkfifo(fifo)
    rel = os.open(fifo, os.O_RDWR | os.O_NONBLOCK)
    since = len(w.a.text())
    w.hold.write_text(f'report-send {ci} {fifo} {ino}\n')
    result = []

    def call():
        try:
            os.pwrite(fd, payload, off)
            os.fsync(fd)
            result.append('0')
        except OSError as e:
            result.append(errno.errorcode[e.errno])
    t = threading.Thread(target=call)
    t.start()
    try:
        w.a.wait_log(rf'u1-held phase=report-send ino={ino} ci={ci}\n', 8)
        act()
    finally:
        os.write(rel, b'G')
        t.join()
        os.close(rel)
    check(result == ['0'], f'A: pwrite()+fsync() gave {result}')
    return w.refused(since)


def cell_held(w, ci, what):
    """B acts between A's capture and A's publication."""
    name, fd, other = w.file()
    off = ci * CS
    os.pwrite(fd, data('base', CS), off)
    os.fsync(fd)
    new = data(f'held-{what}', CS)
    end = off + CS
    if what == 'shrink-far':
        n = with_held_send(w, name, fd, ci, off, new, lambda: os.ftruncate(other, TOP - 4096))
        want_size, refused = TOP - 4096, 0
    elif what == 'extend':
        n = with_held_send(w, name, fd, ci, off, new, lambda: os.ftruncate(other, TOP + 4096))
        want_size, refused = TOP + 4096, 0
    elif what == 'shrink-then-extend':
        def act():
            os.ftruncate(other, off + 4096)
            os.ftruncate(other, TOP)
        n = with_held_send(w, name, fd, ci, off, new, act)
        want_size, refused = TOP, 1
    elif what == 'o-trunc':
        n = with_held_send(w, name, fd, ci, off, new,
                           lambda: os.close(os.open(w.b.path / name, os.O_WRONLY | os.O_TRUNC)))
        want_size, refused = end, 1
    else:  # A writes past the end while B shrinks below
        os.ftruncate(fd, off)
        os.fsync(fd)
        n = with_held_send(w, name, fd, ci + 1, off + CS, new, lambda: os.ftruncate(other, 4096))
        off, end = off + CS, off + 2 * CS
        want_size, refused = end, 1
    got, size = w.read(name, off, CS)
    print(f'  {what}: {n} refused rounds, size {size}', flush=True)
    check(got == new, 'the third mount reads A\'s bytes')
    check(size == want_size, f'size {size}, want {want_size}')
    if what in ('o-trunc', 'past-end') and off:
        head, _ = w.read(name, max(0, off - CS), min(CS, off))
        check(head == bytes(len(head)), 'zeros before A\'s bytes')
    check(n >= refused if refused else n == 0, f'{n} refused rounds, want {"at least 1" if refused else "0"}')
    os.close(fd), os.close(other)


def cell_raced(w, ci):
    """B cuts into A's chunk after the member has judged A's record and before it is applied. A third mount may read
    A's chunk masked at the cut, or A's whole write sent again after it; never the old bytes beyond the cut."""
    name, fd, other = w.file()
    off = ci * CS
    os.pwrite(fd, data('base-raced', CS), off)
    os.fsync(fd)
    ino = os.fstat(fd).st_ino
    claim, held = w.work / f'pause.{ino}', w.work / f'pause.{ino}.held'
    new = data(f'raced-{ci}', CS)
    mark = f'host-fault: report held ino={ino}'
    before = w.daemon_logs().count(mark)
    held.write_text('')
    claim.write_text('')
    since, result = len(w.a.text()), []

    def call():
        try:
            os.pwrite(fd, new, off)
            os.fsync(fd)
            result.append('0')
        except OSError as e:
            result.append(errno.errorcode[e.errno])
    t = threading.Thread(target=call)
    t.start()
    try:
        end = time.monotonic() + 10
        while w.daemon_logs().count(mark) == before:
            check(time.monotonic() < end, 'the member never held the REPORT')
            time.sleep(0.02)
        os.ftruncate(other, off + 4096)
        os.ftruncate(other, TOP)
    finally:
        held.unlink()
        t.join()
    got, size = w.read(name, off, CS)
    n = w.refused(since)
    how = 'masked at the cut' if got == new[:4096] + bytes(CS - 4096) else 'sent again, whole' if got == new else 'WRONG'
    lane, home = re.findall(rf'host-fault: report lane ino={ino} ci={ci} lane_group=(\d+) inode_group=(\d+)', w.daemon_logs())[-1]
    group = "the inode's group" if lane == home else 'the other group'
    print(f'  lane in {group}: A {result}, {n} refused rounds, third mount: {how}, size {size}', flush=True)
    check(result == ['0'], f'A: pwrite()+fsync() gave {result}')
    check(how != 'WRONG', 'bytes that are neither masked nor A\'s whole write')
    check(size == TOP, f'size {size}')
    os.close(fd), os.close(other)


def cell_samelane(w, ci):
    """Two writers on one lane (chunks ci and ci + 64) beside truncates that reach neither. The lane's stamp rises with
    each published epoch, so the older record of the two may be refused: counted, not bounded to zero."""
    name, fd, other = w.file()
    for c2 in (ci, ci + 64):
        os.pwrite(fd, bytes(CS), c2 * CS)
    os.fsync(fd)
    outs = [new_out(), new_out()]
    since = len(w.a.text())

    def during(stop):
        ts = [threading.Thread(target=writes, args=(w, name, fd, c2, stop, o)) for c2, o in zip((ci, ci + 64), outs)]
        for t in ts:
            t.start()
        for t in ts:
            t.join()
    n, errs = storm(w, name, other, STORM_S, far, during)
    refused = w.refused(since)
    errors = outs[0]['err'] + outs[1]['err']
    total = outs[0]['ok'] + outs[1]['ok']
    print(f'  {n} truncates, {total} writes by two threads, {refused} refused rounds, errors {errors[:3]} {errs[:3]}', flush=True)
    check(not errors and not errs, f'errors {errors[:3]} {errs[:3]}')
    for c2, o in zip((ci, ci + 64), outs):
        check(w.read(name, c2 * CS, CS)[0] == o['last'], 'the last acknowledged bytes')
    os.close(fd), os.close(other)


def cell_storm1m(w):
    """A 1 MiB write is one staged set over both groups, beside truncates that never reach it."""
    name, fd, other = w.file()
    os.pwrite(fd, bytes(MIB), 0)
    os.fsync(fd)
    out = new_out()
    n, errs = storm(w, name, other, STORM_S, far, lambda stop: writes(w, name, fd, 0, stop, out, MIB))
    got, _ = w.read(name, 0, MIB)
    print(f'  {n} truncates, {out["ok"]} writes of 1 MiB, {out["refused"]} refused rounds, errors {out["err"][:3]} {errs[:3]}', flush=True)
    check(not out['err'] and not errs and got == out['last'], 'no error, bytes read back')
    check(out['refused'] <= out['ok'] // 4, f'{out["refused"]} refused rounds for {out["ok"]} writes')
    os.close(fd), os.close(other)


def cell_storm_once(w, ci, published):
    """The old test's 'storm first' (published=False: 1 MiB over chunks never written) and 'storm mixed' (one chunk of the
    eight published first): ONE 1 MiB pwrite()+fsync() on A beside two seconds of far truncates on B that never reach it.
    POSIX: pwrite() returns the full count, fsync() returns 0 (no errno), each call returns inside the I/O bound (D64,
    30 s), the bytes read back on a third mount are the bytes written, st_size is B's. The client's internal replay
    rounds (report-stale lines in mount A's log) are recorded, not asserted: a replay is internal and costs time only
    (Fable's ruling, Dec 17; the earlier limit of one round was the test author's, not the row's, and is removed)."""
    name, fd, other = w.file()
    base = ci * CS
    if published:
        os.pwrite(fd, data(name + '-pub', CS), base)
        os.fsync(fd)
    d, out = data(name + '-1m', MIB), {}

    def during(stop):
        since = len(w.a.text())
        try:
            t = time.monotonic()
            out['count'] = os.pwrite(fd, d, base)
            out['pwrite_s'] = time.monotonic() - t
            t = time.monotonic()
            os.fsync(fd)
            out['fsync_ret'] = 0   # os.fsync() returns None; reaching here is its return 0 (no OSError)
            out['fsync_s'] = time.monotonic() - t
        except OSError as e:
            out['err'] = errno.errorcode[e.errno]
        out['replays'] = replay_lines(w.a.text()[since:])
        stop.wait()
    n, errs = storm(w, name, other, 2, far, during)
    got, size = w.read(name, base, MIB)
    rep_ = out['replays']
    print(f'  {n} truncates, pwrite {out.get("count")} in {out.get("pwrite_s", -1):.3f} s, fsync {out.get("fsync_ret")} '
          f'in {out.get("fsync_s", -1):.3f} s, replay rounds {rep_["rounds"]} replay_ms {rep_["replay_ms"]} '
          f'pull_ms max {rep_["pull_ms_max"]}, errors {errs[:3]}', flush=True)
    check('err' not in out and not errs, f'no errno from pwrite() or fsync(): {out} {errs[:3]}')
    check(out.get('count') == MIB and out.get('fsync_ret') == 0,
          f'pwrite() returned the full count and fsync() returned 0: {out.get("count")}, {out.get("fsync_ret")}')
    check(out.get('pwrite_s', 1e9) < IO_BOUND and out.get('fsync_s', 1e9) < IO_BOUND,
          f'each call returned inside the I/O bound {IO_BOUND} s: pwrite {out.get("pwrite_s")}, fsync {out.get("fsync_s")}')
    check(got == d, 'the 1 MiB read back is the 1 MiB written')
    check(TOP - 4096 * 200000 <= size <= TOP, f"st_size {size} is one of B's")
    os.close(fd), os.close(other)


def cell_large8m(w):
    """The old test's 'large': B shrinks once (to 4 KiB below the top, so it reaches nothing of A's), then A writes 8 MiB at
    16 MiB. POSIX: pwrite() returns 8 MiB, fsync() and close() 0, a third mount reads the 8 MiB back, st_size stays B's."""
    name, fd, other = w.file()
    os.ftruncate(other, TOP - 4096)
    d = data(name + '-8m', 8 * MIB)
    since = len(w.a.text())
    check(os.pwrite(fd, d, 16 * MIB) == 8 * MIB, 'pwrite() of 8 MiB returned its count')
    os.fsync(fd)
    got, size = w.read(name, 16 * MIB, 8 * MIB)
    print(f'  8 MiB written, {w.refused(since)} refused rounds, size {size}', flush=True)
    check(got == d, 'the 8 MiB read back are the bytes written')
    check(size == TOP - 4096, f"st_size {size} is B's")
    check(w.refused(since) <= 1, f'{w.refused(since)} refused rounds for one write after one shrink')
    os.close(fd), os.close(other)


def cutting(off):
    def shape(other, i):
        os.ftruncate(other, off + 4096)
        os.ftruncate(other, TOP)
    return shape


def cell_cutting(w, ci):
    """B keeps cutting into A's chunk: A's fsync() waits for it, no EIO."""
    name, fd, other = w.file()
    os.pwrite(fd, bytes(CS), ci * CS)
    os.fsync(fd)
    out = new_out()
    n, errs = storm(w, name, other, CUT_STORM_S, cutting(ci * CS), lambda stop: writes(w, name, fd, ci, stop, out))
    d = data('after', CS)
    os.pwrite(fd, d, ci * CS)
    os.fsync(fd)
    got, size = w.read(name, ci * CS, CS)
    print(f'  {n} cuts, {out["ok"]} writes, {out["refused"]} refused rounds, errors {out["err"][:3]} {errs[:3]}, '
          f'waiting lines {w.a.text().count("report-wait ino=")}', flush=True)
    check(not out['err'] and not errs, f'errors {out["err"][:3]} {errs[:3]}')
    check(got == d and size == TOP, 'after the storm a write reads back')
    check(w.a.text().count('report-wait ino=') <= 1, 'the mount logs the wait once')
    os.close(fd), os.close(other)


def cell_signal(w):
    """While fsync() waits on B's cuts, a handled signal ends it with EINTR; the next fsync() after the storm works."""
    name, fd, other = w.file()
    libc = ctypes.CDLL(None, use_errno=True)
    signal.signal(signal.SIGUSR1, lambda *a: None)
    libc.pwrite.argtypes, libc.pwrite.restype = [ctypes.c_int, ctypes.c_char_p, ctypes.c_size_t, ctypes.c_long], ctypes.c_ssize_t
    results, sent, tid = [], [0], []

    def result(rc):
        return '0' if rc >= 0 else errno.errorcode[ctypes.get_errno()]

    def caller(stop):
        tid.append(threading.get_ident())
        i = 0
        while not stop.is_set():
            i += 1
            # libc: Python's os.pwrite and os.fsync would retry EINTR by themselves
            n = libc.pwrite(fd, data(f's{i}', CS), CS, 0)
            results.append('pwrite ' + result(n))
            if n == CS:
                results.append('fsync ' + result(libc.fsync(fd)))

    def during(stop):
        t = threading.Thread(target=caller, args=(stop,))
        t.start()
        while not stop.wait(0.05):
            if tid:
                signal.pthread_kill(tid[0], signal.SIGUSR1)
                sent[0] += 1
        t.join()

    n, errs = storm(w, name, other, CUT_STORM_S, cutting(0), during)
    d = data('after-signal', CS)
    os.pwrite(fd, d, 0)
    os.fsync(fd)
    count = {r: results.count(r) for r in set(results)}
    print(f'  {n} cuts, {sent[0]} signals, calls {count}', flush=True)
    check({r.split()[1] for r in count} <= {'0', 'EINTR'}, f'only 0 or EINTR: {count}')
    check(any(r.endswith('EINTR') for r in count), 'no call was ever ended by a signal')
    check(w.read(name, 0, CS)[0] == d, 'a write after the storm reads back')
    os.close(fd), os.close(other)


def cell_pinned(w, group, move):
    """A's 1 MiB set is decided; the RESOLVE to one group is held. B's shrink into it waits for the pin; then B
    extends, and a third mount reads zeros beyond the cut, never A's bytes. With move, the member leading both groups
    is killed meanwhile, so the next leader resolves."""
    name, fd, other = w.file()
    os.pwrite(fd, bytes(MIB), 0)
    os.fsync(fd)
    new = data(f'pinned-{group}-{move}', MIB)
    # page-aligned, so the pwrite() is one FUSE request: from a Python bytes object the kernel sends the last 32 bytes
    # as a second write, which may rightly land after B's ftruncate()
    buf = mmap.mmap(-1, MIB)
    buf[:] = new
    if move:
        place_leaders(w.c, 3, (0, 2))
    gate = w.work / 'resolve-hold'
    before = w.daemon_logs().count(f'K208 RESOLVE held, group {group}')
    gate.write_text(f'{group}\n')
    a_rc, b_rc, busy = [], [], []

    def shrink_into():
        # devel also answers EBUSY here sometimes after 8 s (K282): counted, and the bytes are still checked
        while True:
            try:
                return os.ftruncate(other, CS + 10)
            except OSError as e:
                if e.errno != errno.EBUSY or len(busy) == 3:
                    raise
                busy.append(1)

    def call(out, f):
        try:
            f()
            out.append('0')
        except OSError as e:
            out.append(errno.errorcode[e.errno])

    def a():
        os.pwrite(fd, buf, 0)
        os.fsync(fd)
    ta = threading.Thread(target=call, args=(a_rc, a))
    tb = threading.Thread(target=call, args=(b_rc, shrink_into))
    try:
        ta.start()
        end = time.monotonic() + 10
        while w.daemon_logs().count(f'K208 RESOLVE held, group {group}') == before:
            check(time.monotonic() < end, 'the hold was never reached')
            time.sleep(0.02)
        tb.start()
        tb.join(1.0)
        waited = tb.is_alive()
        if move:
            # not place_leaders(): its subprocess inherits fd, and closing it at exec flushes the file, which waits
            # for the held write
            w.c.expect_exit(3)
            w.c.stop(3, signal.SIGKILL)
    finally:
        gate.unlink()
        ta.join()
        if tb.ident:
            tb.join()
    if move:
        w.c.restart(3)
        w.c.wait_members([1, 2, 3], 3)
        w.place()
    cut_size = os.fstat(other).st_size
    os.ftruncate(other, 2 * MIB)
    got, size = w.read(name, 0, MIB)
    print(f'  group {group}{" with a leader move" if move else ""}: B waited {waited}, A {a_rc}, B {b_rc}, '
          f'size {size}, B\'s size before the extend {cut_size}, EBUSY before that {len(busy)} times', flush=True)
    check(waited, 'B\'s shrink into the pinned set did not wait')
    check(b_rc == ['0'] and cut_size == CS + 10, f'B\'s ftruncate(): {b_rc}, size {cut_size}')
    check(got[CS + 10:] == bytes(MIB - CS - 10), 'beyond the cut a third mount reads zeros')
    check(got[:CS + 10] == new[:CS + 10] or a_rc != ['0'], 'below the cut, A\'s acknowledged bytes')
    os.close(fd), os.close(other)


def cell_history(w, ci):
    """The sweep is held while B makes more shrinks than the history keeps: B waits or gets an error, A is unaffected;
    nothing is dropped silently, and after the release both go on."""
    name, fd, other = w.file()
    os.pwrite(fd, bytes(CS), ci * CS)
    os.fsync(fd)
    gate = w.work / 'sweep-hold'
    gate.write_text('')
    made, b_err = 0, []

    def shrinks():
        nonlocal made
        for i in range(40):
            try:
                os.ftruncate(other, TOP)
                os.ftruncate(other, TOP // 2 + i * 4096)  # each larger than the last: none replaces an older entry
                made += 1
            except OSError as e:
                b_err.append(errno.errorcode[e.errno])
                break
    t = threading.Thread(target=shrinks)
    try:
        t.start()
        t.join(5)
        full_at = made
        since = len(w.a.text())
        d = data('full', CS)
        os.pwrite(fd, d, ci * CS)
        os.fsync(fd)
        refused = w.refused(since)
    finally:
        gate.unlink()
        t.join()
    got, _ = w.read(name, ci * CS, CS)
    print(f'  history held at {full_at} shrinks; B finished {made}, errors {b_err}; A refused rounds {refused}', flush=True)
    check(32 <= full_at < 40, f'the history did not stop B: {full_at}')
    check(got == d, 'A\'s bytes')
    os.close(fd), os.close(other)


def cell_restart(w, ci):
    """A leader move and a member restart in the middle of a storm that never reaches A's chunk."""
    name, fd, other = w.file()
    os.pwrite(fd, bytes(CS), ci * CS)
    os.fsync(fd)
    out = new_out()
    moved = []

    def during(stop):
        t = threading.Thread(target=writes, args=(w, name, fd, ci, stop, out))
        t.start()
        if not stop.wait(2):
            place_leaders(w.c, 2, (0, 2))
            moved.append('leaders to 2')
        if not stop.wait(2):
            # member 3 serves mount C and is idle here; restarting it keeps the quorum
            w.c.stop(3)
            w.c.restart(3)
            moved.append('member 3 restarted')
        t.join()
    n, errs = storm(w, name, other, max(STORM_S, 15), far, during)
    w.c.wait_members([1, 2, 3], 3)
    w.place()
    got, _ = w.read(name, ci * CS, CS)
    print(f'  {n} truncates, {out["ok"]} writes, {out["refused"]} refused rounds, {moved}, errors A {out["err"][:3]} B {errs[:3]}', flush=True)
    check(not out['err'] and got == out['last'], 'A: no error, the last acknowledged bytes')
    os.close(fd), os.close(other)


def cell_killed(w):
    """A's set is staged below B's shrink and never decided; then A's mount and the member driving the set are killed.
    The truncate sweep waits for the stage; recovery aborts it (HOST_REC_AGE_NS, 5 s) and the sweep must then finish."""
    name, fd, other = w.file()
    ino = os.fstat(fd).st_ino
    fifo = w.work / 'fifo-killed'
    os.mkfifo(fifo)
    rel = os.open(fifo, os.O_RDWR | os.O_NONBLOCK)
    gate = w.work / 'resolve-hold'
    at = 64 * MIB  # chunks with no stored row: only the new wait holds the sweep on them
    os.pwrite(fd, data('lanes', MIB), 0)  # their lanes are in use before the shrink, or the stage is not older than it
    os.fsync(fd)
    buf = mmap.mmap(-1, MIB)  # page aligned: one FUSE request, so one epoch for the whole set (see cell_pinned)
    buf[:] = data('killed', MIB)
    w.hold.write_text(f'report-send {at // CS} {fifo} {ino}\n')
    retired = lambda: w.daemon_logs().count(f'applied history-retire ino={ino} ')
    before = w.daemon_logs().count('K208 DECIDE held')

    def call():
        try:
            os.pwrite(fd, buf, at)
            os.fsync(fd)
        except OSError:
            pass
    t = threading.Thread(target=call)
    # member 1 drives A's REPORT and is killed, so the leaders are elsewhere; before the write, as in cell_pinned
    place_leaders(w.c, 2, (0, 2))
    t.start()
    try:
        w.a.wait_log(rf'u1-held phase=report-send ino={ino} ', 8)
        os.ftruncate(other, TOP - 4096)  # after A's capture: the history entry the stage is older than
        shrunk = time.monotonic()
        held_retires = retired()
        gate.write_text('decide\n')
        os.write(rel, b'G')
        end = time.monotonic() + 10
        while w.daemon_logs().count('K208 DECIDE held') == before:
            check(time.monotonic() < end, 'the set never reached its DECIDE')
            time.sleep(0.02)
        time.sleep(max(0, shrunk + 6 - time.monotonic()))  # three times the 2 s at which the sweep takes an entry
        check(retired() == held_retires, 'the sweep did not wait for the staged set')
        w.a.closing = True
        w.a.p.kill()
        w.c.expect_exit(1)
        w.c.stop(1, signal.SIGKILL)
        t.join()
        gate.unlink()
        start = time.monotonic()
        while retired() == held_retires:
            check(time.monotonic() - start < 30, 'the sweep did not finish within 30 s of the driver\'s death')
            time.sleep(0.1)
        took = time.monotonic() - start
    finally:
        if gate.exists():
            gate.unlink()
        os.close(rel)
    got, size = w.read(name, at, MIB)
    print(f'  history retired {took:.1f} s after the kill; third mount: size {size}, '
          f'{"zeros" if got == bytes(len(got)) else "DATA"} in the abandoned range', flush=True)
    check(got == bytes(len(got)), 'the aborted set stored nothing')
    check(size == TOP - 4096, 'st_size is B\'s')


def run(label, f, *a):
    if ONLY and label.split()[0] not in ONLY:
        return
    print(f'-- {PLACE} {label}', flush=True)
    OPEN.clear()
    try:
        f(*a)
        print(f'ok {PLACE} {label}', flush=True)
    except Exception as e:
        traceback.print_exc()
        reds.append(label)
        print(f'RED {PLACE} {label}: {e}', flush=True)
    finally:   # a failed check() skips the cell's own os.close: the mounts could not unmount (Mount.close() names this pid)
        for d, where in OPEN:
            try:
                if os.readlink(f'/proc/self/fd/{d}').startswith(where):
                    os.close(d)
            except OSError:
                pass


work = Path(tempfile.mkdtemp(prefix='efs-k208m-', dir=os.environ.get('TMPDIR')))
env = {key: v for key, v in os.environ.items() if not key.startswith('EFS_FAULT_')}
env.update(EFS_TRANSPORT='tcp', EFS_RAFT_DBG='1', EFS_FAULT_RESOLVE_HOLD_FILE=str(work / 'resolve-hold'),
           EFS_FAULT_TRUNC_SWEEP_HOLD_FILE=str(work / 'sweep-hold'), EFS_FAULT_REPORT_PAUSE_FILE=str(work / 'pause'))
c = Cluster(work, 'k208m', [1, 2, 3], env)
try:
    for i in (1, 2, 3):
        c.start(i, join=None if i == 1 else 1, quota='4G')
    c.wait_members([1, 2, 3], 3)
    for i in (1, 2, 3):
        c.wait_log(i, r'raft-host: formed: 3 members')
    w = World(c, work)
    w.place()
    for ci in (2, 3):
        run(f'noncut chunk {ci}', cell_noncut, w, ci, False, far)
        run(f'noncut chunk {ci} first use', cell_noncut, w, ci + 8, True, far)
        run(f'noncut chunk {ci} non-monotonic', cell_noncut, w, ci, False, nonmonotonic)
        run(f'raced chunk {ci}', cell_raced, w, ci)
        run(f'samelane chunk {ci}', cell_samelane, w, ci)
        for what in ('shrink-far', 'extend', 'shrink-then-extend', 'o-trunc', 'past-end'):
            run(f'held chunk {ci} {what}', cell_held, w, ci, what)
        run(f'history chunk {ci}', cell_history, w, ci)
        run(f'restart chunk {ci}', cell_restart, w, ci)
        run(f'cutting chunk {ci}', cell_cutting, w, ci)
    run('storm1m', cell_storm1m, w)
    run('stormfirst', cell_storm_once, w, 64, False)
    run('stormmixed', cell_storm_once, w, 96, True)
    run('large8m', cell_large8m, w)
    run('signal', cell_signal, w)
    for group in (0, 2):
        for move in (False, True):
            run(f'pinned group {group}{" move" if move else ""}', cell_pinned, w, group, move)
    run('killed', cell_killed, w)  # last: it kills mount A and member 1
    print(f'history retires applied (all members\' logs): {w.daemon_logs().count("applied history-retire")}', flush=True)
finally:
    c.stop_all()
    print(f'logs in {c.dir}', flush=True)
print(f'{PLACE}: {len(reds)} RED {reds}', flush=True)
sys.exit(1 if reds else 0)
