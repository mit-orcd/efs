#!/usr/bin/env python3
"""K208 wait fix: what a signal, a close(), an unmount and a SIGTERM do while another mount shrinks the file back to back.

Run from the root of a built tree: python3 scripts/evidence/k208/cells.py ROUNDS CELL   (CELL: signal, close, unmount, term)
Three members on loopback, TCP, no fault hook. Mount B ftruncate()s 4 KiB off the far end of a 1 GiB file back to back for
K208_STORM_S seconds (default 30), cutting none of mount A's bytes; mount A writes 1 MiB; a third mount C reads it.
  signal   A pwrite()s, then fsync() (libc, no retry); a signal reaches the thread K208_SIGNAL_AT seconds into the fsync.
           Prints how long after the signal fsync() returned and with which errno, and what C reads of the 1 MiB during
           the storm and after it (whole, absent = zeros, partial) following a second fsync().
  close    A pwrite()s and calls close() (no fsync()); prints the close() errno and time, and when C reads the whole 1 MiB
           after the storm ended (polling every 0.5 s, up to 60 s).
  unmount  a fresh mount A2 pwrite()s and close()s, then `fusermount3 -u` starts inside the storm: prints the time it takes
           (and the end of the storm), the efs-fuse exit and what C reads.
  kill     a child process pwrite()s and fsync()s through mount A; SIGKILL reaches it K208_SIGNAL_AT seconds into the call. Prints
           how long after the kill the mount's REPORT loop ended (a report-sync-fail line) and what C reads (whole, absent,
           partial) during and after the storm. (A handled signal does not end the wait: fuse_call_interrupted, write.c.)
  writers  mount A, two threads on the one file during the storm: one pwrite()s 1 MiB and fsync()s in a loop, the other pwrite()s
           64 KiB blocks inside the same 8 MiB (blocking descriptor). Prints every errno of either thread and the longest write().
  term     as unmount, but SIGTERM to efs-fuse instead of fusermount3.
"""
import ctypes, errno, hashlib, os, re, signal, subprocess, sys, tempfile, threading, time
from pathlib import Path

sys.path.insert(0, str(Path.cwd() / 'tests'))
from k33_daemons import Cluster, Mount, NO_COPY, fuse_ok, tool  # noqa: E402

ROUNDS = int(sys.argv[1]) if len(sys.argv) > 1 else 10
CELL = sys.argv[2] if len(sys.argv) > 2 else 'signal'
STORM_S = float(os.environ.get('K208_STORM_S', 30))
SIGNAL_AT = float(os.environ.get('K208_SIGNAL_AT', 3))
MIB, TOP, CUT = 1 << 20, 1 << 30, 4096
if not fuse_ok():
    sys.exit('NOTRUN: no /dev/fuse, fusermount3 or efs-fuse')
libc = ctypes.CDLL(None, use_errno=True)


def kind(got, data):
    if got == data:
        return 'whole'
    if got == bytes(len(data)) and len(got) == len(data):
        return 'absent'
    return f'PARTIAL ({sum(a == b for a, b in zip(got, data))} of {len(data)} equal, {len(got)} read)'


