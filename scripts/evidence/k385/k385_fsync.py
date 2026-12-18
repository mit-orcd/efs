#!/usr/bin/env python3
"""K385: what fsync() and close() return on a file whose stripe was recorded degraded right after node 3's
restart, and whether its bytes read back exact (through a second mount) before and after the rebuild.

Each restart writes W files of 4 MiB at once: even restarts write, fsync(), close(); odd restarts write,
close(), then open and fsync(). Run from a tree root (python3 scripts/evidence/k385/k385_fsync.py); stops after WANT restarts with a degraded
publication, so on a fixed tree it runs all ITERS and reports none."""
import os, re, sys, time
from pathlib import Path

test = Path.cwd() / 'tests/test_k36_recovery.py'
g = {'__file__': str(test)}
exec(compile(test.read_text().split('\nc = Cluster(work,')[0], str(test), 'exec'), g)
Cluster, Mount, up, work, env, mgmt, payload = (g[k] for k in ('Cluster', 'Mount', 'up', 'work', 'env', 'mgmt', 'payload'))
SIZE = 4 * 1024 * 1024 + 5


def degraded_count():
    rc, out = mgmt(c.env, 'status', c.ep(1))
    m = re.search(r'^Degraded chunks: (\d+) ', out, re.M)
    return int(m[1]) if m else None


def zero(limit=240):
    end = time.time() + limit
    while time.time() < end:
        if degraded_count() == 0:
            return
        time.sleep(0.2)
    raise AssertionError(f'STRIPES STILL DEGRADED after {limit} s: {degraded_count()}')


def call(fn, *a):
    try:
        fn(*a)
        return 0
    except OSError as e:
        return e.errno


def write_file(path, data, fsync_first):
    """errno of every call, 0 for success."""
    fd = os.open(path, os.O_WRONLY | os.O_CREAT, 0o644)
    rc = {}
    view, rc['write'] = memoryview(data), 0
    try:
        while view:
            view = view[os.write(fd, view):]
    except OSError as e:
        rc['write'] = e.errno
    if fsync_first:
        rc['fsync'] = call(os.fsync, fd)
        rc['close'] = call(os.close, fd)
    else:
        rc['close'] = call(os.close, fd)
        fd = os.open(path, os.O_WRONLY)
        rc['fsync'] = call(os.fsync, fd)
        rc['close2'] = call(os.close, fd)
    return rc


def read_ok(m, name):
    try:
        return 'exact' if (m.path / name).read_bytes() == payload(name, SIZE) else 'DIFFERS'
    except OSError as e:
        return f'errno {e.errno}'


c = Cluster(work, 'k36', [1, 2, 3, 4], env)
mounts, hits, stripes, bad = [], 0, 0, 0
try:
    c.start(1)
    c.start(2, join=1)
    c.start(3, join=1)
    for i in (1, 2, 3):
        c.wait_log(i, r'raft-host: formed: 3 members')
    a = Mount(c, 1, 'mnt-a')
    mounts.append(a)
    write_file(a.path / 'A', payload('A', SIZE), True)
    for it in range(int(os.environ.get('ITERS', '400'))):
        zero()
        c.stop(3)
        seen = len(a.logp.read_text(errors='replace'))
        c.restart(3)
        up(c, 3)
        name = f'R{it}'
        rc = write_file(a.path / name, payload(name, SIZE), it % 2 == 0)
        new = a.logp.read_text(errors='replace')[seen:].splitlines()
        deg = [x for x in new if 'degraded acknowledgement, fragment' in x]
        if any(rc.values()):
            bad += 1
            print(f'PROGRAM-VISIBLE ERROR iter {it} {rc} degraded={len(deg)}', flush=True)
        if not deg:
            continue
        hits += 1
        ino = (a.path / name).stat().st_ino
        chunks = [re.search(r'ino=(\d+) chunk=(\d+)', x).groups() for x in deg]
        assert all(int(i) == ino for i, _ in chunks), (ino, chunks)
        whole_acked = sum(any(f'put-att ino={i} ci={ci} attempt=2' in x and 'acked=111' in x for x in new)
                          for i, ci in chunks)
        stripes += len(deg)
        fresh = Mount(c, 1, f'mnt-r{it}')
        early = read_ok(fresh, name)
        fresh.close()
        zero()
        again = call(os.fsync, fd) if (fd := os.open(a.path / name, os.O_WRONLY)) >= 0 else None
        os.close(fd)
        late_m = Mount(c, 1, f'mnt-l{it}')
        late = read_ok(late_m, name)
        late_m.close()
        if early != 'exact' or late != 'exact' or again:
            bad += 1
        print(f'iter {it} order={"fsync,close" if it % 2 == 0 else "close,fsync"} rc={rc} degraded={len(deg)} '
              f'all_three_acked={whole_acked} read_before_rebuild={early} fsync_after_rebuild={again} '
              f'read_after_rebuild={late}', flush=True)
        if hits >= int(os.environ.get('WANT', '16')):
            break
    zero()
    print(f'restarts with a degraded publication: {hits}; stripes: {stripes}; files with any error or wrong '
          f'bytes: {bad}; Degraded chunks at end: {degraded_count()}')
finally:
    failed = sys.exc_info()[0] is not None
    for m in mounts:
        m.close()
    c.stop_all()
    if failed or os.environ.get('EFS_K36_KEEP'):
        print('kept', work)
