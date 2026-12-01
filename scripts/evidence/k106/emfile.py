#!/usr/bin/env python3
"""K106 follow-up a: one member out of descriptors. It serves the connections it has and leaves new ones unanswered
(the kernel completes TCP, nothing accepts). Three loopback members, one mount, K106_THREADS (16) steady writers
(create, 256 KiB write, fsync, close); every K106_EVERY (10) s of the window K106_BURST (0) more writers run for 2 s,
which makes the mount dial. After K106_WARM (10) s member 3 stops accepting for K106_WINDOW (60) s, then accepts
again and the degraded count is polled to 0. K106_LEAD (1) is the member leading both metadata groups.

K106_MODE=shim (default): an LD_PRELOAD accept() answers EMFILE while a flag file exists; nothing else changes, on
any build. K106_MODE=prlimit: the real thing, member 3's descriptor limit lowered to what it has open, so its opens
and outbound connects fail too.

K106_LOGS=<dir> keeps the daemon and mount logs there. Stripes: distinct object generations in the members' `raft-host: rebuilt` lines plus marks still pending (the clients'
lines are capped at 100/s). Dials: member 3's listen queue (`ss`), which holds every connection made and not accepted,
whatever the client build; it stops near the backlog (512). Linux, FUSE, no root. From the repository root:
  TMPDIR=<dir> [EFS_EVIDENCE_PORTS=20000-20099 EFS_EVIDENCE_REUSE=1] python3 scripts/evidence/k106/emfile.py"""
import datetime, errno, os, re, resource, shutil, signal, subprocess, sys, tempfile, threading, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'tests'))
import k33_daemons as k  # noqa: E402
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'task-gg'))
import degraded  # noqa: E402

num = lambda name, d: int(os.environ.get(name, d))
THREADS, BURST, EVERY = num('K106_THREADS', 16), num('K106_BURST', 0), num('K106_EVERY', 10)
WARM, WINDOW, LEAD = num('K106_WARM', 10), num('K106_WINDOW', 60), num('K106_LEAD', 1)
MODE = os.environ.get('K106_MODE', 'shim')
SIZE = 256 * 1024
SHIM = r'''#define _GNU_SOURCE
#include <dlfcn.h>
#include <errno.h>
#include <stdlib.h>
#include <sys/socket.h>
#include <unistd.h>
int accept(int s, struct sockaddr *a, socklen_t *l) {
    const char *f = getenv("K106_NOACCEPT");
    if (f && !access(f, F_OK)) { errno = EMFILE; return -1; }
    int (*real)(int, struct sockaddr *, socklen_t *) =
        (int (*)(int, struct sockaddr *, socklen_t *))dlsym(RTLD_NEXT, "accept");
    return real(s, a, l);
}
'''
work = Path(tempfile.mkdtemp(prefix='efs-k106-emfile-', dir=os.environ.get('TMPDIR')))
env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
env.setdefault('EFS_TRANSPORT', 'tcp')
flag = work / 'noaccept'
extra = {}
if MODE == 'shim':
    (work / 'noaccept.c').write_text(SHIM)
    subprocess.run(['cc', '-shared', '-fPIC', '-O1', '-o', str(work / 'noaccept.so'), str(work / 'noaccept.c'), '-ldl'],
                   check=True)
    extra = {'LD_PRELOAD': str(work / 'noaccept.so'), 'K106_NOACCEPT': str(flag)}
else:
    assert MODE == 'prlimit', MODE
c = k.Cluster(work, 'c', (1, 2, 3), env)
stopping = threading.Event()


def queued():
    """Connections made to member 3 and not accepted: the listen socket's receive queue."""
    out = subprocess.run(['ss', '-Hltn', f'sport = :{c.ports[3]}'], capture_output=True, text=True).stdout.split()
    return int(out[1]) if out else -1


