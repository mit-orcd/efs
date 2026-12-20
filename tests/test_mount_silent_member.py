#!/usr/bin/env python3
"""A mount of three members of which one or two accept TCP connections and never answer (SIGSTOP).

The endpoints are given in node order. With one silent member (first, second or third) both groups are led by a member
that answers, so the cluster serves, and efs-fuse must have the mount up within BOUND seconds, in the background (the
command returns 0 once the mount serves) and with -f. With two silent members there is no quorum: the mount must fail
with the child's own error. Cases (arguments; default all, one cluster):

  background-N, foreground-N    member N (1, 2 or 3) is silent
  two-silent-background,
  two-silent-foreground         members 1 and 2 are silent
  early-exit                    no cluster at the endpoint: the background command fails at once with the child's own
                                error and must not say that it waited 30 s

Every case prints its time. Skipped (NOTRUN, exit 0) without /dev/fuse, fusermount3 or efs-fuse.
"""
import os, re, shutil, signal, socket, subprocess, sys, tempfile, time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from k33_daemons import Cluster, EFSD, MGMT, FUSE, SLOW, fuse_ok, place_leaders  # noqa: E402

# One silent member: discovery, protocol_check and the view each give it at most the 3 s declaration wait, and session
# start has two 5 s waits. Any 30 s wait left in the path exceeds this, and so does the parent's 30 s window.
BOUND = 25.0 * SLOW
# Two silent members: three steps pay both declaration waits (18 s), then session start gives up without a quorum after
# about 47 s. In the background the launcher's 30 s window ends first.
FAIL_BOUND = 80.0 * SLOW
WATCH = 150.0 * SLOW  # how long a start is watched, so a slow one is timed and not only refused
WAITED = 'did not start serving within 30s'
# K414: one message per start-up failure (test_k414_boot_bound.py's list)
STARTUP = ('no node reports a Raft export', 'did not start serving within', 'Could not discover cluster',
           'no node answered the protocol check', 'no member returned the committed membership record')
ALL = [f'{how}-{n}' for n in (1, 2, 3) for how in ('background', 'foreground')] + \
      ['two-silent-background', 'two-silent-foreground', 'early-exit']


def mounted(path):
    return f' {path} fuse' in Path('/proc/mounts').read_text()


def child_of(text):
    m = re.search(r'efs-fuse daemon pid=(\d+)', text)
    return int(m.group(1)) if m else None


def running(pid):
    """pid is still our efs-fuse (a recycled pid is not)."""
    try:
        return os.readlink(f'/proc/{pid}/exe') == str(FUSE)
    except OSError:
        return False


def stop_mount(p, mnt, text):
    """Unmount and end both efs-fuse processes of one start; every member answers again by now."""
    if mounted(mnt):
        if subprocess.run(['fusermount3', '-u', str(mnt)], capture_output=True).returncode:
            subprocess.run(['fusermount3', '-uz', str(mnt)], capture_output=True)
    pid = child_of(text())
    end = time.monotonic() + 40 * SLOW
    while time.monotonic() < end and (p.poll() is None or (pid and running(pid))):
        time.sleep(0.05)
    if p.poll() is None:
        p.kill()
        p.wait()
    if pid and running(pid):
        os.kill(pid, signal.SIGKILL)
    if mounted(mnt):
        subprocess.run(['fusermount3', '-uz', str(mnt)], capture_output=True)


def start(work, case, endpoints, env, foreground):
    mnt, logp = work / f'mnt-{case}', work / f'{case}.log'
    mnt.mkdir()
    argv = [str(FUSE), *endpoints, str(mnt)] + (['-f'] if foreground else [])
    with open(logp, 'w') as log:
        p = subprocess.Popen(argv, stdout=log, stderr=subprocess.STDOUT, env=env)
    return p, mnt, lambda: logp.read_text(errors='replace')


