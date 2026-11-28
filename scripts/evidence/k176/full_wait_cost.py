#!/usr/bin/env python3
"""K176: what writers waiting on a full store cost, for a before/after comparison.

Three private members at a 24 MiB quota, one mount with the buffer budget of
tests/test_k176_full_store.py. A first mount fills the cluster; then W threads
of a second mount each call a blocking 1 MiB write() on their own file again and
again, whatever it returns. From WARM to WARM+WINDOW seconds after the writers
start (default 2 to 24) it takes the CPU seconds of the client and of the three members
(/proc/PID/stat) and counts what write() returned; the default window ends
before 30 s, so no call has reached its end and no member's verdict is final. A
later window with "stop" as the fourth argument shows what a mount costs once
its writers were refused and only hold their descriptors. Fragment PUTs the
members refused (efs-mgmt io-stats, put errors) and RDMA connections the client
set up (its "RDMA transport up" lines) are counted from the writers' start to
just after that window (a saturated member answers io-stats late, so the span is
timed and printed). IDLE seconds of the same mount before the writers start give
the CPU used anyway. The mount is then killed: what its held chunks do at
unmount is not measured. The writers run in a process of their own: a process
spawned by one holding their descriptors (efs-mgmt) closes them before exec,
and that close() waits for the flush on the full store.

Run from the root of a built tree, for each build to compare:
    python3 scripts/evidence/k176/full_wait_cost.py WRITERS [WARM WINDOW [again|stop]]
Needs FUSE, tests/faults/efsd, efs-fuse, efs-mgmt. On a shared host run it
through a wrapper that confines k33_daemons.free_port to the allowed ports.
"""
import collections, errno, faulthandler, os, re, subprocess, sys, tempfile, threading, time
from pathlib import Path
sys.path.insert(0, str(Path.cwd() / 'tests'))
from k33_daemons import Cluster, Mount, give_up_held, mgmt, payload  # noqa: E402

