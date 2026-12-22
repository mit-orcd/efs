#!/usr/bin/env python3
"""K431 mounted cell: a mount whose session an operator fenced, with a writer holding unstored bytes, is stopped by
`client.sh stop --force-discard` (the documented route).

POSIX/ops terms. Three private members, one mount, a writer that write()s 4 MiB and keeps the file open (no fsync, no
close). `efs-mgmt raft-session fence <uuid>` fences the mount's session. Then `scripts/client.sh stop MNT` and
`scripts/client.sh stop --force-discard MNT` run from the tree. Required: the forced stop exits 0 within BOUND_S, prints
"force-discard" data-loss lines, and no efs-fuse of that mount is left; the stop, never a signal, ends the client.
Red on devel (Grok, K431): the forced stop prints "client stop stalled ... no progress for 30 s in phase draining step 1;
client remains alive", exits 1, and only SIGTERM ends the client.
The cell records for each command its output, exit code and wall time (printed as REC lines); `--record` prints them and
exits 0 whatever they are. Exits strict otherwise; NOTRUN is 77."""
import os, re, signal, subprocess, sys, tempfile, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import k33_daemons as k

ROOT = Path(__file__).resolve().parents[1]
BOUND_S = 60
RECORD = '--record' in sys.argv
CLOSE_FIRST = '--close-first' in sys.argv


def run(argv, secs):
    t = time.time()
    try:
        p = subprocess.run(argv, cwd=ROOT, capture_output=True, text=True, timeout=secs, **k.NO_COPY)
        return p.returncode, (p.stdout + p.stderr), time.time() - t
    except subprocess.TimeoutExpired as e:
        return 'TIMEOUT', ((e.stdout or b'') + (e.stderr or b'')).decode(errors='replace') if isinstance(e.stdout, bytes) else str(e.stdout), time.time() - t


def main():
    if os.getuid() == 0 or not k.fuse_ok():
        print('NOTRUN: needs FUSE as non-root')
        return 77
    work = Path(tempfile.mkdtemp(prefix='k431-', dir=os.environ.get('TMPDIR')))
    env = {n: v for n, v in os.environ.items() if not n.startswith('EFS_FAULT_')}
    env.setdefault('EFS_TRANSPORT', 'tcp')
    c = k.Cluster(work, 'c', [1, 2, 3], env)
    bad, fd, m = [], None, None
    try:
        for i in (1, 2, 3):
            c.start(i, join=None if i == 1 else 1, quota='256M')
        c.wait_members((1, 2, 3), 3, timeout=120)
        m = k.Mount(c, 1, 'm')
        m.wait_log(r'session uuid=[0-9a-f]{32}')
        uuid = re.search(r'session uuid=([0-9a-f]{32})', m.text()).group(1)
        fd = os.open(m.path / 'f', os.O_WRONLY | os.O_CREAT, 0o644)
        for _ in range(4):
            assert os.write(fd, os.urandom(1 << 20)) == 1 << 20
        rc, out, t = run([str(k.MGMT), 'raft-session', c.ep(1), 'fence', uuid], 120)
        print(f'REC fence rc={rc} {t:.1f}s\n{out.strip()[-400:]}', flush=True)
        if CLOSE_FIRST:    # the writer's close() returns EIO on a fenced session; it holds the mount no longer
            try:
                os.close(fd)
                print('REC close() returned 0', flush=True)
            except OSError as e:
                print(f'REC close() failed errno {e.errno} ({e.strerror})', flush=True)
            fd = None
        rc, out, t = run(['scripts/client.sh', 'stop', str(m.path)], 120)
        print(f'REC stop rc={rc} {t:.1f}s\n{out.strip()[-600:]}', flush=True)
        rc, out, t = run(['scripts/client.sh', 'stop', '--force-discard', str(m.path)], 180)
        print(f'REC stop --force-discard rc={rc} {t:.1f}s\n{out.strip()[-900:]}', flush=True)
        alive = m.p.poll() is None
        print(f'REC efs-fuse pid {m.p.pid} {"still running" if alive else "exited rc " + str(m.p.returncode)}', flush=True)
        if not RECORD:
            if rc != 0 or t > BOUND_S or 'force-discard' not in out or alive:
                bad.append(f'forced stop: rc {rc}, {t:.1f}s (bound {BOUND_S}), data-loss line {"force-discard" in out}, client alive {alive}')
        if alive:
            m.p.send_signal(signal.SIGTERM)   # the workaround, only to end this fixture
            try:
                m.p.wait(timeout=30)
            except subprocess.TimeoutExpired:
                m.p.kill(); m.p.wait()
    finally:
        if fd is not None:
            try: os.close(fd)
            except OSError: pass
        if m is not None and m in c.mounts:
            c.mounts.remove(m)
        if m is not None and m.mounted():
            subprocess.run([k.tool('fusermount3'), '-u', str(m.path)], **k.NO_COPY)
        c.stop_all()
    for b in bad:
        print('FAIL', b)
    print('kept', work)
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main())
