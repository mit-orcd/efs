#!/usr/bin/env python3
"""K403 cells: the three cases the latch change must answer, on a mount (not run: written without a host).

Three private members; the writing mount is tests/faults/fullwait-client with EFS_FAULT_GIVE_UP (one record given up
once per file, as report-stuck does). Cells, each on a file of its own with its own give-up:

- two-open: two descriptors are open when the record is given up. Each gets its one EIO from its own first fsync(),
  then 0; the stored bytes are read on both.
- probe-120: refused-discard, then fsync() samples every 10 s for 120 s: each answers 0.
- refused-discard (D86): the give-up's refused bytes are discarded, and nothing keeps them. The writing description gets
  its one EIO, then 0; a read returns the stored bytes, never the refused ones. A second description opened after the
  writer's fsync() has reported the EIO gets 0 (the Linux column, K403.md table, fable wave 964: "opened after the
  give-up: 0"). The one EIO of a description open at the give-up is the two-open cell.
- matched-discard: the given-up record's bytes are discarded by the mount's own discard (the record that matches the
  give-up); the next fsync() on the writing descriptor is 0 and read() returns the stored bytes.
- put-fails: the PUT of chunk 2 is held in flight at the give-up, then fails. Two events, two answers (fable, Dec 22):
  the writer gets EIO for the failed attempt while the bytes were held, EIO for their loss, then 0 and the file is
  usable; at most one EIO per event. The second descriptor, open at the give-up, gets the loss EIO once.
- put-fails-stop: as put-fails, but the held PUT is sent (released with a byte that lets it go) after two members
  are SIGSTOPped, so its stores never answer and the 30 s receive timer (EFS_IO_TIMEOUT_MS) ends it. The latch ends
  with the drop; the refused bytes never reach a fresh mount. SIGCONT afterwards. The measured time is printed.
- unseen (Linux rule, ruled): the writer gives up its bytes and closes without fsync. If its close() returned EIO the loss
  was reported and the later description gets 0; if close returned 0 the later description gets EIO once. The close result
  is printed. (The give-up here lands inside close, so the close-returns-0 branch is not reached yet: needs the give-up after close.)
- read-race (D128, by name): a reader and a second fsync() thread run while the writer's fsync() discards a 3-chunk
  write(); no read() begun after any EIO may differ from the stored bytes. K403_RACE_ROUNDS files (40). A run that passes
  shows only that no round hit the window.
- kept (D131): as below-read; while kept the bytes are readable on this mount and every fsync() answers EIO until
  they are stored, then 0 (the stored bytes read back on a fresh mount).
- below-read: chunk 0 is dirty below the lost byte (chunk 2, given up): its bytes are kept, stored by their own REPORT
  and read back from a fresh mount; the given-up chunk never appears (the size stays at the published size).

Usage: test_k403_cells.py [two-open|refused-discard|matched-discard|put-fails|put-fails-stop|below-read ...]. Needs FUSE and the
built tests/faults binaries.
"""
import errno, mmap, os, signal, sys, tempfile, threading, time
from pathlib import Path
import k33_daemons as k
from k33_daemons import Cluster, Mount, payload

FAULT, plain = Path(__file__).resolve().parent / 'faults/fullwait-client', k.FUSE
BLK, PAGE = 1 << 17, 4096
work = Path(tempfile.mkdtemp(prefix='efs-k403c-', dir=os.environ.get('TMPDIR')))
env = {n: v for n, v in os.environ.items() if not n.startswith('EFS_FAULT_')}
c = Cluster(work, 'k403c', [1, 2, 3], env)
failed = []
# 'unseen' is run by name only: no cell reaches it (close() stores the bytes before it returns 0), so it stays NOTRUN.
ROUNDS = int(os.environ.get('K403_RACE_ROUNDS', '40'))
CELLS = sys.argv[1:] or ('two-open', 'refused-discard', 'matched-discard', 'put-fails', 'unseen-reported')  # kept, below-read, kept-size, kept-past, kept-fails, kept-mid, kept-trunc: K459, by name
stopped = []  # members SIGSTOPped by put-fails-stop; SIGCONT in the finally


