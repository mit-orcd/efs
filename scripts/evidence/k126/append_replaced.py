#!/usr/bin/env python3
"""K126 found beside (R2): what does a descriptor that mount B holds open do after mount A replaced or removed the file?

Three loopback daemons (tests/k33_daemons.py), leaders on node 3. Six cases, each on a fresh file `f` holding 100,000 bytes:
  append_rename  B holds f open O_APPEND and appends once; A then renames another file over f; B appends 10 more times.
  append_unlink  the same, A calls unlink(f).
  pwrite_rename  B holds f open O_WRONLY and pwrites once; A renames another file over f; B pwrites 10 more times.
  pwrite_unlink  the same, A calls unlink(f).
  appendsync_*   as append_*, with an fsync after each write (the shape of the K126 contention appenders).
For each: the errno and seconds of each of B's 10 next writes, then what a read through B's descriptor returns (the descriptors
are opened O_RDWR so that the read goes through the same open file), and what a fresh open of f on B returns.
I19 (docs/how-it-works/architecture.md): an inode with nlink=0 remains valid for pre-existing authorized open handles.
Run from the tree under test:  python3 scripts/evidence/k126/append_replaced.py  -> one `APPEND-REPLACED {json}` line per case.
TMPDIR on the test host; never /data1, /data2."""
import errno, json, os, subprocess, sys, tempfile, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'tests'))
import k33_daemons as k  # noqa: E402

N_AFTER = 10
CASES = (('append_rename', 'append', 'rename'), ('append_unlink', 'append', 'unlink'),
         ('pwrite_rename', 'pwrite', 'rename'), ('pwrite_unlink', 'pwrite', 'unlink'),
         ('appendsync_rename', 'append+fsync', 'rename'), ('appendsync_unlink', 'append+fsync', 'unlink'))


def one(a, b, name, mode, how):
    da, db = a.path / 'd', b.path / 'd'
    f, g = da / f'f_{name}', da / f'g_{name}'
    f.write_bytes(b'A' * 100000)
    g.write_bytes(b'G' * 3000)
    fb = db / f'f_{name}'
    flags = os.O_RDWR | (os.O_APPEND if mode.startswith('append') else 0)
    fd = os.open(fb, flags)
    res = dict(case=name, tree=Path(__file__).resolve().parents[3].name)

    def write(n):
        t = time.monotonic()
        try:
            if mode.startswith('append'):
                w = os.write(fd, b'B' * 1000)
                if mode.endswith('fsync'):
                    os.fsync(fd)
            else:
                w = os.pwrite(fd, b'B' * 1000, 1000 * n)
            err = 0
        except OSError as e:
            w, err = -1, e.errno
        return dict(n=n, wrote=w, errno=errno.errorcode.get(err, err) if err else 0, s=round(time.monotonic() - t, 2))
    res['before'] = write(0)
    t0 = time.monotonic()
    if how == 'rename':
        os.rename(g, f)
    else:
        os.unlink(f)
    res['replace_s'] = round(time.monotonic() - t0, 2)
    res['after'] = [write(n) for n in range(1, N_AFTER + 1)]
    try:
        os.lseek(fd, 0, 0)
        data = os.read(fd, 200000)
        res['read_through_fd'] = dict(bytes=len(data), first=data[:1].decode('latin1'), has_new_bytes=b'B' in data)
    except OSError as e:
        res['read_through_fd'] = dict(errno=errno.errorcode.get(e.errno, e.errno))
    try:
        fsync = os.fsync(fd)
        res['fsync'] = 0
    except OSError as e:
        res['fsync'] = errno.errorcode.get(e.errno, e.errno)
    try:
        os.close(fd)
        res['close'] = 0
    except OSError as e:
        res['close'] = errno.errorcode.get(e.errno, e.errno)
    try:
        fresh = fb.read_bytes()
        res['fresh_open'] = dict(bytes=len(fresh), first=fresh[:1].decode('latin1'))
    except OSError as e:
        res['fresh_open'] = dict(errno=errno.errorcode.get(e.errno, e.errno))
    print('APPEND-REPLACED ' + json.dumps(res), flush=True)
    return res


def race(a, b, rounds=200):
    """B reopens f by name (O_APPEND), writes 4096 bytes and fsyncs, in a loop, while A renames a new file over f `rounds`
    times (the shape of the review's contention appenders): the open can resolve the old inode just before the rename."""
    import threading
    da, db = a.path / 'd', b.path / 'd'
    f = da / 'race'
    f.write_bytes(b'A' * 4096)
    stop = threading.Event()
    bad = []
    n = [0]

    def appender():
        while not stop.is_set():
            t = time.monotonic()
            where = 'open'
            try:
                fd = os.open(db / 'race', os.O_WRONLY | os.O_APPEND)
                try:
                    where = 'write'
                    os.write(fd, b'B' * 4096)
                    where = 'fsync'
                    os.fsync(fd)
                finally:
                    where = 'close'
                    os.close(fd)
                n[0] += 1
            except OSError as e:
                bad.append(dict(where=where, errno=errno.errorcode.get(e.errno, e.errno), s=round(time.monotonic() - t, 2)))
    th = threading.Thread(target=appender)
    th.start()
    for i in range(rounds):
        g = da / 'race_new'
        g.write_bytes(b'N' * 100)
        os.rename(g, f)
    time.sleep(0.5)
    stop.set()
    th.join()
    print('APPEND-REPLACED-RACE ' + json.dumps(dict(tree=Path(__file__).resolve().parents[3].name, renames=rounds,
          appends_ok=n[0], failures=len(bad), first_failures=bad[:5])), flush=True)


def main():
    if not k.fuse_ok():
        print('NOTRUN: needs FUSE')
        return 0
    work = Path(tempfile.mkdtemp(prefix='efs-k126ar-', dir=os.environ.get('TMPDIR')))
    env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
    env.update(EFS_TRANSPORT='tcp', EFS_RAFT_DBG='1')
    c = k.Cluster(work, 'c', (1, 2, 3), env)
    try:
        for i in (1, 2, 3):
            c.start(i, join=None if i == 1 else 1)
        c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
        k.place_leaders(c, 3, groups=(0, 2), timeout=30)
        a = k.Mount(c, 1, 'mntA')
        b = k.Mount(c, 2, 'mntB')
        (a.path / 'd').mkdir()
        for name, mode, how in CASES:
            one(a, b, name, mode, how)
        race(a, b)
        for i in (1, 2):
            txt = c.last_run(i)
            print(f'node {i} log: append_rsv rc=-3: {txt.count("append_rsv rc=-3")}, append-abandon rc=-3: {txt.count("append-abandon rc=-3")}', flush=True)
        if os.environ.get('K126_KEEP'):
            print('kept', work)
            return 0
    finally:
        c.stop_all()
    subprocess.run(['rm', '-rf', str(work)])
    return 0


if __name__ == '__main__':
    sys.exit(main())
