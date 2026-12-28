#!/usr/bin/env python3
"""A mount of three members of which one or two accept TCP connections and never answer (SIGSTOP).

The endpoints are given in node order. With one silent member (first, second or third) both groups are led by a member
that answers, so the cluster serves, and efs-fuse must have the mount up within bound_for() seconds, in the background (the
command returns 0 once the mount serves) and with -f. With two silent members there is no quorum: the mount must fail
with the child's own error. Cases (arguments; default all, one cluster):

  background-N, foreground-N    member N (1, 2 or 3) is silent
  two-silent-background,
  two-silent-foreground         members 1 and 2 are silent
  resumed-3                     member 3 is silent at mount and resumed once the mount serves: the mark set at mount
                                must clear, and a write+fsync() and a read then use member 3, inside the 30 s down time
  down-3                        member 3 is killed (its port refuses): no declaration wait and no mark at mount
  early-exit                    no cluster at the endpoint: the background command fails at once with the child's own
                                error and must not say that it waited 30 s

Every case prints its time. Skipped (NOTRUN, exit 0) without /dev/fuse, fusermount3 or efs-fuse.
"""
import os, re, shutil, signal, socket, subprocess, sys, tempfile, time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from k33_daemons import Cluster, EFSD, MGMT, FUSE, SLOW, fuse_ok, payload, place_leaders  # noqa: E402

# One silent member costs whole declaration waits: protocol_check's (EFS_BOOT_DECLARE_MS, 3 s), and for member 1 (the
# first endpoint) discovery's 3 s before it too: efs_client_discover_nodes runs before the node table, so its verdict is
# not shared. Every later step uses protocol_check's (K449; before it member 1 took 14.1 s: the view waited 3 s and
# session start 5 s more). Above the waits, eight copies at once measured 0.1 s; OVERHEAD allows 1 s, under the
# smallest wait that could come back (3 s).
DECLARE_S, OVERHEAD_S = 3.0, 1.0


def bound_for(waits):
    return (waits * DECLARE_S + OVERHEAD_S) * SLOW


# Two silent members: there is no quorum, so the mount fails with an error (19 s measured, K449).
FAIL_BOUND = 80.0 * SLOW
WATCH = 150.0 * SLOW  # how long a start is watched, so a slow one is timed and not only refused
WAITED = 'did not start serving within 30s'
# K414: one message per start-up failure (test_k414_boot_bound.py's list)
STARTUP = ('no node reports a Raft export', 'did not start serving within', 'Could not discover cluster',
           'no node answered the protocol check', 'no member returned the committed membership record')
ALL = [f'{how}-{n}' for n in (1, 2, 3) for how in ('background', 'foreground')] + \
      ['resumed-3', 'down-3', 'two-silent-background', 'two-silent-foreground', 'early-exit']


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
            named = all(re.search(rf'No answer from node {i} \({re.escape(c.ep(i))}\)', text()) for i in silent)
            good = not up and not mounted(mnt) and p.poll() not in (None, 0) and secs <= FAIL_BOUND and errors and named
            bound = FAIL_BOUND
        else:
            bound = bound_for(2 if silent == (1,) else 1)
            good = up and listed == 0 and secs <= bound
        return None if good else f'{verdict} (bound {bound:.1f} s)\n{text()[-6000:]}'
    finally:
        for i in silent:
            c.procs[i].send_signal(signal.SIGCONT)
        if p:
            stop_mount(p, mnt, text)


def has_fragment(c, node, ino):
    g = f'{ino:020d}'
    d = c.dir / f'n{node}' / 'data/exports/1' / '/'.join(g[i:i + 4] for i in range(0, 20, 4)) / '0'
    return d.is_dir() and any(d.iterdir())