def call(fn, *args):
    try:
        return fn(*args)
    except OSError as e:
        return errno.errorcode[e.errno]


def release(fifo, byte):
    """Release the held phase with one byte. False when no hold is waiting (it expired at its own bound)."""
    try:
        fd = os.open(fifo, os.O_WRONLY | os.O_NONBLOCK)
    except OSError as e:  # ENXIO: no reader
        if e.errno == errno.ENXIO:
            print(f'release: no reader on {fifo} (exists={os.path.exists(fifo)})')
            return False
        raise
    try:
        os.write(fd, byte)
    finally:
        os.close(fd)
    return True


def closefd(name):
    """Close the descriptor the global NAME holds, then clear the name so the finally block cannot close a reused number."""
    os.close(globals()[name])
    globals()[name] = None
    return 0

def mapped_page(m):
    """The mapping's page as the kernel reads it for a write() into a pipe: EFAULT where a touch would be SIGBUS (past
    the end of the file). No fork: a child's exit closes the descriptors, and that close() would be told the EIO."""
    r, to = os.pipe()
    try:
        os.write(to, m)
        got = os.read(r, PAGE)
    except OSError as e:
        return 'SIGBUS' if e.errno == errno.EFAULT else errno.errorcode[e.errno]
    finally:
        os.close(r)
        os.close(to)
    return 'zeros' if got == bytes(PAGE) else 'the refused bytes' if got == payload('y', PAGE) else 'other bytes'


def expect(cell, what, got, want):
    if got != want:
        failed.append(f'{cell}: {what}: got {got!r}, want {want!r}')


