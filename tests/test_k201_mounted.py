#!/usr/bin/env python3
"""K201 mounted: while a lower chunk of a file is not stored, a second mount never sees the file's size pass it, and
overwrites and holes below the published size are published as before.

Three private daemons. The writing mount is tests/faults/fullwait-client, which holds one chunk's flush (chunk 0
unless said; EFS_FAULT_U1_HOLD, at most 8 s) until the test releases it; the other chunks are written meanwhile and
their PUTs land (waited for above the held chunk; one below it can queue behind the held one).
The committed-image observation happens inside the hold after the requested REPORT. The mounted reader enters
recall inside that same fault and checks every acknowledged byte after release.
- new: a new file. The second mount sees size 0, and all of it after the release and close(). Without the rule: size
  1 MiB with zeros below it.
- killed: the same, then the writer is killed. A fresh mount sees size 0.
- overwrite: the file was stored by another mount. The second mount sees the new chunks 1-7, the old chunk 0 and the
  same size (the published size comes from a server reply).
- hole: ftruncate() to 1 MiB first. Chunk 0 reads zeros, chunks 1-7 the new bytes (the published size comes from this
  mount's truncate).
- rewrite (K190's shape): O_TRUNC on a stored file, written front to back with chunk 3 held. The second mount sees at
  most 3 chunks, all new. Without the rule: 1 MiB with zeros at chunk 3.
- dropped, five times: one write() over several chunks with one chunk's record given up (EFS_FAULT_GIVE_UP: what
  report-stuck does, forced). Four rounds write chunks 1-6 of a file stored up to chunk 1 and give up chunk 2; the fifth
  (below) overwrites chunks 1-2 of a file stored up to chunk 3 and gives up chunk 1. The next call, fsync() (a close() in
  the O_TRUNC round), runs the REPORT that gives up and discards, and returns EIO; so does the first fsync() of another
  descriptor open then, and write() then works. close() releases its descriptor. The whole write() is discarded (the
  drop's log line counts its chunks and finds none still cached) and both mounts read the bytes stored before it: chunk 1
  keeps its old bytes, nothing past the old size appears. Then, per round: ftruncate() or O_TRUNC succeeds (after the
  ftruncate(), part and then all of discarded chunk 1 are written again, before this mount has asked for its row),
  write() and fsync() work, half of chunk 2 written again reads back alone on the other mount, and a descriptor open at
  the drop that never asked gets EIO once; or unlink() of the file, or rename() over it, succeeds. below: nothing was lost past the
  stored size. In every round the given-up record leaves no sticky error (K403, D86): the descriptor that ran the REPORT gets EIO
  that once, one that never asked gets it once at its first fsync(), one opened later gets none, write() works without
  a truncate, and ftruncate() then write() and fsync() work. That round's writer then does it with the published size inside a chunk (100 bytes stored, 200 written at 50
  and their record given up): fsync() and close() return EIO, the other mount reads the 100 stored bytes, one drop line,
  and ftruncate(100) ends the error.
Not covered: report-stuck and report-span-lost themselves, a record given up while newer bytes of its chunk wait, a
chunk whose PUT is in flight at the discard, writes merged into one unit (all unit test only), the cut of a chunk partly
stored, the forced unmount (tests/test_k201_ordered_size.py and scripts/evidence/k201/repro.py), a granted append, a file
written by several mounts at once, and publication while the writer makes no further call (it has none, with or without
the rule: scripts/evidence/k201/repro.py late).
- window (shares a gate with tail): 100 bytes stored. A write() of all of chunk 0 whose PUT is held, then 200 bytes at
  50, stored by a close() of a second descriptor that then waits for the held PUT; their record is given up. Inside the
  hold: no later REPORT names the chunk, each claims size 0, and the raw committed image is the 100 stored bytes.
  A real second-mount read enters recall inside the hold and returns those same bytes after manual release. After it:
  close() and fsync() return EIO and the second mount reads the same. ftruncate(100), 200 bytes at 100, fsync(): the
  second mount reads 300 bytes.
- tail (shares a gate with window): window's writes, but the held PUT is never released: the hook ends it after 8 s as a
  failure before it sends, and the chunk is dirtied again with the given-up bytes in it. close() and fsync() return EIO,
  ftruncate(300) succeeds, and both mounts read zeros from the old size 100 up; bytes 50 to 99 are the given-up write()'s, below 50 those stored
  before it. Then
  ftruncate(100) ends the error.
Arguments: the cases to run (default all but dropped, window and tail). On a tree without the rule new, killed and rewrite fail and overwrite and
hole pass. Skipped (NOTRUN) without FUSE.
"""
from concurrent.futures import Future, ThreadPoolExecutor, wait
import select, subprocess
import errno, itertools, os, re, resource, signal, sys, tempfile, threading, time
from pathlib import Path

