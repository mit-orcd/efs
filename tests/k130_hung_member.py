#!/usr/bin/env python3
"""K130 measurement, BY HAND, not a gate and not in any make target (python3 tests/k130_hung_member.py with EFS_STORE_ROOT and TMPDIR under the run
directory; EFS_TRANSPORT=tcp; minutes per phase, e.g. 300 s for soak/recover). Findings: K449.

K130 measurement (not a gate): what a mount's calls cost while one member is hung but connected (SIGSTOP), after it is back
(SIGCONT), and while it is gone (SIGKILL: refused connects, the control).

Three members, one mount on member 1 (made while all are up, so it holds connections to the victim). K130H_VICTIM (default 2,
the leader of both groups; 3 is a follower) is stopped by its exact pid, the elections are waited for, then per phase N calls
(K130H_N, default 100) of each kind, each timed alone:
  stat-new   stat() of a name that does not exist (a lookup: ENOENT)
  mkdir      mkdir() of a new name
  create     open(O_CREAT|O_EXCL) + write 4 KiB + fsync() + close() of a new file
  rewrite    open + pwrite() of a whole 128 KiB chunk + fsync() of one of 4 files (the K130 REPORT / apply path)
  dirsync    mkdir() + fsync() of the directory     rename / chmod / unlink  of the files `create` made
  B-stat-A-new / B-create / B-mkdir  mount A creates (fsync()ed) or mkdirs in a directory, then mount B (member 3) stats the new name / creates /
             mkdirs in the same directory: the timed call is B's (the cross-mount hand-off of the directory)
  read-pre   open + pread() of a whole 128 KiB chunk written before the stop (pages dropped), a fresh file per call
  stat-old   stat() of an existing file          open-old  open(O_RDONLY) + read 4 KiB + close() of an existing file
Printed per kind: min / p50 / p90 / max (ms), the calls over 4 s with their index and start offset (the mount's own pacing shows in
the offsets: once, every Nth, or every call), the errnos, and the mount log's `node-dial-silent` and `inode-rpc: retry` counts of
the phase. Phases: up (control, nobody stopped), hung, cont (SIGCONT), killed (SIGKILL, the member is gone).
K130H_PHASES=up,hung,hung2,cont,killed to choose (hung2: 35 s later, still hung). K130H_NOWAIT=1: the hung phase starts at once, without waiting for the elections. An atexit SIGCONT covers the victim. Skipped (NOTRUN) without FUSE.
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
    for p in list(c.procs.values()):  # every member: a read-back arm stops others too
        try:
            os.kill(p.pid, signal.SIGCONT)
        except OSError:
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


def _rewrite(p, i):  # a whole-chunk rewrite and fsync: the REPORT / apply path of the K130 cells
    fd = os.open(p, os.O_RDWR | os.O_CREAT, 0o644)
    try:
        os.pwrite(fd, payload(f'{p}{i}', 128 * 1024), 0)
        os.fsync(fd)
    finally:
        os.close(fd)


def _dirsync(d, i):
    os.mkdir(d / f'ds{i}')
    fd = os.open(d, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _read_pre(p):  # a whole 128 KiB chunk written before the member was hung, its pages dropped
    fd = os.open(p, os.O_RDONLY)
    try:
        os.posix_fadvise(fd, 0, 0, os.POSIX_FADV_DONTNEED)
        assert len(os.pread(fd, 128 * 1024, 0)) == 128 * 1024
    finally:
        os.close(fd)


def make_pre(a):
    for ph in PHASES:
        (a.path / f'pre-{ph}').mkdir()
        for i in range(N):
            fd = os.open(a.path / f'pre-{ph}' / f'p{i}', os.O_RDWR | os.O_CREAT | os.O_EXCL, 0o644)
            os.pwrite(fd, payload(f'pre{ph}{i}', 128 * 1024), 0)
            os.fsync(fd)
            os.posix_fadvise(fd, 0, 0, os.POSIX_FADV_DONTNEED)
            os.close(fd)


PAT = re.compile(r'dial|admission|silent|marked down|probe|protocol|retry|slow-ok|node [0-9]+|membership|put-ticket')


def loglines(a, log0, t_wall0, limit=60):
    """The mount's log lines of the phase that name a dial, probe, down mark or retry, with their offset from the phase start."""
    from k130_order import epoch
    out = []
    for line in a.text()[log0:].splitlines():
        if PAT.search(line) and 'u1-' not in line:
            t = epoch(line)
            out.append(f'  +{t - t_wall0:7.2f} s {line[25:].strip()[:200]}' if t else f'  {line[:200]}')
    print(f'K130H mount log lines naming dial/probe/down/retry ({len(out)}):\n' + '\n'.join(out[:limit]), flush=True)