try:
    for i in (1, 2, 3):
        c.start(i, join=None if i == 1 else 1)
    c.wait_members([1, 2, 3], 3)
    c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
    other = Mount(c, 2, 'other')
    give = work / 'giveup'
    k.FUSE = FAULT
    hold, fifo = work / 'u1hold', work / 'u1fifo'
    os.mkfifo(fifo)
    w = Mount(c, 1, 'writer', env=dict(env, EFS_FAULT_GIVE_UP=str(give), EFS_FAULT_U1_HOLD=str(hold)))
    k.FUSE = plain
    old, x, y = payload('old', 4 * BLK), payload('x', PAGE), payload('y', PAGE)
    stored = old[2 * BLK:2 * BLK + PAGE]
    for n, cell in enumerate(CELLS):
        path = w.path / cell
        fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_EXCL, 0o644)
        if cell == 'kept-trunc':
            # K459: the REPORT that ends a lost byte runs beside truncates of the same file (lock order; for TSan).
            assert os.pwrite(fd, old[:2 * BLK], 0) == 2 * BLK
            os.fsync(fd)
            assert os.pwrite(fd, x, 0) == PAGE
            give.write_text('4\n')
            assert os.pwrite(fd, y, 4 * BLK) == PAGE
            stop, sizes = threading.Event(), []
            def truncater():
                while not stop.is_set() or len(sizes) < 20:
                    sizes.append(call(os.truncate, path, (6 + len(sizes) % 2) * BLK))
            t = threading.Thread(target=truncater)
            t.start()
            got = [call(lambda: os.fsync(fd) or 0) for _ in range(20)]
            stop.set()
            t.join()
            expect(cell, 'truncates that failed', [r for r in sizes if r not in (None, 'EIO')], [])
            expect(cell, 'fsync answers beside them', sorted(set(map(str, got)) - {'0', 'EIO'}), [])
            expect(cell, 'a record was given up', w.text().count('fault-give-up ino=') >= n + 1, True)
            call(os.ftruncate, fd, BLK)
            expect(cell, 'then fsync() and the size', (call(lambda: os.fsync(fd) or 0), os.fstat(fd).st_size), (0, BLK))
            expect(cell, 'close', call(lambda: closefd('fd') or 0), 0)
            continue
        if cell in ('kept-size', 'kept-past', 'kept-fails', 'kept-mid'):
            # K459. base is stored, x is kept (accepted, not yet stored), y lies past the published size and is given up
            # (lost byte = the start of its chunk). The file then ends at max(published, lost byte): cut.
            base_end, x_at, y_at = (BLK, 2 * BLK, 4 * BLK) if cell == 'kept-past' else (2 * BLK, 0, 2 * BLK)
            cut, one_at = y_at, PAGE  # kept-past: x lies between the published size and the lost byte
            if cell == 'kept-mid':  # the lost byte lies inside a chunk: the published size is not chunk-aligned
                base_end, y_at, cut = 2 * BLK + 100, 2 * BLK + 200, 2 * BLK + 100
            assert os.pwrite(fd, old[:base_end], 0) == base_end
            os.fsync(fd)
            def fsync_failing_put():
                # K459 (c): the PUT of chunk 0 (x) is held and then failed, once per call: the store keeps failing.
                ready = Path(f'{fifo}.ready')
                ready.unlink(missing_ok=True)
                hold.write_text(f'put 0 {fifo} {os.fstat(fd).st_ino}\n')
                res = []
                t = threading.Thread(target=lambda: res.append(call(lambda: os.fsync(fd) or 0)))
                t.start()
                for _ in range(100):
                    if ready.exists(): break
                    time.sleep(0.1)
                if not ready.exists() or not release(fifo, b'L'):
                    t.join()
                    raise AssertionError(f'NOTRUN: no PUT of chunk 0 was failed (fsync answered {res})')
                t.join()
                return res[0]
            assert os.pwrite(fd, x, x_at) == PAGE
            give.write_text(f'{y_at // BLK}\n')
            g = os.open(path, os.O_RDWR)  # the description that writes the bytes that will be cut
            assert os.pwrite(g, y, y_at) == PAGE
            m = None
            if cell in ('kept-size', 'kept-past'):  # (d): a mapped page of the range the cut removes, faulted in now
                m = mmap.mmap(fd, PAGE, flags=mmap.MAP_PRIVATE, prot=mmap.PROT_READ, offset=y_at)
                # only a child ever touches m: once the bytes are cut, a touch here would be this process's SIGBUS
                primed = mapped_page(m)
            first = fsync_failing_put() if cell == 'kept-fails' else call(os.fsync, fd)
            expect(cell, 'first fsync (the given-up chunk)', first, 'EIO')
            for _ in range(100):  # with the failed PUT the give-up can come from a REPORT just after the fsync() returned
                if w.text().count('fault-give-up ino=') == n + 1: break
                time.sleep(0.1)
            assert w.text().count('fault-give-up ino=') == n + 1, 'NOTRUN: no record given up'
            if cell == 'kept-fails':
                for i in range(5):
                    expect(cell, f'fsync {i + 2} while the kept bytes cannot be stored', fsync_failing_put(), 'EIO')
                    expect(cell, f'kept bytes readable after fsync {i + 2}', call(os.pread, fd, PAGE, x_at), x)
            expect(cell, 'close() of the description that wrote the refused bytes', call(lambda: os.close(g) or 0), 'EIO')
            expect(cell, 'the next fsync()', call(lambda: os.fsync(fd) or 0), 0)
            # The size: cut to max(published, lost) and only ever lowered, so between the kept bytes and that.
            size = os.fstat(fd).st_size
            fresh = Mount(c, 3, f'fresh-{cell}')
            fp = fresh.path / cell
            expect(cell, f'st_size {size} between the end of the kept bytes and the lost byte', x_at + PAGE <= size <= cut or size == cut, True)
            if cell == 'kept-size':
                expect(cell, 'st_size', size, cut)
            expect(cell, 'st_size on a second mount', os.path.getsize(fp), size)
            expect(cell, 'read of the refused range on this mount', call(os.pread, fd, PAGE, y_at), b'')
            if m is not None and primed != 'the refused bytes':  # a background REPORT cut before the page was cached
                print(f'NOTRUN {cell}: the mapped page was not faulted in before the cut (read {primed})')
            elif m is not None:  # removed asynchronously: the open difference from Linux on the row
                for _ in range(50):
                    seen = mapped_page(m)
                    if seen != 'the refused bytes': break
                    time.sleep(0.1)
                print(f'{cell}: the mapped page past the new end reads {seen}')
                expect(cell, 'the mapped page no longer shows the refused bytes', seen in ('zeros', 'SIGBUS'), True)
            with open(fp, 'rb') as f:
                f.seek(y_at)
                expect(cell, 'read of the refused range on the second mount', f.read(PAGE), b'')
            b = os.open(path, os.O_RDONLY)  # a second descriptor, opened after the byte ended
            expect(cell, 'fstat() and a read() past the cut on a second descriptor', (os.fstat(b).st_size, call(os.pread, b, PAGE, size)), (size, b''))
            os.close(b)
            expect(cell, 'kept bytes on that descriptor', call(os.pread, fd, PAGE, x_at), x)
            expect(cell, 'one byte written below the lost byte', call(os.pwrite, fd, b'z', one_at), 1)
            expect(cell, 'fsync of it', call(lambda: os.fsync(fd) or 0), 0)
            expect(cell, 'second mount: the byte below leaves the size', os.path.getsize(fp), size)
            with open(fp, 'rb') as f:
                f.seek(x_at)
                expect(cell, 'second mount: kept bytes', f.read(PAGE), x)
                f.seek(one_at)
                expect(cell, 'second mount: the one byte', f.read(1), b'z')
            a = os.open(path, os.O_WRONLY | os.O_APPEND)
            expect(cell, 'O_APPEND write after the error', call(os.write, a, b'a'), 1)
            expect(cell, 'it lands at the new end', (call(lambda: os.fsync(a) or 0), os.path.getsize(path)), (0, size + 1))
            expect(cell, 'close of the appender', call(lambda: os.close(a) or 0), 0)
            if cell == 'kept-mid':  # a byte past the cut: the gap must be zeros, never a refused byte
                expect(cell, 'one byte past the cut', call(os.pwrite, fd, b'q', 3 * BLK), 1)
                expect(cell, 'fsync of it', call(lambda: os.fsync(fd) or 0), 0)
                head_of = old[2 * BLK:cut]  # the published bytes of the given-up chunk
                expect(cell, 'its published bytes stay on this mount', call(os.pread, fd, len(head_of), 2 * BLK), head_of)
                with open(fp, 'rb') as f:
                    f.seek(2 * BLK)
                    expect(cell, 'its published bytes stay on the second mount', f.read(len(head_of)), head_of)
                gap = 3 * BLK - (cut + 1)  # cut + 1: the appender's byte
                expect(cell, 'the gap on this mount is zeros', call(os.pread, fd, gap, cut + 1), b'\0' * gap)
                with open(fp, 'rb') as f:
                    f.seek(cut + 1)
                    expect(cell, 'the gap on the second mount is zeros', f.read(gap), b'\0' * gap)
            expect(cell, 'close', call(lambda: closefd('fd') or 0), 0)
            if m is not None:
                m.close()  # after close(): it holds its own descriptor, which would keep the mount busy
            continue
        size = 2 * BLK if cell in ('below-read', 'kept') else len(old)  # below-read: the give-up lies past the published size (K201)
        assert os.pwrite(fd, old[:size], 0) == size
        os.fsync(fd)
        # no cell reaches the 'unseen' branch: close() stores the bytes before it returns 0, so no give-up follows (kept as defence)
        if cell == 'read-race':
            # D128: once any call has returned EIO for a discarded write(), no read() sees its bytes. A second descriptor
            # reads the range and a third calls fsync() while the writer's fsync() runs the give-up of a 3-chunk write().
            early = 0
            for r in range(ROUNDS):
                p = w.path / f'rr{r}'
                f = os.open(p, os.O_RDWR | os.O_CREAT | os.O_EXCL, 0o644)
                base, new = payload('rrb', 6 * BLK), payload('rrn', 3 * BLK)
                want = base[2 * BLK:5 * BLK]
                assert os.pwrite(f, base, 0) == len(base)
                os.fsync(f)
                rd, sy = os.open(p, os.O_RDONLY), os.open(p, os.O_RDWR)
                told, stop, bad, reads = threading.Event(), threading.Event(), [], [0]

                def reader():
                    while not stop.is_set():
                        after = told.is_set()
                        got = call(os.pread, rd, 3 * BLK, 2 * BLK)
                        if after:
                            reads[0] += 1
                            if got != want:
                                bad.append(got if isinstance(got, str) else
                                           [i for i in range(3) if got[i * BLK:(i + 1) * BLK] != want[i * BLK:(i + 1) * BLK]])

                def syncer():
                    while not stop.is_set():
                        if call(os.fsync, sy) == 'EIO':
                            told.set()

                threads = [threading.Thread(target=reader), threading.Thread(target=syncer)]
                before = w.text().count('fault-give-up ino=')
                for t in threads: t.start()
                # Before the write(): a background REPORT takes a landed chunk within about 10 ms, and a hook file written
                # after that finds nothing left to give up.
                give.write_text('3\n')
                assert os.pwrite(f, new, 2 * BLK) == len(new)
                res = call(os.fsync, f)
                if told.is_set(): early += 1
                if res == 'EIO': told.set()
                time.sleep(0.05)
                stop.set()
                for t in threads: t.join()
                for d in (f, rd, sy): call(os.close, d)
                if w.text().count('fault-give-up ino=') != before + 1 or not told.is_set():
                    raise AssertionError(f'NOTRUN: round {r}: no give-up or no EIO')
                expect(cell, f'round {r}: reads begun after an EIO that were not the stored bytes ({reads[0]} reads)', bad[:3], [])
                if bad: break
            print(f'read-race: {ROUNDS} rounds, the second descriptor got its EIO before the writer returned in {early}')
            closefd('fd')
            continue
        if cell == 'unseen-open':
            # The loss comes while the writer is open and has made no call: another file's fsync() runs the REPORT.
            # Each description opened before anyone is told gets one EIO; one opened afterwards gets 0.
            # NOTRUN on devel and the branch (Dec 22): another file's fsync() does not send this file's records. The state is
            # reached only by the unit cell (test_k403_discard_unit, unseen section).
            assert os.pwrite(fd, x, 2 * BLK) == PAGE
            give.write_text('2\n')
            trig = os.open(w.path / 'trigger', os.O_RDWR | os.O_CREAT, 0o644)
            assert os.pwrite(trig, x, 0) == PAGE
            os.fsync(trig)
            for _ in range(100):
                if w.text().count('fault-give-up ino=') == n + 1: break
                time.sleep(0.1)
            else:
                raise AssertionError('NOTRUN: no REPORT gave the record up while the writer had made no call')
            os.close(trig)
            new = os.open(path, os.O_RDWR)
            expect(cell, 'fsync of a description opened before anyone was told', call(lambda: os.fsync(new) or 0), 'EIO')
            expect(cell, 'then 0', call(lambda: os.fsync(new) or 0), 0)
            expect(cell, 'fsync of the description open at the loss', call(lambda: os.fsync(fd) or 0), 'EIO')
            expect(cell, 'then 0 on it', call(lambda: os.fsync(fd) or 0), 0)
            later = os.open(path, os.O_RDWR)
            expect(cell, 'a description opened after the report', call(lambda: os.fsync(later) or 0), 0)
            expect(cell, 'read returns the stored bytes', call(os.pread, later, PAGE, 2 * BLK), stored)
            os.close(later); os.close(new)
            expect(cell, 'close', call(lambda: closefd('fd') or 0), 0)
            continue
        if cell in ('unseen', 'unseen-reported'):
            # Linux rule (ruled): a description opened after a loss that no description has reported gets EIO once.
            # unseen: the writer closes first (close returns 0: nothing is lost yet), the give-up comes after, from the
            # background REPORT; a new open's first fsync gets EIO once. unseen-reported: the give-up lands inside the
            # writer's close, which returns EIO (the loss was reported), so a later open gets 0.
            assert os.pwrite(fd, x, 2 * BLK) == PAGE
            if cell == 'unseen-reported':
                give.write_text('2\n')
            closed = call(lambda: closefd('fd') or 0)
            print(f'{cell}: close of the writer (no fsync) returned {closed}')
            if cell == 'unseen':
                expect(cell, 'close of the writer before any loss', closed, 0)
                # The loss comes after the close: the next REPORT of chunk 2 (the new description's own fsync below) gives it up.
                give.write_text('2\n')
                new = os.open(path, os.O_RDWR)
                first = call(lambda: os.fsync(new) or 0)
                if w.text().count('fault-give-up ino=') != n + 1:
                    # close() ran the REPORT itself and stored chunk 2, so no loss came after it: the unseen branch is not reached.
                    raise AssertionError('NOTRUN: no loss after the writer closed: close() stored chunk 2 (its REPORT ran inside close); the give-up cannot be placed after close with the current triggers')
                expect(cell, 'fsync of a new description after an unseen give-up: its one EIO', first, 'EIO')
                expect(cell, 'then 0 on the new description', call(lambda: os.fsync(new) or 0), 0)
                expect(cell, 'read returns the stored bytes', call(os.pread, new, PAGE, 2 * BLK), stored)
                expect(cell, 'close of the new description', call(lambda: os.close(new) or 0), 0)
                continue
            for _ in range(300):
                if w.text().count('fault-give-up ino=') == n + 1: break
                time.sleep(0.1)
            else:
                raise AssertionError(f'NOTRUN: no record given up after the writer closed ({cell})')
            new = os.open(path, os.O_RDWR)
            want = 0 if closed == 'EIO' else 'EIO'
            expect(cell, 'fsync of a new description after the give-up', call(lambda: os.fsync(new) or 0), want)
            expect(cell, 'then 0 on the new description', call(lambda: os.fsync(new) or 0), 0)
            expect(cell, 'read returns the stored bytes', call(os.pread, new, PAGE, 2 * BLK), stored)
            expect(cell, 'close of the new description', call(lambda: os.close(new) or 0), 0)
            continue
        if cell in ('below-read', 'kept'):
            # Chunk 0 is dirty below the lost byte (chunk 2, given up): kept, stored by its own REPORT, read back fresh.
            assert os.pwrite(fd, x, 0) == PAGE
            give.write_text('2\n')
            assert os.pwrite(fd, y, 2 * BLK) == PAGE
            expect(cell, 'first fsync (the given-up chunk)', call(os.fsync, fd), 'EIO')
            if cell == 'kept':
                # D131 kept: the bytes stay readable on this mount; every fsync() answers EIO until they are stored, then 0.
                samples = []
                for _ in range(60):
                    expect(cell, 'kept bytes readable on this mount', os.pread(fd, PAGE, 0), x)
                    samples.append(call(lambda: os.fsync(fd) or 0))
                    if samples[-1] == 0: break
                    time.sleep(0.5)
                expect(cell, 'fsync answers EIO on every call until stored', samples[:-1], ['EIO'] * (len(samples) - 1))
                expect(cell, 'fsync after the bytes are stored', samples[-1], 0)
            # K403 (b): the error ends once the refused bytes are dropped, the kept bytes are stored and each description
            # got its EIO: fsync() then returns 0 within the bound, and a write() at the kept range works again.
            got = []
            for _ in range(60 if cell == 'below-read' else 0):
                got.append(call(lambda: os.fsync(fd) or 0))
                if got[-1] == 0: break
                time.sleep(0.5)
            if cell == 'below-read':
                expect(cell, 'fsync after the loss ends (within the bound)', got[-1], 0)
                expect(cell, 'write() after the error ends', call(lambda: os.pwrite(fd, y, PAGE) or PAGE), PAGE)  # PAGE: keeps the first page
            fresh = Mount(c, 3, 'fresh-below')
            fp = fresh.path / cell
            expect(cell, 'fresh mount: size stays at the published size', os.path.getsize(fp), 2 * BLK)
            with open(fp, 'rb') as f:
                expect(cell, 'fresh mount: bytes below the lost byte', f.read(PAGE), x)
                f.seek(2 * BLK)
                expect(cell, 'fresh mount: nothing at or past the lost byte', f.read(PAGE), b'')
            expect(cell, 'close', call(lambda: closefd('fd') or 0), 0)
            continue
        if cell in ('put-fails', 'put-fails-stop'):
            # The PUT of chunk 2 is in flight when its record is given up, and then fails: one EIO, then success.
            # put-fails-stop: the held PUT is sent to members that are stopped, so only the 30 s timer ends it.
            stop = cell == 'put-fails-stop'
            hold.write_text(f'{"put-pre" if stop else "put"} 2 {fifo}\n')  # put-pre: held before any fragment is sent
            assert os.pwrite(fd, x, 2 * BLK) == PAGE
            res = {}
            t = threading.Thread(target=lambda: res.__setitem__('fd', call(os.fsync, fd)))
            t.start()
            tready = time.monotonic()
            for _ in range(300):
                if Path(f'{fifo}.ready').exists(): break
                time.sleep(0.1)
            else:
                raise AssertionError('NOTRUN: the PUT of chunk 2 was not held')
            print(f'{cell}: ready seen after {time.monotonic() - tready:.2f} s')
            other = os.open(path, os.O_RDWR)
            give.write_text('2\n')
            t2 = threading.Thread(target=lambda: res.__setitem__('other', call(os.fsync, other)))
            t2.start()
            if stop:
                # Two of the three members: one left answers alone, so the PUT needs the timer to end. The give-up record
                # is made only when the PUT is acknowledged, so the latch cannot be up during the stop; the write below
                # is observed, not asserted.
                stopped[:] = [c.procs[i].pid for i in (2, 3)]
                for pid in stopped: os.kill(pid, signal.SIGSTOP)
                t0 = time.monotonic()
                print(f'put-fails-stop: members {stopped} stopped; release {release(fifo, b"x")}')
                print(f'put-fails-stop: write() during the stop: {call(lambda: os.pwrite(fd, y, 0) or 0)}')
            else:
                t0 = time.monotonic()
                if not release(fifo, b'L'):
                    raise AssertionError('NOTRUN: the hold had expired (its 8 s bound) before the release')
                for _ in range(300):  # the give-up follows the refused PUT (it used to be awaited before the release: a deadlock to the bound)
                    if w.text().count('fault-give-up ino=') == n + 1: break
                    time.sleep(0.1)
                else:
                    raise AssertionError('NOTRUN: no record given up after the refused PUT')
            t.join(); t2.join()
            if stop:
                elapsed = time.monotonic() - t0
                print(f'put-fails-stop: release to the first fsync result {elapsed:.1f} s; fsync fd={res.get("fd")} other={res.get("other")}')
                for pid in stopped: os.kill(pid, signal.SIGCONT)
                stopped[:] = []
                expect(cell, 'first fsync answers within the timer plus the flush bound (45 s)', elapsed < 45, True)
                expect(cell, 'fsync of the writing descriptor answers an error', res.get('fd') in ('EIO', 'EBUSY', 'ETIMEDOUT', 'EAGAIN', 'EFS_ERR_BUSY'), True)
                expect(cell, 'close of the second descriptor', call(lambda: closefd('other') or 0), 0)
                expect(cell, 'close of the writing descriptor', call(lambda: closefd('fd') or 0), 0)
                fresh = Mount(c, 3, 'fresh-stop')
                with open(fresh.path / cell, 'rb') as f:
                    f.seek(2 * BLK)
                    expect(cell, 'fresh mount: the refused bytes never appear', f.read(PAGE), stored)
                continue
            expect(cell, 'fsync of the writing descriptor while its PUT failed', res.get('fd'), 'EIO')
            expect(cell, 'fsync of the second descriptor (open at the give-up): its one EIO', res.get('other'), 'EIO')
            expect(cell, 'second descriptor, then', call(lambda: os.fsync(other) or 0), 0)
            expect(cell, 'writing descriptor, the loss of the held bytes: its EIO', call(os.fsync, fd), 'EIO')
            expect(cell, 'writing descriptor, then', call(lambda: os.fsync(fd) or 0), 0)
            expect(cell, 'read of the stored bytes', call(os.pread, fd, PAGE, 2 * BLK), stored)
            expect(cell, 'close of the second descriptor', call(lambda: closefd('other') or 0), 0)
            expect(cell, 'write after', call(lambda: os.pwrite(fd, y, 0) or 0), PAGE)
            expect(cell, 'fsync after write', call(lambda: os.fsync(fd) or 0), 0)
            expect(cell, 'close', call(lambda: closefd('fd') or 0), 0)
            continue
        other_fd = os.open(path, os.O_RDONLY) if cell == 'two-open' else None
        give.write_text('2\n')
        os.pwrite(fd, x, 2 * BLK)
        expect(cell, 'first fsync', call(os.fsync, fd), 'EIO')
        assert w.text().count('fault-give-up ino=') == n + 1, 'NOTRUN: no record given up'
        if cell == 'two-open':
            expect(cell, 'second descriptor, its one EIO', call(os.fsync, other_fd), 'EIO')
            expect(cell, 'second descriptor, then', call(lambda: os.fsync(other_fd) or 0), 0)
            expect(cell, 'first descriptor, then', call(lambda: os.fsync(fd) or 0), 0)
            expect(cell, 'read on the second descriptor', call(os.pread, other_fd, PAGE, 2 * BLK), stored)
            expect(cell, 'close of the second descriptor', call(lambda: closefd('other_fd') or 0), 0)
        elif cell in ('refused-discard', 'probe-120'):
            # D86: the refused copy is discarded; the writer got its one EIO above; a later open gets 0 (K403.md, wave 964).
            again = os.open(path, os.O_RDWR)  # a separate description, opened after the give-up
            expect(cell, 'fsync on a descriptor opened after the reported EIO', call(lambda: os.fsync(again) or 0), 0)
            expect(cell, 'writing descriptor, then', call(lambda: os.fsync(fd) or 0), 0)
            expect(cell, 'read returns the stored bytes, not the refused ones', call(os.pread, fd, PAGE, 2 * BLK), stored)
            expect(cell, 'close of the second descriptor', call(lambda: os.close(again) or 0), 0)
            if cell == 'probe-120':  # the after-figure: every later sample answers 0 (the one EIO was taken above)
                for _ in range(12):
                    time.sleep(10)
                    expect(cell, 'fsync sample after 10 s steps (up to 120 s)', call(lambda: os.fsync(fd) or 0), 0)
        elif cell == 'matched-discard':
            expect(cell, 'retried fsync after the matched discard', call(lambda: os.fsync(fd) or 0), 0)
            expect(cell, 'read after the matched discard', call(os.pread, fd, PAGE, 2 * BLK), stored)
        expect(cell, 'write after', call(lambda: os.pwrite(fd, y, 0) or 0), PAGE)
        expect(cell, 'fsync after write', call(lambda: os.fsync(fd) or 0), 0)
        expect(cell, 'close', call(lambda: closefd('fd') or 0), 0)
finally:
    for pid in stopped: os.kill(pid, signal.SIGCONT)
    for name in ('fd', 'other', 'other_fd'):  # a descriptor still open (its cell stopped early): close before unmount
        try:
            fdv = globals().get(name)
            if isinstance(fdv, int):
                os.close(fdv)
                globals()[name] = None
        except OSError:
            pass
    print('K403 cells failed so far: ' + repr(failed))
    c.stop_all()
assert not failed, 'K403 cells:\n  ' + '\n  '.join(failed)
print('K403 cells PASS: ' + ' '.join(CELLS))
