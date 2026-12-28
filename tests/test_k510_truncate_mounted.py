#!/usr/bin/env python3
"""K510 mounted cell: a truncate(2) the server refuses (BUSY, before anything is proposed) ends with EIO at the request's
bound, and a SIGKILL to the blocked caller ends its wait at once while the file keeps moving, after which the mount unmounts.

Three private members (tests/k33_daemons.py, fault build: tests/faults/efsd and efs-fuse). Every member refuses a truncate
with BUSY while the gate file exists (EFS_FAULT_TRUNCATE_BEFORE_FILE: a definite refusal before anything is proposed).
A STALE refusal cannot be forced from a mount (the fault set has no hook for it): the STALE-at-bound errno is traced in
namespace.c (efs_rc_to_errno default -> EIO), and this cell covers the BUSY-at-bound errno on the mounted path.

Arm A (errno at the bound, unmoved file): truncate(2) on a refused file returns EIO, after about the request's bound
(30 s), not at once and not after a longer wait. The file is unchanged.
Arm B (kill -9 while the file moves): a second writer appends to the file on mount 2 while a child process's truncate(2) on
mount 1 waits on the refusal; SIGKILL to the child returns it within 2 s; the appends go on; mount 1 then unmounts
(fusermount3 -u) and its efs-fuse exits.
Arm C (SIGUSR1 with a handler, file moving): the blocked truncate goes on, no EINTR and no EIO; once the writer pauses and
the refusal is lifted, truncate returns 0 and the file is empty.
Arms D and E (SIGINT and SIGTERM with the default action, plain kill, file moving, the caller has a second, idle thread):
the caller dies within 2 s, by the signal, and fusermount3 -u then works.
Arm F (D64, progress past the bound): the file moves through a truncate wait of more than 30 s; the refusal is lifted
after the writer pauses, and the truncate returns 0 with the file empty.
Exit 0 on pass; NOTRUN is 77 (no fuse, no fault build).
"""
import errno, os, re, signal, subprocess, sys, tempfile, threading, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import k33_daemons as k

ROOT = Path(__file__).resolve().parents[1]
BOUND_S = 30
KILL_S = 2.0
CHILD = (
    "import os,signal,sys,threading,time\n"
    "sig = getattr(signal, sys.argv[2])\n"
    "signal.signal(sig, signal.SIG_DFL if sys.argv[3] == 'dfl' else (lambda s, f: None))\n"
    "threading.Thread(target=time.sleep, args=(600,), daemon=True).start()\n"
    "os.truncate(sys.argv[1], 0)\n"
)


def appender(path, stop, writes):
    fd = os.open(path, os.O_WRONLY | os.O_APPEND)
    try:
        while not stop.is_set():
            os.write(fd, b'B' * 4096)
            writes[0] += 1
            time.sleep(0.02)
    finally:
        os.close(fd)