import k33_daemons
plain = k33_daemons.FUSE
from k33_daemons import Cluster, Mount, fuse_ok, payload

if not fuse_ok():
    print('K201 mounted: NOTRUN (FUSE unavailable)')
    raise SystemExit(0)
ALL = ['new', 'killed', 'overwrite', 'hole', 'rewrite', 'dropped', 'window', 'tail']
CASES = sys.argv[1:] or ALL[:5]  # dropped has its own gate row, window and tail share one
assert set(CASES) <= set(ALL), CASES
BLK, N = 1 << 17, 8
SIZE, TAIL = N * BLK, b'x'
work = Path(tempfile.mkdtemp(prefix='efs-k201m-', dir=os.environ.get('TMPDIR')))
env = {k: v for k, v in os.environ.items() if not k.startswith('EFS_FAULT_')}
c = Cluster(work, 'k201m', [1, 2, 3], env)


def fault_writer(name, **fault):
    k33_daemons.FUSE = k33_daemons.root / 'tests/faults/fullwait-client'
    try:
        return Mount(c, 1, name, env=dict(env, EFS_DCACHE_TRACE='1', **fault))
    finally:
        k33_daemons.FUSE = plain


def held_writer(name):
    hold, fifo = work / f'{name}.hold', work / f'{name}.release'
    os.mkfifo(fifo)
    release = os.open(fifo, os.O_RDWR | os.O_NONBLOCK)
    return fault_writer(name, EFS_FAULT_U1_HOLD=str(hold)), hold, fifo, release


# Two original up-to6000 searches; each needs a distinct final RELEASE.
# OPEN/DAC/lease admission for unrelated g is setup work, not the held oracle.
CLOSE_BANK_COUNT = 2 * 6000
class CloseBank:
    def __init__(self, path, count=CLOSE_BANK_COUNT):
        self.fds = []
        self.original_limits = resource.getrlimit(resource.RLIMIT_NOFILE)
        self.restore_limit = False
        if type(count) is not int or not 0 < count <= CLOSE_BANK_COUNT:
            raise ValueError('K201 close bank count outside fixed bound')
        soft, hard = self.original_limits
        # Linux target: listdir's own transient descriptor makes this conservative.
        used = len(os.listdir('/proc/self/fd'))
        needed = used + count + 64
        if needed > 16384:
            raise RuntimeError('K201 descriptor bank exceeds 16384 descriptor footprint')
        if soft != resource.RLIM_INFINITY and needed > soft:
            if hard != resource.RLIM_INFINITY and needed > hard:
                raise RuntimeError('K201 descriptor bank exceeds existing hard limit or 16384 soft cap')
            resource.setrlimit(resource.RLIMIT_NOFILE, (needed, hard))
            self.restore_limit = True
        try:
            for _ in range(count):
                fd = os.open(path, os.O_RDONLY | os.O_CLOEXEC)
                try:
                    self.fds.append(fd)
                except BaseException:
                    # Registration failed: the bank does not own this fd yet.
                    try:
                        os.close(fd)
                    except BaseException as exc:
                        try:
                            print('K201 unregistered descriptor close failed:', str(exc), file=sys.stderr)
                        except BaseException:
                            pass  # Preserve the original registration exception.
                    raise
        except BaseException:
            self.close(raising=False)
            raise
    def __enter__(self):
        return self
    def one(self):
        assert self.fds, 'K201 close bank exhausted before original search bound'
        os.close(self.fds.pop())  # Never retry a possibly consumed close/error.
    def close(self, raising=True):
        error = None
        try:
            while self.fds:
                fd = self.fds.pop()
                try:
                    os.close(fd)
                except BaseException as exc:
                    if error is None:
                        error = exc
        finally:
            if self.restore_limit:
                self.restore_limit = False  # Attempt once; report failure, never hide it.
                try:
                    resource.setrlimit(resource.RLIMIT_NOFILE, self.original_limits)
                except BaseException as exc:
                    try:
                        print('K201 close-bank limit restoration failed:', str(exc), file=sys.stderr)
                    except BaseException:
                        pass
                    if error is None:
                        error = exc
        if error is not None:
            try:
                print('K201 close-bank cleanup failed:', str(error), file=sys.stderr)
            except BaseException:
                pass
            if raising:
                raise error
    def __exit__(self, kind, value, tb):
        self.close(raising=kind is None)


