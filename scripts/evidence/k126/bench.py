#!/usr/bin/env python3
"""K126 phase 3 measurements on a healthy loopback cluster (three efsd, tests/k33_daemons.py). Run from the tree under test:
  python3 scripts/evidence/k126/bench.py rates      # unlink and rename rates by victim kind, RPC counts, background refusals
  python3 scripts/evidence/k126/bench.py contention N   # N appenders (write+fsync) while 100 unlink/recreate and 100 rename-over cycles
Prints one JSON object per measurement line (prefix `K126-BENCH `). Environment: TMPDIR on the test host; never /data1, /data2.
Mount A (node 1) runs the unlink/rename calls; mount B (node 2) is "another client". Leaders are on node 3."""
import json, os, re, subprocess, sys, tempfile, threading, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'tests'))
import k33_daemons as k  # noqa: E402

N_FILES = int(os.environ.get('K126_N', '2000'))
N_REN = int(os.environ.get('K126_NREN', '500'))
SIZE = 256 * 1024
BLOB = b'x' * SIZE


def out(**kw):
    print('K126-BENCH ' + json.dumps(kw), flush=True)


def prof(mount):
    """cumulative (lookup, getattr, unlink, calls) from the last RPC-PROF line of the mount log."""
    last = None
    for line in mount.text().splitlines():
        if line.startswith('RPC-PROF'):
            last = line
    if not last:
        return None
    g = lambda key: int(re.search(key + r'=(\d+)', last).group(1))
    return dict(calls=g('calls'), lookup=g('lookup'), getattr=g('getattr'), unlink=g('unlink'))


def probe(mount, d):
    """a lookup RPC of a name that does not exist forces a profile dump (they are rate limited to one per 2 s)."""
    time.sleep(2.3)
    try:
        os.stat(d / ('probe-%d' % time.monotonic_ns()))
    except OSError:
        pass
    time.sleep(0.2)
    return prof(mount)


def delta(a, b):
    if not a or not b:
        return None
    r = {key: b[key] - a[key] for key in a}
    r['lookup'] -= 1   # the probe's own lookup
    r['calls'] -= 1
    return r