def soak(a, seconds):
    """One call per second for `seconds` s against the hung member, rotating stat-new / mkdir / small create+fsync, each timed."""
    d = a.path / 'soak'
    d.mkdir()
    log0, t_wall0, t0 = len(a.text()), time.time(), time.monotonic()
    rows = []
    for k in range(seconds):
        wait = t0 + k - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        kind = ('stat-new', 'mkdir', 'create')[k % 3]
        fn = {'stat-new': lambda: os.stat(d / f'n{k}'), 'mkdir': lambda: os.mkdir(d / f'd{k}'), 'create': lambda: _create(d / f'f{k}', k)}[kind]
        ms, e = timed(fn)
        rows.append((k, kind, ms, e))
    for kind in ('stat-new', 'mkdir', 'create'):
        v = sorted(r[2] for r in rows if r[1] == kind)
        print(f'K130H soak {kind:8s} n={len(v)} min {v[0]:.2f} p50 {v[len(v) // 2]:.2f} p90 {v[int(len(v) * .9)]:.2f} max {v[-1]:.1f} ms', flush=True)
    slow = [r for r in rows if r[2] >= 100]
    print(f'K130H soak {seconds} s, {len(rows)} calls, {len(slow)} over 100 ms, {sum(1 for r in rows if r[2] >= SLOWMS)} over {SLOWMS} ms: '
          + '; '.join(f'+{r[0]} s {r[1]} {r[2]:.0f} ms errno {r[3]}' for r in slow), flush=True)
    loglines(a, log0, t_wall0, 120)


def create_ino(p, k):
    fd = os.open(p, os.O_RDWR | os.O_CREAT | os.O_EXCL, 0o644)
    try:
        os.write(fd, payload(str(p), 4096))
        os.fsync(fd)
        return os.fstat(fd).st_ino
    finally:
        os.close(fd)


def frags_on(node, inos):
    """How many of these inodes have a fragment file for chunk 0 in node `node`'s store."""
    n = 0
    for ino in inos:
        g = f'{ino:020d}'
        d = c.dir / f'n{node}' / 'data/exports/1' / '/'.join(g[i:i + 4] for i in range(0, 20, 4)) / '0'
        n += bool(d.is_dir() and any(d.iterdir()))
    return n


def degraded_inos(a):
    return {int(m) for m in re.findall(r'put_fragments ino=(\d+) chunk=\d+ gen=\S+ nodes=\S+: degraded acknowledgement', a.text())}


