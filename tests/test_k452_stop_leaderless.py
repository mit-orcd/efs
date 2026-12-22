#!/usr/bin/env python3
"""K452: `client.sh stop` reaches a mount whose members are leaderless and adds nothing to what efs-fuse itself takes.

Three members. First, with a healthy cluster, `client.sh stop` of one mount is timed: the script's own overhead.
Then members 2 and 3 are stopped, so member 1 has no leader, and two mounts are stopped, each to its efs-fuse process
exit: `a` with `efs-fuse --stop` + fusermount3 -u, `b` with `client.sh stop`. Asserted for client.sh:
  1. its mount leaves /proc/mounts within 5 s (only /proc/mounts is read; nothing calls into the mount);
  2. it returns within the session end's give-up bound (the deadline literal in sess_retry_until,
     src/common/session_revoke.c) plus the overhead measured above;
  3. it exits non-zero.
Red: the mount is never unmounted (a stat of it in client.sh waits for the leader). `linkparent` (argv) names mount b
through a symlinked parent directory. NOTRUN (77) without FUSE or as root."""
import os, re, subprocess, sys, tempfile, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import k33_daemons as k  # noqa: E402

UNMOUNT_S = 5
KILL_S = 60     # a command still running is killed here; not an asserted bound
ROOT = Path(__file__).resolve().parent.parent


def session_end_bound_s():
    src = (ROOT / 'src/common/session_revoke.c').read_text()
    body = src[src.index('static int sess_retry_until('):]
    return int(re.search(r'tv_nsec/1000000\+(\d+);', body).group(1)) / 1000


def timed(cmd, env, cwd, mount):
    """rc (None: killed), seconds to return, seconds until `mount` left /proc/mounts (None: it did not), output."""
    out = tempfile.TemporaryFile('w+')
    t0 = time.monotonic()
    p = subprocess.Popen(cmd, env=env, cwd=cwd, stdout=out, stderr=subprocess.STDOUT, **k.NO_COPY)
    gone = None
    while time.monotonic() - t0 < KILL_S:
        mount.p.poll()   # reap: a zombie efs-fuse reads as exited to the script either way
        if gone is None and not mount.mounted():
            gone = time.monotonic() - t0
        if p.poll() is not None:
            break
        time.sleep(0.05)
    secs = time.monotonic() - t0
    rc = p.poll()
    if rc is None:
        p.kill()
        p.wait()
    out.seek(0)
    return rc, secs, gone, out.read()


def exit_after(mount, t0, who):
    try:
        mount.p.wait(timeout=max(0.1, KILL_S - (time.monotonic() - t0)))
    except subprocess.TimeoutExpired:
        print(f'REC {who}: efs-fuse still running {time.monotonic() - t0:.1f} s after the stop', flush=True)
        return None
    secs = time.monotonic() - t0
    print(f'REC {who}: efs-fuse ended {secs:.1f} s after the stop started (exit {mount.p.returncode})', flush=True)
    return secs


def main():
    if os.getuid() == 0 or not k.fuse_ok():
        print('NOTRUN: needs FUSE as non-root')
        return 77
    bound = session_end_bound_s()
    work = Path(tempfile.mkdtemp(prefix='k452-', dir=os.environ.get('TMPDIR')))
    env = {n: v for n, v in os.environ.items() if not n.startswith('EFS_FAULT_')}
    env.setdefault('EFS_TRANSPORT', 'tcp')
    c = k.Cluster(work, 'c', [1, 2, 3], env)
    bad = []
    script = lambda path: ['bash', 'scripts/client.sh', 'stop', str(path)]
    try:
        for i in (1, 2, 3):
            c.start(i, join=None if i == 1 else 1)
        c.wait_members((1, 2, 3), 3, timeout=120)
        h = k.Mount(c, 1, 'h')
        h.wait_log(r'session uuid=[0-9a-f]{32}')
        rc, overhead, _, out = timed(script(h.path), c.env, ROOT, h)
        print(f'REC healthy client.sh stop: rc {rc} in {overhead:.2f} s (the script\'s overhead)', flush=True)
        assert rc == 0, out[-600:]
        h.p.wait(timeout=30)
        a, b = k.Mount(c, 1, 'a'), k.Mount(c, 1, 'b')
        for m in (a, b):
            m.wait_log(r'session uuid=[0-9a-f]{32}')
        for i in (2, 3):
            c.stop(i)

        t0 = time.monotonic()
        rc, secs, _, out = timed([str(k.FUSE), '--stop', str(a.path)], c.env, None, a)
        print(f'REC efs-fuse --stop: rc {rc} in {secs:.1f} s', flush=True)
        subprocess.run(['fusermount3', '-u', str(a.path)], timeout=KILL_S, **k.NO_COPY)
        direct = exit_after(a, t0, 'efs-fuse --stop')

        stop_path = b.path
        if 'linkparent' in sys.argv:
            (work / 'lnk').symlink_to(b.path.parent)
            stop_path = work / 'lnk' / b.path.name
        t0 = time.monotonic()
        rc, secs, gone, out = timed(script(stop_path), c.env, ROOT, b)
        print(f'REC client.sh stop: rc {rc} in {secs:.1f} s; mount left /proc/mounts after '
              f'{None if gone is None else round(gone, 2)} s', flush=True)
        for line in out.strip().splitlines()[-3:]:
            print('REC out', line[:400], flush=True)
        total = exit_after(b, t0, 'client.sh stop') if gone is not None else None
        if direct is not None and total is not None:
            print(f'REC client.sh surplus over efs-fuse --stop, to process exit: {max(total, secs) - direct:.1f} s', flush=True)
        if gone is None or gone > UNMOUNT_S:
            bad.append(f'client.sh stop: the mount was not unmounted inside {UNMOUNT_S} s')
        if rc is None or secs > bound + overhead:
            bad.append(f'client.sh stop returned after {secs:.1f} s, over the session end bound {bound:.0f} s + '
                       f'script overhead {overhead:.2f} s')
        if rc == 0:
            bad.append('client.sh stop exited 0 although the session end gave up')

        for i in (2, 3):
            c.start(i)
        for m in (h, a, b):
            m.close()
    finally:
        c.stop_all()
    for msg in bad:
        print('FAIL', msg)
    print('PASS' if not bad else 'FAIL')
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main())
