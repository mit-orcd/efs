#!/usr/bin/env python3
"""K137 round 2: an append that waits behind another mount's OPEN reservation writes nothing to the Raft log.

Mount A appends one record and is stopped (SIGSTOP), so its reservation stays OPEN. One thread of mount B
then appends to the same file and waits. Round 1 of the fix fenced and polled with durable abandons (about
16 Raft entries a second, 400 per failed write); the wait now fences once and polls with read-only probes.
The test reads the Raft commit index of both groups over a 6 s window of the wait and requires it to grow
no more than over an idle window of the same cluster plus 3 entries, then lets A go and requires B's write
to complete (probe clear, new reserve) with both records exactly once.
Three loopback daemons, two efs-fuse mounts, about 25 s; make test-long.
"""
import os, re, signal, subprocess, sys, tempfile, threading, time, shutil
from pathlib import Path
root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / 'tests'))
from k33_daemons import Cluster, Mount, MGMT, fuse_ok  # noqa: E402

REC = 4096


def commit(helper, c):
    """Sum of the commit index of both groups as hosted by member 1. The command runs in a shell started
    before the mount was stopped: spawning a process from this one while a mount is SIGSTOPped can hang."""
    helper.stdin.write(f'{MGMT} raft-status {c.ep(1)} 2>&1; echo ENDSNAP\n'); helper.stdin.flush()
    out = []
    for line in helper.stdout:
        if line.strip() == 'ENDSNAP': break
        out.append(line)
    out = ''.join(out)
    got = [int(m) for m in re.findall(r'group [02] hosted=1 .*? commit=(\d+)', out)]
    assert len(got) == 2, out[-2000:]
    return sum(got)


def main():
    if not fuse_ok():
        print('k137 foreign hold: SKIP (no /dev/fuse, fusermount3 or efs-fuse)')
        return 0
    work = Path(tempfile.mkdtemp(prefix='efs-k137h-', dir=os.environ.get('TMPDIR')))
    env = {k: v for k, v in os.environ.items() if not k.startswith('EFS_FAULT_')}
    env['EFS_TRANSPORT'] = 'tcp'
    c = Cluster(work, 'c', [1, 2, 3], env)
    A = B = helper = None
    try:
        helper = subprocess.Popen(['bash'], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, env=env)
        c.start(1); c.start(2, join=1); c.start(3, join=1)
        for i in (1, 2, 3): c.wait_log(i, r'raft-host: formed: 3 members')
        c.wait_members([1, 2, 3], 3)
        A = Mount(c, 2, 'M0'); B = Mount(c, 3, 'N1')
        fa = os.open(A.path / 'C0', os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o644)
        os.write(fa, b'a' * REC)
        os.kill(A.p.pid, signal.SIGSTOP)
        time.sleep(1)
        i0 = commit(helper, c); time.sleep(6); i1 = commit(helper, c)
        idle = i1 - i0
        res = []

        def run():
            f = os.open(B.path / 'C0', os.O_WRONLY | os.O_APPEND)
            try: os.write(f, b'b' * REC); res.append(0)
            except OSError as x: res.append(x.errno)
            os.close(f)
        t = threading.Thread(target=run); t.start()
        time.sleep(3)           # B's first refusal and its fence are done
        w0 = commit(helper, c); time.sleep(6); w1 = commit(helper, c)
        waiting = w1 - w0
        assert t.is_alive() and not res, f'the append ended while A held its reservation: {res}'
        assert waiting <= idle + 3, f'a waiting append wrote to the Raft log: +{waiting} entries in 6 s of waiting, +{idle} idle'
        os.kill(A.p.pid, signal.SIGCONT)
        os.close(fa)
        t.join(60)
        assert not t.is_alive() and res == [0], f'B append after the hold: {res}'
        for m in (A, B):
            for _ in range(30):
                data = (m.path / 'C0').read_bytes()
                if sorted(data[o:o + REC] for o in range(0, len(data), REC)) == [b'a' * REC, b'b' * REC]: break
                time.sleep(1)
            else:
                raise AssertionError(f'{m.path.name}: both records exactly once, got {len(data)} bytes')
    finally:
        if A:
            try: os.kill(A.p.pid, signal.SIGCONT)
            except OSError: pass
        for m in (A, B):
            if m: m.close()
        if helper: helper.stdin.close()
        c.stop_all(); shutil.rmtree(work, ignore_errors=True)
    print(f'k137 foreign hold: PASS (waiting +{waiting} Raft entries in 6 s, idle +{idle}; the append completed once A released)')
    return 0


if __name__ == '__main__':
    sys.exit(main())
