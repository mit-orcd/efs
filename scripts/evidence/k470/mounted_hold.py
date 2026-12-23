#!/usr/bin/env python3
"""K470 on a mount with existing fault hooks only: open() of an existing file and open(O_CREAT|O_EXCL), each with the
open lease's request held on the server (EFS_FAULT_HOLD_REQUEST_FILE) until every member answers NOT_PRIMARY
(EFS_FAULT_HOST_NOT_RUNNING_FILE). The create has applied by then. Expected: EIO with one line each; a tree without
K470 gives EBUSY and no line. In a built tree after `make all tests/faults/efsd`:
EFS_STORE_ROOT=<run dir> TMPDIR=<local dir> python3 <this file>."""
import errno, os, sys, tempfile, threading, time
from pathlib import Path
sys.path.insert(0, str(Path.cwd() / 'tests'))
import k33_daemons as k

work = Path(tempfile.mkdtemp(prefix='efs-k470h-', dir=os.environ['TMPDIR']))
hold, fifo, down = work / 'hold', work / 'release', work / 'down'
os.mkfifo(fifo)
env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
env.update(EFS_TRANSPORT='tcp', EFS_FAULT_HOLD_REQUEST_FILE=str(hold), EFS_FAULT_HOST_NOT_RUNNING_FILE=str(down))
c = k.Cluster(work, 'c', (1, 2, 3), env)
bad = unreached = 0


def held():
    return sum(c.log(i).count('HOLD_REQUEST_FILE holds type=') for i in (1, 2, 3))


def call(what, path, flags, arm):
    global unreached
    before, got = held(), []

    def body():
        t = time.monotonic()
        try:
            os.close(os.open(path, flags, 0o644))
            got.append('OK')
        except OSError as e:
            got.append(errno.errorcode[e.errno])
        got.append(time.monotonic() - t)

    if arm:  # type EFS_MSG_RAFT_MKFS, body[2] = EFS_MD_SESS_LEASE_EDGE_DEFERRED
        hold.write_text(f'95 2 16 {fifo}\n')
    th = threading.Thread(target=body)
    th.start()
    if arm:
        end = time.monotonic() + 30
        while held() == before and th.is_alive() and time.monotonic() < end:
            time.sleep(0.01)
        if held() == before:
            unreached += 1
            hold.unlink(missing_ok=True)
        else:
            down.write_text('')
            with open(fifo, 'w') as f:
                f.write('x')
    th.join()
    down.unlink(missing_ok=True)
    print(f'{what}: {got[0]} after {got[1]:.2f} s', flush=True)
    return got[0]


try:
    for i in (1, 2, 3):
        c.start(i, join=None if i == 1 else 1)
    c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
    a, b = k.Mount(c, 1, 'mntA'), k.Mount(c, 2, 'mntB')
    (a.path / 'old').write_bytes(b'x' * 4096)
    os.stat(b.path / 'old')
    bad += call('open() of an existing file', b.path / 'old', os.O_RDONLY, True) != 'EIO'
    bad += call('open(O_CREAT|O_EXCL)', b.path / 'new', os.O_CREAT | os.O_EXCL | os.O_WRONLY, True) != 'EIO'
    log = b.logp.read_text(errors='replace').splitlines()
    plain = [x for x in log if ' open ino=' in x]
    create = [x for x in log if ' create-eio stage=open-acquire ' in x]
    print('requests held:', held(), '; lines:', len(plain), 'plain,', len(create), 'create')
    for x in plain + create:
        print(' ', x)
    bad += len(plain) != 1 or len(create) != 1
    bad += call('after: open() of the old file', b.path / 'old', os.O_RDONLY, False) != 'OK'
    bad += call('after: open() of the created file', a.path / 'new', os.O_RDONLY, False) != 'OK'
finally:
    down.unlink(missing_ok=True)
    c.stop_all()
print('K470 held open:', 'NOTRUN (the request was not held)' if unreached else 'FAIL' if bad else 'PASS', flush=True)
sys.exit(2 if unreached else 1 if bad else 0)
