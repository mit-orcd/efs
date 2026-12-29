#!/usr/bin/env python3
"""K614: a second SIGTERM (or SIGHUP) while efs-fuse finishes after its unmount.

A mount is stopped with SIGTERM while its three members are stopped (SIGSTOP), so the session revoke in
efs_fuse_destroy() waits for them and the finishing after the unmount lasts. Once the log says "finishing after
unmount" and /proc/<pid>/status shows SIGTERM is no longer caught (fuse_remove_signal_handlers ran), a second
SIGTERM is sent. Expected, as on a local file system: the process is not ended by the signal; it goes on, and once
the members run again it revokes its session and exits 0. On v1.0.2-alpha the second signal takes its default
action and ends the process before the revoke.

usage: test_k614_second_signal.py [TERM|HUP]      Skipped (77, NOTRUN) without FUSE.
"""
import os, signal, subprocess, sys, tempfile, time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import k33_daemons as k


def caught(pid, sig):
    for line in Path(f'/proc/{pid}/status').read_text().splitlines():
        if line.startswith('SigCgt:'):
            return bool(int(line.split()[1], 16) & (1 << (sig - 1)))
    raise RuntimeError('no SigCgt')


def fuse_type(path):
    out = subprocess.run(['findmnt', '-n', '-o', 'FSTYPE', '--mountpoint', str(path)], capture_output=True, text=True)
    return out.stdout.strip()


def wait_for(cond, timeout):
    end = time.time() + timeout
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.02)
    return cond()


def main():
    second = signal.SIGHUP if len(sys.argv) > 1 and sys.argv[1] == 'HUP' else signal.SIGTERM
    if os.getuid() == 0 or not k.fuse_ok():
        print('K614: NOTRUN (needs FUSE as non-root)')
        return 77
    work = Path(tempfile.mkdtemp(prefix='k614-', dir=os.environ.get('TMPDIR')))
    env = {n: v for n, v in os.environ.items() if not n.startswith('EFS_FAULT_')}
    env.setdefault('EFS_TRANSPORT', 'tcp')
    c = k.Cluster(work, 'c', [1, 2, 3], env)
    stopped = []
    verdict, detail = 'NOTRUN', ''
    m = None
    try:
        for i in (1, 2, 3):
            c.start(i, join=None if i == 1 else 1, quota='256M')
        c.wait_members((1, 2, 3), 3, timeout=120)
        m = k.Mount(c, 1, 'k614', env=env)
        fst = fuse_type(m.path)
        assert fst.startswith('fuse.efs'), f'{m.path}: findmnt says {fst!r}, not fuse.efs*'
        (m.path / 'f').write_bytes(b'k614' * 1024)
        assert (m.path / 'f').read_bytes() == b'k614' * 1024
        for i in (1, 2, 3):
            os.kill(c.procs[i].pid, signal.SIGSTOP)
            stopped.append(c.procs[i].pid)
        pid = m.p.pid
        assert caught(pid, signal.SIGTERM), 'SIGTERM not caught while the mount serves'
        os.kill(pid, signal.SIGTERM)
        if not wait_for(lambda: 'finishing after unmount' in m.text() or m.p.poll() is not None, 60):
            detail = 'the line "finishing after unmount" was not seen'
            return report(verdict, detail, m)
        if not wait_for(lambda: m.p.poll() is not None or not caught(pid, signal.SIGTERM), 30):
            detail = 'SIGTERM stayed caught after "finishing after unmount"'
            return report(verdict, detail, m)
        if m.p.poll() is not None:
            detail = f'efs-fuse ended (rc {m.p.returncode}) before the second signal'
            return report(verdict, detail, m)
        os.kill(pid, second)
        time.sleep(1.0)
        rc_after = m.p.poll()
        for p in stopped:
            os.kill(p, signal.SIGCONT)
        stopped = []
        try:
            rc = m.p.wait(timeout=120)
        except subprocess.TimeoutExpired:
            rc = None
        text = m.text()
        revoked = 'session revoked at unmount' in text
        name = signal.Signals(second).name
        detail = (f'second {name}: rc right after it {rc_after}, final rc {rc}, '
                  f'session revoked line {"seen" if revoked else "absent"}')
        if rc is not None and rc < 0 and -rc == second:
            verdict = 'RED'
        elif rc == 0 and revoked:
            verdict = 'GREEN'
        else:
            verdict = 'OTHER'
        return report(verdict, detail, m)
    finally:
        for p in stopped:
            try:
                os.kill(p, signal.SIGCONT)
            except ProcessLookupError:
                pass
        if m is not None and m.mounted():
            subprocess.run([k.tool('fusermount3'), '-u', str(m.path)], capture_output=True)
        c.stop_all()
        print('work', work, flush=True)


def report(verdict, detail, m):
    print(f'K614 {verdict}: {detail}', flush=True)
    if verdict != 'GREEN':
        print(m.text()[-2500:], flush=True)
    return 0 if verdict == 'GREEN' else 1


if __name__ == '__main__':
    sys.exit(main())
