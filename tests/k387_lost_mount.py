#!/usr/bin/env python3
"""K387 lost mount, BY HAND (not a gate). Build with EFS_SERVER_MAX_CONNS 128. 3 members, 12 mounts x 8 writers started 6 s
apart; a mount whose 8 fsync() all fail is lost. Then, every 5 s for 10 minutes, on that mount only: open+write 1 MiB+
fsync+close of a new file, read() of a file another mount wrote (never read here before), stat() of another such file.
LOAD=0: the other mounts are closed first. LOAD=1: they stay and keep rewriting one file per writer.
Run from the tree root: python3 tests/k387_lost_mount.py ROUND OUTDIR   (env EFS_STORE_ROOT, TMPDIR, LOAD)."""
import errno, json, os, subprocess, sys, threading, time
from pathlib import Path
sys.path.insert(0, 'tests')
from k33_daemons import Cluster, Mount, fuse_ok

if not fuse_ok():
    print('LOST MOUNT: NOTRUN (FUSE unavailable)')
    raise SystemExit(2)
ROUND, OUT, LOAD = int(sys.argv[1]), Path(sys.argv[2]), os.environ.get('LOAD') == '1'
MOUNTS, WRITERS, SIZE, PERIOD, SPAN = 12, 8, 1 << 20, 5, float(os.environ.get('K387_SPAN', '600'))
OUT.mkdir(parents=True, exist_ok=True)
env = {k: v for k, v in os.environ.items() if not k.startswith(('EFS_FAULT_', 'EFS_TEST_'))}
fsync_rc, lock, stop = {}, threading.Lock(), threading.Event()


def expect(i, w):
    return bytes([65 + (i * WRITERS + w) % 26]) * SIZE


def err(e):
    return errno.errorcode.get(e.errno, str(e.errno))


def write_file(path, data):
    fd = os.open(path, os.O_CREAT | os.O_WRONLY | os.O_TRUNC, 0o644)
    try:
        if os.pwrite(fd, data, 0) != len(data):
            raise OSError(errno.EIO, 'short write')
        os.fsync(fd)
    finally:
        os.close(fd)


def writer(i, w, m):
    try:
        write_file(m.path / f'm{i}w{w}.dat', expect(i, w))
        rc = 'OK'
    except OSError as e:
        rc = err(e)
    with lock:
        fsync_rc[i, w] = rc
    if not LOAD:
        return
    while not stop.is_set():
        with lock:
            if sum(fsync_rc.get((i, k)) not in (None, 'OK') for k in range(WRITERS)) == WRITERS:
                return   # this mount is lost: it gets the probes only
        try:
            write_file(m.path / f'load-m{i}w{w}.dat', expect(i, w))
        except OSError:
            stop.wait(1)


def timed(fn):
    """Run one probe in a thread: (result, seconds); a call that does not return in 60 s is 'HUNG'."""
    out = []

    def run():
        t = time.monotonic()
        try:
            fn()
            out.append(('OK', time.monotonic() - t))
        except OSError as e:
            out.append((err(e), time.monotonic() - t))
    th = threading.Thread(target=run, daemon=True)
    th.start()
    th.join(60)
    return out[0] if out else ('HUNG', 60.0)


def member_conns(c):
    """The member's side: TCP sockets whose local port is its port, by state (LISTEN left out)."""
    out = subprocess.run(['ss', '-tanH'], capture_output=True, text=True).stdout
    port = {str(p): n for n, p in c.ports.items()}
    held = {n: {} for n in c.ports}
    for line in out.splitlines():
        f = line.split()
        n = port.get(f[3].rsplit(':', 1)[1]) if len(f) > 4 else None
        if n and f[0] != 'LISTEN':
            held[n][f[0]] = held[n].get(f[0], 0) + 1
    return held


def count(c, when):
    print('MEMBER CONNS', when, json.dumps(member_conns(c)), flush=True)


def lost_mounts():
    with lock:
        return [i for i in range(MOUNTS)
                if sum(fsync_rc.get((i, k)) not in (None, 'OK') for k in range(WRITERS)) == WRITERS]


