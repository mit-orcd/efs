#!/usr/bin/env python3
"""PYTHONPATH=<built tree>/tests python3 parked_publisher.py [preopen]    (Linux, FUSE; three loopback daemons)

K204: a second mount's shrinking ftruncate() + fsync() while the publisher of a committed multi-chunk write() is parked
between DECIDE COMMIT and its RESOLVEs (existing hook EFS_FAULT_PUB_BARRIER "commit", parked at most 15 s). By default
the second mount opens the file while the publisher is parked; with `preopen` it holds a descriptor from before. Prints
each call's errno and duration, the truncate-pin-finish and txn-recover/txn-sweep lines, and what a third mount reads.
An observation, not a gate.
"""
import errno, os, sys, tempfile, threading, time
from pathlib import Path
import k33_daemons as k

SIZE, CUT = 2 << 20, 4096


def call(name, fn, *a):
    at = time.monotonic()
    try:
        out, rc = fn(*a), '0'
    except OSError as e:
        out, rc = None, errno.errorcode.get(e.errno, str(e.errno))
    print('%s: %s after %.2f s' % (name, rc, time.monotonic() - at), flush=True)
    return out


work = Path(tempfile.mkdtemp(prefix='efs-k204-parked-', dir=os.environ.get('TMPDIR')))
barrier = work / 'barrier'
ready = Path(str(barrier) + '.ready')
env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
env.setdefault('EFS_TRANSPORT', 'tcp')
env['EFS_RAFT_DBG'] = '1'
env['EFS_FAULT_PUB_BARRIER'] = str(barrier)
c = k.Cluster(work, 'c', (1, 2, 3), env)
try:
    for i in (1, 2, 3):
        c.start(i, join=None if i == 1 else 1)
    c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
    k.place_leaders(c, 1, groups=(0,), timeout=15)
    k.place_leaders(c, 2, groups=(2,), timeout=15)
    w, t = k.Mount(c, 1, 'writer'), k.Mount(c, 3, 'cutter')
    body = k.payload('k204 new', SIZE)
    fd = os.open(w.path / 'f', os.O_RDWR | os.O_CREAT | os.O_EXCL, 0o644)
    assert os.pwrite(fd, k.payload('k204 old', SIZE), 0) == SIZE
    os.fsync(fd)
    cut = call('cutter open() before', os.open, t.path / 'f', os.O_RDWR) if 'preopen' in sys.argv[1:] else None
    barrier.write_text('commit')

    def publish():
        call('writer pwrite()', os.pwrite, fd, body, 0)
        call('writer fsync()', os.fsync, fd)

    writer = threading.Thread(target=publish)
    writer.start()
    end = time.monotonic() + 30
    while not ready.exists():
        assert time.monotonic() < end, 'the publisher never parked'
        time.sleep(0.005)
    if cut is None:
        cut = call('cutter open()', os.open, t.path / 'f', os.O_RDWR)
    if cut is not None:
        call('cutter ftruncate()', os.ftruncate, cut, CUT)
        call('cutter fsync()', os.fsync, cut)
        call('cutter close()', os.close, cut)
    print('publisher still parked after the cutter: %s' % ready.exists())
    barrier.unlink()
    writer.join(60)
    assert not writer.is_alive(), 'the writer did not return'
    call('writer close()', os.close, fd)
    for i in (1, 2, 3):
        for x in c.last_run(i).splitlines():
            if any(w in x for w in ('raft-host: truncate-pin-finish ', 'raft-host: txn-recover ', 'raft-host: txn-sweep ')):
                print('n%d %s' % (i, x.split('raft-host: ')[1]))
    got = (k.Mount(c, 2, 'chk').path / 'f').read_bytes()
    print('third mount: %d bytes, equal to the new data cut at that size: %s' % (len(got), got == body[:len(got)]))
finally:
    c.stop_all()
