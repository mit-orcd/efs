#!/usr/bin/env python3
"""K441 companion cell: closing a read-only descriptor releases the process's POSIX record locks on the file.

Process P (this test) takes an exclusive record lock (fcntl F_SETLK, bytes 0-1) through an O_RDWR descriptor, opens a second,
O_RDONLY descriptor of the same file and closes it. Process Q (a helper started before the file is opened) then tries F_SETLK on
the same range without waiting. POSIX (close(2)): closing any descriptor of a file releases every lock the process holds on it,
so Q must get the lock at once. Control, before the close: Q's attempt fails (EAGAIN or EACCES), so the lock really is held.
The lock release at a close rides on FUSE_FLUSH (fs/fuse/file.c, fuse_setlk skips an unlock with FL_CLOSE): a client that asks
the kernel for no flush at the close of a read-only descriptor (FOPEN_NOFLUSH) leaves the lock held, and Q's attempt fails: red.
K441_ROUNDS (default 1) rounds. NOTRUN without FUSE.
"""
import atexit, errno, fcntl, json, os, subprocess, sys, tempfile, time
from pathlib import Path
import k33_daemons
from k33_daemons import Cluster, Mount, fuse_ok

if not fuse_ok():
    print('K441 read-only close releases record locks: NOTRUN (FUSE unavailable)')
    raise SystemExit(0)
ROUNDS = int(os.environ.get('K441_ROUNDS', '1'))
_Q = ('import errno,fcntl,json,os,sys\n'
      'for l in sys.stdin:\n'
      '    fd=os.open(l.strip(),os.O_RDWR)\n'
      '    try: fcntl.lockf(fd,fcntl.LOCK_EX|fcntl.LOCK_NB,1,0,0); e=0\n'
      '    except OSError as x: e=x.errno\n'
      '    os.close(fd)\n'
      '    print(json.dumps(e),flush=True)\n')
q = subprocess.Popen([sys.executable, '-c', _Q], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, close_fds=True)
atexit.register(q.stdin.close)
work = Path(tempfile.mkdtemp(prefix='efs-k441l-', dir=os.environ.get('TMPDIR')))
env = {k: v for k, v in os.environ.items() if not k.startswith(('EFS_FAULT_', 'EFS_TEST_'))}
c = Cluster(work, 'k441l', [1, 2, 3], env)
bad = []


def q_try(path):
    q.stdin.write(f'{path}\n')
    q.stdin.flush()
    return json.loads(q.stdout.readline())


def name_of(e):
    return 'got the lock' if not e else errno.errorcode[e]


t0 = time.time()
try:
    c.start(1); c.start(2, join=1); c.start(3, join=1)
    for i in (1, 2, 3):
        c.wait_log(i, r'raft-host: formed: 3 members')
    c.wait_members([1, 2, 3], 3)
    a = Mount(c, 1, 'mnta')
    for k in range(ROUNDS):
        path = a.path / f'lock-{k}'
        fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_EXCL, 0o644)
        ro = -1
        try:
            os.pwrite(fd, b'x' * 4096, 0)
            fcntl.lockf(fd, fcntl.LOCK_EX | fcntl.LOCK_NB, 1, 0, 0)
            before = q_try(path)
            ro = os.open(path, os.O_RDONLY)
            try:
                os.close(ro)
                ce = 0
            except OSError as e:
                ce = e.errno
            ro = -1
            after = q_try(path)
            ok = before in (errno.EAGAIN, errno.EACCES) and ce == 0 and after == 0
            print(f'K441 lock-{k}: Q before the read-only close: {name_of(before)}; read-only close() returned {name_of(ce).replace("got the lock", "0")}; '
                  f'Q after: {name_of(after)}' + ('' if ok else '  <- RED: the record lock was not released by the close'), flush=True)
            if not ok:
                bad.append(k)
        finally:
            for f_ in (fd, ro):
                if f_ >= 0:
                    os.close(f_)
    assert not bad, f'K441 lock release: RED in rounds {bad}'
    print(f'K441 read-only close releases the process record locks, {ROUNDS} rounds: PASS ({time.time() - t0:.1f} s)')
finally:
    c.stop_all()
    if sys.exc_info()[0] is not None:
        print('kept', work)
    else:
        import shutil
        shutil.rmtree(work, ignore_errors=True)
