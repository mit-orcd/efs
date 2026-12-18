#!/usr/bin/env python3
"""K403 cells: the three cases the latch change must answer, on a mount (not run: written without a host).

Three private members; the writing mount is tests/faults/fullwait-client with EFS_FAULT_GIVE_UP (one record given up
once per file, as report-stuck does). Cells, each on a file of its own with its own give-up:

- two-open: two descriptors are open when the record is given up. Each gets its one EIO from its own first fsync(),
  then 0; the stored bytes are read on both.
- kept: the give-up leaves the bytes kept (-1 EIO on every descriptor of the mount until they are stored).
- matched-discard: the given-up record's bytes are discarded by the mount's own discard (the record that matches the
  give-up); the next fsync() on the writing descriptor is 0 and read() returns the stored bytes.
- put-fails: the PUT of chunk 2 is held in flight at the give-up, then fails (one EIO, then success).
- put-fails-stop: as put-fails, but the held PUT is sent (released with a byte that lets it go) after two members
  are SIGSTOPped, so its stores never answer and the 30 s receive timer (EFS_IO_TIMEOUT_MS) ends it. The latch ends
  with the drop; the refused bytes never reach a fresh mount. SIGCONT afterwards. The measured time is printed.
- below-read: chunk 0 is dirty below the lost byte (chunk 2, given up): its bytes are kept, stored by their own REPORT
  and read back from a fresh mount; the given-up chunk never appears (the size stays at the published size).

Usage: test_k403_cells.py [two-open|kept|matched-discard|put-fails|put-fails-stop|below-read ...]. Needs FUSE and the
built tests/faults binaries.
"""
import errno, os, signal, sys, tempfile, threading, time
from pathlib import Path
import k33_daemons as k
from k33_daemons import Cluster, Mount, payload

FAULT, plain = Path(__file__).resolve().parent / 'faults/fullwait-client', k.FUSE
BLK, PAGE = 1 << 17, 4096
work = Path(tempfile.mkdtemp(prefix='efs-k403c-', dir=os.environ.get('TMPDIR')))
env = {n: v for n, v in os.environ.items() if not n.startswith('EFS_FAULT_')}
c = Cluster(work, 'k403c', [1, 2, 3], env)
failed = []
CELLS = sys.argv[1:] or ('two-open', 'kept', 'matched-discard', 'put-fails')
stopped = []  # members SIGSTOPped by put-fails-stop; SIGCONT in the finally