def main():
    if not k.fuse_ok() or not (ROOT / 'tests/faults/efsd').exists():
        print('NOTRUN: needs FUSE and the fault build (tests/faults/efsd, efs-fuse)')
        return 77
    work = Path(tempfile.mkdtemp(prefix='efs-k510-mounted-', dir=os.environ.get('TMPDIR')))
    env = {n: v for n, v in os.environ.items() if not n.startswith('EFS_FAULT_')}
    env['EFS_TRANSPORT'] = 'tcp'
    refuse = work / 'refuse'
    c = k.Cluster(work, 'c', [1, 2, 3], env)
    m1 = m2 = None
    try:
        gate = {'EFS_FAULT_TRUNCATE_BEFORE_FILE': str(refuse)}
        c.start(1, extra_env=gate)
        c.start(2, join=1, extra_env=gate)
        c.start(3, join=1, extra_env=gate)
        c.wait_members([1, 2, 3], 3)
        m1 = k.Mount(c, 1, 'one')
        m2 = k.Mount(c, 2, 'two')
        f = m1.path / 'f'
        f.write_bytes(b'A' * 65536)
        refuse.write_text('1')

        # Arm A: refused at once, every time: EIO at the bound, the file unchanged.
        t0 = time.monotonic()
        try:
            os.truncate(f, 0)
            raise AssertionError('truncate of a refused file returned success')
        except OSError as e:
            took = time.monotonic() - t0
            print(f'arm A: truncate of a refused, unmoved file: errno {errno.errorcode.get(e.errno, e.errno)} after {took:.1f} s', flush=True)
            assert e.errno == errno.EIO, f'errno {e.errno}, want EIO'
            assert took >= BOUND_S - 5, f'EIO after {took:.1f} s: the bound (about {BOUND_S} s) was not waited'
            assert took <= BOUND_S + 10, f'EIO after {took:.1f} s: waited well past the bound'
        assert f.stat().st_size == 65536, 'a refused truncate changed the file'

        # Arm B: a moving file, a blocked truncate caller, SIGKILL to the caller.
        stop = threading.Event()
        writes = [0]
        w = threading.Thread(target=appender, args=(m2.path / 'f', stop, writes), daemon=True)
        w.start()
        child = subprocess.Popen([sys.executable, '-c', 'import os,sys; os.truncate(sys.argv[1], 0)', str(m1.path / 'f')])
        time.sleep(3)
        assert child.poll() is None, 'the truncate returned before the kill (the refusal did not hold it)'
        before = writes[0]
        time.sleep(1)
        moved = writes[0] > before
        t_kill = time.monotonic()
        child.send_signal(signal.SIGKILL)
        child.wait(timeout=KILL_S + 3)
        ended = time.monotonic() - t_kill
        print(f'arm B: SIGKILL to the blocked truncate caller, file moving={moved}: waiter ended {ended:.2f} s after the kill', flush=True)
        assert ended <= KILL_S, f'the killed caller ended {ended:.2f} s after the kill (bound {KILL_S} s)'
        assert moved, 'the file did not move while the caller waited (no writer progress)'
        stop.set()
        w.join(timeout=10)
        # unmount after the kill: fusermount3 -u ends, and efs-fuse exits
        m1.close()
        assert not m1.mounted(), 'mount 1 still mounted after fusermount3 -u'
        print('arm B: mount 1 unmounted after the kill', flush=True)
        m1 = None
        print('K510 mounted cell: EIO at the bound for a refused, unmoved file; a killed caller ends within 2 s while the file moves; the mount unmounts PASS', flush=True)

        # Arm C: SIGUSR1 handled, the file moving. The truncate goes on: no EINTR, no EIO. Lifting the refusal once the
        # writer has paused makes it return 0, with the file empty.
        m1 = k.Mount(c, 1, 'one-c')
        refuse.write_text('1')
        stop = threading.Event(); writes = [0]
        w = threading.Thread(target=appender, args=(m2.path / 'f', stop, writes), daemon=True); w.start()
        err = work / 'arm-c.err'
        with open(err, 'w') as ef:
            child = subprocess.Popen([sys.executable, '-c', CHILD, str(m1.path / 'f'), 'SIGUSR1', 'handled'], stderr=ef)
            time.sleep(3)
            assert child.poll() is None, 'the blocked truncate returned before the signal'
            before = writes[0]
            child.send_signal(signal.SIGUSR1)
            time.sleep(2)
            assert child.poll() is None, 'a handled SIGUSR1 ended the truncate (EINTR or EIO)'
            assert writes[0] > before, 'the file did not move while the signal was handled'
            stop.set(); w.join(timeout=10)
            time.sleep(2)
            refuse.unlink()
            t_lift = time.monotonic()
            rc = child.wait(timeout=BOUND_S + 10)
        assert rc == 0, f'truncate after a handled SIGUSR1 exited {rc}: {err.read_text()[-300:]}'
        assert err.read_text() == '', f'stderr: {err.read_text()[-300:]}'
        assert m1.path.joinpath('f').stat().st_size == 0, 'the truncate did not empty the file'
        print(f'arm C: SIGUSR1 handled while the file moved: truncate went on, returned 0 {time.monotonic() - t_lift:.2f} s after the refusal was lifted', flush=True)
        m1.close(); assert not m1.mounted(); m1 = None
        refuse.write_text('1')

        # Arms D and E: SIGINT and SIGTERM with the default action, plain kill, file moving, caller with a second thread.
        for name, signum in (('SIGINT', signal.SIGINT), ('SIGTERM', signal.SIGTERM)):
            m1 = k.Mount(c, 1, 'one-' + name.lower())
            stop = threading.Event(); writes = [0]
            w = threading.Thread(target=appender, args=(m2.path / 'f', stop, writes), daemon=True); w.start()
            child = subprocess.Popen([sys.executable, '-c', CHILD, str(m1.path / 'f'), name, 'dfl'])
            time.sleep(3)
            assert child.poll() is None, f'{name}: the blocked truncate returned before the signal'
            before = writes[0]
            time.sleep(1)
            moved = writes[0] > before
            t_kill = time.monotonic()
            child.send_signal(signum)
            child.wait(timeout=KILL_S + 3)
            ended = time.monotonic() - t_kill
            stop.set(); w.join(timeout=10)
            print(f'arm {name[3:]}: plain {name} to the caller with a second thread, file moving={moved}: caller ended {ended:.2f} s after the signal (returncode {child.returncode})', flush=True)
            assert child.returncode == -signum, f'{name}: returncode {child.returncode}, want {-signum}'
            assert ended <= KILL_S, f'{name}: the caller ended {ended:.2f} s after the signal (bound {KILL_S} s)'
            assert moved, f'{name}: the file did not move while the caller waited'
            m1.close()
            assert not m1.mounted(), f'{name}: mount 1 still mounted after fusermount3 -u'
            print(f'arm {name[3:]}: mount 1 unmounted after the signal', flush=True)
            m1 = None
        # Arm F: progress beyond the bound (D64). The file moves through a wait of more than 30 s; the refusal is
        # lifted after the writer has paused, and the truncate returns 0 with the file empty.
        m1 = k.Mount(c, 1, 'one-f')
        refuse.write_text('1')
        stop = threading.Event(); writes = [0]
        w = threading.Thread(target=appender, args=(m2.path / 'f', stop, writes), daemon=True); w.start()
        err = work / 'arm-f.err'
        with open(err, 'w') as ef:
            t_start = time.monotonic()
            child = subprocess.Popen([sys.executable, '-c', 'import os,sys; os.truncate(sys.argv[1], 0)',
                                      str(m1.path / 'f')], stderr=ef)
            time.sleep(BOUND_S + 5)
            assert child.poll() is None, 'arm F: the truncate returned before the refusal was lifted'
            before = writes[0]
            time.sleep(1)
            moved = writes[0] > before
            stop.set(); w.join(timeout=10)
            time.sleep(2)
            refuse.unlink()
            rc = child.wait(timeout=BOUND_S + 10)
            took = time.monotonic() - t_start
        assert moved, 'arm F: the file did not move during the wait beyond the bound'
        assert rc == 0, f'arm F: truncate exited {rc}: {err.read_text()[-300:]}'
        assert took > BOUND_S, f'arm F: truncate returned after {took:.1f} s, want more than {BOUND_S} s'
        assert err.read_text() == '', f'arm F: stderr: {err.read_text()[-300:]}'
        assert m1.path.joinpath('f').stat().st_size == 0, 'arm F: the truncate did not empty the file'
        print(f'arm F: file moving through a wait of {took:.1f} s (past the {BOUND_S} s bound): truncate returned 0 PASS', flush=True)
        m1.close(); assert not m1.mounted(); m1 = None

        refuse.unlink(missing_ok=True)
        print('K510 mounted cell, signals: SIGUSR1 handled goes on and returns 0; plain SIGINT and SIGTERM end the caller within 2 s and the mount unmounts PASS', flush=True)

        # No refusal from here. Arms G to I hold members with SIGSTOP (their pid from the cluster) and resume them with SIGCONT.
        def child_truncate(path):
            return subprocess.Popen([sys.executable, '-c', 'import os,sys; os.truncate(sys.argv[1], 0)', str(path)],
                                    stderr=subprocess.PIPE, text=True)

        def fresh_file(mount, name, fill):
            f = mount.path / name
            f.write_bytes(fill * 65536)
            return f

        # Arm G: one member's reply is held (stopped). Two of three answer: the truncate returns 0 with the file empty.
        m1 = k.Mount(c, 1, 'one-g')
        f = fresh_file(m1, 'g', b'G')
        held = 3
        os.kill(c.procs[held].pid, signal.SIGSTOP)
        t0 = time.monotonic()
        try:
            os.truncate(f, 0)
        finally:
            os.kill(c.procs[held].pid, signal.SIGCONT)
        took = time.monotonic() - t0
        assert took <= BOUND_S, f'arm G: one held member took the truncate {took:.1f} s (want under the bound)'
        assert f.stat().st_size == 0, 'arm G: the truncate did not empty the file'
        print(f'arm G: one member held (stopped) during truncate: returned 0 after {took:.1f} s, file empty PASS', flush=True)
        m1.close(); assert not m1.mounted(); m1 = None

        # Arm H: every member is held for 10 s while the truncate waits; the caller returns 0 once they resume, one effect.
        m1 = k.Mount(c, 1, 'one-h')
        f = fresh_file(m1, 'h', b'H')
        ids = sorted(c.procs)
        for i in ids:
            os.kill(c.procs[i].pid, signal.SIGSTOP)
        child = child_truncate(f)
        t_hold = time.monotonic()
        time.sleep(10)
        assert child.poll() is None, 'arm H: the truncate returned while every member was held'
        for i in ids:
            os.kill(c.procs[i].pid, signal.SIGCONT)
        rc = child.wait(timeout=BOUND_S + 10)
        took = time.monotonic() - t_hold
        assert rc == 0, f'arm H: truncate exited {rc}: {child.stderr.read()[-300:]}'
        assert f.stat().st_size == 0, 'arm H: the truncate did not empty the file'
        print(f'arm H: every member held 10 s during truncate: returned 0 {took:.1f} s after the hold began, file empty PASS', flush=True)
        m1.close(); assert not m1.mounted(); m1 = None

        # Arm I: the leader of group 0 is stopped BEFORE the truncate starts, so the truncate waits while the other members
        # elect a new leader for group 0. The caller returns 0; the new leader is read from another member while it waits.
        m1 = k.Mount(c, 1, 'one-i')
        f = fresh_file(m1, 'i', b'I')
        old = c.leader_placement(1)[0]
        old_idx = next(i for i in ids if c.node_id(i) == old)
        other = next(i for i in ids if i != old_idx)
        os.kill(c.procs[old_idx].pid, signal.SIGSTOP)
        child = child_truncate(f)
        new = None
        try:
            end = time.monotonic() + BOUND_S + 20
            while time.monotonic() < end and child.poll() is None:
                _rc, out = k.mgmt(c.env, 'status', c.ep(other))
                for nid, rest in re.findall(r'^\s+node (\d+): leads (.*)$', out, re.M):
                    if re.search(r'group 0 \(term', rest) and int(nid) != old:
                        new = int(nid)
                if new is not None:
                    break
                time.sleep(1)
            rc = child.wait(timeout=BOUND_S + 20)
        finally:
            os.kill(c.procs[old_idx].pid, signal.SIGCONT)
        assert new is not None, f'arm I: no new leader for group 0 while node {old} was stopped'
        assert rc == 0, f'arm I: truncate exited {rc}: {child.stderr.read()[-300:]}'
        assert f.stat().st_size == 0, 'arm I: the truncate did not empty the file'
        print(f'arm I: leader node {old} stopped before truncate: group 0 led by node {new} while it waited; truncate returned 0 PASS', flush=True)
        m1.close(); assert not m1.mounted(); m1 = None
        return 0
    finally:
        for i, p in list(c.procs.items()):
            try:
                os.kill(p.pid, signal.SIGCONT)
            except OSError:
                pass
        if m2 is not None:
            m2.close()
        if m1 is not None:
            m1.close()
        c.stop_all()


if __name__ == '__main__':
    sys.exit(main())