def silent_case(c, work, case, env):
    two = case.startswith('two-silent-')
    foreground = 'foreground' in case
    silent = (1, 2) if two else (int(case[-1]),)
    leader = next(i for i in (2, 3, 1) if i not in silent)
    place_leaders(c, leader)
    p = None
    try:
        for i in silent:
            c.procs[i].send_signal(signal.SIGSTOP)
        t0 = time.monotonic()
        p, mnt, text = start(work, case, [c.ep(i) for i in (1, 2, 3)], env, foreground)
        up = False
        while time.monotonic() - t0 < WATCH:
            rc = p.poll()
            # -f serves in this process; without it the command's exit status is the answer
            if foreground and rc is None and mounted(mnt) and 'fuse serving' in text():
                up = True
                break
            if rc is not None:
                up = not foreground and rc == 0 and mounted(mnt)
                break
            time.sleep(0.05)
        secs = time.monotonic() - t0
        listed = None
        if up:
            listed = subprocess.run(['ls', '-a', str(mnt)], capture_output=True, timeout=60 * SLOW).returncode
        verdict = f'{case}: mounted={up} after {secs:.1f} s, command exit {p.poll()}, ls of the mount rc={listed}'
        print(verdict, flush=True)
        if two:
            # log lines carry a time stamp
            errors = [m.group(0) for m in re.finditer(r'(ERROR: |Could not |membership view: no ).*', text())]
            print(f'{case}: ' + ' | '.join(errors), flush=True)
            good = not up and not mounted(mnt) and p.poll() not in (None, 0) and secs <= FAIL_BOUND and errors
        else:
            good = up and listed == 0 and secs <= BOUND
        bound = FAIL_BOUND if two else BOUND
        return None if good else f'{verdict} (bound {bound:.0f} s)\n{text()[-6000:]}'
    finally:
        for i in silent:
            c.procs[i].send_signal(signal.SIGCONT)
        if p:
            stop_mount(p, mnt, text)


def early_exit(work, env):
    with socket.socket() as s:      # bound, not listening: every connect is refused
        s.bind(('127.0.0.1', 0))
        t0 = time.monotonic()
        p, mnt, text = start(work, 'early-exit', [f'127.0.0.1:{s.getsockname()[1]}'], env, False)
        try:
            rc = p.wait(timeout=60 * SLOW)
            secs = time.monotonic() - t0
            out = text()
            verdict = (f'early-exit: command exit {rc} after {secs:.1f} s, child error printed='
                       f'{"Could not discover cluster" in out}, claims a 30 s wait={WAITED in out}')
            print(verdict, flush=True)
            good = rc == 1 and 'Could not discover cluster' in out and WAITED not in out and \
                sum(out.count(m) for m in STARTUP) == 1
            return None if good else f'{verdict}\n{out[-3000:]}'
        finally:
            stop_mount(p, mnt, text)


def main():
    for binary in (EFSD, MGMT, FUSE):
        if not binary.exists():
            sys.exit(f'{binary} missing: build it with make')
    if not fuse_ok():
        print('mount with a silent member: NOTRUN (no /dev/fuse, fusermount3 or efs-fuse)')
        return
    cases = sys.argv[1:] or ALL
    assert set(cases) <= set(ALL), cases
    env = {k: v for k, v in os.environ.items() if not k.startswith('EFS_FAULT_')}
    env['EFS_TRANSPORT'] = 'tcp'
    work = Path(tempfile.mkdtemp(prefix='efs-silent-', dir=os.environ.get('TMPDIR'))).resolve()
    c = Cluster(work, 'silent', [1, 2, 3], env)
    bad = []
    try:
        if any(case != 'early-exit' for case in cases):
            c.start(1)
            for i in (2, 3):
                c.start(i, join=1)
            for i in (1, 2, 3):
                c.wait_log(i, r'raft-host: formed: 3 members')
            assert [c.node_id(i) for i in (1, 2, 3)] == [1, 2, 3], 'SETUP: the endpoints are not in node order'
        for case in cases:
            b = early_exit(work, env) if case == 'early-exit' else silent_case(c, work, case, env)
            if b:
                bad.append(b)
    finally:
        c.stop_all()
        shutil.rmtree(work, ignore_errors=True)
    assert not bad, 'mount with a silent member FAIL:\n' + '\n'.join(bad)
    print(f'mount with a silent member: PASS ({" ".join(cases)})')


if __name__ == '__main__':
    main()
