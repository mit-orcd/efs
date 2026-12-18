#!/usr/bin/env python3
"""K121 step 4 / K126: is a directory operation whose caller got an error applied later over newer acknowledged data?

Wired in test-long since K126 (UNLINK and RENAME name the victim they destroy; the late copy is refused). Exit 1 on RESULT A.
Up to three attempts (a fresh cluster each) are made when the order was not produced: exit 0 only on RESULT B of an attempt
that produced it, 1 on RESULT A of any attempt, 3 when none produced it.
Optional second argument `single`: no member is stopped (K126 phase 1, question e: is one stuck request enough? It is not:
the repeats succeed on another member and the caller gets its answer, so that run asserts NOTRUN-ORDER and fails by design).
Three loopback daemons (tests/k33_daemons.py, the EFS_FAULTS efsd), one mount on node 1, leaders on node 3. Argument:
  Node 3 (holding) and node 2 are stopped (SIGSTOP) until the call returns, so its repeats cannot be answered (as the
  `stopped` mode of test_k121_late_truncate.py).
  unlink : f holds 200000 bytes. unlink(f) is held on node 3 (EFS_FAULT_HOLD_REQUEST_FILE), fails at the caller's own deadline.
           The application then appends 60000 bytes to f through the same mount and closes. The held copy is released.
  rename : s holds 'S', f holds 200000 bytes. rename(s, f) (over the existing target) is held and fails. The application
           writes 60000 bytes at the end of f and closes. The held copy is released.
  unlink-link: as unlink, but f has a second hard link g (link count 2). Codex review-2466/574: the guard returns OK for an
           unchanged link count above one before it checks revision and size, so the late unlink may still remove the NAME f
           while g keeps the data. POSIX: a failed unlink leaves the name; after the append f and g are one inode, link count 2,
           260000 bytes. Not in the Makefile yet; red on devel is the finding, not a regression.
RESULT B: the late copy changed nothing (f is there with its 260000 bytes; for rename s is still there too).
RESULT A: the late copy was applied (f is gone, or f was replaced by s): acknowledged data is lost. Exit 1 on A.

Strict exit (Codex 501), POSIX terms. unlink(f) / rename(s, f): the caller's call returns EBUSY at its own deadline (the
call failed; POSIX leaves a failed unlink/rename without effect, and Linux on xfs applies it exactly once or not at all).
The application then write()s 60000 bytes, fsync()s (must return 0: the write is ACKNOWLEDGED and durable, not only closed)
and close()s (0). Qualified ordering: the late copy counts only if the member logged its dispatch (handled and answered)
AFTER that fsync() returned; any other order, an error other than EBUSY at the first call, a failed append/fsync/close,
or a missing FUSE is a FAIL (exit 3 or 1), never a pass (an EBUSY unlink or rename that took effect before the application wrote is
the documented 'order not produced' case: attempt again, exit 3 after three). Durable fresh read: a mount made after the dispatch reads f with
the exact 260000 bytes, st_size 260000, and (rename) s holding b'S'. Exit 0 only on RESULT B of an attempt with that order."""
import errno, os, signal, subprocess, sys, tempfile, threading, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import k33_daemons as k  # noqa: E402

root = Path(__file__).resolve().parents[1]
HOLD_NODE, MOUNT_NODE = 3, 1
MODE = sys.argv[1] if len(sys.argv) > 1 else 'unlink'
assert MODE in ('unlink', 'rename', 'unlink-link', 'unlink-solo'), MODE
OP = 'rename' if MODE == 'rename' else 'unlink'   # unlink-link: the same unlink of a file that has a second hard link; unlink-solo: the same with nlink 1 (no link() step)
SINGLE = len(sys.argv) > 2 and sys.argv[2] == 'single'   # K126 phase 1 (e): no member is stopped, only the first copy is held


def msg_type(work):
    src = work / 'ty.c'
    src.write_text('#include <stdio.h>\n#include "efs/protocol.h"\nint main(void){printf("%u",(unsigned)'
                   + ('EFS_MSG_INODE_UNLINK' if OP == 'unlink' else 'EFS_MSG_INODE_RENAME_AT') + ');return 0;}\n')
    subprocess.run(['cc', '-std=gnu11', '-I' + str(root / 'include'), str(src), '-o', str(work / 'ty')], check=True)
    return subprocess.run([str(work / 'ty')], check=True, capture_output=True, text=True).stdout.strip()


