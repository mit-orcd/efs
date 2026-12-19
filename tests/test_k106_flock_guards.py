#!/usr/bin/env python3
"""GUARD (not a gate): blocking flock(LOCK_EX) wait across a member hang, three arms (one run each).
Holder A (node 1) and waiter B (node 2). B's flock(LOCK_EX) blocks in the main thread from +5 s. Member STOP (3, leader of
groups 0 and 2) gets SIGSTOP at +5 s and SIGCONT at +45 s. Arms:
  1 release: A unlocks at +20 s (during the hang).   Expect: B granted before the resume (other members elect and grant), no EIO.
  2 kill:    A's process (a child holding the lock) is SIGKILLed at +20 s.   Expect: B granted before the resume, no EIO.
  3 sigint:  SIGINT to B's blocked thread at +20 s.   Expect: flock() returns EINTR promptly after the signal (the cancel
             is routed like the unlock: node verdict ~6 s plus an election), before the resume at +45 s.
Records the return of B's flock (granted or errno) and the times relative to the waiter's start (+5 s from run start).
usage: test_k106_flock_guards.py ARM"""
import fcntl, os, signal, sys, tempfile, threading, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import k33_daemons as k  # noqa: E402

STOP = 3
BASE, RELEASE, RESUME, END = 5, 20, 45, 60


class Intr(Exception):
    pass


WAITING = [False]
SIG_T = [None]


def on_sigint(signum, frame):
    SIG_T[0] = time.monotonic()
    if WAITING[0]:  # raise only inside the blocked flock: otherwise PEP 475 would retry the call
        raise Intr('SIGINT')


def main():
    arm = int(sys.argv[1])
    if not k.fuse_ok():
        print('NOTRUN: needs FUSE'); return 77
    work = Path(tempfile.mkdtemp(prefix='efs-k106g-', dir=os.environ.get('TMPDIR')))
    env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
    env.setdefault('EFS_TRANSPORT', 'tcp')
    c = k.Cluster(work, 'c', (1, 2, 3), env)
    signal.signal(signal.SIGINT, on_sigint)
    child = None
    try:
        for i in (1, 2, 3):
            c.start(i, join=None if i == 1 else 1, quota=os.environ.get('K106_QUOTA', '4G'))
        c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
        k.place_leaders(c, STOP, groups=(0, 2), timeout=15)
        ma = k.Mount(c, 1, 'holder')
        mb = k.Mount(c, 2, 'waiter')
        fa = os.open(ma.path / 'lockfile', os.O_RDWR | os.O_CREAT, 0o644)
        if arm == 2:
            child = os.fork()
            if child == 0:
                cf = os.open(ma.path / 'lockfile', os.O_RDWR)
                fcntl.flock(cf, fcntl.LOCK_EX)
                time.sleep(3600)
                os._exit(0)
            time.sleep(1.0)  # the child takes its lock before the waiter starts
        else:
            fcntl.flock(fa, fcntl.LOCK_EX)
        fb = os.open(mb.path / 'lockfile', os.O_RDWR)
        t0 = time.monotonic()

        def events():
            time.sleep(BASE)
            c.procs[STOP].send_signal(signal.SIGSTOP)
            t_stop = time.monotonic() - t0
            time.sleep(RELEASE - BASE)
            t_ev = time.monotonic()
            if arm == 1:
                fcntl.flock(fa, fcntl.LOCK_UN)
            elif arm == 2:
                os.kill(child, signal.SIGKILL)
            else:
                signal.pthread_kill(threading.main_thread().ident, signal.SIGINT)
            ev['t'] = t_ev - t0
            time.sleep(RESUME - RELEASE)
            c.procs[STOP].send_signal(signal.SIGCONT)
            ev['stop'] = t_stop
        ev = {}
        th = threading.Thread(target=events)
        th.start()
        t_wait = time.monotonic()
        result = 'granted'
        WAITING[0] = True
        try:
            fcntl.flock(fb, fcntl.LOCK_EX)
        except Intr:
            WAITING[0] = False
            result = 'EINTR (SIGINT handler)'
        except OSError as e:
            WAITING[0] = False
            result = 'errno %s (%s)' % (e.errno, os.strerror(e.errno))
        WAITING[0] = False
        t_ret = time.monotonic() - t0
        print('arm %d: flock returned %s at +%.2f s; SIGINT handler ran at %s' % (
            arm, result, t_ret, ('+%.2f s' % (SIG_T[0] - t0)) if SIG_T[0] else 'never'), flush=True)
        th.join()
        print('arm %d: waiter %s at +%.2f s; wait began +%.2f s; SIGSTOP +%.2f s; event +%.2f s; resume +%.1f s' % (
            arm, result, t_ret, t_wait - t0, ev['stop'], ev['t'], RESUME), flush=True)
        if arm == 3 and SIG_T[0]:
            print('arm 3: SIGINT to return %.2f s' % (t_ret - (SIG_T[0] - t0)), flush=True)
        if arm == 1 or arm == 2:
            print('arm %d: after the event, grant to return %.2f s' % (arm, t_ret - ev['t']), flush=True)
        # the release is not lost: a fresh descriptor on B gets the lock once the waiter's own descriptor closes
        os.close(fb)
        fc = os.open(mb.path / 'lockfile', os.O_RDWR)
        try:
            fcntl.flock(fc, fcntl.LOCK_EX | fcntl.LOCK_NB)
            print('after: B fresh flock granted', flush=True)
        except OSError as e:
            print('after: B fresh flock errno %s' % e.errno, flush=True)
        os.close(fc)
        if arm != 3 and fa is not None:
            try:
                os.close(fa)
            except OSError:
                pass
        ok = (arm == 1 or arm == 2) and result == 'granted' and t_ret < RESUME + 1
        if arm == 3:
            ok = result.startswith('EINTR') and SIG_T[0] is not None and (t_ret - (SIG_T[0] - t0)) < 15
        print('K106 guard arm %d %s' % (arm, 'PASS' if ok else 'FAIL'), flush=True)
        return 0 if ok else 1
    finally:
        if child:
            try:
                os.kill(child, signal.SIGKILL)
            except OSError:
                pass
        c.stop_all()


if __name__ == '__main__':
    sys.exit(main())
