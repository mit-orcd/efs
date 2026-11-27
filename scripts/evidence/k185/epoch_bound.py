#!/usr/bin/env python3
"""epoch_bound.py: the seen-epoch table stays bounded on a live mount, and reads stay right while it is swept.

Three members on loopback, daemons on 18900 to 18999, mounts A (member 1) and B (member 2). B runs with a
1 MB row cache (EFS_CLIENT_META_MB=1) and EFS_STAGE_DBG=1, which prints one `epoch-sweep: kept= next=` line
per walk. A writes 1,500 files twice, 32 at a time (the second time through O_TRUNC, so each has an epoch); B reads all.
A then shrinks every file; B reads all of them again, each answer the old or the new content, and once more past
its 200 ms mapping freshness, each the new content. VERDICT PASS: no other answer, and B had dropped entries
before the shrink, so the later passes read files whose entry was gone.

A walk needs more than 4096 entries and a drop needs rows evicted from a cache of at least 16 MB, more files than a
300 s run writes here, so this runs only in a host copy with both floors lowered (sweep_floors.py).
"""
import itertools, os, re, shutil, socket, sys, tempfile, time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
root = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(root / 'tests'))
import k33_daemons as k  # noqa: E402

PORTS = itertools.count(18900)


def free_port(host=k.HOST, udp=False):
    for port in PORTS:
        assert port <= 18999, 'no free port left in 18900..18999'
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM if udp else socket.SOCK_STREAM) as s:
            try:
                s.bind((host, port))
            except OSError:
                continue
        return port


k.free_port = free_port
assert k.fuse_ok()
assert 'EPOCH_SWEEP_MIN 64u' in (root / 'src/client/ops.c').read_text(), 'run in a copy prepared by sweep_floors.py'
FILES = int(os.environ.get('K185_FILES') or 1500)
env = {key: value for key, value in os.environ.items() if not key.startswith('EFS_')}
env['EFS_TRANSPORT'] = 'tcp'
work = Path(tempfile.mkdtemp(prefix='efs-k185e-', dir=os.environ.get('TMPDIR')))
c = k.Cluster(work, 'k185e', [1, 2, 3], env)


def old(i):
    return (f'old-{i:08d}.' * 200).encode()


def new(i):
    return old(i)[:100 + i % 900]


def read(path):
    with open(path, 'rb') as f:
        return f.read()


def sweeps(mount):
    return [line for line in mount.logp.read_text(errors='replace').splitlines() if ' epoch-sweep: ' in line]  # the log stamps each line


def total(lines, key):
    return [int(re.search(key + r'=(\d+)', line).group(1)) for line in lines]


try:
    c.start(1)
    for i in (2, 3):
        c.start(i, join=1)
    for i in (1, 2, 3):
        c.wait_log(i, r'raft-host: formed: 3 members')
    A = k.Mount(c, 1, 'a')
    B = k.Mount(c, 2, 'b', env=dict(env, EFS_CLIENT_META_MB=os.environ.get('K185_META_MB') or '1', EFS_STAGE_DBG='1'))
    pool = ThreadPoolExecutor(32)

    def each(fn):
        return sum(pool.map(fn, range(FILES)))

    def write_twice(i):
        for data in (b'x', old(i)):
            with open(A.path / f'f{i}', 'wb') as f:
                f.write(data)
        return 0

    t = time.monotonic()
    each(write_twice)
    print(f'epoch-bound wrote {FILES} files twice in {time.monotonic() - t:.0f} s', flush=True)
    bad = each(lambda i: read(B.path / f'f{i}') != old(i))
    print(f'epoch-bound first pass: wrong={bad} at {time.monotonic() - t:.0f} s', flush=True)
    early = sum(total(sweeps(B), 'dropped'))
    print(f'epoch-bound dropped before the shrink={early}', flush=True)
    each(lambda i: os.truncate(A.path / f'f{i}', len(new(i))) or 0)
    print(f'epoch-bound shrunk at {time.monotonic() - t:.0f} s', flush=True)
    mixed = each(lambda i: read(B.path / f'f{i}') not in (old(i), new(i)))
    time.sleep(0.5)  # past B's 200 ms freshness; judges nothing before it
    late = each(lambda i: read(B.path / f'f{i}') != new(i))
    lines = sweeps(B)
    kept, dropped = total(lines, 'kept'), total(lines, 'dropped')
    print(f'epoch-bound after shrink: neither={mixed} not_new={late} at {time.monotonic() - t:.0f} s')
    print(f'epoch-bound files={FILES} sweeps={len(lines)} kept_max={max(kept, default=-1)} dropped={sum(dropped)} '
          f'first={lines[:3]} last={lines[-3:]}')
    ok = not (bad or mixed or late) and early > 0
    print(f'VERDICT K185 epoch-bound {"PASS" if ok else "FAIL"}')
    B.close()
    A.close()
finally:
    c.stop_all()
    shutil.rmtree(work, ignore_errors=True)
sys.exit(0 if ok else 1)