def attempt(n):
    if not k.fuse_ok():
        print('NOTRUN: needs FUSE (fusermount3 and /dev/fuse): not a pass, exit 3')
        return 3
    work = Path(tempfile.mkdtemp(prefix='efs-k121d-', dir=os.environ.get('TMPDIR')))
    typ = msg_type(work)
    hold, fifo = work / 'hold', work / 'release'
    os.mkfifo(fifo)
    env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
    env['EFS_TRANSPORT'] = 'tcp'
    env['EFS_RAFT_DBG'] = '1'
    c = k.Cluster(work, 'c', (1, 2, 3), env)
    res = None
    try:
        for i in (1, 2, 3):
            c.start(i, join=None if i == 1 else 1,
                    extra_env={'EFS_FAULT_HOLD_REQUEST_FILE': str(hold)} if i == HOLD_NODE else None)
        c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
        k.place_leaders(c, HOLD_NODE, groups=(0, 2), timeout=15)
        m = k.Mount(c, MOUNT_NODE, 'mnt')
        d = m.path / 'd'
        d.mkdir()
        f, s = d / 'f', d / 's'
        f.write_bytes(b'A' * 200000)
        if MODE == 'rename':
            s.write_bytes(b'S')
        g = d / 'g'
        if MODE == 'unlink-link':
            os.link(f, g)   # the victim's link count is 2 and stays 2 until the late unlink applies
        hold.write_text(f'{typ} -1 0 {fifo}\n')
        r = {}

        def body():
            t0 = time.monotonic()
            try:
                os.unlink(f) if OP == 'unlink' else os.rename(s, f)
                r['value'] = 'ok'
            except OSError as e:
                r['error'] = repr(e)
                r['errno'] = e.errno
            r['seconds'] = time.monotonic() - t0
        t = threading.Thread(target=body)
        t.start()
        c.wait_log(HOLD_NODE, r'EFS_FAULT_HOLD_REQUEST_FILE holds type=')
        # the repeats must fail too (a healthy member answers the repeat and the caller gets its answer):
        # node 3 (holding) and node 2 are stopped until the caller's own deadline passes
        if not SINGLE:
            c.procs[HOLD_NODE].send_signal(signal.SIGSTOP)
            c.procs[2].send_signal(signal.SIGSTOP)
        try:
            t.join(timeout=120 * k.SLOW)
            assert not t.is_alive(), 'the operation did not return'
        finally:
            if not SINGLE:
                c.procs[2].send_signal(signal.SIGCONT)
                c.procs[HOLD_NODE].send_signal(signal.SIGCONT)
        k.place_leaders(c, HOLD_NODE, groups=(0, 2), timeout=60)
        print(f'step 3: {MODE} returned {r}', flush=True)
        if 'error' not in r:
            print(f'NOTRUN-ORDER: the operation succeeded ({r})', flush=True)
            return 2
        if r['errno'] != errno.EBUSY:
            print(f'FAIL: the failed {MODE} did not return EBUSY at its deadline: {r}', flush=True)
            return 1
        want = b'A' * 200000 + b'Z' * 60000
        try:
            fd2 = os.open(f, os.O_WRONLY | os.O_APPEND)
            try:
                put = os.write(fd2, b'Z' * 60000)
                assert put == 60000, f'short write {put}'
                os.fsync(fd2)   # acknowledged and durable before the late copy is released
            finally:
                os.close(fd2)
            now = f.read_bytes()
        except (OSError, AssertionError) as e:
            if isinstance(e, FileNotFoundError):   # the caller's own repeat applied the operation first: not the order under test
                print(f'NOTRUN-ORDER: {MODE} returned EBUSY but took effect before the application wrote ({e!r})', flush=True)
                return 2
            print(f'FAIL step 4: the application write/fsync/close failed: {e!r}', flush=True)
            return 1
        print(f'step 4: 60000 bytes appended and closed; file now {None if now is None else len(now)} bytes, '
              f'reads back whole: {now == want}', flush=True)
        if now != want:   # the operation was already applied (or the append failed): not the order under test
            print('NOTRUN-ORDER: the file did not hold the appended bytes before the release', flush=True)
            return 2
        fd = os.open(fifo, os.O_WRONLY)
        os.close(fd)
        c.wait_log(HOLD_NODE, r'EFS_FAULT_HOLD_REQUEST_FILE dispatched type=')
        m2 = k.Mount(c, MOUNT_NODE, 'fresh')
        q, qs = m2.path / 'd' / 'f', m2.path / 'd' / 's'
        exists = q.exists()
        got = q.read_bytes() if exists else None
        size = q.stat().st_size if exists else None
        if got == want and size != len(want):
            print(f'FAIL step 6: st_size {size} differs from the bytes read ({None if got is None else len(got)})', flush=True)
            return 1
        print(f'step 6: f exists: {exists}; bytes equal: {got == want}; s exists: {qs.exists()}', flush=True)
        linked = True
        if MODE == 'unlink-link':
            qg = m2.path / 'd' / 'g'
            linked = (exists and qg.exists() and q.stat().st_nlink == 2 and qg.stat().st_nlink == 2
                      and os.path.samestat(q.stat(), qg.stat()) and qg.read_bytes() == want)
            gb = qg.read_bytes() if qg.exists() else None
            print(f'step 6: g exists: {qg.exists()}, g size {None if gb is None else len(gb)}, g bytes equal {gb == want}, '
                  f'g nlink {qg.stat().st_nlink if qg.exists() else None}, f exists {exists}; f and g one inode with '
                  f'2 links and the bytes: {linked}', flush=True)
        res = 'B' if got == want and linked and (MODE != 'rename' or (qs.exists() and qs.read_bytes() == b'S')) else 'A'
        what = {'B': '(late copy changed nothing)', 'A': '(late copy APPLIED: acknowledged data lost)'}[res]
        if MODE == 'unlink-link' and res == 'A':
            what = '(name removed after a failed unlink and a later acknowledged write; data kept under the other link)'
        print(f'K121 {MODE}: RESULT {res} ' + what, flush=True)
    finally:
        try:
            fd = os.open(fifo, os.O_WRONLY | os.O_NONBLOCK)
            os.close(fd)
        except OSError:
            pass
        c.stop_all()
        if res != 'A' and not os.environ.get('K121_KEEP'):
            subprocess.run(['rm', '-rf', str(work)])
        else:
            print(f'kept {work}', flush=True)
    return 0 if res == 'B' else 1


def main():
    """The order is produced by timing (the stopped members resume while the caller's own repeat is in flight): an attempt
    that did not produce it is set up again from a fresh cluster, three attempts in all. RESULT A on any attempt fails."""
    for n in (1, 2, 3):
        rc = attempt(n)
        if rc in (0, 1):
            return rc
        print(f'attempt {n} of 3 did not produce the order', flush=True)
    print('FAIL: no attempt of 3 produced the order (the call returned an error after its effect each time); not a pass', flush=True)
    return 3


if __name__ == '__main__':
    sys.exit(main())
