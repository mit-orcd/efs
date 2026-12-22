#!/usr/bin/env python3
"""K452: `efs-fuse --stop` and `client.sh stop` reach a mount whose members are leaderless.

Three members, one mount on member 1; members 2 and 3 are stopped, so member 1 has no leader. Each stop command is
run with a bound (BOUND_S) and its time to return is measured: the stop request is delivered to the mount's control
socket when the command returns (rc 0, the mount's log shows the stop) inside the bound. Red: a command still
running at the bound (the stat of the mount waits for the leader). Reports each command's time; NOTRUN (77) without
FUSE or as root. The cell's own mount is ended with SIGTERM."""
import os, re, signal, subprocess, sys, tempfile, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import k33_daemons as k  # noqa: E402

BOUND_S = 10
ROOT = Path(__file__).resolve().parent.parent


def timed(cmd, env, cwd):
    t0 = time.monotonic()
    p = subprocess.Popen(cmd, env=env, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, **k.NO_COPY)
    try:
        out, _ = p.communicate(timeout=BOUND_S * k.SLOW)
        return p.returncode, time.monotonic() - t0, out
    except subprocess.TimeoutExpired:
        p.kill()
        out, _ = p.communicate()
        return None, time.monotonic() - t0, out


def main():
    if os.getuid() == 0 or not k.fuse_ok():
        print('NOTRUN: needs FUSE as non-root')
        return 77
    work = Path(tempfile.mkdtemp(prefix='k452-', dir=os.environ.get('TMPDIR')))
    env = {n: v for n, v in os.environ.items() if not n.startswith('EFS_FAULT_')}
    env.setdefault('EFS_TRANSPORT', 'tcp')
    c = k.Cluster(work, 'c', [1, 2, 3], env)
    bad = []
    try:
        for i in (1, 2, 3):
            c.start(i, join=None if i == 1 else 1)
        c.wait_members((1, 2, 3), 3, timeout=120)
        a = k.Mount(c, 1, 'a')
        a.wait_log(r'session uuid=[0-9a-f]{32}')
        (a.path / 'f2').write_bytes(b'x')
        for i in (2, 3):
            c.stop(i)
        # what client.sh stop does to the mount before it sends the stop (each alone, nothing is stopped yet)
        probes = [('python os.path.realpath', [sys.executable, '-c', 'import os,sys;os.path.realpath(sys.argv[1])', str(a.path)], None),
                  ('realpath -m', ['realpath', '-m', str(a.path)], None),
                  ('mountpoint -q', ['mountpoint', '-q', str(a.path)], None)]
        for name, cmd, cwd in (probes if 'probes' in sys.argv else ()):   # optional: a killed probe can stay stuck on the mount
            rc, secs, out = timed(cmd, c.env, cwd)
            print(f'REC probe {name}: rc {rc} in {secs:.1f} s', flush=True)
        # one stop command per run (a delivered stop detaches the mount): `direct` or `script`, and with `linkparent` the mount named through a symlinked parent
        which = sys.argv[1] if len(sys.argv) > 1 else 'direct'
        stop_path = a.path
        if 'linkparent' in sys.argv:   # the mount named through a symlinked parent directory
            (work / 'lnk').symlink_to(a.path.parent)
            stop_path = work / 'lnk' / a.path.name
        name, cmd, cwd = (('efs-fuse --stop', [str(k.FUSE), '--stop', str(stop_path)], None) if which == 'direct' else
                          ('client.sh stop', ['bash', '-x', 'scripts/client.sh', 'stop', str(stop_path)], ROOT))
        rc, secs, out = timed(cmd, c.env, cwd)
        print(f'REC {name}: rc {rc} in {secs:.1f} s (bound {BOUND_S * k.SLOW:.0f} s)', flush=True)
        if rc != 0:
            print('REC last trace lines:\n' + '\n'.join(out.strip().splitlines()[-12:]), flush=True)
        if rc is None:
            bad.append(f'{name} did not return inside {BOUND_S * k.SLOW:.0f} s: the stop request did not reach the mount')
        elif rc != 0:
            bad.append(f'{name} returned {rc}: {out.strip()[-300:]}')
        elif secs > 5:
            bad.append(f'{name} took {secs:.1f} s: it waited for something (efs-fuse --stop takes ~0 s)')
        a.p.send_signal(signal.SIGTERM)
        for i in (2, 3):
            c.start(i)
        try:
            a.p.wait(timeout=300 * k.SLOW)
        except subprocess.TimeoutExpired:
            bad.append('the mount did not end after the members continued')
        a.close()
    finally:
        c.stop_all()
    for b in bad:
        print('FAIL', b)
    print('PASS' if not bad else 'FAIL')
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main())