def shape(v):
    return v[0], ''.join(f'{chr(c) if c else "NUL"}x{len(list(g))} ' for c, g in itertools.groupby(v[1])).strip()


def result(call, *args):
    try:
        call(*args)
        return 'OK'
    except OSError as e:
        return errno.errorcode[e.errno]


def wait_flushed(m, mark, lines):
    """Wait for every awaited line in the log after mark, 5 s in all; lines maps a chunk to the line its flush logs.
    The writer makes no further call meanwhile: K171 sends an idle writer's chunk."""
    return m.wait_log(r'(?s)\A' + ''.join(rf'(?=.{{{mark}}}.*{lines[c]})' for c in lines), 5)


def write_held(m, hold, fifo, fd, data, k=0):
    """Written front to back with chunk k's flush held, the others stored, then one byte past the end: a landed PUT asks
    for no REPORT, the write() does, and that REPORT is sent while chunk k is held."""
    ino = os.fstat(fd).st_ino
    hold.write_text(f'detached {k} {fifo}\n')
    mark = len(m.text())
    for ci in range(N):
        assert os.pwrite(fd, data[ci * BLK:(ci + 1) * BLK], ci * BLK) == BLK
        if ci == k:  # before any chunk above it exists: one the held thread had picked would wait with it
            wait_flushed(m, mark, {k: rf'u1-held phase=detached ino={ino} ci={k}\n'})
    # every PUT above the held one landed (one below it can sit behind the held one in the writer's own queue)
    wait_flushed(m, mark, {ci: f'dcache ino={ino} ci={ci} put-record' for ci in range(k + 1, N)})
    mark2 = len(m.text())
    assert os.pwrite(fd, TAIL, SIZE) == 1  # stays in the writer's cache until close()
    m.wait_log(rf'(?s)\A.{{{mark2}}}.*report-irec ino={ino} ', 5)
    assert 'u1-released' not in m.text()[mark:], 'the hold ended before the look'
    return ino


def see(mount, name):
    fd = os.open(mount.path / name, os.O_RDONLY)
    try:
        size = os.fstat(fd).st_size
        return size, os.pread(fd, SIZE + 2, 0)
    finally:
        os.close(fd)


def observe_held(w, peer, name, ino, release):
    """Check what reached storage while a real peer waits for the held write."""
    observer.stdin.write(f'{ino}\n')
    observer.stdin.flush()
    reply = observer.stdout.readline()
    assert reply == 'read complete\n', (name, 'committed observation failed', reply, observer.poll())
    stored = image.read_bytes()
    mark = len(peer.text())
    with ThreadPoolExecutor(1) as pool:
        reader = pool.submit(see, peer, name)
        try:
            # Wait for evidence the syscall reached the mount or completed.
            # An immediate exact answer also satisfies D74.
            deadline = time.monotonic() + 5 * k33_daemons.SLOW
            while not reader.done() and not re.search(
                    rf'delegation metadata ino={ino} .*phase=4 barrier=1', peer.text()[mark:]):
                remaining = deadline - time.monotonic()
                assert remaining > 0, (name, 'missing mounted access inside the fault')
                wait([reader], timeout=min(remaining, 0.05))
            still_held(w)
        finally:
            os.write(release, b'R')
        assert reader.result() == (SIZE + 1, new + TAIL), (name, 'mounted read across recall')
    return len(stored), stored



# Window/tail workers own their descriptors. On failure they are daemon
# threads so unwind can retire the fixture mounts before bounded joins.
drop_workers = []

def committed_drop_image(ino, name, deadline):
    observer.stdin.write(f'{ino}\n')
    observer.stdin.flush()
    reply = bytearray()
    while not reply.endswith(b'\n'):
        remaining = deadline - time.monotonic()
        assert remaining > 0 and select.select([observer.stdout], [], [], remaining)[0], \
            (name, 'committed observer deadline', bytes(reply), observer.poll())
        byte = os.read(observer.stdout.fileno(), 1)
        assert byte and len(reply) < 64, (name, 'committed observer reply', bytes(reply), observer.poll())
        reply += byte
    assert reply == b'read complete\n', (name, 'committed observation failed', bytes(reply), observer.poll())
    data = image.read_bytes()
    return len(data), data


