#!/usr/bin/env python3
"""K589 mounted, the other cuts: one call, its handler stopped while a command of it is held by the other leader.

    python3 scripts/evidence/k589/stop_cut_cell.py OP [odd|even]

OP: unlink link chmod truncate rename-prepare rename-decide setxattr flock flock-wait create create-decide
(open(O_CREAT|O_EXCL) of a new name; created is read by the listing). The second argument is the parity
of the file's inode (even: group 2; odd: group 0). Member 1 leads group 0 and member 3 group 2; both are armed to hold the
forwarded command the OP names (HOLD below). The one that holds it is frozen and the other gets SIGTERM, then the holder
is continued and the copy released. Prints one line: `RESULT <op> <errno> ms=<call> after=<ms after the freeze> made=<yes|
no>`, or `NOTRUN <op>` (exit 77) when no such command was held, which includes a handler that leads the target itself.
Built tree (make all tests/faults/efsd), EFS_STORE_ROOT set to the run's directory on the data volume."""
import os, signal, subprocess, sys, tempfile, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'tests'))
import k33_daemons as k  # noqa: E402

# EFS_MD_CMD_*: PREPARE 5, DECIDE 6, RESOLVE 7, LOCK 12, SETATTR 13, TRUNCATE 15, XATTR 27
HOLD = {'unlink': 7, 'link': 7, 'chmod': 13, 'truncate': 15, 'rename-prepare': 5,   # inside TXN_BATCH: byte 2
        'rename-decide': 6, 'setxattr': 27,
        'flock': 12, 'flock-wait': 12, 'create': 5, 'create-decide': 6}
OP = sys.argv[1]
EVEN = (sys.argv[2] if len(sys.argv) > 2 else 'even') == 'even'
assert OP in HOLD, OP

# Its own process, and it keeps its descriptor (a lock) until told to leave.
CALL = r'''
import errno, fcntl, os, sys, time
op, a, b = sys.argv[1], sys.argv[2], sys.argv[3]
fd = os.open(a, os.O_RDWR) if op.startswith('flock') else None
print('ready', flush=True)
while True:   # one call per 'go' line; 'leave' ends it
    if sys.stdin.readline().strip() != 'go':
        break
    start = time.monotonic()
    try:
        if op == 'unlink': os.unlink(a)
        elif op == 'link': os.link(a, b)
        elif op == 'chmod': os.chmod(a, 0o600)
        elif op == 'truncate': os.truncate(a, 0)
        elif op.startswith('create'): os.close(os.open(b, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644))
        elif op.startswith('rename'): os.rename(a, b)
        elif op == 'setxattr': os.setxattr(a, 'user.k', b'v')
        elif op == 'flock': fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        else: fcntl.flock(fd, fcntl.LOCK_EX)
        got = '0'
    except OSError as e:
        got = errno.errorcode[e.errno]
    print('%s %d' % (got, (time.monotonic() - start) * 1000), flush=True)
'''


def made(f, t):
    if OP == 'unlink':
        return f.name not in os.listdir(f.parent)
    if OP == 'link':
        return t.name in os.listdir(t.parent)
    if OP.startswith('create'):
        return t.name in os.listdir(t.parent)
    if OP.startswith('rename'):
        return t.name in os.listdir(t.parent) and f.name not in os.listdir(f.parent)
    if OP == 'chmod':
        return os.stat(f).st_mode & 0o777 == 0o600
    if OP == 'truncate':
        return os.stat(f).st_size == 0
    if OP == 'setxattr':
        return 'user.k' in os.listxattr(f)
    probe = subprocess.run([sys.executable, '-c', 'import fcntl,os,sys\nfd=os.open(sys.argv[1],os.O_RDWR)\n'
                            'try: fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)\nexcept BlockingIOError: sys.exit(9)', str(f)],
                           timeout=60)
    return probe.returncode == 9