def recover(a, how, seconds):
    """Durability after the member is back: how = cont (SIGSTOP then SIGCONT) or restart (SIGKILL then a new daemon from its store)."""
    from k130_order import epoch
    d = a.path / f'rec-{how}'
    d.mkdir()
    victim = c.procs[VICTIM].pid
    if how == 'cont':
        os.kill(victim, signal.SIGSTOP)
    else:
        c.expect_exit(VICTIM)
        os.kill(victim, signal.SIGKILL)
        c.wait_exit(VICTIM, timeout=30)
    print(f'K130H recover-{how}: leaders while the member is away: {leaders_off(VICTIM)} (node ids; member {VICTIM} is node {c.node_id(VICTIM)})', flush=True)
    hung = [create_ino(d / f'h{k}', k) for k in range(30)]  # written while the member is gone: degraded
    n_hung_deg = len(degraded_inos(a) & set(hung))
    pre = frags_on(VICTIM, hung)
    print(f'K130H recover-{how}: 30 files written while the member was {"hung" if how == "cont" else "killed"}: {n_hung_deg} logged degraded, '
          f'{pre} have a fragment file on member {VICTIM} before the return', flush=True)
    log0 = len(a.text())
    t_wall0 = time.time()
    if how == 'cont':
        os.kill(victim, signal.SIGCONT)
    else:
        c.restart(VICTIM)
        c.wait_members([1, 2, 3], 3)
    t_ret = time.time() - t_wall0
    print(f'K130H recover-{how}: member back (signal sent / daemon up) after {t_ret:.2f} s', flush=True)
    t0 = time.monotonic()
    rows, inos, extra = [], [], []
    marks = {k: None for k in (1, 2, 5, 10, 30, 60, 120, seconds - 1) if k < seconds}
    for k in range(seconds):
        wait = t0 + k - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        t = time.perf_counter()
        ino = create_ino(d / f'u{k}', k)
        rows.append((k, (time.perf_counter() - t) * 1000))
        inos.append(ino)
        if k == 5 or k == seconds - 1:  # a second mount started after the return: its first creates
            m = Mount(c, 1, f'mnt{"c" if k == 5 else "d"}')
            ci = [create_ino(m.path / f'c{k}-{j}', j) for j in range(5)]
            extra.append((k, m, ci))
            print(f'K130H recover-{how}: second mount at +{k} s: fragment files on member {VICTIM} right after its 5 creates {frags_on(VICTIM, ci)} of 5; after 1 s {(time.sleep(1), frags_on(VICTIM, ci))[1]}; after 3 s {(time.sleep(2), frags_on(VICTIM, ci))[1]}', flush=True)
        if k in marks:
            marks[k] = (frags_on(VICTIM, hung), frags_on(VICTIM, inos))
    deg = degraded_inos(a)
    seq = ''.join('D' if i in deg else 'F' for i in inos)
    first_full = next((k for k in range(seconds) if 'D' not in seq[k:]), None)
    last_deg = max((k for k in range(seconds) if seq[k] == 'D'), default=None)
    print(f'K130H recover-{how}: per second after the return (D degraded ack, F all fragments acknowledged): {seq}', flush=True)
    print(f'K130H recover-{how}: {seq.count("D")} degraded of {seconds}; last degraded create at second {last_deg}; every create from second {first_full} on is full; '
          f'create ms min {min(r[1] for r in rows):.1f} p50 {sorted(r[1] for r in rows)[seconds // 2]:.1f} max {max(r[1] for r in rows):.1f}', flush=True)
    for i in inos[:3]:
        ln = [l for l in a.text().splitlines() if f'put_fragments ino={i} ' in l]
        print(f'K130H recover-{how}: create of ino {i} (second {inos.index(i)}): ' + (ln[0][25:230] if ln else 'no degraded line'), flush=True)
    for k, (h, u) in sorted((k, v) for k, v in marks.items() if v):
        print(f'K130H recover-{how}: +{k} s: fragment files on member {VICTIM}: {h} of 30 degraded-while-away files, {u} of {k + 1} files created since the return', flush=True)
    for k, m, ci in extra:
        md = {int(x) for x in re.findall(r'put_fragments ino=(\d+) chunk=\d+ gen=\S+ nodes=\S+: degraded acknowledgement', m.text())}
        print(f'K130H recover-{how}: second mount started at +{k} s: first 5 creates degraded {[i in md for i in ci]}, fragment files on member {VICTIM} {frags_on(VICTIM, ci)} of 5', flush=True)
    lines = []
    for line in a.text()[log0:].splitlines():
        if 'put_fragments' not in line and 'u1-' not in line:
            t = epoch(line)
            lines.append(f'  +{t - t_wall0:7.2f} s {line[25:].strip()[:200]}' if t else f'  {line[:200]}')
    print(f'K130H recover-{how}: mount A log lines after the return other than put_fragments ({len(lines)}):\n' + '\n'.join(lines[:60]), flush=True)
    for i in (1, 2, 3):
        f = c.dir / f'n{i}.log'
        ls = [l for l in f.read_text(errors='replace').splitlines() if re.search(r'rebuilt ino=|rebuild', l) and (epoch(l) or 0) >= t_wall0]
        if ls:
            print(f'K130H recover-{how}: member {i} log: {len(ls)} rebuild line(s), first +{epoch(ls[0]) - t_wall0:.1f} s, last +{epoch(ls[-1]) - t_wall0:.1f} s: {ls[0][25:200]}', flush=True)
        else:
            print(f'K130H recover-{how}: member {i} log: no rebuild line after the return', flush=True)


def read_all(m, files):
    """Read every file through mount m and compare: [(name, ok, errno, ms)]."""
    out = []
    for name, want in files.items():
        t = time.perf_counter()
        e, ok = 0, False
        try:
            fd = os.open(m.path / name, os.O_RDONLY)
            try:
                ok = os.pread(fd, 8192, 0) == want
            finally:
                os.close(fd)
        except OSError as x:
            e = x.errno
        out.append((name, ok, e, (time.perf_counter() - t) * 1000))
    return out


