#!/usr/bin/env python3
"""K130 measurement (not a gate): what a mount's calls cost while one member is hung but connected (SIGSTOP), after it is back
(SIGCONT), and while it is gone (SIGKILL: refused connects, the control).

Three members, one mount on member 1 (made while all are up, so it holds connections to the victim). K130H_VICTIM (default 2,
the leader of both groups; 3 is a follower) is stopped by its exact pid, the elections are waited for, then per phase N calls
(K130H_N, default 100) of each kind, each timed alone:
  stat-new   stat() of a name that does not exist (a lookup: ENOENT)
  mkdir      mkdir() of a new name
  create     open(O_CREAT|O_EXCL) + write 4 KiB + fsync() + close() of a new file
  stat-old   stat() of an existing file          open-old  open(O_RDONLY) + read 4 KiB + close() of an existing file
Printed per kind: min / p50 / p90 / max (ms), the calls over 4 s with their index and start offset (the mount's own pacing shows in
the offsets: once, every Nth, or every call), the errnos, and the mount log's `node-dial-silent` and `inode-rpc: retry` counts of
the phase. Phases: up (control, nobody stopped), hung, cont (SIGCONT), killed (SIGKILL, the member is gone).
K130H_PHASES=up,hung,cont,killed to choose. An atexit SIGCONT covers the victim. Skipped (NOTRUN) without FUSE.
"""
import atexit, errno, os, re, signal, statistics, subprocess, sys, tempfile, time
from pathlib import Path
import k33_daemons
from k33_daemons import Cluster, Mount, fuse_ok, payload, place_leaders, SLOW

if not fuse_ok():
    print('K130 hung member: NOTRUN (FUSE unavailable)')
    raise SystemExit(0)
N = int(os.environ.get('K130H_N', '100'))
VICTIM = int(os.environ.get('K130H_VICTIM', '2'))
PHASES = os.environ.get('K130H_PHASES', 'up,hung,cont,killed').split(',')
SLOWMS = 4000
work = Path(tempfile.mkdtemp(prefix='efs-k130h-', dir=os.environ.get('TMPDIR')))
env = {k: v for k, v in os.environ.items() if not k.startswith(('EFS_FAULT_', 'EFS_TEST_'))}
c = Cluster(work, 'k130h', [1, 2, 3], env)


def _cont():
    try:
        os.kill(c.procs[VICTIM].pid, signal.SIGCONT)
    except (OSError, KeyError):
        pass


atexit.register(_cont)


def leaders_off(old, timeout=60):
    end = time.monotonic() + timeout * SLOW
    while time.monotonic() < end:
        p = subprocess.run([str(k33_daemons.MGMT), 'status', c.ep(1)], capture_output=True, text=True, env=c.env, timeout=120)
        led = {}
        for nid, rest in re.findall(r'^\s+node (\d+): leads (.*)$', p.stdout + p.stderr, re.M):
            for g in re.findall(r'group (\d+) \(term \d+\)', rest):
                led[int(g)] = int(nid)
        if all(g in led and led[g] != c.node_id(old) for g in (0, 2)):
            return led
        time.sleep(0.2)
    raise AssertionError('leaders did not leave member %d' % old)


def timed(fn):
    t = time.perf_counter()
    try:
        fn()
        e = 0
    except OSError as x:
        e = x.errno
    return (time.perf_counter() - t) * 1000, e


def _create(p, k):
    fd = os.open(p, os.O_RDWR | os.O_CREAT | os.O_EXCL, 0o644)
    try:
        os.write(fd, payload(str(p), 4096))
        os.fsync(fd)
    finally:
        os.close(fd)


def _open_old(p):
    fd = os.open(p, os.O_RDONLY)
    try:
        os.read(fd, 4096)
    finally:
        os.close(fd)


def phase(name, a, tag):
    d = a.path / f'{tag}'
    d.mkdir()
    old = d / 'old'
    old.write_bytes(payload('old' + tag, 4096))
    log0 = len(a.text())
    t_phase = time.monotonic()
    ops = {
        'stat-new': lambda i: os.stat(d / f'nx{i}'),
        'mkdir': lambda i: os.mkdir(d / f'dir{i}'),
        'create': lambda i: _create(d / f'f{i}', i),
        'stat-old': lambda i: os.stat(old),
        'open-old': lambda i: _open_old(old),
    }
    for kind, fn in ops.items():
        rows = []
        for i in range(N if kind in ('stat-new', 'mkdir', 'create') else max(20, N // 5)):
            t0 = time.monotonic() - t_phase
            ms, e = timed(lambda: fn(i))
            rows.append((ms, e, i, t0))
        ms = sorted(r[0] for r in rows)
        slow = [r for r in rows if r[0] >= SLOWMS]
        errs = {}
        for r in rows:
            if r[1]:
                errs[errno.errorcode[r[1]]] = errs.get(errno.errorcode[r[1]], 0) + 1
        q = lambda f: ms[min(len(ms) - 1, int(f * len(ms)))]
        print(f'K130H {tag} {kind:8s} n={len(rows)} min {ms[0]:.2f} p50 {q(.5):.2f} p90 {q(.9):.2f} max {ms[-1]:.1f} ms; '
              f'{len(slow)} call(s) >= {SLOWMS} ms at index/offset(s) {[(r[2], round(r[3], 1)) for r in slow][:12]}'
              f' (slow ms {[round(r[0]) for r in slow][:12]}); errno {errs or "none"}', flush=True)
    log = a.text()[log0:]
    print(f'K130H {tag}: mount log of the phase: node-dial-silent {len(re.findall("node-dial-silent", log))}, inode-rpc retry '
          f'{len(re.findall("inode-rpc: retry", log))}, put-ticket lost {len(re.findall("put-ticket: lost", log))}; wall {time.monotonic() - t_phase:.1f} s', flush=True)


try:
    c.start(1); c.start(2, join=1); c.start(3, join=1)
    for i in (1, 2, 3):
        c.wait_log(i, r'raft-host: formed: 3 members')
    c.wait_members([1, 2, 3], 3)
    place_leaders(c, VICTIM)
    a = Mount(c, 1, 'mnta')
    for k in range(3):
        (a.path / f'warm{k}').write_bytes(payload('warm', 4096))
    for ph in PHASES:
        if ph == 'up':
            phase('up', a, 'up')
        elif ph == 'hung':
            os.kill(c.procs[VICTIM].pid, signal.SIGSTOP)
            t = time.monotonic()
            print(f'K130H member {VICTIM} (pid {c.procs[VICTIM].pid}) stopped; leaders now {leaders_off(VICTIM)} after {time.monotonic() - t:.1f} s', flush=True)
            phase('hung', a, 'hung')
        elif ph == 'cont':
            os.kill(c.procs[VICTIM].pid, signal.SIGCONT)
            time.sleep(3 * SLOW)
            phase('cont', a, 'cont')
        elif ph == 'killed':
            c.expect_exit(VICTIM)
            os.kill(c.procs[VICTIM].pid, signal.SIGKILL)
            c.wait_exit(VICTIM, timeout=30)
            t = time.monotonic()
            print(f'K130H member {VICTIM} killed; leaders now {leaders_off(VICTIM)} after {time.monotonic() - t:.1f} s', flush=True)
            phase('killed', a, 'killed')
    print('K130H done')
finally:
    _cont()
    c.stop_all()
    print('kept', work)