def main():
    work = Path(tempfile.mkdtemp(prefix='efs-k589-', dir=os.environ.get('TMPDIR')))
    env = {key: val for key, val in os.environ.items() if not key.startswith('EFS_FAULT_')}
    env.setdefault('EFS_TRANSPORT', 'tcp')
    gate, fifo = work / 'gate', work / 'held'
    os.mkfifo(fifo)
    c = k.Cluster(work, 'c', [1, 2, 3], env)
    frozen = call = None
    try:
        for n in (1, 2, 3):
            c.start(n, join=None if n == 1 else 1, extra_env={'EFS_FAULT_HOLD_REQUEST_FILE': str(gate)} if n != 2 else None)
        c.wait_members([1, 2, 3], 3)
        k.place_leaders(c, 1, groups=(0,))
        k.place_leaders(c, 3, groups=(2,))
        m = k.Mount(c, 2, 'w', env=env)
        for i in range(64):   # a directory of group 2: a file made in it has an even inode, one in the root an odd one
            d = m.path / f'd{i}'
            os.mkdir(d)
            if not os.stat(d).st_ino & 1:
                break
        f = (d if EVEN else m.path) / 'f'
        t = (m.path if EVEN else d) / 'g'   # link and rename cross to the other directory's group
        f.write_bytes(b'x' * 4096)
        if bool(os.stat(f).st_ino & 1) == EVEN:
            print(f'NOTRUN {OP}: no file inode of that parity')
            return 77
        if OP == 'unlink':   # its name moves to the other group, so the unlink is a transaction of two
            f = f.rename(t.parent / 'f')
        os.chmod(f, 0o644)
        call = subprocess.Popen([sys.executable, '-c', CALL, OP, str(f), str(t)], stdin=subprocess.PIPE,
                                stdout=subprocess.PIPE, text=True)
        assert call.stdout.readline() == 'ready\n'
        time.sleep(2)   # earlier transactions' commands are out before the hold is armed
        k.place_leaders(c, 1, groups=(0,))
        k.place_leaders(c, 3, groups=(2,))
        gate.write_text(f'95 {2 if OP == "rename-prepare" else 1} {HOLD[OP]} {fifo}\n')
        call.stdin.write('go\n')
        call.stdin.flush()
        holder, end = None, time.monotonic() + 10
        while not holder and time.monotonic() < end:
            holder = next((n for n in (1, 3) if 'EFS_FAULT_HOLD_REQUEST_FILE holds type=95' in c.last_run(n)), None)
            time.sleep(0.02)
        if not holder:
            gate.unlink(missing_ok=True)
            print(f'NOTRUN {OP}: command {HOLD[OP]} was not forwarded; the call said {call.stdout.readline().strip()}')
            return 77
        leaver = 4 - holder
        frozen = c.procs[holder]
        frozen.send_signal(signal.SIGSTOP)
        leaving = c.procs.pop(leaver)
        leaving.send_signal(signal.SIGTERM)
        rc = leaving.wait(timeout=60)
        frozen.send_signal(signal.SIGCONT)
        continued = time.monotonic()
        os.close(os.open(fifo, os.O_WRONLY))
        said = call.stdout.readline().split()
        after = int((time.monotonic() - continued) * 1000)
        time.sleep(8)   # past HOST_REC_AGE_NS: what the cut left is resolved
        there = made(f, t)
        for x in m.logp.read_text(errors='replace').splitlines():
            if 'inode-rpc: slow-ok' in x or 'retry-stop' in x or 'outcome' in x:
                print('mount:', x[:200])
        for x in c.last_run(leaver).splitlines():
            if 'forward-cut' in x:
                print(f'member {leaver}:', x[:200])
        print(f'held command {HOLD[OP]} at member {holder}; member {leaver} exited rc={rc}')
        print(f'RESULT {OP} {said[0]} ms={said[1]} after={after} made={"yes" if there else "no"}')
        if said[0] != '0' and not there:   # the same call once more: what a user's retry meets
            call.stdin.write('go\n')
            call.stdin.flush()
            again = call.stdout.readline().split()
            print(f'REPEAT {OP} {again[0]} ms={again[1]} made={"yes" if made(f, t) else "no"}')
        call.stdin.write('leave\n')
        call.stdin.flush()
        call.wait(timeout=60)
        m.close()
        return 0
    finally:
        if frozen and frozen.poll() is None:
            frozen.send_signal(signal.SIGCONT)
        if call and call.poll() is None:
            call.kill()
        c.stop_all()
        print(f'logs: {work}')


if __name__ == '__main__':
    sys.exit(main())
