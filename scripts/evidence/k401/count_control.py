"""K401: in a tree built with count_changed.py, run from its root: operations that enter the changed functions the
first read control never did. Two mounts, small buffer budget (so the read cache reaches it). Prints the counters
after each operation. EFS_STORE_ROOT and TMPDIR as for any mounted test."""
import os
import signal
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, 'tests')
import k33_daemons as k

CS = 128 << 10


def main():
    env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
    env.update(EFS_TRANSPORT='tcp', EFS_DCACHE_HARD_BYTES=str(64 << 20), EFS_DCACHE_DRAIN_BYTES=str(32 << 20),
               EFS_DCACHE_READ_BYTES=str(32 << 20),
               EFS_BUF_BUDGET_TRACE='1')
    c = k.Cluster(Path(tempfile.mkdtemp(prefix='efs-k401c-', dir=os.environ.get('TMPDIR'))), 'c', (1, 2, 3), env)
    for i in (1, 2, 3):
        c.start(i, join=None if i == 1 else 1)
    c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
    k.place_leaders(c, 3, groups=(0, 2), timeout=15)
    mounts = [k.Mount(c, 1, 'ma'), k.Mount(c, 2, 'mb')]
    a, b = (m.path for m in mounts)
    fd = os.open(a / 'f', os.O_WRONLY | os.O_CREAT, 0o644)
    for i in range(384):
        os.pwrite(fd, bytes([i % 251]) * CS, i * CS)
    os.fsync(fd)
    os.close(fd)

    def count(label, op):
        time.sleep(0.5)
        for m in mounts:
            os.kill(m.p.pid, signal.SIGRTMIN + 5)
        time.sleep(0.3)
        op()
        time.sleep(0.5)
        for m in mounts:
            os.kill(m.p.pid, signal.SIGRTMIN + 6)
        time.sleep(0.3)
        for m in mounts:
            last = [x for x in m.logp.read_text(errors='replace').split('\n') if x.startswith('K401C')][-1]
            moved = [w for w in last.split()[1:] if not w.endswith('=0')]
            print('COUNT', label, m.logp.name, ' '.join(moved) or '(none)', flush=True)

    def strided():
        r = os.open(b / 'f', os.O_RDONLY)
        for i in range(24):
            os.pread(r, 32768, i * 12 * CS)
            time.sleep(0.05)
        os.close(r)

    def part_write():
        w = os.open(b / 'f', os.O_WRONLY)
        os.pwrite(w, b'y' * 100, 200 * CS + 1000)
        os.fsync(w)
        os.close(w)

    def long_read():
        r = os.open(b / 'f', os.O_RDONLY)
        off = 0
        while os.pread(r, 32768, off):
            off += 32768
        os.close(r)

    def virtual():
        print('.efs/help bytes', len((b / '.efs' / 'help').read_bytes()), flush=True)

    for label, op in (('strided-read', strided), ('part-chunk-write', part_write), ('long-read-small-budget', long_read),
                      ('virtual-stats', virtual)):
        count(label, op)
    for m in mounts:
        print('BUDGET', m.logp.name, [x for x in m.logp.read_text(errors='replace').split('\n') if 'buf-budget hard' in x][-1:], flush=True)
    for m in mounts:
        m.close()
    c.stop_all()


main()
