#!/usr/bin/env python3
"""K452: `client.sh stop` reaches a mount whose members are leaderless and adds nothing to what efs-fuse itself takes.

Three members. First, with a healthy leader, efs-fuse's own exit time is measured (`efs-fuse --stop` + fusermount3 -u to
process exit). Then members 2 and 3 are stopped, so member 1 has no leader, and two mounts are stopped, each to its
efs-fuse process exit: `a` with `efs-fuse --stop` + fusermount3 -u, `b` with `client.sh stop`. Asserted:
  (a) client.sh returns within 1 s of the mount process's exit: of mount b's own, and of the time efs-fuse --stop
      takes to end mount a (the second is what a stat of the mount in the script breaks: 32 s on devel dc193cdf3);
  (b) mount b leaves /proc/mounts within 5 s (only /proc/mounts is read; nothing calls into the mount);
  (c) efs-fuse --stop: the process exits within the session-end deadline (the literal in sess_retry_until,
      src/common/session_revoke.c) plus the healthy exit time measured above;
and client.sh exits non-zero. `linkparent` (argv) names mount b
through a symlinked parent directory. NOTRUN (77) without FUSE or as root."""
import os, re, subprocess, sys, tempfile, threading, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import k33_daemons as k  # noqa: E402

UNMOUNT_S = 5
AFTER_EXIT_S = 1
KILL_S = 60     # a command still running is killed here; not an asserted bound
ROOT = Path(__file__).resolve().parent.parent


def session_end_bound_s():
    src = (ROOT / 'src/common/session_revoke.c').read_text()
    body = src[src.index('static int sess_retry_until('):]
    return int(re.search(r'tv_nsec/1000000\+(\d+);', body).group(1)) / 1000


def exit_watch(mount, t0):
    """A thread and a list that gets the seconds from t0 to the mount's efs-fuse exit."""
    seen = []
    def wait():
        mount.p.wait()
        seen.append(time.monotonic() - t0)
    th = threading.Thread(target=wait, daemon=True)
    th.start()
    return th, seen


def efs_stop(mount, env):
    """`efs-fuse --stop` + fusermount3 -u to the process exit: (rc of --stop, seconds or None)."""
    t0 = time.monotonic()
    th, seen = exit_watch(mount, t0)
    rc = subprocess.run([str(k.FUSE), '--stop', str(mount.path)], env=env, timeout=KILL_S, **k.NO_COPY).returncode
    subprocess.run(['fusermount3', '-u', str(mount.path)], timeout=KILL_S, **k.NO_COPY)
    th.join(KILL_S)
    return rc, seen[0] if seen else None


def script_stop(path, mount, env):
    """`client.sh stop`: rc (None: killed), seconds to return, to unmount and to the process exit (None: not), output."""
    out = tempfile.TemporaryFile('w+')
    t0 = time.monotonic()
    th, seen = exit_watch(mount, t0)
    p = subprocess.Popen(['bash', 'scripts/client.sh', 'stop', str(path)], env=env, cwd=ROOT, stdout=out,
                         stderr=subprocess.STDOUT, **k.NO_COPY)
    gone = None
    while time.monotonic() - t0 < KILL_S and p.poll() is None:
        if gone is None and not mount.mounted():
            gone = time.monotonic() - t0
        time.sleep(0.02)
    secs = time.monotonic() - t0
    rc = p.poll()
    if rc is None:
        p.kill()
        p.wait()
    th.join(AFTER_EXIT_S)
    out.seek(0)
    return rc, secs, gone, seen[0] if seen else None, out.read()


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
    try:
        for i in (1, 2, 3):
            c.start(i, join=None if i == 1 else 1)
        c.wait_members((1, 2, 3), 3, timeout=120)
        h = k.Mount(c, 1, 'h')
        h.wait_log(r'session uuid=[0-9a-f]{32}')
        rc, healthy = efs_stop(h, c.env)
        assert rc == 0 and healthy is not None, (rc, healthy)
        a, b = k.Mount(c, 1, 'a'), k.Mount(c, 1, 'b')
        for m in (a, b):
            m.wait_log(r'session uuid=[0-9a-f]{32}')
        for i in (2, 3):
            c.stop(i)
        rc_a, direct = efs_stop(a, c.env)
        stop_path = b.path
        if 'linkparent' in sys.argv:
            (work / 'lnk').symlink_to(b.path.parent)
            stop_path = work / 'lnk' / b.path.name
        rc, secs, gone, own, out = script_stop(stop_path, b, c.env)
        for line in out.strip().splitlines()[-3:]:
            print('REC out', line[:400], flush=True)
        f = lambda v: 'never' if v is None else f'{v:.3f}'
        print(f'REC measured: client.sh returned {secs:.3f} s (rc {rc}), its efs-fuse exited {f(own)} s, unmounted {f(gone)} s; '
              f'efs-fuse --stop exit {f(direct)} s (rc {rc_a}), healthy exit {healthy:.3f} s, deadline {bound:.3f} s', flush=True)
        if own is None or secs - own > AFTER_EXIT_S:
            bad.append(f'(a) client.sh returned more than {AFTER_EXIT_S} s after its efs-fuse exited')
        if direct is None or secs - direct > AFTER_EXIT_S:
            bad.append(f'(a) client.sh took {secs:.1f} s, efs-fuse --stop to exit {f(direct)} s: over {AFTER_EXIT_S} s more')
        if gone is None or gone > UNMOUNT_S:
            bad.append(f'(b) the mount was not unmounted inside {UNMOUNT_S} s')
        if direct is None or direct > bound + healthy:
            bad.append(f'(c) efs-fuse exited after {f(direct)} s, over the deadline {bound:.0f} s + healthy exit {healthy:.3f} s')
        if rc == 0:
            bad.append('client.sh stop exited 0 although the session end gave up')
        # K453: the mount log names the session and the fence command the operator runs, once.
        uuid = re.search(r'session uuid=([0-9a-f]{32})', b.text()).group(1)
        said = [l for l in b.text().splitlines()
                if 'session end gave up' in l and re.search(r'raft-session \S+ fence ' + uuid, l)]
        if len(said) != 1:
            bad.append(f'{len(said)} "session end gave up" lines name the fence command for {uuid}, want 1')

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
