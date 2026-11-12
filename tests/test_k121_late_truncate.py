#!/usr/bin/env python3
"""K121: a truncate whose caller was told it failed is applied later and shrinks newer acknowledged data.

Three loopback daemons (tests/k33_daemons.py, the EFS_FAULTS efsd), one efs-fuse mount on node 1, leaders on node 3.
  1. a file of 200000 bytes is written and closed;
  2. the truncate to 50000 bytes is held on node 3 by EFS_FAULT_HOLD_REQUEST_FILE (the first copy never runs);
  3. node 3 and node 2 are stopped (SIGSTOP): the client cuts node 3's wait (`node-waiter-cut`) and its repeats find no
     leader, so the truncate fails when its own 8 s deadline passes. The application gets an error;
  4. both members are resumed; node 3 leads again; the application writes 60000 more bytes (260000 in all) and closes;
  5. the held first copy is released and runs now (the daemon's `dispatched` line);
  6. size and bytes are read through the mount and through a fresh mount.
Result A (the defect): the file is 50000 bytes, or lost the new bytes. Result B: the late copy was refused. Exit 1 on A.
Modes (argument): `slow` (default): node 3 stays healthy and only the one request is held, so the client has no cut and no
second copy: the truncate fails at its own 8 s deadline; `stopped`: steps 2-3 as above, node 3 and node 2 are SIGSTOPped
(the client's repeat then waits in node 3's socket and runs when it resumes); `fenced`: as `slow`, then the first mount is
unmounted (its session is revoked) after the error and a second mount extends the file."""
import os, signal, subprocess, sys, tempfile, threading, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import k33_daemons as k  # noqa: E402

root = Path(__file__).resolve().parents[1]
HOLD_NODE, STOP_NODE, MOUNT_NODE = 3, 2, 1
MODE = sys.argv[1] if len(sys.argv) > 1 else 'slow'
assert MODE in ('slow', 'stopped', 'fenced'), MODE
FENCED = MODE == 'fenced'


def layout(work):
    src = work / 'layout.c'
    src.write_text('#include <stddef.h>\n#include <stdio.h>\n#include "efs/protocol.h"\n'
                   'int main(void){printf("%u %zu %u",(unsigned)EFS_MSG_INODE_SETATTR,'
                   'offsetof(struct efs_msg_inode_setattr,mask),(unsigned)(EFS_SETATTR_SIZE|EFS_SETATTR_MTIME));return 0;}\n')
    subprocess.run(['cc', '-std=gnu11', '-I' + str(root / 'include'), str(src), '-o', str(work / 'layout')], check=True)
    return subprocess.run([str(work / 'layout')], check=True, capture_output=True, text=True).stdout.split()


def main():
    if not k.fuse_ok():
        print('NOTRUN: needs FUSE (fusermount3 and /dev/fuse)')
        return 0
    work = Path(tempfile.mkdtemp(prefix='efs-k121-', dir=os.environ.get('TMPDIR')))
    typ, off, mask = layout(work)
    hold, fifo = work / 'hold', work / 'release'
    os.mkfifo(fifo)
    env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
    env['EFS_TRANSPORT'] = 'tcp'
    env['EFS_RAFT_DBG'] = '1'   # the apply lines `applied truncate-lazy`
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
        f = d / 'f'
        f.write_bytes(b'A' * 200000)
        assert f.stat().st_size == 200000

        hold.write_text(f'{typ} {off} {mask} {fifo}\n')
        r = {}

        def body():
            t0 = time.monotonic()
            try:
                os.truncate(f, 50000)
                r['value'] = 'ok'
            except OSError as e:
                r['error'] = repr(e)
            r['seconds'] = time.monotonic() - t0
        t = threading.Thread(target=body)
        t.start()
        c.wait_log(HOLD_NODE, r'EFS_FAULT_HOLD_REQUEST_FILE holds type=')
        if MODE == 'stopped':
            c.procs[HOLD_NODE].send_signal(signal.SIGSTOP)
            c.procs[STOP_NODE].send_signal(signal.SIGSTOP)
        try:
            t.join(timeout=120 * k.SLOW)
            assert not t.is_alive(), 'truncate did not return'
        finally:
            if MODE == 'stopped':
                c.procs[STOP_NODE].send_signal(signal.SIGCONT)
                c.procs[HOLD_NODE].send_signal(signal.SIGCONT)
        print(f"step 3: truncate returned {r} ; cut line seen: {'node-waiter-cut' in m.text()}", flush=True)
        assert 'error' in r, f'the truncate succeeded ({r}): the repeat did not fail, order not produced'
        k.place_leaders(c, HOLD_NODE, groups=(0, 2), timeout=60)
        st = f.stat().st_size
        chk = k.Mount(c, MOUNT_NODE, 'chk')   # a fresh mount: no cached attributes
        st2 = (chk.path / 'd' / 'f').stat().st_size
        print(f'step 3: size after the error: first mount {st}, fresh mount {st2}', flush=True)
        assert st == st2 == 200000, (st, st2)
        if FENCED:
            m.close()
            m = k.Mount(c, MOUNT_NODE, 'mnt1b')   # the first mount's session is gone; a new one reads the file
            f = m.path / 'd' / 'f'
        with open(f, 'r+b') as h:
            h.seek(200000)
            h.write(b'Z' * 60000)
        assert f.stat().st_size == 260000
        want = b'A' * 200000 + b'Z' * 60000
        assert f.read_bytes() == want
        print('step 4: file extended to 260000 bytes, reads back whole', flush=True)
        fd = os.open(fifo, os.O_WRONLY)
        os.close(fd)
        c.wait_log(HOLD_NODE, r'EFS_FAULT_HOLD_REQUEST_FILE dispatched type=')
        m2 = k.Mount(c, MOUNT_NODE, 'fresh')
        q = m2.path / 'd' / 'f'
        sz, got = q.stat().st_size, q.read_bytes()
        res = 'B' if got == want else 'A'
        print(f'step 6: after the late copy: size {sz} (was 260000), bytes equal: {got == want}', flush=True)
        print(f'K121 late truncate: RESULT {res} ' + ('(late copy refused)' if res == 'B' else '(REPRODUCED: acknowledged data lost)'), flush=True)
    finally:
        for p in c.procs.values():
            if p.poll() is None:
                p.send_signal(signal.SIGCONT)
        try:
            fd = os.open(fifo, os.O_WRONLY | os.O_NONBLOCK)
            os.close(fd)
        except OSError:
            pass
        c.stop_all()
        if res == 'B' and not os.environ.get('K121_KEEP'):
            subprocess.run(['rm', '-rf', str(work)])
        else:
            print(f'kept {work}', flush=True)
    return 0 if res == 'B' else 1


if __name__ == '__main__':
    sys.exit(main())
