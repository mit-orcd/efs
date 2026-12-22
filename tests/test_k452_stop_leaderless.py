#!/usr/bin/env python3
"""K452: `efs-fuse --stop` and `client.sh stop` reach a mount whose members are leaderless.

Three members, one mount on member 1; members 2 and 3 are stopped, so member 1 has no leader. One stop command per run.
`direct`: `efs-fuse --stop` returns 0 inside BOUND_S. `script`: `client.sh stop` unmounts inside BOUND_S (the request
reached the mount; /proc/mounts is read, nothing calls into the mount), then follows the client to its end, which
without a leader is the session end's own bound: it returns inside RETURN_S, with the revoke reason if it fails.
Red: the mount is never unmounted (a stat of it in client.sh waits for the leader). NOTRUN (77) without FUSE or as
root. The cell's own mount is ended with SIGTERM."""
import os, signal, subprocess, sys, tempfile, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import k33_daemons as k  # noqa: E402

BOUND_S = 5     # the stop request reaches the mount and it leaves /proc/mounts
RETURN_S = 60   # client.sh then follows the client to its end (the session end gives up after its own 15 s without a leader)
ROOT = Path(__file__).resolve().parent.parent


def timed(cmd, env, cwd, mount=None):
    """rc (None: killed at RETURN_S), seconds to return, seconds until `mount` left /proc/mounts (None: it did not), output."""
    out = tempfile.TemporaryFile('w+')
    t0 = time.monotonic()
    p = subprocess.Popen(cmd, env=env, cwd=cwd, stdout=out, stderr=subprocess.STDOUT, **k.NO_COPY)
    gone = None
    while time.monotonic() - t0 < RETURN_S * k.SLOW:
        if mount is not None and gone is None and not mount.mounted():   # /proc/mounts: no call into the mount
            gone = time.monotonic() - t0
        if p.poll() is not None:
            break
        time.sleep(0.05)
    secs = time.monotonic() - t0
    if p.poll() is None:
        p.kill()
        p.wait()
        rc = None
    else:
        rc = p.returncode
    out.seek(0)
    return rc, secs, gone, out.read()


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
            rc, secs, _, out = timed(cmd, c.env, cwd)
            print(f'REC probe {name}: rc {rc} in {secs:.1f} s', flush=True)
        # one stop command per run (a delivered stop detaches the mount): `direct` or `script`, and with `linkparent` the mount named through a symlinked parent
        which = sys.argv[1] if len(sys.argv) > 1 else 'direct'
        stop_path = a.path
        if 'linkparent' in sys.argv:
            (work / 'lnk').symlink_to(a.path.parent)
            stop_path = work / 'lnk' / a.path.name
        script = which == 'script'
        name, cmd, cwd = (('client.sh stop', ['bash', 'scripts/client.sh', 'stop', str(stop_path)], ROOT) if script else
                          ('efs-fuse --stop', [str(k.FUSE), '--stop', str(stop_path)], None))
        started = time.monotonic()
        rc, secs, gone, out = timed(cmd, c.env, cwd, a if script else None)
        print(f'REC {name}: rc {rc} in {secs:.1f} s; mount left /proc/mounts after {gone if gone is None else round(gone, 1)} s', flush=True)
        for line in out.strip().splitlines()[-4:]:
            print('REC out', line[:300], flush=True)
        if script:
            if gone is None or gone > BOUND_S * k.SLOW:
                bad.append(f'{name}: the mount was not unmounted inside {BOUND_S * k.SLOW:.0f} s: the stop request did not reach it')
            if rc is None:
                bad.append(f'{name} did not return inside {RETURN_S * k.SLOW:.0f} s')
            elif rc != 0 and 'revoke rc=' not in out:
                bad.append(f'{name} returned {rc} without the revoke reason')
        elif rc != 0 or secs > BOUND_S * k.SLOW:
            bad.append(f'{name} returned {rc} in {secs:.1f} s')
        # the client's own end, from the start of the stop command: client.sh waits for it; after efs-fuse --stop the
        # operator unmounts (fusermount3 -u, no call that needs a leader) and the process ends.
        if rc == 0 and not script:
            subprocess.run(['fusermount3', '-u', str(a.path)], timeout=BOUND_S * k.SLOW, **k.NO_COPY)
        try:
            a.p.wait(timeout=0.1 if rc is None else RETURN_S * k.SLOW)
            print(f'REC {name}: efs-fuse ended {time.monotonic() - started:.1f} s after the stop command started (exit {a.p.returncode})', flush=True)
        except subprocess.TimeoutExpired:
            print(f'REC {name}: efs-fuse still running {time.monotonic() - started:.1f} s after the stop command started', flush=True)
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
