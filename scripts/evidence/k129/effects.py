#!/usr/bin/env python3
"""effects.py [--runs 10] [--cells NAME,...] [--gone]

K129: what other mounts get while a dead O_APPEND writer's reservation is OPEN, and after the operator fences it.
3 members; writer = a fresh mount A on member 1, other client = mount B on member 2, observer = a fresh mount on
member 3. A dies by SIGKILL, or with --gone by SIGSTOP (a vanished host: connections stay open, nothing answers).
  alone     A alone has the file: 8 records, fsync, 8 records, dies. B then calls stat(), open() twice, truncate(path)
            down and up (concurrently).
  The other cells: B has the file open BEFORE A writes; A appends 128 KiB records in a loop and dies inside a write()
  (retried until raft-append-holders shows an OPEN row). P = published size, E = reserved end. On B's descriptor:
  shrink    ftruncate(64 KiB)
  grow      ftruncate(E + 2 MiB)
  other     pwrite 128 KiB at the first odd-numbered block from E (its lane is in the OTHER Raft group than the
            inode: lane shard = inode shard + lane * odd stride, group = shard parity), fsync
  same      the same at the first even-numbered block (the inode's own group)
  append    write() 4 KiB with O_APPEND, fsync
  killb     `other` on a mount of its own, SIGKILLed after fsync() returned, before the fence
  live      A is only paused (SIGSTOP) inside a write(): `other`, pread() on the same descriptor, then A resumes and
            B reads again. No fence. (K338)
  natural   A appends without pause; B does `other` plus a pread() 50 times, each 64 MiB past the current size, so
            A cannot reach it in one cycle. Each miss records the length read and whose bytes they are; after A's writer
            is stopped every missed block is read again, by B and by a fresh mount. (K338)
Calls are [call, 'OK' or errno, seconds]. Prints one `K129 {json}` line per run.
"""
import argparse, json, os, random, re, signal, subprocess, sys, time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path.cwd() / 'scripts/evidence/facts'))
import lib  # noqa: E402
from effects_data import blob  # noqa: E402
from k33_daemons import MGMT, Mount  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument('--runs', type=int, default=10)
ap.add_argument('--cells', default='alone,shrink,grow,other,same,append,killb')
ap.add_argument('--gone', action='store_true')
a = ap.parse_args()
R, MB = lib.CHUNK, lib.MIB


# A's writer is a process of its own: if this script held the descriptor, every command it spawns would close its copy
# at exec(), which flushes to A and hangs for ever once A is SIGSTOPped.
WRITER = """
import os, sys
sys.path.insert(0, sys.argv[1])
from effects_data import blob, R
path, name, mode = sys.argv[2:]
fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o644)
data = blob(name, 16 * R)
for k in range(8):
    os.write(fd, data[k * R:(k + 1) * R])
os.fsync(fd)
if mode == 'alone':
    for k in range(8, 16):
        os.write(fd, data[k * R:(k + 1) * R])
print(os.fstat(fd).st_ino, flush=True)
sys.stdin.readline()
while mode == 'loop':
    os.write(fd, data[:R])
sys.stdin.read()
"""


