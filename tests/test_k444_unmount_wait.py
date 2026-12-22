#!/usr/bin/env python3
"""K444: an unmount that waits for a metadata leader says so (D64: the wait itself is unchanged).

Three members, one mount on member 1 with a file stored through an earlier mount (the session has touched shards, so the session end has a revoke to run). Members 2 and 3 are stopped, so member 1 is a
voter with no leader. The mount is stopped (SIGTERM to efs-fuse, which runs the FUSE destroy: the drain, then the session end).
While the members are down the mount log must show a line naming what the unmount waits for
('efs-fuse: unmount: drain waiting for ...' or '... session end waiting for ...'), and when the session end gives up,
one line naming the session uuid and the fence command (K453, K442), and the wait itself is not changed here (the session end's own bound, D64). Then the
members restart and the file stored before the stop is whole on a second mount. Red on a build without the
lines: the log carries only 'finishing after unmount'.
NOTRUN (77) without FUSE or as root."""
import os, re, signal, subprocess, sys, tempfile, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import k33_daemons as k  # noqa: E402

FROZEN_S = 40   # how long the members stay down: the drain's own attempts run on their no-progress budget (D64), not a fixed end


def main():
    if os.getuid() == 0 or not k.fuse_ok():
        print('NOTRUN: needs FUSE as non-root')
        return 77
    work = Path(tempfile.mkdtemp(prefix='k444-', dir=os.environ.get('TMPDIR')))
    env = {n: v for n, v in os.environ.items() if not n.startswith('EFS_FAULT_')}
    env.setdefault('EFS_TRANSPORT', 'tcp')
    c = k.Cluster(work, 'c', [1, 2, 3], env)
    bad = []
    try:
        for i in (1, 2, 3):
            c.start(i, join=None if i == 1 else 1)
        c.wait_members((1, 2, 3), 3, timeout=120)
        # The file goes in through a first mount that is unmounted before the cell starts: a close() still giving its rights
        # back when the members stop is a second, silent wait (ll_release, 34 s in one run) before the destroy, and the
        # cell is about the destroy.
        w = k.Mount(c, 1, 'w')
        data = os.urandom(1 << 20)
        fd = os.open(w.path / 'f', os.O_CREAT | os.O_WRONLY, 0o644)
        os.write(fd, data)
        os.fsync(fd)
        os.close(fd)
        w.close()
        a = k.Mount(c, 1, 'a')
        a.wait_log(r'session uuid=[0-9a-f]{32}')
        assert (a.path / 'f').stat().st_size == len(data)
        for i in (2, 3):
            c.stop(i)   # member 1 alone: a voter with no majority, so no leader
        t0 = time.monotonic()
        a.p.send_signal(signal.SIGTERM)   # as the K234 run stopped its mount; scripts/client.sh stop stats the mount first and that stat waits for the leader too (K452)
        pat = r'efs-fuse: unmount: (?:drain|session end) waiting for .*$'   # the line names which of the two waits runs
        end = time.monotonic() + FROZEN_S * k.SLOW
        while time.monotonic() < end and a.p.poll() is None and not re.search(pat, a.text(), re.M):
            time.sleep(0.2)
        alive = a.p.poll() is None
        lines = re.findall(pat, a.text(), re.M)
        print(f'REC {time.monotonic() - t0:.1f} s after the stop, members down: efs-fuse alive {alive}; wait lines {len(lines)}', flush=True)
        for l in lines:
            print('REC', l, flush=True)
        if not lines:
            bad.append('no "unmount: waiting for" line while the unmount waited for a leader')
        # K442's invariant on the path where the session end gives up after its own 15 s (rc=-15) with the members still down:
        # the mount exits non-zero and prints one line naming the session uuid and the fence command the operator runs.
        uuid = re.search(r'session uuid=([0-9a-f]{32})', a.text()).group(1)
        try:
            a.p.wait(timeout=60 * k.SLOW)
        except subprocess.TimeoutExpired:
            bad.append('the unmount did not give up within 60 s with the members down')
        print(f'REC exit {a.p.returncode} with the members still down', flush=True)
        opline = [l for l in a.text().splitlines() if uuid in l and re.search(r'raft-session \S+ fence ' + uuid, l)]
        print(f'REC operator line(s) naming the uuid and the fence command: {len(opline)}', flush=True)
        for l in opline:
            print('REC', l[:400], flush=True)
        if a.p.returncode in (0, None):
            bad.append(f'exit {a.p.returncode} after a session end that gave up: want non-zero (K442)')
        if len(opline) != 1:
            bad.append(f'{len(opline)} lines name the session uuid and the fence command, want 1 (K442)')
        for i in (2, 3):
            c.start(i)   # same store, same endpoint
        c.wait_members((1, 2, 3), 3, timeout=120)
        b = k.Mount(c, 2, 'b')
        if (b.path / 'f').read_bytes() != data:
            bad.append('the file is not whole on a second mount')
        b.close()
        a.close()
    finally:
        c.stop_all()
    for b_ in bad:
        print('FAIL', b_)
    print('PASS' if not bad else 'FAIL')
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main())