try:
    for i in (1, 2, 3):
        c.start(i, join=None if i == 1 else 1, quota='32G', extra_env=extra if i == 3 else None)
    c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
    k.place_leaders(c, LEAD, groups=(0, 2), timeout=15)
    m = k.Mount(c, 1, 'mnt')
    root = m.path / 'load'; root.mkdir()
    data = os.urandom(SIZE)
    calls = []  # (start, seconds, syscall, errno or 0, bytes written or None)
    files = []

    def call(name, fn, *a):
        t = time.monotonic()
        try:
            r = fn(*a)
        except OSError as e:
            calls.append((t, time.monotonic() - t, name, e.errno, None))
            raise
        calls.append((t, time.monotonic() - t, name, 0, r if name == 'write' else None))
        return r

    def one(path):
        fd = call('open', os.open, path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
        try:
            n = call('write', os.write, fd, data)
            call('fsync', os.fsync, fd)
        finally:
            call('close', os.close, fd)
        if n == SIZE:
            files.append(path)

    def run(t, until):
        d = root / f't{t}'; d.mkdir(exist_ok=True); n = 0
        while not stopping.is_set() and time.monotonic() < until():
            n += 1
            try:
                one(d / f'f{time.monotonic_ns()}-{n}')
            except OSError:
                pass

    steady = [threading.Thread(target=run, args=(i, lambda: float('inf'))) for i in range(THREADS)]
    [t.start() for t in steady]
    time.sleep(WARM)
    assert degraded.status(k, env, c)[0] == 0
    queue0 = queued()
    if MODE == 'shim':
        flag.touch()
    else:
        pid = c.procs[3].pid
        used = {int(x) for x in os.listdir(f'/proc/{pid}/fd')}
        old = resource.prlimit(pid, resource.RLIMIT_NOFILE)
        low = next(i for i in range(len(used) + 1) if i not in used)
        resource.prlimit(pid, resource.RLIMIT_NOFILE, (low, old[1]))
        print(f'  prlimit: member 3 had {len(used)} descriptors, soft limit {old[0]} -> {low}')
    begin, wall = time.monotonic(), time.time()
    extra_threads, queue, full, next_burst, burst_no = [], [], None, begin + 1, 0
    while (now := time.monotonic()) < begin + WINDOW:
        if BURST and now >= next_burst:
            until = now + 2
            ts = [threading.Thread(target=run, args=(1000 + i, lambda u=until: u)) for i in range(BURST)]
            [t.start() for t in ts]
            extra_threads += ts
            next_burst += EVERY; burst_no += 1
        q = queued()
        queue.append(q)
        if full is None and q >= 512:
            full = now - begin
        time.sleep(0.2)
    end = time.monotonic()
    queue.append(queued())
    if MODE == 'shim':
        flag.unlink()
    else:
        resource.prlimit(pid, resource.RLIMIT_NOFILE, old)
    stopping.set()
    [t.join(120) for t in steady + extra_threads]
    hung = sum(t.is_alive() for t in steady + extra_threads)
    drained, t0 = None, time.monotonic()
    while time.monotonic() - t0 < 300:  # about 200 rebuilds/s; the count below needs no 0
        s = degraded.status(k, env, c)
        if s[0] == 0:
            drained = time.monotonic() - end
            break
        time.sleep(0.5)
    short = sum(1 for p in files if p.stat().st_size != SIZE)
    wrong = sum(1 for p in files[:: max(1, len(files) // 300)] if p.read_bytes() != data)
    log = m.text()
    last = degraded.status(k, env, c)
    m.close()
    c.stop_all()
    marked_at = [datetime.datetime.fromisoformat(x + '+00:00').timestamp() - wall
             for x in re.findall(r'^([0-9T:.-]+)Z node-dial-silent', log, re.M)]
    if os.environ.get('K106_LOGS'):
        keep = Path(os.environ['K106_LOGS']) / work.name
        keep.mkdir(parents=True)
        for f in c.dir.glob('*.log'):
            shutil.copy(f, keep / f.name)
        print(f'  logs: {keep}')
    logs = [(c.dir / f'n{i}.log').read_text(errors='replace') for i in (1, 2, 3)]
    gens = {g for x in logs for g in re.findall(r'raft-host: rebuilt ino=\d+ ci=\d+ gen=([0-9a-f]+)', x)}
    stripes = len(gens) + (last[0] or 0)
    why = {}
    for w, marks in re.findall(r'published degraded for rebuild on return \(why=(\S+) marks=(\S+)\)', log):
        key = f'{w}/{"member-marked" if re.search(r"(?<![0-9])3:[AF]*D", marks) else "no-mark"}'
        why[key] = why.get(key, 0) + 1
    win = [x for x in calls if x[0] + x[1] >= begin and x[0] < end]
    errs = {}
    for x in calls:
        if x[3]:
            key = f'{x[2]}:{errno.errorcode.get(x[3], x[3])}'
            errs[key] = errs.get(key, 0) + 1
    short_writes = sum(1 for x in calls if x[4] is not None and x[4] != SIZE)
    done = sum(1 for x in win if x[2] == 'close' and not x[3] and x[0] < end)
    slow = lambda lo: sum(1 for x in win if x[1] >= lo)
    lat = sorted(x[1] for x in win) or [0]
    slow_by = {}
    for x in win:
        if x[1] >= 4.9:
            slow_by[x[2]] = slow_by.get(x[2], 0) + 1
    print(f'EMFILE mode={MODE} lead={LEAD} threads={THREADS}+{BURST}x{burst_no} window={WINDOW}s '
          f'stripes={stripes} ({stripes * 60 / WINDOW:.1f}/min; pending={last[0]} retired={last[2]} failures={last[3]}) '
          f'drained=+{"never" if drained is None else f"{drained:.1f}"}s after accept resumed')
    print(f'  files-closed-in-window={done} ({done / WINDOW:.0f}/s) calls={len(win)} >=1.9s={slow(1.9)} >=4.9s={slow(4.9)} '
          f'{slow_by} p99={lat[int(len(lat) * .99)]:.3f}s max={lat[-1]:.2f}s errors={errs} short-writes={short_writes} '
          f'hung-threads={hung} wrong-size={short} wrong-bytes={wrong}')
    print(f'  dials: listen-queue start={queue0} end={queue[-1]} max={max(queue)} backlog-full-at='
          f'{"-" if full is None else f"+{full:.0f}s"}')
    print(f'  mount: dial-silent={log.count("node-dial-silent")} at={[f"+{x:.1f}" for x in marked_at[:8]]} '
          f'waiter-cut={log.count("node-waiter-cut")} '
          f'degraded-lines={degraded.client(log)} why={why}')
    print(f'  member 3: accept-refused-lines={logs[2].count("backing off")} '
          f'rebuilt-lines={[x.count("raft-host: rebuilt ") for x in logs]}')
finally:
    stopping.set()  # an interrupted run: writers on a removed mount would loop for ever
    flag.unlink(missing_ok=True)
    for p in c.procs.values():
        if p.poll() is None:
            p.send_signal(signal.SIGCONT)
    c.stop_all()
    if not os.environ.get('K106_KEEP'):
        subprocess.run(['rm', '-rf', str(work)])
