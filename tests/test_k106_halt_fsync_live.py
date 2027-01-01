#!/usr/bin/env python3
"""K106 (batch R): fsync and close under a halted member. No operation may fail.

Three loopback daemons (tests/k33_daemons.py, the EFS_FAULTS efsd), both Raft groups led by node 3, one efs-fuse mount on
node 1. Four threads each loop create, 256 KiB write, fsync, close on their own files. After K106_BASE s (5) node 3, which
leads group 0 and holds a fragment of every stripe, is stopped (SIGSTOP); the load runs K106_HOLD s (20) more; node 3 is
resumed (SIGCONT) and the load ends after K106_TAIL s (5). Per operation: start, duration, errno (ops.jsonl in the work
directory); the client log stays there too.
FAIL on any operation error (this is the K106 reproducer; it is NOT in the make test-long list because it still fails with the K106
changes in 4 of 30 runs (2 put-window, 2 REPORT in flight), see docs/status/2026-11/k106-halt-fsync-20261112.md). The client log
reasons are printed: `stage=put-window` (the PUT window outlasting its 8 s waiter) and `report-slot-timeout`/`report-sync-fail`
(a REPORT already in flight to the halted leader; cut since
Nov 27, docs/status/2026-11/k106-halt-waits-20261127.md). K106_PUTWINDOW_ONLY=1 fails only on `stage=put-window`. Any
operation longer than K106_HOLD + the node-waiter verdict (EFS_NODE_PROBE_MS + EFS_NODE_ADMISSION_MS, 6 s) fails the run.
The test sets K106_QUOTA=16G itself (per-member quota; K106_QUOTA overrides it): at 1G a host fills the store within
about 25 s and the fsync failures that follow (EIO or errno 28 after 30 s) are not K106.
K481, by name only: python3 tests/test_k106_halt_fsync_live.py full_store
No member stopped, 1 GiB each. Write until fsync fails, statvfs shows no space, or 20 minutes elapse.
Every failure must be ENOSPC in under one second.
Variants for investigation only: K106_NOSTOP=1 (no member is stopped, any node-waiter-cut line fails: the false-cut check under
load, with large K106_SIZE), K106_META=1 (adds mkdir, stat, readdir, rename, unlink, rmdir to every iteration; refused together with K106_TRUNC), K106_THREADS, K106_SIZE (bytes), K106_STOP (node 1..3), K106_QUOTA (per-member quota, default 16G; at 1G the store fills and fsync fails after 30 s), K106_KEEP=1 keeps the work dir.
Skipped (NOTRUN, exit 0) without /dev/fuse, fusermount3 or efs-fuse. Usage: test_k106_halt_fsync_live.py (run by hand on a Linux host with FUSE, about 40 s)."""
import errno, json, os, re, signal, subprocess, sys, tempfile, threading, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import k33_daemons as k  # noqa: E402

if os.environ.get('K106_META') and os.environ.get('K106_TRUNC'):
    # meta_ops renames and unlinks each file before trunc_ops runs on it: every truncate would answer ENOENT
    sys.exit('K106 halt fsync: setup error: K106_META with K106_TRUNC; run them separately')
for b in (k.EFSD, k.MGMT):
    if not b.exists():
        sys.exit(f'{b} missing: run make first')
if not k.fuse_ok():
    print('K106 halt fsync: NOTRUN (no /dev/fuse, fusermount3 or efs-fuse)')
    sys.exit(0)

BASE, HOLD, TAIL = (float(os.environ.get(n, d)) for n, d in (('K106_BASE', 5), ('K106_HOLD', 20), ('K106_TAIL', 5)))
THREADS = int(os.environ.get('K106_THREADS', 4))
SIZE = int(os.environ.get('K106_SIZE', 256 * 1024))
STOP = int(os.environ.get('K106_STOP', 3))
META = bool(os.environ.get('K106_META'))  # also run the metadata requests (mkdir, stat, readdir, rename, unlink, rmdir) per iteration
TRUNC = bool(os.environ.get('K106_TRUNC'))  # also run truncate() and fallocate() per iteration (the 8 s limits K510 removed)
FULL_STORE = sys.argv[1:] == ['full_store']
NOSTOP = bool(os.environ.get('K106_NOSTOP'))
MOUNT_NODE = 1 if STOP != 1 else 2
# No operation may outlast the hold by more than the node-waiter verdict (EFS_NODE_PROBE_MS + EFS_NODE_ADMISSION_MS, read from
# the source): a longer one waited on the halted member beyond the point where the client declares it down.
_nc = (Path(__file__).resolve().parents[1] / 'src/client/node_cache.c').read_text()
VERDICT = sum(int(re.search(r'#define\s+%s\s+(\d+)' % n, _nc).group(1)) for n in ('EFS_NODE_PROBE_MS', 'EFS_NODE_ADMISSION_MS')) / 1000


