#!/usr/bin/env python3
"""K137 round 2: an append that waits behind another mount's OPEN reservation writes nothing to the Raft log.

Mount A stops (SIGSTOP) after reserving one record, before shared publication. One thread on each of
WAITERS mounts (spread over the members) then appends to the same file and waits. Round 2 passed this gate
with one waiter mount and still wrote a durable abandon per poll with two or more (the probes met BUSY behind
the other waiters' abandons, review B1), so the shape has several waiter mounts. Round 1 of the fix fenced and polled with durable abandons (about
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
import k33_daemons

REC = 4096
WAITERS = 8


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


def settle(helper, c, idle_per_s, deadline=12.0):
    """Poll the commit index until two successive 1 s windows grow by no more than the idle rate allows (the
    waiters' fences are done); gives up at the deadline (well inside the 30 s a write waits), and the measurement that follows then fails."""
    limit = int(idle_per_s) + 3
    last = commit(helper, c); quiet = 0; end = time.time() + deadline
    while time.time() < end:
        time.sleep(1)
        now = commit(helper, c)
        quiet = quiet + 1 if now - last <= limit else 0
        last = now
        if quiet >= 2: break
    return last


def main():
    if not fuse_ok():
        print('k137 foreign hold: SKIP (no /dev/fuse, fusermount3 or efs-fuse)')
        return 0
    work = Path(tempfile.mkdtemp(prefix='efs-k137h-', dir=os.environ.get('TMPDIR')))
    env = {k: v for k, v in os.environ.items() if not k.startswith('EFS_FAULT_')}
    env['EFS_TRANSPORT'] = 'tcp'
    menv = dict(env); menv['EFS_OPID_TRACE_VERBOSE'] = '1'   # one log line per abandon and probe
    c = Cluster(work, 'c', [1, 2, 3], env)
    A = helper = None; Bs = []
    peer_fds = []
    fa = None
    try:
        helper = subprocess.Popen(['bash'], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, env=env)
        c.start(1); c.start(2, join=1); c.start(3, join=1)
        for i in (1, 2, 3): c.wait_log(i, r'raft-host: formed: 3 members')
        c.wait_members([1, 2, 3], 3)
        marker = work / 'stop-after-reserve'
        plain = k33_daemons.FUSE
        try:
            k33_daemons.FUSE = root / 'tests/faults/fullwait-client'
            A = Mount(c, 2, 'M0', env=dict(env, EFS_FAULT_APPEND_RESERVED_STOP=str(marker)))
        finally:
            k33_daemons.FUSE = plain
        Bs = [Mount(c, (3, 1, 2)[k % 3], f'N{k + 1}', env=menv) for k in range(WAITERS)]
        fa = os.open(A.path / 'C0', os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o644)
        for m in Bs:
            peer_fds.append(os.open(m.path / 'C0', os.O_WRONLY | os.O_APPEND))
        marker.touch()
        owner_result = []
        owner = threading.Thread(target=lambda: owner_result.append(os.write(fa, b'a' * REC)))
        owner.start()
        A.wait_log(r'append-reserved-stop ino=')
        time.sleep(1)
        i0 = commit(helper, c); time.sleep(6); i1 = commit(helper, c)
        idle = i1 - i0
        res = []

        def run(k, m):
            try: os.write(peer_fds[k], bytes([98 + k]) * REC); res.append(0)
            except OSError as x: res.append(x.errno)
        ts = [threading.Thread(target=run, args=(k, m)) for k, m in enumerate(Bs)]
        for t in ts: t.start()
        settle(helper, c, idle / 6)          # every waiter's first refusal and its fence are done
        sent_settled = [m.text().count('opid-append-flag: abandon') for m in Bs]
        w0 = commit(helper, c); time.sleep(6); w1 = commit(helper, c)
        waiting = w1 - w0
        assert all(t.is_alive() for t in ts) and not res, f'an append ended while A held its reservation: {res}'
        assert waiting <= idle + 3, f'waiting appends wrote to the Raft log: +{waiting} entries in 6 s of waiting, +{idle} idle ({WAITERS} waiter mounts)'
        # exactly one acknowledged abandon (the fence) per waiter, none by the polls; the polls did run. A fence
        # that meets another waiter's fence on the same inode row is answered BUSY and sent again (the exact-image
        # transactions serialize), so requests sent may exceed one per waiter, by at most the number of waiters.
        sent = [m.text().count('opid-append-flag: abandon') for m in Bs]
        acked = [len(re.findall(r'flag-answer: abandon seq=\d+ rpc=0 status=0', m.text())) for m in Bs]
        pr = [m.text().count('opid-append-flag: probe') for m in Bs]
        ans = [l for m in Bs for l in m.text().splitlines() if 'flag-answer: probe' in l or 'append_rsv' in l][:12]
        assert acked == [1] * WAITERS, f'acknowledged abandons per waiter mount {acked} (sent {sent}), probes {pr}; probe answers other than FOREIGN_OPEN: {ans}'
        assert all(n <= WAITERS + 1 for n in sent), f'abandon requests per waiter mount {sent}'
        assert sent == sent_settled, f'abandons were sent while the waiters polled: {sent_settled} -> {sent}'
        assert all(n >= 20 for n in pr), f'the waiters did not poll with probes: {pr}'
        os.kill(A.p.pid, signal.SIGCONT)
        owner.join(60)
        assert not owner.is_alive() and owner_result == [REC], owner_result
        for t in ts: t.join(60)
        assert not any(t.is_alive() for t in ts) and res == [0] * WAITERS, f'waiter appends after the hold: {res}'
        want = sorted([b'a' * REC] + [bytes([98 + k]) * REC for k in range(WAITERS)])
        for m in [A] + Bs:
            for _ in range(30):
                data = (m.path / 'C0').read_bytes()
                if sorted(data[o:o + REC] for o in range(0, len(data), REC)) == want: break
                time.sleep(1)
            else:
                raise AssertionError(f'{m.path.name}: every record exactly once, got {len(data)} bytes')
    finally:
        if A:
            try: os.kill(A.p.pid, signal.SIGCONT)
            except OSError: pass
        for fd in peer_fds:
            os.close(fd)
        if fa is not None:
            os.close(fa)
        for m in [A] + Bs:
            if m: m.close()
        if helper: helper.stdin.close()
        c.stop_all(); shutil.rmtree(work, ignore_errors=True)
    print(f'k137 foreign hold: PASS ({WAITERS} waiter mounts: +{waiting} Raft entries in 6 s of waiting, idle +{idle}; '
          f'one acknowledged abandon each (requests sent {sent}), probes {pr}; every append completed once A released)')
    return 0


if __name__ == '__main__':
    sys.exit(main())
