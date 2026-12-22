#!/usr/bin/env python3
"""K431 mounted cell: a mount whose session an operator fenced, with a writer idle but holding an open file with unstored
bytes, is stopped by `client.sh stop --force-discard` (the documented route).

POSIX/ops terms. Three private members, one mount, a writer that write()s 4 MiB and keeps the file open (no fsync, no
close, then idle). `efs-mgmt raft-session fence <uuid>` fences the mount's session. `scripts/client.sh stop MNT` is refused
(rc 1, "in use by"). `scripts/client.sh stop --force-discard MNT` must exit 0 within BOUND_S = 10 s (the 30 s no-progress line
stays the failure report); the client log must carry both data-loss lines ("force-discard REPORT" and "mount session fenced;
the unstored writes are discarded"), the revoke must return rc 0, the client pid must be gone, a write() on the still open fd
must return ENOTCONN, and once the fd is closed the mount point is no longer a fuse mount.
Recorded, not asserted: what a write in flight at the abort returns (a thread writes 4 KiB in a loop through the stop) and
what close() returns.
Red on devel (Grok, K431; here with the fd open): the forced stop prints "client stop stalled ... no progress for 30 s",
exits 1 and only SIGTERM ends the client. `--record` prints the REC lines and exits 0; `--close-first` closes the writer
before the stops (the control that always passed). `--no-writer` leaves out the second descriptor that writes through the abort,
so the FUSE loop is idle when the stop is sent (same assertions as the default run). `--unfenced` skips the fence and the
in-flight writer: the forced stop must end within the bound, print "force-discard REPORT", and the client must be gone; its exit
code is printed (REC) and asserted to be UNFENCED_RC, and a remount must read the 4 MiB back byte for byte. NOTRUN is 77."""
import errno, os, re, shutil, signal, subprocess, sys, tempfile, threading, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import k33_daemons as k

ROOT = Path(__file__).resolve().parents[1]
BOUND_S = 10
UNFENCED_RC = 0   # recorded: no fence, unstored data, force-discard
RECORD = '--record' in sys.argv
CLOSE_FIRST = '--close-first' in sys.argv
NO_FENCE = '--no-fence' in sys.argv      # record-only: the force stop of a live session, writes in flight
NO_WRITER = '--no-writer' in sys.argv    # asserted: no request in flight when the stop is sent (the idle wake)
UNFENCED = '--unfenced' in sys.argv      # asserted: a live, unfenced session with unstored data, then --force-discard


def run(argv, secs):
    t = time.time()
    try:
        p = subprocess.run(argv, cwd=ROOT, capture_output=True, text=True, timeout=secs, **k.NO_COPY)
        return p.returncode, (p.stdout + p.stderr), time.time() - t
    except subprocess.TimeoutExpired as e:
        return 'TIMEOUT', ((e.stdout or b'') + (e.stderr or b'')).decode(errors='replace') if isinstance(e.stdout, bytes) else str(e.stdout), time.time() - t