def load(root, end, ops, lock):
    data = os.urandom(SIZE)

    def run(t):
        d = root / f't{t}'
        d.mkdir()
        def trunc_ops(n):
            def falloc():
                fd2 = os.open(d / f'f{n}', os.O_WRONLY)
                try:
                    os.posix_fallocate(fd2, 0, 2 * SIZE)
                finally:
                    os.close(fd2)
            for op, fn in (('truncate', lambda: os.truncate(d / f'f{n}', SIZE // 2)), ('fallocate', falloc)):
                t0 = time.time()
                e = 0
                try:
                    fn()
                except OSError as x:
                    e = x.errno
                with lock:
                    ops.append((t, op, t0, round(time.time() - t0, 4), e))

        def meta_ops(n):
            for op, fn in (('mkdir', lambda: os.mkdir(d / f'm{n}')), ('stat', lambda: os.stat(d / f'f{n}')),
                           ('readdir', lambda: os.listdir(d)), ('rename', lambda: os.rename(d / f'f{n}', d / f'g{n}')),
                           ('unlink', lambda: os.unlink(d / f'g{n}')), ('rmdir', lambda: os.rmdir(d / f'm{n}'))):
                t0 = time.time()
                e = 0
                try:
                    fn()
                except OSError as x:
                    e = x.errno
                with lock:
                    ops.append((t, op, t0, round(time.time() - t0, 4), e))

        n = 0
        while time.time() < end:
            n += 1
            fd = -1
            for op, fn in (('create', lambda: os.open(d / f'f{n}', os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)),
                           ('write', lambda: os.write(fd, data)), ('fsync', lambda: os.fsync(fd)),
                           ('close', lambda: os.close(fd))):
                t0 = time.time()
                e = 0
                try:
                    r = fn()
                    if op == 'create':
                        fd = r
                except OSError as x:
                    e = x.errno
                with lock:
                    ops.append((t, op, t0, round(time.time() - t0, 4), e))
                if e and op != 'close':
                    break
            else:
                if META:
                    meta_ops(n)
                if TRUNC:
                    trunc_ops(n)
                continue
            if fd >= 0 and op != 'close':
                try:
                    os.close(fd)
                except OSError:
                    pass
    ts = [threading.Thread(target=run, args=(i,)) for i in range(THREADS)]
    [t.start() for t in ts]
    [t.join() for t in ts]


def full_store(root, ops, mount, cluster):
    """K481 only. Stop issuing work at the first failure of fsync or a full statvfs."""
    lock = threading.Lock()
    stopped = threading.Event()
    start = time.monotonic()
    deadline = start + 20 * 60
    written = 0
    stop = []

    def finish(reason):  # called under lock
        if not stopped.is_set():
            stop.append((reason, written, time.monotonic() - start))
            stopped.set()

    def run(t):
        nonlocal written
        d = root / f't{t}'
        d.mkdir()
        payload = os.urandom(SIZE)
        n = 0
        while not stopped.is_set():
            with lock:
                if time.monotonic() >= deadline:
                    finish('deadline')
            if stopped.is_set():
                break
            n += 1
            fd = -1
            for op, fn in (('create', lambda: os.open(d / f'f{n}', os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)),
                           ('write', lambda: os.write(fd, payload)), ('fsync', lambda: os.fsync(fd)),
                           ('close', lambda: os.close(fd))):
                if op == 'close':
                    if fd < 0:
                        break
                elif stopped.is_set() or time.monotonic() >= deadline:
                    continue
                then = time.monotonic()
                error = 0
                try:
                    result = fn()
                    if op == 'create':
                        fd = result
                except OSError as exc:
                    error = exc.errno
                elapsed = time.monotonic() - then
                with lock:
                    if op == 'write' and not error:
                        written += result  # an accepted short write counts only its returned bytes
                    ops.append((t, op, then - start, elapsed, error, n))
                    if error and op == 'fsync':
                        finish('fsync')
                if error and op == 'create':
                    break
            if not stopped.is_set() and os.statvfs(root).f_bavail == 0:
                with lock:
                    finish('statvfs')

    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=THREADS) as pool:
        list(pool.map(run, range(THREADS)))
    reason, count, seconds = stop[0]
    space = os.statvfs(root)
    available = space.f_bavail * space.f_frsize
    print(f'K481 stop={reason} bytes={count} elapsed={seconds:.6f} rate={count / seconds:.1f} B/s '
          f'drained_bytes={written} available={available}', flush=True)
    errors = [o for o in ops if o[4]]
    for t, op, at, elapsed, e, n in errors:
        print(f'K481 t{t}/f{n} {op} errno={e} seconds={elapsed:.6f} at={at:.6f}', flush=True)
    log = mount.text()
    print(f'K481 put-window failures {log.count("stage=put-window")}', flush=True)
    if reason == 'deadline' or not any(o[1] == 'fsync' for o in errors):
        print('K481 NOTRUN: deadline or no failed fsync before available space reached zero')
        sys.exit(77)
    refused = sum(len(re.findall(r'put-upload refused fi=\d+ seq=\d+ rc=-11\b', cluster.last_run(i)))
                  for i in (1, 2, 3))
    print(f'K481 quota refusals in member logs: {refused}', flush=True)
    if available and not refused and not any(o[4] == errno.ENOSPC for o in errors) and 'quota exceeded' not in log.lower():
        print('K481 NOTRUN: failed fsync without evidence of a full store')
        sys.exit(77)
    bad = [o for o in errors if o[4] != errno.ENOSPC or o[3] >= 1]
    assert not bad, f'full store: {len(bad)} failed calls did not answer ENOSPC in under 1 s'


def main():
    work = Path(tempfile.mkdtemp(prefix='efs-k106-', dir=os.environ.get('TMPDIR')))
    env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
    env['EFS_TRANSPORT'] = os.environ.get('K106_TRANSPORT', 'tcp')  # rdma: the dial-bound RDMA run (K106_TRANSPORT=rdma EFS_RDMA_DEV=mlx5_0)
    if FULL_STORE:
        env['EFS_PUT_TICKET_DBG'] = '1'
    c = k.Cluster(work, 'c', (1, 2, 3), env)
    ok = False
    ops, lock = [], threading.Lock()
    try:
        for i in (1, 2, 3):
            c.start(i, join=None if i == 1 else 1, quota='1G' if FULL_STORE else os.environ.get('K106_QUOTA', '16G'))
        c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
        k.place_leaders(c, STOP, groups=(0, 2), timeout=15)
        m = k.Mount(c, MOUNT_NODE, 'mnt')
        root = m.path / 'k106'
        root.mkdir()
        if FULL_STORE:
            full_store(root, ops, m, c)
            ok = True
            return
        end = time.time() + BASE + HOLD + TAIL
        th = threading.Thread(target=load, args=(root, end, ops, lock))
        th.start()
        time.sleep(BASE)
        t_stop = time.time()
        if not NOSTOP:
            c.procs[STOP].send_signal(signal.SIGSTOP)
        try:
            time.sleep(HOLD)
        finally:
            c.procs[STOP].send_signal(signal.SIGCONT)
        th.join(timeout=120 * k.SLOW)
        assert not th.is_alive(), 'load did not finish'
        (work / 'ops.jsonl').write_text(''.join(json.dumps(o) + '\n' for o in ops))
        errs = [o for o in ops if o[4]]
        slow = max(ops, key=lambda o: o[3])
        print(f'K106 halt fsync: {len(ops)} ops, {len(errs)} errors, longest {slow[1]} {slow[3]} s '
              f'(stop at +{t_stop - (end - BASE - HOLD - TAIL):.1f} s), work {work}', flush=True)
        print(f'  slowest: thread={slow[0]} op={slow[1]} start=+{slow[2] - t_stop:.2f} s after the stop, {slow[2] - t_stop - HOLD:+.2f} s against the resume, dur={slow[3]} s errno={slow[4]}', flush=True)
        stats = [o[3] for o in ops if o[1] == 'stat']   # K488: the row's bound is on one stat()
        print(f'K106 stat: {len(stats)} stats, longest {max(stats, default=0)} s, bound {VERDICT:g} s', flush=True)
        for o in errs[:10]:
            print(f'  error thread={o[0]} op={o[1]} start=+{o[2] - t_stop:.2f} s after the stop dur={o[3]} s errno={o[4]}')
        log = m.text()
        pw = log.count('stage=put-window')
        rep = log.count('report-slot-timeout') + log.count('report-sync-fail')
        print(f'  client log: put-window failures {pw}, report-slot-timeout/report-sync-fail lines {rep}', flush=True)
        if NOSTOP:
            cuts = [l for l in log.splitlines() if 'node-waiter-cut:' in l or 'node-dial-silent:' in l]
            ms = [int(x) for i in (1, 2, 3) for x in re.findall(r'report-receipt [^\n]* ms=(\d+)', c.last_run(i))]
            print(f'  no member stopped: node-waiter-cut or node-dial-silent lines {len(cuts)}, REPORT receipt lines (1 s or longer, or an error) {len(ms)}, longest {max(ms, default=0)} ms', flush=True)
            assert not cuts, cuts[:3]
        assert slow[3] <= HOLD + VERDICT, f'longest operation {slow[1]} took {slow[3]} s, more than the hold {HOLD} s + the verdict {VERDICT} s'
        assert not pw, f'{pw} PUT window waits ended in EBUSY (stage=put-window)'
        assert not (errs and not os.environ.get('K106_PUTWINDOW_ONLY')), f'{len(errs)} operations failed (first: {errs[0]})'
        ok = True
    finally:
        for p in c.procs.values():
            if p.poll() is None:
                p.send_signal(signal.SIGCONT)
        (work / 'ops.jsonl').write_text(''.join(json.dumps(o) + '\n' for o in ops))
        c.stop_all()
        if ok and not os.environ.get('K106_KEEP'):
            subprocess.run(['rm', '-rf', str(work)])
        else:
            print(f'kept {work}', file=sys.stderr)


main()
