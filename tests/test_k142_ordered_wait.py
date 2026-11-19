#!/usr/bin/env python3
"""K142: appenders that wait on a shared file are served in the order they started waiting.

Mount A appends one record and is stopped (SIGSTOP), so its reservation stays OPEN. WAITERS other mounts then
start an append to the same file one after another: waiter k+1 starts only once waiter k's mount has logged
its first wait probe, i.e. once the server has refused k and queued it (no sleep decides the order). A is then
released and every waiter completes. The oracle is the file itself: reservations are granted in queue order,
so the records must stand in the order the waiters started (A's first). Without the ordered wait the waiters
race for the free file and the order is whatever the polls hit (1 in 40320 for 8 waiters to match by chance).
Three loopback daemons, WAITERS + 1 efs-fuse mounts, about 25 s; make test-long.
"""
import os, signal, sys, tempfile, threading, time, shutil
from pathlib import Path
root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / 'tests'))
from k33_daemons import Cluster, Mount, fuse_ok  # noqa: E402

REC = 4096
WAITERS = 8


def main():
    if not fuse_ok():
        print('k142 ordered wait: SKIP (no /dev/fuse, fusermount3 or efs-fuse)')
        return 0
    work = Path(tempfile.mkdtemp(prefix='efs-k142-', dir=os.environ.get('TMPDIR')))
    env = {k: v for k, v in os.environ.items() if not k.startswith('EFS_FAULT_')}
    env['EFS_TRANSPORT'] = 'tcp'
    menv = dict(env); menv['EFS_OPID_TRACE_VERBOSE'] = '1'   # one log line per abandon and probe
    c = Cluster(work, 'c', [1, 2, 3], env)
    A = None; Bs = []
    try:
        c.start(1); c.start(2, join=1); c.start(3, join=1)
        for i in (1, 2, 3): c.wait_log(i, r'raft-host: formed: 3 members')
        c.wait_members([1, 2, 3], 3)
        A = Mount(c, 2, 'M0')
        Bs = [Mount(c, (3, 1, 2)[k % 3], f'N{k + 1}', env=menv) for k in range(WAITERS)]
        fa = os.open(A.path / 'C0', os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o644)
        os.write(fa, b'a' * REC)
        os.kill(A.p.pid, signal.SIGSTOP)
        res = []

        def run(k, m):
            f = os.open(m.path / 'C0', os.O_WRONLY | os.O_APPEND)
            try: os.write(f, bytes([98 + k]) * REC); res.append(0)
            except OSError as x: res.append(x.errno)
            os.close(f)
        ts = []
        for k, m in enumerate(Bs):
            t = threading.Thread(target=run, args=(k, m)); t.start(); ts.append(t)
            end = time.time() + 20
            while m.text().count('opid-append-flag: probe') < 1 and time.time() < end and t.is_alive():
                time.sleep(0.02)
            assert m.text().count('opid-append-flag: probe') >= 1, f'waiter {k} never waited by probe (res {res})'
        assert all(t.is_alive() for t in ts) and not res, f'an append ended while A held its reservation: {res}'
        os.kill(A.p.pid, signal.SIGCONT)
        os.close(fa)
        for t in ts: t.join(60)
        assert not any(t.is_alive() for t in ts) and res == [0] * WAITERS, f'waiter appends after the hold: {res}'
        want = [b'a' * REC] + [bytes([98 + k]) * REC for k in range(WAITERS)]
        for m in [A] + Bs:
            for _ in range(30):
                data = (m.path / 'C0').read_bytes()
                got = [data[o:o + REC] for o in range(0, len(data), REC)]
                if sorted(got) == sorted(want): break
                time.sleep(1)
            else:
                raise AssertionError(f'{m.path.name}: every record exactly once, got {len(data)} bytes')
            assert got == want, f'{m.path.name}: records in order {[r[:1].decode() for r in got]}, waiters started in order {[r[:1].decode() for r in want]}'
    finally:
        if A:
            try: os.kill(A.p.pid, signal.SIGCONT)
            except OSError: pass
        for m in [A] + Bs:
            if m: m.close()
        c.stop_all(); shutil.rmtree(work, ignore_errors=True)
    print(f'k142 ordered wait: PASS ({WAITERS} waiter mounts started one at a time behind a held file; '
          f'records in the order they started waiting: {"".join(r[:1].decode() for r in got)})')
    return 0


if __name__ == '__main__':
    sys.exit(main())