def main():
    if os.getuid() == 0 or not k.fuse_ok():
        print('NOTRUN: needs FUSE as non-root')
        return 77
    work = Path(tempfile.mkdtemp(prefix='k431-', dir=os.environ.get('TMPDIR')))
    env = {n: v for n, v in os.environ.items() if not n.startswith('EFS_FAULT_')}
    env.setdefault('EFS_TRANSPORT', 'tcp')
    c = k.Cluster(work, 'c', [1, 2, 3], env)
    bad, fd, m = [], None, None
    try:
        for i in (1, 2, 3):
            c.start(i, join=None if i == 1 else 1, quota='256M')
        c.wait_members((1, 2, 3), 3, timeout=120)
        m = k.Mount(c, 1, 'm')
        m.wait_log(r'session uuid=[0-9a-f]{32}')
        uuid = re.search(r'session uuid=([0-9a-f]{32})', m.text()).group(1)
        fd = os.open(m.path / 'f', os.O_WRONLY | os.O_CREAT, 0o644)
        written = b''
        for _ in range(4):
            chunk = os.urandom(1 << 20)
            assert os.write(fd, chunk) == 1 << 20
            written += chunk
        f2 = None if NO_WRITER or UNFENCED else os.open(m.path / 'g', os.O_WRONLY | os.O_CREAT, 0o644)   # the in-flight writer's descriptor, opened before the fence
        if not NO_FENCE and not UNFENCED:
            rc, out, t = run([str(k.MGMT), 'raft-session', c.ep(1), 'fence', uuid], 120)
            print(f'REC fence rc={rc} {t:.1f}s\n{out.strip()[-400:]}', flush=True)
        if CLOSE_FIRST:    # control: the writer's close() returns what a fenced session gives it
            try:
                os.close(fd)
                print('REC close() returned 0', flush=True)
            except OSError as e:
                print(f'REC close() failed errno {e.errno} ({e.strerror})', flush=True)
            fd = None
        rc, out, t = run(['scripts/client.sh', 'stop', str(m.path)], 120)
        print(f'REC stop rc={rc} {t:.1f}s\n{out.strip()[-600:]}', flush=True)
        if not RECORD and not CLOSE_FIRST and not NO_FENCE and not UNFENCED and (rc != 1 or 'in use by' not in out):
            bad.append(f'plain stop with the file open must be refused (rc 1, in use by): rc {rc}')
        seen, stopping = [], threading.Event()
        def in_flight():       # a second descriptor, writing through the abort; the first stays idle
            try:
                while not stopping.is_set():
                    os.write(f2, b'x' * 4096)
            except OSError as e:
                seen.append(errno.errorcode.get(e.errno, e.errno))
            finally:
                try: os.close(f2)
                except OSError as e: seen.append('close:' + str(errno.errorcode.get(e.errno, e.errno)))
        th = threading.Thread(target=in_flight, daemon=True)
        if f2 is not None:
            th.start()
        rc, out, t = run(['scripts/client.sh', 'stop', '--force-discard', str(m.path)], 180)
        stopping.set()
        if f2 is not None:
            th.join(30)
        print(f'REC stop --force-discard rc={rc} {t:.1f}s\n{out.strip()[-900:]}', flush=True)
        print(f'REC write in flight at the abort: {seen or "no error seen"}', flush=True)
        try:
            m.p.wait(timeout=15)
        except subprocess.TimeoutExpired:
            pass
        alive = m.p.poll() is None
        log = m.text()
        print(f'REC efs-fuse pid {m.p.pid} {"still running" if alive else "exited rc " + str(m.p.returncode)}', flush=True)
        after = None
        if fd is not None:
            try:
                os.write(fd, b'y')
                after = 0
            except OSError as e:
                after = e.errno
            print(f'REC write() after the client ended: {errno.errorcode.get(after, after)}', flush=True)
            try:
                os.close(fd)
                print('REC close() returned 0', flush=True)
            except OSError as e:
                print(f'REC close() failed errno {e.errno} ({errno.errorcode.get(e.errno, e.errno)})', flush=True)
            fd = None
        mounted = m.mounted()
        rep_m = re.search(r'force-discard REPORT pending=(\d+) inflight=(\d+)', log)
        print('REC table: case=%s client.sh rc=%s efs-fuse rc=%s report=%s data-loss-line=%s' % (
            'unfenced-with-data' if UNFENCED else 'fenced-idle' if NO_WRITER else 'fenced-with-writer',
            rc, m.p.returncode, rep_m.group(0) if rep_m else None, 'UNMOUNT DATA LOSS' in log), flush=True)
        if UNFENCED:
            print(f'REC unfenced force-discard: rc={rc} in {t:.1f}s', flush=True)
            if not isinstance(t, float) or t > BOUND_S:
                bad.append(f'unfenced forced stop: rc {rc}, {t:.1f}s (bound {BOUND_S} s)')
            if 'force-discard REPORT' not in log:
                bad.append('client log lacks "force-discard REPORT"')
            if alive:
                bad.append('the client pid is still running')
            if rc != UNFENCED_RC:
                bad.append(f'unfenced forced stop exit code {rc}, expected {UNFENCED_RC}')
            # nothing was discarded: a new mount reads the 4 MiB back byte for byte
            m2 = k.Mount(c, 1, 'm2')
            try:
                got = (m2.path / 'f').read_bytes()
            except OSError as e:
                got = f'read failed: {e}'
            same = got == written
            print(f'REC remount read-back: {len(got)} bytes, identical to what was written: {same}', flush=True)
            if not same:
                bad.append('the unfenced force-discard lost data: the remounted file differs from what was written')
        elif not RECORD and not CLOSE_FIRST and not NO_FENCE:
            if rc != 0 or not isinstance(t, float) or t > BOUND_S:
                bad.append(f'forced stop: rc {rc}, {t:.1f}s (bound {BOUND_S} s)')
            if NO_WRITER:       # idle: nothing pending, nothing lost, and no loss line to require
                if 'UNMOUNT DATA LOSS' in log or not (rep_m and rep_m.group(1) == '0'):
                    bad.append('idle forced stop: want REPORT pending=0 and no UNMOUNT DATA LOSS line')
            for line in (('force-discard REPORT',) if NO_WRITER else ('force-discard REPORT', 'mount session fenced; the unstored writes are discarded')):
                if line not in log:
                    bad.append(f'client log lacks "{line}"')
            if not re.search(r'session revoked at unmount: .* rc=0 ', log):
                bad.append('the revoke did not return rc 0')
            if alive:
                bad.append('the client pid is still running')
            if after != errno.ENOTCONN:
                bad.append(f'write() after the client ended returned {errno.errorcode.get(after, after)}, want ENOTCONN')
            if mounted:
                bad.append('the mount point is still a fuse mount after the writer closed')
        if alive:
            m.p.send_signal(signal.SIGTERM)   # the workaround, only to end this fixture
            try:
                m.p.wait(timeout=30)
            except subprocess.TimeoutExpired:
                m.p.kill(); m.p.wait()
    finally:
        if fd is not None:
            try: os.close(fd)
            except OSError: pass
        if m is not None and m in c.mounts:
            c.mounts.remove(m)
        if m is not None and m.mounted():
            subprocess.run([k.tool('fusermount3'), '-u', str(m.path)], **k.NO_COPY)
        c.stop_all()
    for b in bad:
        print('FAIL', b)
    if bad:
        print('kept', work)
    else:
        shutil.rmtree(work, ignore_errors=True)
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main())