def observe_drop_window(w, peer, name, ino, release, closer, deadline):
    """Witness the stored window and a real mounted read spanning recall."""
    stored = committed_drop_image(ino, name, min(deadline, time.monotonic() + 5 * k33_daemons.SLOW))
    reader = Future()
    def read_peer():
        try:
            reader.set_result(see(peer, name))
        except BaseException as exc:
            reader.set_exception(exc)
    mark = len(peer.text())
    thread = threading.Thread(target=read_peer, daemon=True)
    drop_workers.append((thread, deadline))
    thread.start()
    entered = min(deadline, time.monotonic() + 5 * k33_daemons.SLOW)
    while not reader.done() and not re.search(
            rf'delegation metadata ino={ino} .*phase=4 barrier=1', peer.text()[mark:]):
        remaining = entered - time.monotonic()
        assert remaining > 0, (name, 'mounted peer did not enter the held recall')
        wait([reader], timeout=min(remaining, 0.05))
    still_held(w)
    if reader.done():
        try:
            early = reader.result()
        except BaseException as exc:
            raise AssertionError((name, 'peer failed before held publication settled', repr(exc))) from exc
        raise AssertionError((name, 'peer completed before held publication settled', shape(early)))
    log = w.text()
    print(f'{name}: committed {stored[0]} bytes; mounted read pending inside hold', flush=True)
    if name == 'window':
        os.write(release, b'R')
    closer.join(max(0, deadline - time.monotonic()))
    assert not closer.is_alive(), 'close() did not return'
    mounted = reader.result(timeout=max(0, deadline - time.monotonic()))
    thread.join(max(0, deadline - time.monotonic()))
    assert not thread.is_alive(), 'mounted observer did not retire'
    print(f'{name}: mounted read spanning recall {shape(mounted)}', flush=True)
    return stored, mounted, log


def still_held(m):
    assert not re.search(r'u1-released phase=detached', m.text()), 'the hold ended during the look'