def readback(a, how):
    """The files written while member VICTIM was away (30) and the first create after its return (1), read from fresh mounts with
    one other member stopped, so that the returned member's fragment is needed. K130H_RB_WAIT s are slept before the reads (the
    packer moves loose fragments older than 60 s into segments)."""
    d = a.path / f'rb-{how}'
    d.mkdir()
    victim = c.procs[VICTIM].pid
    files = {}

    def mk(name):
        p = d / name
        fd = os.open(p, os.O_RDWR | os.O_CREAT | os.O_EXCL, 0o644)
        try:
            data = payload(f'rb-{how}-{name}', 4096)
            os.write(fd, data)
            os.fsync(fd)
            files[f'rb-{how}/{name}'] = data
            return os.fstat(fd).st_ino
        finally:
            os.close(fd)
    if how == 'cont':
        os.kill(victim, signal.SIGSTOP)
    else:
        c.expect_exit(VICTIM)
        os.kill(victim, signal.SIGKILL)
        c.wait_exit(VICTIM, timeout=30)
    leaders_off(VICTIM)
    inos = [mk(f'h{k}') for k in range(30)]
    t_w = time.monotonic()
    if how == 'cont':
        os.kill(victim, signal.SIGCONT)
    else:
        c.restart(VICTIM)
        c.wait_members([1, 2, 3], 3)
    t_ret = time.monotonic()
    inos.append(mk('u0'))
    end = time.monotonic() + 30
    while frags_on(VICTIM, inos) < len(inos) and time.monotonic() < end:
        time.sleep(0.1)
    print(f'K130H readback-{how}: {len(files)} files written (30 while away, 1 right after the return); fragment files on member {VICTIM}: '
          f'{frags_on(VICTIM, inos)} of {len(inos)} after {time.monotonic() - t_ret:.1f} s', flush=True)
    time.sleep(float(os.environ.get('K130H_RB_WAIT', '0')))
    print(f'K130H readback-{how}: the reads start {time.monotonic() - t_w:.0f} s after the 30 files were written '
          f'(packer min_age 60 s: {"after" if time.monotonic() - t_w > 60 else "before"}); fragment files on member {VICTIM} now {frags_on(VICTIM, inos)} of {len(inos)}', flush=True)
    arms = [('all up', None, 1), ('member 3 stopped', 3, 1), ('member 1 stopped', 1, 3)]
    for label, stop, entry in arms:
        if stop:
            os.kill(c.procs[stop].pid, signal.SIGSTOP)
        t = time.monotonic()
        m = Mount(c, entry, f'mnt-rb{how[0]}{stop or 0}')
        t_mount = time.monotonic() - t
        res = read_all(m, files)
        ms = sorted(r[3] for r in res)
        errs = sorted({errno.errorcode[r[2]] for r in res if r[2]})
        bad = [r[0] for r in res if not r[1]]
        print(f'K130H readback-{how} [{label}, fresh mount on member {entry}, mount up in {t_mount:.1f} s]: {sum(r[1] for r in res)} of {len(res)} byte-exact; '
              f'errno {errs or "none"}; read ms min {ms[0]:.1f} p50 {ms[len(ms) // 2]:.1f} max {ms[-1]:.1f}; wall {sum(ms) / 1000:.1f} s'
              + (f'; NOT EXACT: {bad[:5]}' if bad else ''), flush=True)
        if stop:
            os.kill(c.procs[stop].pid, signal.SIGCONT)
            time.sleep(3)