def main(c):
    A, B, C = Mount(c, 1, 'a', env=dict(c.env, EFS_REPORT_DBG='1')), Mount(c, 2, 'b'), Mount(c, 3, 'c')
    (A.path / 'f').touch()
    fd, cut = os.open(A.path / 'f', os.O_WRONLY), os.open(B.path / 'f', os.O_WRONLY)
    os.ftruncate(fd, TOP)
    size = [TOP]
    shrinks = [0]

    def storm():
        end = time.monotonic() + STORM_S
        while time.monotonic() < end:
            size[0] -= CUT
            try:
                os.ftruncate(cut, size[0])
                shrinks[0] += 1
            except OSError as e:
                print(f'  ftruncate: {errno.errorcode[e.errno]}', flush=True)
                break
        return time.monotonic()

    def read_c(off):
        r3 = os.open(C.path / 'f', os.O_RDONLY)
        try:
            return os.pread(r3, MIB, off)
        finally:
            os.close(r3)

    def data_of(k):
        return hashlib.shake_256(b'k208c-%d' % k).digest(MIB)

    ended = [0.0]

    def start_storm():
        th = threading.Thread(target=lambda: ended.__setitem__(0, storm()))
        th.start()
        return th

    for r in range(1, ROUNDS + 1):
        off, data = r * MIB, data_of(r)
        s0 = shrinks[0]
        if CELL == 'signal':
            main_id = threading.get_ident()
            hit = []
            signal.signal(signal.SIGUSR1, lambda *a: None)
            th = start_storm()
            time.sleep(1)
            os.pwrite(fd, data, off)
            t0 = time.monotonic()

            def fire():
                hit.append(time.monotonic())
                signal.pthread_kill(main_id, signal.SIGUSR1)
            tm = threading.Timer(SIGNAL_AT, fire)
            tm.start()
            rc = libc.fsync(fd)
            en = ctypes.get_errno()
            t1 = time.monotonic()
            tm.cancel()
            during = kind(read_c(off), data)
            th.join()
            rc2 = libc.fsync(fd)
            en2 = ctypes.get_errno()
            after = kind(read_c(off), data)
            if hit:
                print(f'round {r}: fsync() {rc} {errno.errorcode.get(en, en) if rc else ""} {t1 - hit[0]:.3f} s after the signal '
                      f'({t1 - t0:.2f} s into the call); C reads {during} during the storm; second fsync() {rc2} '
                      f'{errno.errorcode.get(en2, en2) if rc2 else ""}; C reads {after} after it; {shrinks[0] - s0} shrinks', flush=True)
            else:
                print(f'round {r}: fsync() {rc} after {t1 - t0:.2f} s, before the signal ({shrinks[0] - s0} shrinks)', flush=True)
        elif CELL == 'kill':
            th = start_storm()
            time.sleep(1)
            code = ('import ctypes,hashlib,os,sys;fd=os.open(sys.argv[1],os.O_WRONLY);'
                    'os.pwrite(fd,hashlib.shake_256(b"k208c-%d"%int(sys.argv[3])).digest(1<<20),int(sys.argv[2]));'
                    'print("pwrite done",flush=True);sys.exit(0 if ctypes.CDLL(None).fsync(fd)==0 else 3)')
            ch = subprocess.Popen([sys.executable, '-c', code, str(A.path / 'f'), str(off), str(r)], stdout=subprocess.PIPE)
            ch.stdout.readline()
            ino = os.stat(A.path / 'f').st_ino
            fails = lambda: re.findall(r'report-sync-fail ino=%d stage=(\S+) total_ms=(\d+)' % ino, A.text())
            n0 = len(fails())
            try:
                ch.wait(timeout=SIGNAL_AT)
                th.join()
                print(f'round {r}: fsync() returned (rc {ch.returncode}) before the kill ({shrinks[0] - s0} shrinks)', flush=True)
                continue
            except subprocess.TimeoutExpired:
                pass
            tk = time.monotonic()
            ch.kill()
            ch.wait()
            while len(fails()) == n0 and time.monotonic() - tk < 40:
                time.sleep(0.02)
            first = time.monotonic() - tk if len(fails()) > n0 else None
            during = kind(read_c(off), data)
            th.join()
            time.sleep(1)
            after = kind(read_c(off), data)
            print(f'round {r}: fsync() killed {SIGNAL_AT:.0f} s in; its REPORT loop ended '
                  f'{"%.3f s" % first if first is not None else "NEVER (40 s)"} after the kill; the REPORTs that followed it (stage, ms): '
                  f'{fails()[n0:]}; C reads {during} during the storm and {after} after it; {shrinks[0] - s0} shrinks', flush=True)
        elif CELL == 'writers':
            fd2 = os.open(A.path / 'f', os.O_WRONLY)
            errs, longest, calls, stop = {}, [0.0, 0.0], [0, 0, 0], threading.Event()
            th = start_storm()

            def putter():
                k = 0
                while not stop.is_set():
                    k += 1
                    try:
                        os.pwrite(fd, data_of(1000 * r + k), (k % 8) * MIB)
                        os.fsync(fd)
                        calls[0] += 1
                    except OSError as e:
                        errs[('fsync/pwrite', errno.errorcode[e.errno])] = errs.get(('fsync/pwrite', errno.errorcode[e.errno]), 0) + 1

            def writer():
                k = 0
                blk = os.urandom(65536)
                while not stop.is_set():
                    k += 1
                    t0 = time.monotonic()
                    try:
                        os.pwrite(fd2, blk, (k * 7 % 128) * 65536)
                        calls[1] += 1
                    except OSError as e:
                        errs[('write', errno.errorcode[e.errno])] = errs.get(('write', errno.errorcode[e.errno]), 0) + 1
                    longest[1] = max(longest[1], time.monotonic() - t0)
            ts = [threading.Thread(target=putter), threading.Thread(target=writer)]
            for t in ts:
                t.start()
            th.join()
            stop.set()
            for t in ts:
                t.join(timeout=120)
            os.close(fd2)
            print(f'round {r}: {calls[0]} pwrite+fsync, {calls[1]} write(); longest write() {longest[1]:.2f} s; errors {errs}; {shrinks[0] - s0} shrinks', flush=True)
        elif CELL == 'close':
            th = start_storm()
            time.sleep(1)
            os.pwrite(fd, data, off)
            t0 = time.monotonic()
            try:
                os.close(fd)
                cl = 'close() 0'
            except OSError as e:
                cl = f'close() {errno.errorcode[e.errno]}'
            t1 = time.monotonic()
            fd = os.open(A.path / 'f', os.O_WRONLY)
            th.join()
            got, poll0 = read_c(off), time.monotonic()
            while got != data and time.monotonic() - poll0 < 60:
                time.sleep(0.5)
                got = read_c(off)
            print(f'round {r}: {cl} after {t1 - t0:.2f} s (the storm ended {max(0.0, ended[0] - t1):.1f} s later); '
                  f'C reads {kind(got, data)} {max(0.0, time.monotonic() - ended[0]):.1f} s after the storm ended; {shrinks[0] - s0} shrinks', flush=True)
        else:  # unmount, term
            A2 = Mount(c, 1, f'a{r}', env=dict(c.env, EFS_REPORT_DBG='1'))
            fd2 = os.open(A2.path / 'f', os.O_WRONLY)
            th = start_storm()
            time.sleep(1)
            os.pwrite(fd2, data, off)
            t0 = time.monotonic()
            try:
                os.close(fd2)
                cl = 'close() 0'
            except OSError as e:
                cl = f'close() {errno.errorcode[e.errno]}'
            t1 = time.monotonic()
            if CELL == 'unmount':
                u = subprocess.run([tool('fusermount3'), '-u', str(A2.path)], capture_output=True, text=True, **NO_COPY)
                how = f'fusermount3 -u rc {u.returncode} {u.stderr.strip()[:60]}'
            else:
                os.kill(A2.p.pid, signal.SIGTERM)
                how = 'SIGTERM'
            try:
                A2.p.wait(timeout=120)
                ex = f'efs-fuse exit {A2.p.returncode}'
            except subprocess.TimeoutExpired:
                ex = 'efs-fuse STILL RUNNING after 120 s'
            t2 = time.monotonic()
            th.join()
            still = 'still mounted' if A2.mounted() else 'unmounted'
            if A2.mounted():
                A2.lazy('driver cleanup')
            if A2.p.poll() is None:
                A2.p.kill()
                A2.p.wait()
            got = read_c(off)
            print(f'round {r}: {cl} after {t1 - t0:.2f} s; {how}; returned {t2 - t1:.2f} s after it began, '
                  f'{ended[0] - t2:+.1f} s before the storm ended; {ex}, {still}; C reads {kind(got, data)}; {shrinks[0] - s0} shrinks', flush=True)
            A2.closing = True
    for f in (fd, cut):
        try:
            os.close(f)
        except OSError:
            pass


work = Path(tempfile.mkdtemp(prefix='efs-k208c-', dir=os.environ.get('TMPDIR')))
env = {k: v for k, v in os.environ.items() if not k.startswith('EFS_FAULT_')}
env['EFS_TRANSPORT'] = 'tcp'
c = Cluster(work, 'k208c', [1, 2, 3], env)
try:
    for i in (1, 2, 3):
        c.start(i, join=None if i == 1 else 1)
    c.wait_members([1, 2, 3], 3)
    for i in (1, 2, 3):
        c.wait_log(i, r'raft-host: formed: 3 members')
    main(c)
finally:
    c.stop_all()
    print(f'logs in {work}', flush=True)