observer = None
image = work / "committed-image"
try:
    for i in (1, 2, 3):
        c.start(i, join=None if i == 1 else 1)
    c.wait_members([1, 2, 3], 3)
    other = Mount(c, 1, 'other', env=dict(env, EFS_DCACHE_TRACE='1'))
    if set(CASES) & {'new', 'overwrite', 'hole', 'rewrite', 'window', 'tail'}:
        observer = subprocess.Popen([k33_daemons.root / 'tests/live/k201_committed_read', c.ep(1), image],
                                    stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, env=env)
        ready = observer.stdout.readline()
        assert ready == 'observer ready\n', ('observer start', ready, observer.poll())
        print(f'committed observer ready pid={observer.pid}', flush=True)
    new = payload('new', SIZE)

    if 'new' in CASES:
        w, hold, fifo, release = held_writer('w-new')
        fd = os.open(w.path / 'new', os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
        ino = write_held(w, hold, fifo, fd, new)
        got = observe_held(w, other, 'new', ino, release)
        assert got == (0, b''), ('new, held', got[0])
        os.close(fd)
        got = see(other, 'new')
        assert got == (SIZE + 1, new + TAIL), ('new, after close', got[0])
        os.close(release)
        w.close()

    if 'killed' in CASES:
        w, hold, fifo, release = held_writer('w-killed')
        fd = os.open(w.path / 'killed', os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
        write_held(w, hold, fifo, fd, new)
        w.p.send_signal(signal.SIGKILL)
        w.p.wait()
        try:
            os.close(fd)
        except OSError:
            pass  # the mount is gone
        os.close(release)
        w.close()
        k33_daemons.fence_exited_mount(c, w)
        fresh = Mount(c, 1, 'fresh', env=env)
        got = see(fresh, 'killed')
        assert got == (0, b''), ('killed', got[0])
        fresh.close()

    old = payload('old', SIZE)
    with open(other.path / 'overwrite', 'xb') as f:
        f.write(old)
    for name, want_first in (('overwrite', old[:BLK]), ('hole', bytes(BLK))):
        if name not in CASES:
            continue
        w, hold, fifo, release = held_writer(f'w-{name}')
        if name == 'hole':
            fd = os.open(w.path / name, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
            os.ftruncate(fd, SIZE)
        else:
            fd = os.open(w.path / name, os.O_WRONLY)
        ino = write_held(w, hold, fifo, fd, new)
        got = observe_held(w, other, name, ino, release)
        assert got == (SIZE, want_first + new[BLK:]), (
            name, got[0], [got[1][i * BLK:(i + 1) * BLK] == new[i * BLK:(i + 1) * BLK] for i in range(N)])
        os.close(fd)
        assert see(other, name) == (SIZE + 1, new + TAIL), (name, 'after close')
        os.close(release)
        w.close()
    if 'rewrite' in CASES:
        # K190's shape: another mount reads while this one empties the file and writes it again, front to back
        with open(other.path / 'rewrite', 'xb') as f:
            f.write(old)
        w, hold, fifo, release = held_writer('w-rewrite')
        fd = os.open(w.path / 'rewrite', os.O_WRONLY | os.O_TRUNC)
        ino = write_held(w, hold, fifo, fd, new, 3)
        got = observe_held(w, other, 'rewrite', ino, release)
        assert got[0] <= 3 * BLK and got[1] == new[:got[0]], (
            'rewrite', got[0], [got[1][i * BLK:(i + 1) * BLK] == new[i * BLK:(i + 1) * BLK] for i in range(N)])
        print(f'K201 rewrite: size {got[0]} while chunk 3 was held')
        os.close(fd)
        assert see(other, 'rewrite') == (SIZE + 1, new + TAIL), ('rewrite', 'after close')
        os.close(release)
        w.close()
    for how in ('ftruncate', 'otrunc', 'unlink', 'rename', 'below') if 'dropped' in CASES else ():
        give = work / f'{how}.giveup'
        w = fault_writer(f'w-{how}', EFS_FAULT_GIVE_UP=str(give))
        path = w.path / how
        if how == 'rename':
            (w.path / 'source').write_bytes(old[:BLK])
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
        # chunks stored before, the chunk given up, the chunk the write() ends before, the lost byte its drop logs
        head, ci, end, lost = (4, 1, 3, -1) if how == 'below' else (2, 2, 7, 2 * BLK)
        assert os.pwrite(fd, old[:head * BLK], 0) == head * BLK
        os.fsync(fd)
        asks, quiet = os.open(path, os.O_RDONLY), os.open(path, os.O_RDONLY)
        ino = os.fstat(fd).st_ino
        give.write_text(f'{ci}\n')
        assert os.pwrite(fd, new[BLK:end * BLK], BLK) == (end - 1) * BLK
        assert 'fault-give-up' not in w.text(), (how, 'given up before the first call')
        first = os.dup(fd) if how == 'otrunc' else fd
        ran = result(os.close if how == 'otrunc' else os.fsync, first)
        assert ran == 'EIO' and re.search(rf'(?s)fault-give-up ino={ino} ci={ci}.*report-drop ino={ino} ', w.text()), (
            how, 'the call that ran the REPORT', ran)
        got = [result(os.fsync, fd), result(os.fsync, asks), result(os.pwrite, fd, TAIL, 0)]
        gone = os.dup(fd)
        late = os.open(path, os.O_WRONLY)
        got += [result(os.close, gone), result(os.fsync, late), result(os.close, late)]
        # K403, K459: the loss is told once per description, below the published size and past it alike.
        want = ['OK', 'EIO', 'OK', 'OK', 'OK', 'OK']
        assert got == want and not give.exists(), (how, 'after the give-up', got)
        released = [result(os.fstat, x) for x in (gone, late)]
        assert released == ['EBADF'] * 2, (how, 'close() returned EIO', released)
        # Every line: a chunk whose PUT was in flight is dropped by a later REPORT, after the lost byte ended (lost=-1).
        # A member without a cache entry is counted and has no bytes; the contents are compared below.
        drops = re.findall(rf'report-drop ino={ino} lost=(-?\d+) chunks=(\d+) bytes=(\d+) kept=(\d+)', w.text())
        total = tuple(sum(int(d[i]) for d in drops) for i in range(1, 4))
        assert drops and drops[0][0] == str(lost) and total[0] == end - 1 and total[1] <= (end - 1) * BLK \
            and total[2] == 0, (how, 'the whole write() discarded, none cached', drops)
        stored = old[:head * BLK]
        stored = TAIL + stored[len(TAIL):]  # that pwrite() stored, and the close() after it published it
        # on the writer through a descriptor already open: closing one more would be one more EIO
        if how != 'ftruncate':  # that round writes a discarded chunk before this mount has asked for its row again
            got = (os.fstat(asks).st_size, os.pread(asks, SIZE, 0))
            assert got == (head * BLK, stored), (how, 'writer after the drop', got[0], len(got[1]))
        got = see(other, how)
        assert got == (head * BLK, stored), (how, 'after the drop', got[0], len(got[1]))
        t = time.monotonic()
        if how == 'below':
            cut = result(os.ftruncate, fd, BLK)
            took = time.monotonic() - t
            got = [result(os.pwrite, fd, TAIL, 0), result(os.fsync, fd), result(os.fsync, quiet), result(os.fsync, quiet)]
            assert [cut] + got == ['OK', 'OK', 'OK', 'EIO', 'OK'], (how, 'told once, then works', cut, got)
            assert see(other, how) == (BLK, stored[:BLK]), (how, 'after ftruncate()')
            closes = [result(os.close, x) for x in (fd, asks, quiet)]
            assert [result(os.fstat, x) for x in (fd, asks, quiet)] == ['EBADF'] * 3, (how, closes)
            assert closes == ['OK'] * 3, (how, closes)
            print(f'K201 dropped: {how} ftruncate() {cut} in {took:.3f} s, write() {got[0]}, close() {closes}, '
                  f'drop lines {len(drops)}')
        elif how in ('unlink', 'rename'):
            done = result(os.unlink, path) if how == 'unlink' else result(os.rename, w.path / 'source', path)
            took = time.monotonic() - t
            assert done == 'OK', (how, done)
            if how == 'unlink':
                assert result(os.stat, other.path / how) == 'ENOENT', (how, 'still there')
            else:
                assert see(other, how) == (BLK, old[:BLK]), (how, 'renamed over')
            closes = [result(os.close, x) for x in (fd, asks, quiet)]
            assert [result(os.fstat, x) for x in (fd, asks, quiet)] == ['EBADF'] * 3, (how, closes)
            print(f'K201 dropped: {how} OK in {took:.3f} s, then close() {closes}, drop lines {len(drops)}')
        else:
            if how == 'ftruncate':
                os.ftruncate(fd, 2 * BLK)
            else:
                os.close(os.open(path, os.O_WRONLY | os.O_TRUNC))
                stored = bytes(2 * BLK)
            took = time.monotonic() - t
            got = see(other, how)
            assert got == ((2 * BLK, stored) if how == 'ftruncate' else (0, b'')), (how, 'truncated', got[0])
            # part of the discarded chunk 1, which was stored before the write(), then all of it
            for at, part in ((BLK + 100, new[:1000]), (BLK, new[2 * BLK:3 * BLK])) if how == 'ftruncate' else ():
                got = [result(os.pwrite, fd, part, at), result(os.fsync, fd)]
                assert got == ['OK', 'OK'], (how, 'rewrite of a discarded chunk', at, got)
                stored = stored[:at] + part + stored[at + len(part):]
                for m in (w, other):
                    got = see(m, how)
                    assert got == (2 * BLK, stored), (how, m is w, 'discarded chunk rewritten', at, got[0])
            half = old[4 * BLK:4 * BLK + BLK // 2]
            assert os.pwrite(fd, half, 2 * BLK) == len(half)
            got = [result(os.fsync, fd), result(os.fsync, asks), result(os.fsync, quiet), result(os.fsync, quiet)]
            assert got == ['OK', 'OK', 'EIO', 'OK'], (how, 'after the truncate', got)
            for m in (w, other):
                got = see(m, how)
                assert got == (2 * BLK + len(half), stored + half), (how, m is w, 'rewritten', got[0])
            print(f'K201 dropped: {how} OK in {took:.3f} s, drop lines {len(drops)}')
            for f in (fd, asks, quiet):
                os.close(f)
        if how == 'below':
            # A published size inside a chunk: the lost byte is there, and the given-up chunk's cached body keeps its pin.
            path = w.path / 'mid'
            fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_EXCL, 0o644)
            assert os.pwrite(fd, old[:100], 0) == 100
            os.fsync(fd)
            ino = os.fstat(fd).st_ino
            give.write_text('0\n')
            assert os.pwrite(fd, new[:200], 50) == 200
            t = time.monotonic()
            got = [result(os.fsync, fd), result(os.fsync, fd), result(os.close, os.dup(fd))]
            seen = see(other, 'mid')
            cut = result(os.ftruncate, fd, 100)
            after = [result(os.pwrite, fd, TAIL, 100), result(os.fsync, fd), result(os.close, fd)]
            end = see(other, 'mid')
            drops = re.findall(rf'report-drop ino={ino} lost=(-?\d+) ', w.text())
            print(f'K201 dropped: mid fsync()/fsync()/close() {got}, other mount size {seen[0]} old bytes '
                  f'{seen[1] == old[:100]} (old[:50]+new[:50] {seen[1] == old[:50] + new[:50]}), ftruncate(100) {cut}, '
                  f'pwrite()/fsync()/close() {after}, size {end[0]}, drop lines {len(drops)} '
                  f'lost {sorted(set(drops))}, {time.monotonic() - t:.3f} s')
            assert not give.exists() and got == ['EIO', 'OK', 'OK'], ('mid', 'after the give-up', got)
            assert seen == (100, old[:100]), ('mid', 'none of the write() is seen', seen[0])
            assert [cut] + after == ['OK'] * 4, ('mid', 'the truncate to the published size after the error', cut, after)
            assert end == (101, old[:100] + TAIL), ('mid', 'after the truncate', end[0])
            assert drops == ['100'], ('mid', 'discarded once', drops)
        w.close()
    for case in [k for k in ('window', 'tail') if k in CASES]:
        if not (other.path / 'g').exists():
            with open(other.path / 'g', 'xb') as f:
                f.write(b'g')
        give, hold = work / f'{case}.giveup', work / f'{case}.hold'
        fifo = work / f'{case}.release'
        os.mkfifo(fifo)
        release = os.open(fifo, os.O_RDWR | os.O_NONBLOCK)
        w = fault_writer(f'w-{case}', EFS_FAULT_U1_HOLD=str(hold), EFS_FAULT_GIVE_UP=str(give))
        fd = os.open(w.path / case, os.O_RDWR | os.O_CREAT | os.O_EXCL, 0o644)
        ino = os.fstat(fd).st_ino
        stored = b'0' * 100
        assert os.pwrite(fd, stored, 0) == 100
        os.fsync(fd)

        def after(mark, pattern):
            w.wait_log(rf'(?s)\A.{{{mark}}}.*{pattern}', 5)

        bank = None
        def closes(n, until=None, mark=0):
            """close() of an unchanged file: every 4096th asks for a REPORT of every file with unpublished records
            (the client's batch count), the one such request that waits for no PUT."""
            for i in range(n):
                if bank is None:
                    os.close(os.open(w.path / 'g', os.O_RDONLY))
                else:
                    bank.one()
                if until and not i % 64 and re.search(until, w.text()[mark:]):
                    return
            assert not until, (case, 'no REPORT of every file', until)

        prime_start = time.monotonic()
        with CloseBank(w.path / 'g', count=4000) as bank:
            closes(4000)
        bank = None
        print(f'{case}: 4000 priming descriptions released in {time.monotonic()-prime_start:.3f}s', flush=True)
        with CloseBank(w.path / 'g') as bank:
            hold.write_text(f'detached 0 {fifo}\n')
            older = b'1' * BLK  # a whole chunk: write-behind stores it with no further call, and the hook holds that PUT
            mark = len(w.text())
            assert os.pwrite(fd, older, 0) == BLK
            wait_flushed(w, mark, {0: rf'u1-held phase=detached ino={ino} ci=0\n'})
            # The held chunk has no stored object now: the first record a REPORT can carry for it is of the newer bytes.
            give.write_text('0\n')
            mark = len(w.text())
            assert os.pwrite(fd, b'2' * 200, 50) == 200
            flushed = []
            closer_deadline = time.monotonic() + 30
            t = threading.Thread(target=lambda: flushed.append(result(os.close, os.dup(fd))), daemon=True)
            drop_workers.append((t, closer_deadline))
            t.start()  # stores the newer bytes, then waits for the held PUT
            after(mark, rf'dcache ino={ino} ci=0 put-record')
            closes(6000, rf'fault-give-up ino={ino} ci=0\n', mark)
            given = w.text().index(f'fault-give-up ino={ino} ci=0\n', mark)
            after(given, rf'report-irec ino={ino} ')
            mark = len(w.text())
            closes(6000, rf'report-irec ino={ino} ', mark)  # the REPORT of the window
            during, held_mounted, log = observe_drop_window(w, other, case, ino, release, t, closer_deadline)
            assert during == (100, stored), (case, 'committed image inside hold', shape(during))
            sent = re.findall(rf' report ino={ino} ci=0 .*', log[given:])
            claims = re.findall(rf' report-irec ino={ino} size=(\d+) ', log[given:])
            after(given, rf'u1-released phase=detached ino={ino} ci=0 rc={0 if case == "window" else "-[0-9]+"}\n')
            got = [flushed[0], result(os.fsync, fd)]
            if case == 'tail':
                # Same allowed old prefix and given-up bytes as the existing
                # post-grow oracle; now also check the held mounted read.
                assert held_mounted[0] == 100 and held_mounted[1][:50] in (b'0' * 50, b'1' * 50) and \
                    held_mounted[1][50:] == b'2' * 50, ('tail', 'mounted read spanning recall', shape(held_mounted))
                grow = [result(os.ftruncate, fd, 300), result(os.fsync, fd)]
                kept = b'2' * 50 + bytes(200)  # from byte 50 on; below it, either writer's stored bytes
                there, here = see(other, case), os.pread(fd, 400, 0)
                cut = [result(os.ftruncate, fd, 100), result(os.pwrite, fd, b'3' * 200, 100), result(os.fsync, fd),
                       result(os.close, fd)]
                grown = see(other, case)
                print(f'K217 tail: close()/fsync() {got}; ftruncate(300)/fsync() {grow}, other mount {shape(there)}, writer '
                      f'{shape((len(here), here))}; ftruncate(100)/pwrite()/fsync()/close() {cut}, other mount {shape(grown)}')
                assert got == ['EIO', 'OK'] and grow == ['OK', 'OK'], ('tail', 'errors', got, grow)
                assert there[0] == 300 and there[1][50:] == kept, ('tail', 'zeros above the old size, other mount', shape(there))
                assert here[50:] == kept, ('tail', 'zeros above the old size on the writer', shape((len(here), here)))
                assert there[1][:50] in (b'0' * 50, b'1' * 50) and cut == ['OK'] * 4 and \
                    grown == (300, there[1][:100] + b'3' * 200), ('tail', 'afterwards', cut, shape(grown))
                os.close(release)
                bank.close()
                w.close()
                continue
            ended = see(other, case)
            # the file's end is claimed again once the error ends
            cut = [result(os.ftruncate, fd, 100), result(os.pwrite, fd, b'3' * 200, 100), result(os.fsync, fd),
                   result(os.close, fd)]
            grown = see(other, case)
            drops = re.findall(rf'report-drop ino={ino} lost=(-?\d+) ', w.text())

            print(f'K201 window: during the hold: records of the chunk sent after the give-up {len(sent)}, size claims '
                  f'{claims}, other mount {shape(during)}; after it: close()/fsync() {got}, other mount {shape(ended)}, '
                  f'drop lines {drops}; ftruncate(100)/pwrite()/fsync()/close() {cut}, other mount {shape(grown)}')
            assert held_mounted == (100, stored), ('window', 'mounted read spanning recall', shape(held_mounted))
            assert not sent and claims and set(claims) == {'0'}, ('window', 'nothing of the given-up write() is named',
                                                                  sent, claims)
            assert got == ['EIO', 'OK'] and ended == (100, stored), ('window', 'released', got, shape(ended))
            assert cut == ['OK'] * 4 and grown == (300, stored + b'3' * 200), ('window', 'afterwards', cut, shape(grown))
            os.close(release)
            bank.close()
            w.close()
    other.close()
    print('K201 mounted PASS:', ' '.join(CASES))
finally:
    primary = sys.exc_info()[0] is not None
    cleanup_errors = []
    if observer:
        try:
            observer.stdin.close()
        except BaseException as exc:
            cleanup_errors.append(f'committed observer stdin close: {exc!r}')
        try:
            try:
                observer.wait(timeout=5)
            except subprocess.TimeoutExpired:
                cleanup_errors.append('committed observer did not retire')
                observer.terminate()
                try:
                    observer.wait(timeout=1)
                except subprocess.TimeoutExpired:
                    observer.kill()
                    observer.wait(timeout=1)
        except BaseException as exc:
            cleanup_errors.append(f'committed observer cleanup: {exc!r}')
        finally:
            try:
                observer.stdout.close()
            except BaseException as exc:
                cleanup_errors.append(f'committed observer stdout close: {exc!r}')
    # No executor context can hold this unwind behind a blocked FUSE read.
    # Ordinary owned fixture retirement wakes its pending syscalls first.
    try:
        c.stop_all()
    except BaseException as exc:
        cleanup_errors.append(f'cluster cleanup: {exc!r}')
    for worker, deadline in drop_workers:
        if worker.ident is not None:
            worker.join(max(0, deadline - time.monotonic()))
            if worker.is_alive():
                cleanup_errors.append(f'window worker did not retire: {worker.name}')
    if cleanup_errors:
        if primary:
            print(f'K201 supplemental cleanup failures: {cleanup_errors}', file=sys.stderr)
        else:
            raise AssertionError(cleanup_errors)