def phase(name, a, tag):
    d = a.path / f'{tag}'
    t_phase = time.monotonic()
    m_ms, m_e = timed(d.mkdir)  # the phase's first calls are timed too: they are where a stall shows first
    db = b.path / tag  # the same directory through mount B (member 3)
    old = d / 'old'
    w_ms, w_e = timed(lambda: old.write_bytes(payload('old' + tag, 4096)))
    print(f'K130H {tag} first calls of the phase: mkdir {m_ms:.1f} ms (errno {m_e}), create+write+close {w_ms:.1f} ms (errno {w_e}), '
          f'{time.monotonic() - t_phase:.1f} s after the phase began', flush=True)
    log0, t_wall0 = len(a.text()), time.time()
    ops = {
        'stat-new': lambda i: os.stat(d / f'nx{i}'),
        'mkdir': lambda i: os.mkdir(d / f'dir{i}'),
        'create': lambda i: _create(d / f'f{i}', i),
        'rewrite': lambda i: _rewrite(d / f'rw{i % 4}', i),
        'dirsync': lambda i: _dirsync(d, i),
        'rename': lambda i: os.rename(d / f'f{i}', d / f'g{i}'),
        'chmod': lambda i: os.chmod(d / f'g{i}', 0o600),
        'unlink': lambda i: os.unlink(d / f'g{i}'),
        # cross-mount: A touches the directory (its create is fsync()ed), B's call on the same directory is the timed one
        'B-stat-A-new': (lambda i: _create(d / f'xa{i}', i), lambda i: os.stat(db / f'xa{i}')),
        'B-create': (lambda i: os.mkdir(d / f'xd{i}'), lambda i: _create(db / f'xd{i}/xb', i)),
        'B-mkdir': (lambda i: _create(d / f'xe{i}', i), lambda i: os.mkdir(db / f'xf{i}')),
        'read-pre': lambda i: _read_pre(a.path / f'pre-{tag}' / f'p{i}'),
        'stat-old': lambda i: os.stat(old),
        'open-old': lambda i: _open_old(old),
    }
    for kind, fn in ops.items():
        prep, fn = fn if isinstance(fn, tuple) else (None, fn)
        rows = []
        for i in range(N if kind in ('stat-new', 'mkdir', 'create', 'rewrite', 'dirsync', 'rename', 'chmod', 'unlink', 'B-stat-A-new', 'B-create', 'B-mkdir', 'read-pre') else max(20, N // 5)):
            if prep:
                prep(i)  # untimed: the other mount's step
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
    if os.environ.get('K130H_LOGLINES'):
        loglines(a, log0, t_wall0)
    print(f'K130H {tag}: mount log of the phase: node-dial-silent {len(re.findall("node-dial-silent", log))}, inode-rpc retry '
          f'{len(re.findall("inode-rpc: retry", log))}, put-ticket lost {len(re.findall("put-ticket: lost", log))}; wall {time.monotonic() - t_phase:.1f} s', flush=True)


try:
    c.start(1); c.start(2, join=1); c.start(3, join=1)
    for i in (1, 2, 3):
        c.wait_log(i, r'raft-host: formed: 3 members')
    c.wait_members([1, 2, 3], 3)
    place_leaders(c, VICTIM)
    a = Mount(c, 1, 'mnta')
    b = Mount(c, 3, 'mntb')
    make_pre(a)
    for k in range(3):
        (a.path / f'warm{k}').write_bytes(payload('warm', 4096))
    for ph in PHASES:
        if ph == 'up':
            phase('up', a, 'up')
        elif ph == 'hung':
            os.kill(c.procs[VICTIM].pid, signal.SIGSTOP)
            t = time.monotonic()
            if os.environ.get('K130H_NOWAIT'):  # the calls start at once, while the election is still to come
                print(f'K130H member {VICTIM} (pid {c.procs[VICTIM].pid}) stopped; the calls start at once', flush=True)
            else:
                print(f'K130H member {VICTIM} (pid {c.procs[VICTIM].pid}) stopped; leaders now {leaders_off(VICTIM)} after {time.monotonic() - t:.1f} s', flush=True)
            phase('hung', a, 'hung')
        elif ph == 'soak':  # a long run against the hung member (after the stop and, unless K130H_NOWAIT, the elections)
            os.kill(c.procs[VICTIM].pid, signal.SIGSTOP)
            if not os.environ.get('K130H_NOWAIT'):
                leaders_off(VICTIM)
            soak(a, int(os.environ.get('K130H_SOAK_S', '300')))
        elif ph in ('readback', 'readbackk'):
            readback(a, 'cont' if ph == 'readback' else 'restart')
        elif ph in ('recover', 'recoverk'):
            recover(a, 'cont' if ph == 'recover' else 'restart', int(os.environ.get('K130H_SOAK_S', '300')))
        elif ph == 'hung2':  # the member is still hung; the mounts' memory of it (EFS_NODE_DOWN_MS, 30 s) has run out
            time.sleep(35 * SLOW)
            phase('hung2', a, 'hung2')
        elif ph == 'cont':
            os.kill(c.procs[VICTIM].pid, signal.SIGCONT)
            time.sleep(3 * SLOW)
            phase('cont', a, 'cont')
        elif ph == 'killed':
            c.expect_exit(VICTIM)
            os.kill(c.procs[VICTIM].pid, signal.SIGKILL)
            c.wait_exit(VICTIM, timeout=30)
            t = time.monotonic()
            if os.environ.get('K130H_NOWAIT'):
                print(f'K130H member {VICTIM} killed; the calls start at once', flush=True)
            else:
                print(f'K130H member {VICTIM} killed; leaders now {leaders_off(VICTIM)} after {time.monotonic() - t:.1f} s', flush=True)
            phase('killed', a, 'killed')
    print('K130H done')
finally:
    _cont()
    c.stop_all()
    print('kept', work)