def resumed_case(c, work, case, env):
    place_leaders(c, 1)
    want = payload(case, 256 * 1024)
    p = None
    try:
        # written and unmounted before the stop, so the mount under test holds no page of it
        p, mnt, text = start(work, case + '-pre', [c.ep(1)], env, True)
        wait_serving(p, mnt, text)
        with open(mnt / 'old', 'wb') as f:
            f.write(want)
            f.flush()
            os.fsync(f.fileno())
        stop_mount(p, mnt, text)
        c.procs[3].send_signal(signal.SIGSTOP)
        p, mnt, text = start(work, case, [c.ep(i) for i in (1, 2, 3)], env, True)
        wait_serving(p, mnt, text)
        marked = 'node-dial-silent: node=3 marked down at mount' in text()
        c.procs[3].send_signal(signal.SIGCONT)
        t0 = time.monotonic()
        used, n = None, 0
        while used is None and time.monotonic() - t0 < 20 * SLOW:
            with open(mnt / f'new{n}', 'wb') as f:
                f.write(want[:4096])
                f.flush()
                os.fsync(f.fileno())
                ino = os.fstat(f.fileno()).st_ino
            # sent by this mount, not rebuilt later by the leader: no degraded acknowledgement for the file
            if has_fragment(c, 3, ino) and not re.search(rf'put_fragments ino={ino} .*degraded acknowledgement', text()):
                used = time.monotonic() - t0
            else:
                time.sleep(0.1)
            n += 1
        c.procs[2].send_signal(signal.SIGSTOP)  # 2+1: without member 2 the read needs member 3's fragment
        try:
            exact = (mnt / 'old').read_bytes() == want
        except OSError as e:
            exact = e.strerror
        done = time.monotonic() - t0
        verdict = (f'{case}: marked at mount={marked}, first fsync()ed file with a fragment on member 3 '
                   f'{"never" if used is None else f"{used:.1f} s"} after SIGCONT ({n} files), read without member 2 '
                   f'exact={exact}, done {done:.1f} s after SIGCONT')
        print(verdict, flush=True)
        good = marked and used is not None and used <= bound_for(1) and exact is True and done < 25.0
        return None if good else f'{verdict}\n{text()[-6000:]}'
    finally:
        for i in (2, 3):
            c.procs[i].send_signal(signal.SIGCONT)
        if p:
            stop_mount(p, mnt, text)


def down_case(c, work, case, env):
    place_leaders(c, 1)
    p = None
    try:
        c.expect_exit(3)
        c.procs[3].send_signal(signal.SIGKILL)
        c.wait_exit(3, timeout=30)
        t0 = time.monotonic()
        p, mnt, text = start(work, case, [c.ep(i) for i in (1, 2, 3)], env, True)
        wait_serving(p, mnt, text)
        secs = time.monotonic() - t0
        marked = 'marked down at mount' in text()
        verdict = f'{case}: mounted after {secs:.1f} s, marked at mount={marked}'
        print(verdict, flush=True)
        return None if not marked and secs <= bound_for(0) else f'{verdict}\n{text()[-6000:]}'
    finally:
        if p:
            stop_mount(p, mnt, text)
        c.start(3, join=1)
        c.wait_members([1, 2, 3], 3)


def wait_serving(p, mnt, text):
    end = time.monotonic() + WATCH
    while not (mounted(mnt) and 'fuse serving' in text()):
        assert p.poll() is None and time.monotonic() < end, f'{mnt.name}: mount did not come up\n{text()[-3000:]}'
        time.sleep(0.05)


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
    if os.environ.get('EFS_TRANSPORT') == 'rdma':
        print('test_mount_silent_member: NOTRUN (rdma asked; the silent member accepts TCP connections and never answers)')
        return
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
            if case == 'early-exit':
                b = early_exit(work, env)
            else:
                run = resumed_case if case.startswith('resumed-') else down_case if case.startswith('down-') else silent_case
                b = run(c, work, case, env)
            if b:
                bad.append(b)
    finally:
        c.stop_all()
        shutil.rmtree(work, ignore_errors=True)
    assert not bad, 'mount with a silent member FAIL:\n' + '\n'.join(bad)
    print(f'mount with a silent member: PASS ({" ".join(cases)})')


if __name__ == '__main__':
    main()