def call(fn, *args):
    try:
        return fn(*args)
    except OSError as e:
        return errno.errorcode[e.errno]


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
        size = 2 * BLK if cell in ('kept', 'below-read') else len(old)  # kept: the give-up lies past the published size (K201)
        assert os.pwrite(fd, old[:size], 0) == size
        os.fsync(fd)
        if cell == 'below-read':
            # Chunk 0 is dirty below the lost byte (chunk 2, given up): kept, stored by its own REPORT, read back fresh.
            assert os.pwrite(fd, x, 0) == PAGE
            give.write_text('2\n')
            assert os.pwrite(fd, y, 2 * BLK) == PAGE
            expect(cell, 'first fsync (the given-up chunk)', call(os.fsync, fd), 'EIO')
            got = []
            for _ in range(60):
                got.append(call(os.fsync, fd))
                if got[-1] == 0: break
                time.sleep(0.5)
            expect(cell, 'fsync until the kept bytes are stored', got[-1], 0)
            fresh = Mount(c, 3, 'fresh-below')
            fp = fresh.path / cell
            expect(cell, 'fresh mount: size stays at the published size', os.path.getsize(fp), 2 * BLK)
            with open(fp, 'rb') as f:
                expect(cell, 'fresh mount: bytes below the lost byte', f.read(PAGE), x)
                f.seek(2 * BLK)
                expect(cell, 'fresh mount: nothing at or past the lost byte', f.read(PAGE), b'')
            expect(cell, 'close', call(lambda: os.close(fd) or 0), 0)
            continue
        if cell in ('put-fails', 'put-fails-stop'):
            # The PUT of chunk 2 is in flight when its record is given up, and then fails: one EIO, then success.
            # put-fails-stop: the held PUT is sent to members that are stopped, so only the 30 s timer ends it.
            stop = cell == 'put-fails-stop'
            hold.write_text(f'{"slot-put-pre" if stop else "put"} 2 {fifo}\n')
            assert os.pwrite(fd, x, 2 * BLK) == PAGE
            res = {}
            t = threading.Thread(target=lambda: res.__setitem__('fd', call(os.fsync, fd)))
            t.start()
            for _ in range(300):
                if Path(f'{fifo}.ready').exists(): break
                time.sleep(0.1)
            else:
                raise AssertionError('NOTRUN: the PUT of chunk 2 was not held')
            other = os.open(path, os.O_RDWR)
            give.write_text('2\n')
            t2 = threading.Thread(target=lambda: res.__setitem__('other', call(os.fsync, other)))
            t2.start()
            for _ in range(300):
                if w.text().count('fault-give-up ino=') == n + 1: break
                time.sleep(0.1)
            else:
                raise AssertionError('NOTRUN: no record given up while the PUT is in flight')
            if stop:
                # Two of the three members: one left answers alone, so the PUT needs the timer to end.
                stopped[:] = [c.procs[i].pid for i in (2, 3)]
                for pid in stopped: os.kill(pid, signal.SIGSTOP)
                expect(cell, 'write() during the stop (the latch is up)', call(lambda: os.pwrite(fd, y, 0) or 0), 'EIO')
            t0 = time.monotonic()
            with open(fifo, 'wb') as f: f.write(b'x' if stop else b'L')
            t.join(); t2.join()
            if stop:
                elapsed = time.monotonic() - t0
                print(f'put-fails-stop: release to the first fsync result {elapsed:.1f} s (timer 30 s, flush bound 8 s)')
                for pid in stopped: os.kill(pid, signal.SIGCONT)
                stopped[:] = []
                expect(cell, 'latch ends within 30 s plus the flush bound', elapsed < 45, True)
            expect(cell, 'fsync of the writing descriptor while its PUT failed', res.get('fd'), 'EIO')
            expect(cell, 'fsync of the second descriptor (open at the give-up): its one EIO', res.get('other'), 'EIO')
            expect(cell, 'second descriptor, then', call(lambda: os.fsync(other) or 0), 0)
            expect(cell, 'writing descriptor, after its one EIO', call(lambda: os.fsync(fd) or 0), 0)
            expect(cell, 'read of the stored bytes', call(os.pread, fd, PAGE, 2 * BLK), stored)
            expect(cell, 'close of the second descriptor', call(lambda: os.close(other) or 0), 0)
            if stop:
                fresh = Mount(c, 3, 'fresh-stop')
                with open(fresh.path / cell, 'rb') as f:
                    f.seek(2 * BLK)
                    expect(cell, 'fresh mount: the refused bytes never appear', f.read(PAGE), stored)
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
            expect(cell, 'close of the second descriptor', call(lambda: os.close(other_fd) or 0), 0)
        elif cell == 'kept':
            # Kept bytes: -1 EIO on every descriptor until they are stored, then 0.
            again = os.open(path, os.O_RDWR)
            expect(cell, 'fsync on the writing descriptor while kept', call(os.fsync, fd), 'EIO')
            expect(cell, 'fsync on a second descriptor while kept', call(os.fsync, again), 'EIO')
            expect(cell, 'close of the second descriptor while kept', call(os.close, again), 'EIO')
        elif cell == 'matched-discard':
            expect(cell, 'retried fsync after the matched discard', call(lambda: os.fsync(fd) or 0), 0)
            expect(cell, 'read after the matched discard', call(os.pread, fd, PAGE, 2 * BLK), stored)
        if cell != 'kept':  # kept bytes stay EIO until stored; the write below is not expected to succeed
            expect(cell, 'write after', call(lambda: os.pwrite(fd, y, 0) or 0), PAGE)
            expect(cell, 'fsync after write', call(lambda: os.fsync(fd) or 0), 0)
        expect(cell, 'close', call(lambda: os.close(fd) or 0), 0 if cell != 'kept' else 'EIO')
finally:
    for pid in stopped: os.kill(pid, signal.SIGCONT)
    c.stop_all()
assert not failed, 'K403 cells:\n  ' + '\n  '.join(failed)
print('K403 cells PASS: ' + ' '.join(CELLS))
