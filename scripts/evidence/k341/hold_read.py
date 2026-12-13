#!/usr/bin/env python3
"""K341: a stat() that needs the leader's read while the pump holds h->mu in one apply step.

Three members over TCP on one host, both metadata leaders and both mounts on member 1. Mount a creates files (the
applies), mount b stat()s one file in a loop. After 2 s one leader apply step is held HOLD_MS
(EFS_FAULT_LEADER_APPLY_HOLD_FILE); the load runs 3 s more. Per run: the longest stat() and create, every errno, and
member 1's admitted-read-timeout lines, counting those of a leader (role=2) with no round pending (pending=0).

Usage (tree built with `make efs-fuse efs-mgmt tests/faults/efsd`, EFS_STORE_ROOT and TMPDIR in a run directory):
hold_read.py HOLD_MS RUNS. HOLD_MS 0 is the control (nothing armed)."""
import errno, os, shutil, sys, tempfile, threading, time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'tests'))
import k33_daemons as k  # noqa: E402


def loop(op, stop, out):
    i = 0
    while not stop.is_set():
        i += 1
        began = time.monotonic()
        try:
            op(i)
        except OSError as e:
            out['errors'].append(errno.errorcode[e.errno])
        out['ms'].append((time.monotonic() - began) * 1000)


def one(hold_ms, run):
    work = Path(tempfile.mkdtemp(prefix='efs-k341h-', dir=os.environ.get('TMPDIR')))
    env = {x: v for x, v in os.environ.items() if not x.startswith(('EFS_FAULT_', 'EFS_TEST_'))}
    env.update(EFS_TRANSPORT='tcp', EFS_READ_PROF='1')
    arm = work / 'hold1'
    c = k.Cluster(work, 'c', (1, 2, 3), env)
    try:
        for n in (1, 2, 3):
            c.start(n, join=None if n == 1 else 1, quota='256M',
                    extra_env={'EFS_FAULT_LEADER_APPLY_HOLD_FILE': str(work / f'hold{n}')})
        c.wait_voters((1, 2, 3), lambda n, v: v == {0: (1, 7), 2: (1, 7)})
        k.place_leaders(c, 1)
        a, b = k.Mount(c, 1, 'a'), k.Mount(c, 1, 'b')
        os.mkdir(a.path / 'd')
        (a.path / 'd' / 'seen').write_bytes(b'x' * 4096)

        def create(i):
            os.close(os.open(a.path / 'd' / f'f{i}', os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644))

        def look(i):
            assert os.stat(b.path / 'd' / 'seen').st_size == 4096

        offset = (c.dir / 'n1.log').stat().st_size
        stop = threading.Event()
        got = {name: {'ms': [], 'errors': []} for name in ('create', 'stat')}
        threads = [threading.Thread(target=loop, args=(op, stop, got[name]))
                   for name, op in (('create', create), ('stat', look))]
        for t in threads:
            t.start()
        try:
            time.sleep(2)
            if hold_ms:
                staged = work / 'staged'
                staged.write_text(str(hold_ms))
                staged.rename(arm)
            time.sleep(3 + hold_ms / 1000)
        finally:
            stop.set()
            for t in threads:
                t.join()
        log = (c.dir / 'n1.log').read_bytes()[offset:].decode(errors='replace')
        held = log.count('host-fault: leader apply held')
        lines = [l for l in log.splitlines() if 'admitted-read-timeout' in l]
        idle = [l for l in lines if ' role=2 ' in l and ' pending=0 ' in l]
        print(f"run={run} hold_ms={hold_ms} held={held} read_timeouts={len(lines)} leader_pending0={len(idle)} " +
              ' '.join(f"{n}: calls={len(g['ms'])} max_ms={max(g['ms'], default=0):.0f} "
                       f"errors={sorted(set(g['errors']))}" for n, g in got.items()), flush=True)
        for l in idle[:2]:
            print('  ' + l[l.find('raft-host:'):], flush=True)
        c.check_alive()
    finally:
        arm.unlink(missing_ok=True)
        c.stop_all()
        shutil.rmtree(work, ignore_errors=True)


def main():
    hold_ms, runs = int(sys.argv[1]), int(sys.argv[2])
    if not k.fuse_ok():
        print('K341 hold cell: NOTRUN (FUSE unavailable)')
        return 2
    for run in range(1, runs + 1):
        one(hold_ms, run)
    return 0


if __name__ == '__main__':
    sys.exit(main())