def main():
    (OUT / 'c').mkdir(parents=True, exist_ok=True)
    c = Cluster(OUT / 'c', f'k387lost-{ROUND}', [1, 2, 3], env)
    c.start(1)
    c.start(2, join=1)
    c.start(3, join=1)
    for n in (1, 2, 3):
        c.wait_log(n, r'raft-host: formed: 3 members')
    c.wait_members([1, 2, 3], 3)
    mounts, threads = {}, []
    try:
        for i in range(MOUNTS):
            try:
                mounts[i] = Mount(c, (1, 2, 3, 1, 2)[i] if i < 5 else 1 + i % 3, f'w{i}-lost-{ROUND}', env=env)
            except AssertionError:
                continue
            for w in range(WRITERS):
                t = threading.Thread(target=writer, args=(i, w, mounts[i]), daemon=True)
                t.start()
                threads.append(t)
            if i < MOUNTS - 1:
                time.sleep(6)
            if LOAD and lost_mounts():
                break
        deadline = time.monotonic() + 300
        while len(fsync_rc) < len(threads) and time.monotonic() < deadline:
            if LOAD and lost_mounts():
                break
            time.sleep(1)
        if not lost_mounts():
            print('LOST MOUNT', json.dumps({'round': ROUND, 'lost': None, 'refused': MOUNTS - len(mounts),
                                            'fails': sorted(f'm{i}w{w}:{r}' for (i, w), r in fsync_rc.items() if r != 'OK')}))
            return
        lost = lost_mounts()[0]
        m = mounts[lost]
        old = [(i, w) for (i, w), r in sorted(fsync_rc.items()) if r == 'OK' and i != lost]
        count(c, 'mount lost')
        closed = []
        if not LOAD:
            stop.set()
            for i, x in mounts.items():
                if i != lost:
                    x.close()
                    closed.append(i)
        time.sleep(10)
        count(c, 'after closing the others' if closed else 'load running')
        print(f'lost mount {lost}, mounts {len(mounts)}, closed {closed}, old files {len(old)}, load {LOAD}', flush=True)
        t0, rows, k = time.monotonic(), [], 0
        while time.monotonic() - t0 < SPAN:
            at = time.monotonic() - t0
            i, w = old[(2 * k) % len(old)]
            j, v = old[(2 * k + 1) % len(old)]

            def read_old():
                if (m.path / f'm{i}w{w}.dat').read_bytes() != expect(i, w):
                    raise OSError(errno.EILSEQ, 'bytes differ')
            row = {'at': round(at, 1),
                   'write_fsync': timed(lambda: write_file(m.path / f'probe-{k}.dat', b'p' * SIZE)),
                   'read': timed(read_old),
                   'stat': timed(lambda: os.stat(m.path / f'm{j}w{v}.dat'))}
            rows.append(row)
            print('PROBE', json.dumps({n: (v if n == 'at' else [v[0], round(v[1], 2)]) for n, v in row.items()}), flush=True)
            k += 1
            time.sleep(max(0, PERIOD - (time.monotonic() - t0 - at)))
        count(c, 'after the probes')
        if LOAD:
            stop.set()
            for t in threads:
                t.join(120)
            time.sleep(10)
            count(c, 'load ended, every mount still up')
            for i, x in list(mounts.items()):
                if i != lost:
                    x.close()
            time.sleep(10)
            count(c, 'other mounts closed')
            m.close()
            time.sleep(10)
            count(c, 'lost mount closed')
        summary = {'round': ROUND, 'load': LOAD, 'lost': lost, 'mounts': len(mounts), 'probes': len(rows)}
        for op in ('write_fsync', 'read', 'stat'):
            ok = [r['at'] for r in rows if r[op][0] == 'OK']
            fails = sorted({r[op][0] for r in rows if r[op][0] != 'OK'})
            summary[op] = {'first_ok_s': ok[0] if ok else None, 'ok': len(ok), 'errors': fails,
                           'last_fail_s': max([r['at'] for r in rows if r[op][0] != 'OK'], default=None)}
        print('LOST MOUNT', json.dumps(summary))
    finally:
        stop.set()
        for x in mounts.values():
            try:
                x.close()
            except Exception as e:   # a lost mount may refuse to unmount cleanly: say so, keep going
                print('close failed', e)
        c.stop_all()


main()