if sys.argv[1] == '--writers':   # the writers' process: one "time result" line per write()
    path, count, once = Path(sys.argv[2]), int(sys.argv[3]), sys.argv[4] == 'stop'

    def writer(i):
        fd = os.open(path / f'w{i}', os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
        data = payload(f'w{i}', 1 << 20)
        while True:
            try:
                got = 'full count' if os.write(fd, data) == len(data) else 'short'
            except OSError as e:
                if e.errno in (errno.ENOTCONN, errno.ECONNABORTED):
                    return   # the mount was killed: the measurement is over
                got = errno.errorcode.get(e.errno, str(e.errno))
            os.write(1, f'{time.monotonic()} {got}\n'.encode())   # one call per line: threads share stdout
            if once and got not in ('full count', 'short'):
                threading.Event().wait()   # refused: keep the descriptor, call nothing more

    ts = [threading.Thread(target=writer, args=(i,)) for i in range(count)]
    for t in ts:
        t.daemon = once
        t.start()
    if once:   # ends when the measurement kills the mount: a held descriptor then reports it
        while os.path.ismount(path):
            time.sleep(0.5)
        raise SystemExit(0)
    for t in ts:
        t.join()
    raise SystemExit(0)
WRITERS = int(sys.argv[1])
WARM, WINDOW = (float(a) for a in sys.argv[2:4]) if len(sys.argv) > 3 else (2.0, 22.0)
ON_REFUSAL = sys.argv[4] if len(sys.argv) > 4 else 'again'   # 'stop': no further call after an error
IDLE = 5.0
QUOTA, REQ = 24 << 20, 1 << 20
work = Path(tempfile.mkdtemp(prefix='efs-k176-cost-', dir=os.environ.get('TMPDIR')))
env = {k: v for k, v in os.environ.items() if not k.startswith('EFS_FAULT_')}
env.update(EFS_FAULT_PACK_MIN_AGE_MS='600000')
mount_env = dict(env, EFS_DCACHE_HARD_BYTES=str(32 << 20),
                 EFS_DCACHE_DRAIN_BYTES=str(32 << 20), EFS_DCACHE_BYTES=str(4 << 20))
c = Cluster(work, 'full', [1, 2, 3], env)


def cpu_s(pid):
    f = Path(f'/proc/{pid}/stat').read_text().rsplit(')', 1)[1].split()
    return (int(f[11]) + int(f[12])) / os.sysconf('SC_CLK_TCK')


def refused():
    total = 0
    for i in (1, 2, 3):
        rc, text = mgmt(env, 'io-stats', c.ep(i))
        m = re.search(r'put[^\n]*?\berrors=(\d+)', text)
        assert rc == 0 and m, text
        total += int(m[1])
    return total


def cpu(m):
    """(time, client CPU seconds, members' CPU seconds)."""
    return (time.monotonic(), cpu_s(m.p.pid), sum(cpu_s(c.procs[i].pid) for i in (1, 2, 3)))


def connections(m):
    return m.text().count('RDMA transport up')


def cores(a, b):
    return [(y - x) / (b[0] - a[0]) for x, y in zip(a[1:], b[1:])]


def phase(what):
    print(f'phase +{time.monotonic() - T0:.1f}s {what}', flush=True)


T0 = time.monotonic()
faulthandler.dump_traceback_later(240)   # a hung run names where, before timeout(1) ends it


try:
    quota = str(QUOTA >> 20) + 'M'
    c.start(1, quota=quota); c.start(2, join=1, quota=quota); c.start(3, join=1, quota=quota)
    for i in (1, 2, 3):
        c.wait_log(i, r'raft-host: formed: 3 members')
    phase('formed')
    filler = Mount(c, 1, 'mnt-f', env=mount_env)
    fd = os.open(filler.path / 'fill', os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
    try:
        for _ in range(96):
            os.write(fd, payload('fill', REQ))
            os.fsync(fd)
        raise AssertionError('the fill was never refused')
    except OSError as e:
        assert e.errno in (errno.ENOSPC, errno.EIO, errno.EAGAIN), e
    phase('filled')
    try:
        os.close(fd)
    except OSError:
        pass
    give_up_held(filler)
    m = Mount(c, 1, 'mnt-w', env=mount_env)
    phase('writer mount up')
    i0 = cpu(m)
    time.sleep(IDLE)       # measurement windows: nothing is ordered by these sleeps
    i1 = cpu(m)
    puts0, conns0 = refused(), connections(m)
    out = work / 'writes'
    start = time.monotonic()
    with open(out, 'w') as f:
        ws = subprocess.Popen([sys.executable, os.path.abspath(__file__), '--writers', str(m.path), str(WRITERS),
                               ON_REFUSAL],
                              stdout=f, cwd=os.getcwd())
    time.sleep(WARM)
    mid_puts, mid_at = refused(), time.monotonic()
    a = cpu(m)
    time.sleep(WINDOW)
    b = cpu(m)
    phase('window done')
    asked = time.monotonic()
    last_puts = refused()
    puts, conns = last_puts - puts0, connections(m) - conns0
    span = (asked + time.monotonic()) / 2 - start
    window_rate = (last_puts - mid_puts) / ((asked + time.monotonic()) / 2 - mid_at)
    used, idle = cores(a, b), cores(i0, i1)
    transport = re.search(r'efs-fuse: transport [^\n]*', m.text())
    m.p.kill()             # ends every blocked write(); stop_all() removes the mount
    ws.wait(30)
    phase('writers ended')
    seen = collections.Counter(
        r for at, r in (x.split(' ', 1) for x in out.read_text().split('\n') if ' ' in x)
        if a[0] <= float(at) < b[0])
    print(f'writers={WRITERS} on_refusal={ON_REFUSAL} warm={WARM:g}s cpu_window={b[0] - a[0]:.1f}s client_cores={used[0]:.3f} (idle {idle[0]:.3f}) '
          f'members_cores={used[1]:.3f} (idle {idle[1]:.3f}) writes={dict(seen)} refused_puts={puts} '
          f'over={span:.1f}s ({puts / span:.0f}/s, in the window {window_rate:.0f}/s) client_connections={conns} '
          f'per_refused_put={conns / puts if puts else 0:.5f} io_stats_took={time.monotonic() - asked:.1f}s '
          f'| {transport[0] if transport else "no transport line"}', flush=True)
finally:
    c.stop_all()
