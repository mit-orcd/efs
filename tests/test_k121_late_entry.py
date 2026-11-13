#!/usr/bin/env python3
"""K121 guard: a truncate or unlink handler held at any point before its entry is proposed must not cut or unlink
bytes written after the caller was told it failed.

Three loopback daemons (tests/k33_daemons.py, the EFS_FAULTS efsd), one efs-fuse mount on node 1, leaders on node 3.
Every node runs with the three hold hooks of host_truncate_lazy (a hold lasts while its file exists):
  before:   EFS_FAULT_TRUNC_HOLD_BEFORE_FILE   before the attempt reads anything (before the capture);
  captured: EFS_FAULT_TRUNC_HOLD_CAPTURED_FILE after the one capture, before the caller's tuple is checked;
  propose:  EFS_FAULT_TRUNC_HOLD_PROPOSE_FILE  after the check and the pins, just before the entry is proposed
            (only the apply's compare of the capture can refuse it there).
The unlink handler has the same three points (EFS_FAULT_UNLINK_HOLD_{BEFORE,CAPTURED,PROPOSE}_FILE, before its first
read, after its capture, before its entry or its guarded DECIDE is proposed) and two paths: `single` (one guarded entry)
and `txn` (a transaction whose verdict is the guarded DECIDE; forced by EFS_FAULT_UNLINK_TXN_FILE).
A 200000-byte file is written and closed; the truncate to 50000 (or the unlink) is held; the caller gets its error at its 8 s deadline;
the caller then writes and fsyncs (`own`: 4096 bytes inside chunk 0, a lane of the inode's group, size unchanged;
`other`: 60000 bytes at 200000, chunk 1, a lane of the other group, size 260000); the hold is released.
RESULT A (the defect, reviewer's run): the file is cut to 50000 (unlinked: gone). RESULT B: size and bytes are as acknowledged.
Exit 1 on A. Arguments: `<op> <point> <write> [single|txn]`; with none, every run (14 runs, about 4 minutes). On devel (no
capture) with the same hooks at the equivalent points, the truncate cut the file at `captured` and `propose`, 4 of 4."""
import os, sys, tempfile, threading, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import k33_daemons as k  # noqa: E402

POINTS = {'truncate': {'before': 'EFS_FAULT_TRUNC_HOLD_BEFORE_FILE', 'captured': 'EFS_FAULT_TRUNC_HOLD_CAPTURED_FILE',
                       'propose': 'EFS_FAULT_TRUNC_HOLD_PROPOSE_FILE'},
          'unlink': {'before': 'EFS_FAULT_UNLINK_HOLD_BEFORE_FILE', 'captured': 'EFS_FAULT_UNLINK_HOLD_CAPTURED_FILE',
                     'propose': 'EFS_FAULT_UNLINK_HOLD_PROPOSE_FILE'}}
SIZE = 200000


def one(op, point, write, mode='single'):
    work = Path(tempfile.mkdtemp(prefix='efs-k121-late-', dir=os.environ.get('TMPDIR')))
    gate = work / 'hold'
    force = work / 'force_txn'
    env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
    env['EFS_TRANSPORT'] = 'tcp'
    env['EFS_RAFT_DBG'] = '1'
    c = k.Cluster(work, 'c', (1, 2, 3), env)
    try:
        for i in (1, 2, 3):
            c.start(i, join=None if i == 1 else 1,
                    extra_env={POINTS[op][point]: str(gate), 'EFS_FAULT_UNLINK_TXN_FILE': str(force)})
        c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
        k.place_leaders(c, 3, groups=(0, 2), timeout=15)
        m = k.Mount(c, 1, 'mnt')
        f = m.path / 'f'
        f.write_bytes(b'A' * SIZE)
        gate.write_text('x')
        if op == 'unlink' and mode == 'txn':
            force.write_text('1')   # the fault hook sends the unlink down the transaction path
        r = {}

        def body():
            try:
                if op == 'truncate':
                    os.truncate(f, 50000)
                else:
                    os.unlink(f)
                r['value'] = 'ok'
            except OSError as e:
                r['error'] = repr(e)
        t = threading.Thread(target=body)
        t.start()
        t.join(timeout=120)
        assert not t.is_alive() and 'error' in r, r
        want = SIZE if write == 'own' else 260000
        with open(f, 'r+b') as h:
            if write == 'own':
                h.seek(60000)
                h.write(b'B' * 4096)
            else:
                h.seek(200000)
                h.write(b'B' * 60000)
            h.flush()
            os.fsync(h.fileno())
        assert f.stat().st_size == want
        gate.unlink()
        time.sleep(3)
        chk = k.Mount(c, 2, 'chk')
        try:
            sizes = (f.stat().st_size, (chk.path / 'f').stat().st_size)
            data = (chk.path / 'f').read_bytes()
        except FileNotFoundError:
            sizes, data = ('unlinked', 'unlinked'), b''
        ok = sizes == (want, want) and (data[60000:64096] == b'B' * 4096 if write == 'own'
                                        else data[200000:260000] == b'B' * 60000)
        print(f'{op}/{point}/{write}/{mode}: caller {r["error"]}; sizes after release {sizes}, want {want}: '
              f'{"RESULT B" if ok else "RESULT A: acknowledged bytes cut"}', flush=True)
        return ok
    finally:
        c.stop_all()


def main():
    if not k.fuse_ok():
        print('NOTRUN: needs FUSE (fusermount3 and /dev/fuse)')
        return 0
    if len(sys.argv) > 1:
        runs = [tuple(sys.argv[1:])]
    else:
        runs = [('truncate', p, w) for p in POINTS['truncate'] for w in ('own', 'other')]
        runs += [('unlink', p, w, 'single' if w == 'own' else 'txn') for p in POINTS['unlink'] for w in ('own', 'other')]
        runs += [('unlink', 'propose', 'own', 'txn'), ('unlink', 'propose', 'other', 'single')]
    bad = [r for r in runs if not one(*r)]
    print('RESULT A' if bad else 'RESULT B: every late entry was refused', bad)
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main())