def make(kind, mount_a, mount_b, d_a, d_b, names, prefix):
    """create `names` under the directory so that, from client A's view, each file is of `kind`."""
    for n in names:
        if kind == 'a_empty':
            fd = os.open(d_a / n, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
            os.close(fd)
        elif kind == 'b_written_here':
            with open(d_a / n, 'wb') as h:
                h.write(BLOB)
        elif kind == 'c_written_elsewhere':
            with open(d_b / n, 'wb') as h:
                h.write(BLOB)
    if kind == 'c_written_elsewhere':
        end = time.time() + 60
        while time.time() < end and not all((d_a / n).exists() for n in names[-3:]):
            time.sleep(0.05)


def cluster(env_extra=None):
    work = Path(tempfile.mkdtemp(prefix='efs-k126b-', dir=os.environ.get('TMPDIR')))
    env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
    env['EFS_TRANSPORT'] = 'tcp'
    env.update(env_extra or {})
    c = k.Cluster(work, 'c', (1, 2, 3), env)
    for i in (1, 2, 3):
        c.start(i, join=None if i == 1 else 1)
    c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
    k.place_leaders(c, 3, groups=(0, 2), timeout=30)
    return work, c


def rates():
    work, c = cluster({'EFS_RPC_PROF': '1', 'EFS_RAFT_DBG': '1'})
    try:
        a, b = k.Mount(c, 1, 'mntA'), k.Mount(c, 2, 'mntB')
        for kind in ('a_empty', 'b_written_here', 'c_written_elsewhere'):
            for op in ('unlink', 'rename'):
                n = N_FILES if op == 'unlink' else N_REN
                dn = f'{op}-{kind}'
                (a.path / dn).mkdir()
                da, db = a.path / dn, b.path / dn
                end = time.time() + 30
                while time.time() < end and not db.exists():
                    time.sleep(0.05)
                names = [f'f{i:05d}' for i in range(n)]
                if op == 'unlink':
                    make(kind, a, b, da, db, names, 'f')
                    p0 = probe(a, da)
                    t0 = time.monotonic()
                    for nm in names:
                        os.unlink(da / nm)
                    dt = time.monotonic() - t0
                else:
                    make(kind, a, b, da, db, names, 't')      # the existing targets
                    for i in range(n):
                        with open(da / f's{i:05d}', 'wb') as h:
                            h.write(b's')
                    p0 = probe(a, da)
                    t0 = time.monotonic()
                    for i in range(n):
                        os.rename(da / f's{i:05d}', da / names[i])
                    dt = time.monotonic() - t0
                p1 = probe(a, da)
                out(measure='rate', op=op, kind=kind, n=n, seconds=round(dt, 3), per_s=round(n / dt, 1),
                    rpc=delta(p0, p1))
        # background movers: files written once (4 KiB), left alone for 10 s, then unlinked
        (a.path / 'idle').mkdir()
        nm = [f'g{i:05d}' for i in range(N_FILES)]
        for n in nm:
            with open(a.path / 'idle' / n, 'wb') as h:
                h.write(b'y' * 4096)
        a.close() if False else None
        before = sum(c.last_run(i).count('victim refused') for i in (1, 2, 3))
        time.sleep(10)
        p0 = probe(a, a.path / 'idle')
        t0 = time.monotonic()
        for n in nm:
            os.unlink(a.path / 'idle' / n)
        dt = time.monotonic() - t0
        p1 = probe(a, a.path / 'idle')
        after = sum(c.last_run(i).count('victim refused') for i in (1, 2, 3))
        out(measure='idle_unlinks', n=N_FILES, seconds=round(dt, 3), per_s=round(N_FILES / dt, 1),
            refusals=after - before, rpc=delta(p0, p1))
    finally:
        c.stop_all()
        subprocess.run(['rm', '-rf', str(work)])


def contention(nappend):
    work, c = cluster({'EFS_RAFT_DBG': '1'})
    try:
        a, b = k.Mount(c, 1, 'mntA'), k.Mount(c, 2, 'mntB')
        for op in ('unlink', 'rename'):
            dn = f'{op}-c{nappend}'
            (a.path / dn).mkdir()
            da, db = a.path / dn, b.path / dn
            end = time.time() + 30
            while time.time() < end and not db.exists():
                time.sleep(0.05)
            fa, fb = da / 'F', db / 'F'
            fd = os.open(fa, os.O_CREAT | os.O_WRONLY, 0o644)
            os.close(fd)
            stop = threading.Event()
            appended = [0]
            aerr = {}

            def appender():
                while not stop.is_set():
                    try:
                        fd = os.open(fb, os.O_WRONLY | os.O_APPEND)
                    except OSError:
                        time.sleep(0.001)
                        continue
                    try:
                        os.write(fd, b'p' * 4096)
                        os.fsync(fd)
                        appended[0] += 1
                    except OSError as e:
                        aerr[e.errno] = aerr.get(e.errno, 0) + 1
                    finally:
                        os.close(fd)
            ts = [threading.Thread(target=appender) for _ in range(nappend)]
            for t in ts:
                t.start()
            before = sum(c.last_run(i).count('victim refused') for i in (1, 2, 3))
            errs, longest, calls = {}, 0.0, 0
            for cyc in range(100):
                t0 = time.monotonic()
                try:
                    if op == 'unlink':
                        os.unlink(fa)
                    else:
                        tmp = da / f'T{cyc}'
                        with open(tmp, 'wb') as h:
                            h.write(b't')
                        t0 = time.monotonic()
                        os.rename(tmp, fa)
                except OSError as e:
                    errs[e.errno] = errs.get(e.errno, 0) + 1
                calls += 1
                longest = max(longest, time.monotonic() - t0)
                if op == 'unlink':
                    try:
                        fd = os.open(fa, os.O_CREAT | os.O_WRONLY, 0o644)
                        os.close(fd)
                    except OSError as e:
                        errs['create-%s' % e.errno] = errs.get('create-%s' % e.errno, 0) + 1
            stop.set()
            for t in ts:
                t.join()
            after = sum(c.last_run(i).count('victim refused') for i in (1, 2, 3))
            out(measure='contention', op=op, appenders=nappend, calls=calls, failed=errs, longest_s=round(longest, 3),
                refusals=after - before, appends_ok=appended[0], append_errors=aerr)
    finally:
        c.stop_all()
        subprocess.run(['rm', '-rf', str(work)])


if __name__ == '__main__':
    if not k.fuse_ok():
        print('NOTRUN: needs FUSE')
        sys.exit(0)
    if sys.argv[1] == 'rates':
        rates()
    else:
        contention(int(sys.argv[2]))