def writer(path, name, mode):
    """-> (process, ino) once its first writes have returned; mode 'loop' appends for ever after p.stdin gets a line"""
    p = subprocess.Popen([sys.executable, '-c', WRITER, str(Path(__file__).resolve().parent), str(path), name, mode],
                         stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    return p, int(p.stdout.readline())


def call(label, fn, *args):
    got, rc, s = lib.call(fn, *args)
    return got, [label, rc, s]


with lib.cluster('k129', mounts=('b',)) as (work, c, m):
    B = m['b']
    n_mounts = [0]

    def mgmt(*args):
        p = subprocess.run([str(MGMT), *args], env=c.env, capture_output=True, text=True, timeout=120)
        return p.returncode, (p.stdout + p.stderr).strip()

    def mount(node, tag):
        n_mounts[0] += 1
        return Mount(c, node, '%s%d' % (tag, n_mounts[0]))

    def holders(ino):
        q = mgmt('raft-append-holders', c.ep(1), str(ino))[1]
        h = re.search(r'holder uuid=([0-9a-f]{32}) .*?rows=(\d+) first_off=(\d+)', q)
        return (h.group(1), int(h.group(2)), int(h.group(3))) if h else None

    def block(start, parity):
        """offset of the first 128 KiB block at or past start whose number has that parity"""
        n = (start + R - 1) // R
        return (n + (n % 2 != parity)) * R

    def die(A, gone):
        A.closing = True
        if gone:
            A.p.send_signal(signal.SIGSTOP)
        else:
            A.p.kill()
            A.p.wait()

    def bury(A, w):
        A.p.kill()
        A.p.wait()
        w.kill()
        w.wait()
        A.close()

    def observe(name, want):
        """A fresh mount: stat() size, open(), read all; want = {label: (offset, bytes)}"""
        C = mount(3, 'c')
        try:
            st, rc, s = lib.call(os.stat, C.path / name)
            out = dict(stat=st.st_size if st else rc, stat_s=s)
            fd, rc, s = lib.call(os.open, C.path / name, os.O_RDONLY)
            if fd is None:
                out.update(open=rc, open_s=s)
                return out
            data = bytearray()
            while True:
                b, rc, s = lib.call(os.pread, fd, MB, len(data))
                if not b:
                    break
                data += b
            os.close(fd)
            out['read_len'] = len(data) if rc == 'OK' else [len(data), rc]
            out['present'] = {k: bytes(data[o:o + len(v)]) == v for k, (o, v) in want.items()}
            return out
        finally:
            C.close()

    def same_fd(fd, path, off, want):
        got, rc, _ = lib.call(os.fstat, fd)
        out = dict(fstat=got.st_size if got else rc)
        if want:
            got, rc, s = lib.call(os.pread, fd, len(want), off)
            out['pread'] = [len(got), got == want[:len(got)], s] if got is not None else [rc, s]
        got, rc, _ = lib.call(os.stat, path)
        out['stat'] = got.st_size if got else rc
        return out

    def fence(ino, rec):
        h = holders(ino)
        rec['fence'] = mgmt('raft-session', c.ep(1), 'fence', h[0])[0] if h else 'no holder'

    def alone(run):
        name = 'alone-%d' % run
        A = mount(1, 'a')
        data = blob(name, 16 * R)
        w, ino = writer(A.path / name, name, 'alone')
        die(A, a.gone)
        rec = dict(cell='alone', run=run, gone=a.gone, holders=holders(ino) and holders(ino)[1:])
        p = B.path / name

        def opened(flags):
            fd = os.open(p, flags)
            try:
                return os.fstat(fd).st_size
            finally:
                os.close(fd)

        with ThreadPoolExecutor(5) as pool:
            jobs = [pool.submit(call, 'stat', lambda: os.stat(p).st_size),
                    pool.submit(call, 'open(O_RDONLY)', opened, os.O_RDONLY),
                    pool.submit(call, 'open(O_WRONLY|O_APPEND)', opened, os.O_WRONLY | os.O_APPEND),
                    pool.submit(call, 'truncate(64K)', os.truncate, p, R // 2),
                    pool.submit(call, 'truncate(4M)', os.truncate, p, 4 * MB)]
            res = [j.result() for j in jobs]
        rec['calls'] = [r[1] + ([r[0]] if isinstance(r[0], int) else []) for r in res]
        fence(ino, rec)
        rec['after'] = observe(name, {'A_synced': (0, data[:8 * R])})
        bury(A, w)
        return rec

    def shared(cell, run):
        for attempt in range(20):
            name = '%s-%d-%d' % (cell, run, attempt)
            A = mount(1, 'a')
            Bm = mount(2, 'kb') if cell == 'killb' else B
            os.close(os.open(A.path / name, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644))
            bfd = os.open(Bm.path / name, os.O_RDWR | (os.O_APPEND if cell == 'append' else 0))
            data = blob(name, 8 * R)
            w, ino = writer(A.path / name, name, 'loop')
            w.stdin.write('go\n')
            w.stdin.flush()
            time.sleep(random.uniform(0.05, 0.3))  # where inside a write() the death falls
            die(A, a.gone or cell == 'live')
            time.sleep(0.5)  # a request already sent may still apply
            h = holders(ino)
            if h:
                break
            lib.call(os.close, bfd)
            if Bm is not B:
                Bm.close()
            bury(A, w)
        else:
            return dict(cell=cell, run=run, error='no OPEN row in 20 attempts')
        _, rows, first = h
        end = first + rows * R
        path = Bm.path / name
        rec = dict(cell=cell, run=run, gone=a.gone, attempts=attempt + 1, ino=ino, rows=rows, P=first, E=end)
        rec['before_call'] = same_fd(bfd, path, 0, data[:R])
        mine = blob(name + 'B', R)
        calls, off, want = [], None, None
        if cell == 'shrink':
            calls.append(call('ftruncate(64K)', os.ftruncate, bfd, R // 2)[1])
            off, want = 0, data[:R]
        elif cell == 'grow':
            calls.append(call('ftruncate(E+2M)', os.ftruncate, bfd, end + 2 * MB)[1])
        else:
            if cell == 'append':
                off, want = end, mine[:4096]
                calls.append(call('write(O_APPEND)', os.write, bfd, want)[1])
            else:
                off, want = block(end, 0 if cell == 'same' else 1), mine
                calls.append(call('pwrite', os.pwrite, bfd, want, off)[1])
            calls.append(call('fsync', os.fsync, bfd)[1])
        rec['calls'] = calls
        rec['chunk'] = None if off is None else off // R
        rec['same_fd'] = same_fd(bfd, path, off, want)
        checks = {'A_synced': (0, data)}
        if cell in ('other', 'same', 'killb', 'live') and all(x[1] == 'OK' for x in calls):
            checks['B_synced'] = (off, want)
        if cell == 'live':
            rec['third_mount'] = observe(name, checks)
            A.p.send_signal(signal.SIGCONT)
            t = time.monotonic()
            while True:  # until A's resumed write() has ended and B's bytes are inside the size
                got = lib.call(os.pread, bfd, len(want), off)[0]
                if got == want or time.monotonic() - t > 60:
                    break
                time.sleep(0.01)
            rec['after_resume'] = [got == want, round(time.monotonic() - t, 3)]
            lib.call(os.close, bfd)
            bury(A, w)
            return rec
        if cell == 'killb':
            Bm.closing = True
            Bm.p.kill()
            Bm.p.wait()
            lib.call(os.close, bfd)
            Bm.close()
        rec['third_mount'] = observe(name, checks)
        fence(ino, rec)
        rec['after'] = observe(name, checks)
        if cell in ('shrink', 'grow', 'other'):
            if cell == 'other':
                rec['same_fd_after'] = same_fd(bfd, path, off, want)
            else:
                size = R // 2 if cell == 'shrink' else end + 2 * MB
                calls_after = call('retry ftruncate', os.ftruncate, bfd, size)[1]
                rec['retry'] = calls_after + [os.fstat(bfd).st_size]
        if cell != 'killb':
            lib.call(os.close, bfd)
        bury(A, w)
        return rec

    def whose(got, mine, theirs):
        """a read's length and content: B's bytes, A's record, zeros or other"""
        if not got:
            return [None if got is None else 0, 'nothing']
        for label, ref in (('B', mine), ('A', theirs), ('zeros', bytes(R))):
            if got == ref[:len(got)]:
                return [len(got), label]
        return [len(got), 'other']

    def natural(run):
        name = 'natural-%d' % run
        A = mount(1, 'a')
        os.close(os.open(A.path / name, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644))
        bfd = os.open(B.path / name, os.O_RDWR)
        w, ino = writer(A.path / name, name, 'loop')
        w.stdin.write('go\n')
        w.stdin.flush()
        mine = blob(name + 'B', R)
        seen, errors, times, misses = dict(visible=0, hidden=0, failed=0), [], [], []
        theirs = blob(name, R)  # every record the looping writer appends
        for i in range(50):
            off = block(os.fstat(bfd).st_size + 64 * MB, 1)
            t = time.monotonic()
            rc = lib.call(os.pwrite, bfd, mine, off)[1]
            if rc == 'OK':
                rc = lib.call(os.fsync, bfd)[1]
            times.append(time.monotonic() - t)
            if rc != 'OK':
                seen['failed'] += 1
                errors.append(rc)
                continue
            got = lib.call(os.pread, bfd, R, off)[0]
            seen['visible' if got == mine else 'hidden'] += 1
            if got != mine:
                misses.append([off, whose(got, mine, theirs)])
        rec = dict(cell='natural', run=run, ino=ino, writer_alive=w.poll() is None, errors=errors[:5],
                   write_fsync_ms=lib.pct(times), **seen)
        w.kill()
        w.wait()
        C = mount(3, 'c')
        cfd = os.open(C.path / name, os.O_RDONLY)
        # [offset, at the time, later on B's descriptor, later on a fresh mount]
        rec['misses'] = [m + [whose(lib.call(os.pread, fd, R, m[0])[0], mine, theirs) for fd in (bfd, cfd)]
                         for m in misses]
        os.close(cfd)
        C.close()
        lib.call(os.close, bfd)
        A.close()
        return rec

    for run in range(a.runs):
        for cell in a.cells.split(','):
            try:
                rec = alone(run) if cell == 'alone' else natural(run) if cell == 'natural' else shared(cell, run)
            except Exception as e:  # one broken run must not lose the series; it is printed and counted
                rec = dict(cell=cell, run=run, error=repr(e))
            print('K129 ' + json.dumps(rec), flush=True)
