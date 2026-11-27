#!/usr/bin/env python3
"""K185 gate: what mount B reads while mount A, on another member, shrinks or rewrites a file.

Three members on loopback (tests/k33_daemons.py), private stores under TMPDIR, mounts A (node 1) and B (node 2).
Content is random non-zero bytes, so a zero in a read is never file content. No step waits a fixed time: after each
step of A the test waits until a member's own getattr shows the expected size; where B's 200 ms mapping freshness
decides, B's read is repeated, every answer in the allowed set, until the "must" answer or past the window
(docs/status/2026-11/k185-read-truncate-20261127.md, Tests).

  steps  B holds the file open: shrink (after open or fstat), a chunk wholly past the cut, a split and an aligned
         512 KiB read, a rewrite followed step by step, shrink then grow
  race   B reads in a loop while A shrinks and rewrites: no zero past a new end; a file read by one request never
         mixes old bytes with another length
  gone   (tests/faults/mapttl-client: a mapping stays fresh for 10 minutes) the objects of a chunk are removed under
         B's fresh mapping: B pulls it again and answers from the new version; with the objects left, the old bytes

Skipped (NOTRUN, exit 0) without /dev/fuse, fusermount3 or efs-fuse. EFS_K185_PARTS=steps,race,gone
EFS_K185_RACE_S=20.
"""
import hashlib, os, random, shutil, sys, tempfile, threading, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import k33_daemons  # noqa: E402
from k33_daemons import Cluster, Mount, EFSD, MGMT, fuse_ok, mgmt  # noqa: E402

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / 'scripts'))
import b_checks  # noqa: E402

TTL_CLIENT = root / 'tests/faults/mapttl-client'
for binary in (EFSD, MGMT, TTL_CLIENT):
    if not binary.exists():
        sys.exit(f'{binary} missing: build it with make')
if not fuse_ok():
    print('K185 read/truncate: NOTRUN (no /dev/fuse, fusermount3 or efs-fuse)')
    sys.exit(0)

K = 1024
CS = 128 * K
REQUEST = 512 * K
NZ = bytes([1] + list(range(1, 256)))
WINDOW = 0.5  # reads repeat past B's 200 ms freshness
parts = (os.environ.get('EFS_K185_PARTS') or 'steps,race,gone').split(',')
env = {k: v for k, v in os.environ.items() if not k.startswith('EFS_FAULT_')}
env.update(EFS_TRANSPORT='tcp', EFS_FAULT_GC_DISABLE='1')  # the test alone removes objects


def content(seed, n):
    out, i = bytearray(), 0
    while len(out) < n:
        out += hashlib.shake_256(f'{seed}/{i}'.encode()).digest(65536).translate(NZ)
        i += 1
    return bytes(out[:n])


def write(path, data):
    with open(path, 'wb') as f:
        f.write(data)


def read_all(path):
    with open(path, 'rb') as f:
        return f.read()


def show(data, old, new):
    zeros = [i for i in range(len(new), len(data)) if not data[i]]
    return (f'len={len(data)} old_len={len(old)} new_len={len(new)} old={data == old} new={data == new} '
            f'zeros_past_new_end={len(zeros)}' + (f' from {zeros[0]}' if zeros else ''))


def zeros_past_end(data, old, new):
    return data != old and data[len(new):].count(0) > 0


def partial(data, new):
    """A read of a version being written: no longer than it, each byte its own or not yet written (zero)."""
    return len(data) <= len(new) and all(b == 0 or b == n for b, n in zip(data, new))


work = Path(tempfile.mkdtemp(prefix='efs-k185-', dir=os.environ.get('TMPDIR')))
c = Cluster(work, 'k185', [1, 2, 3], env)


def member_size(ino):
    for i in (1, 2, 3):
        _, out = mgmt(env, 'raft-getattr', c.ep(i), str(ino))
        if 'status=0 ' in out:
            return int(out.split(' size=')[1].split()[0])
    return None


def awaited(ino, size):
    end = time.monotonic() + 30
    while (got := member_size(ino)) != size:
        assert time.monotonic() < end, f'ino {ino}: member size {got}, want {size}'
        time.sleep(0.02)


def repeat(what, read, allowed, must=None):
    """Read until `must` (a byte string) is answered, or, without one, until WINDOW has passed."""
    start = time.monotonic()
    while True:
        late = time.monotonic() - start > (10 if must is not None else WINDOW)
        got = read()
        ok = allowed(got)
        assert ok, f'{what}: not allowed after {time.monotonic() - start:.3f} s: len={len(got)} ' \
                   f'zeros={got.count(0)}'
        if must is not None and got == must:
            return
        if late:
            assert must is None, f'{what}: len={len(must)} never answered, last len={len(got)}'
            return
        time.sleep(0.01)


def steps(A, B):
    def make(name, size):
        old = content(name + 'old', size)
        write(A.path / name, old)
        fd = os.open(B.path / name, os.O_RDONLY)
        assert os.pread(fd, size, 0) == old, name
        return old, fd, os.fstat(fd).st_ino

    def shrink(name, ino, size):
        w = os.open(A.path / name, os.O_WRONLY)
        os.ftruncate(w, size)
        os.close(w)
        awaited(ino, size)

    def done(name, fd, want):
        os.close(fd)
        got = read_all(B.path / name)
        assert got == want, f'{name} new open: len={len(got)} want {len(want)}'
        print(f'steps {name}: PASS', flush=True)

    for label, s0, s1 in (('1chunk', 100000, 35114), ('s6', 198604, 35114), ('over512k', 600000, 250000),
                          ('over1m', 1300000, 290000)):
        for before in ('open', 'fstat'):
            name = f'held-{label}-{before}'
            old, fd, ino = make(name, s0)
            if before == 'fstat':
                os.fstat(fd)
            new = old[:s1]
            shrink(name, ino, s1)
            repeat(name, lambda: os.pread(fd, s0, 0), lambda d: d in (old, new), new)
            done(name, fd, new)

    name = 'past-cut'
    old, fd, ino = make(name, 600000)
    at = 3 * CS + 4096
    shrink(name, ino, 100000)
    repeat(name, lambda: os.pread(fd, 4096, at), lambda d: d in (old[at:at + 4096], b''), b'')
    done(name, fd, old[:100000])

    name = 'split'
    old, fd, ino = make(name, 600000)
    assert os.pread(fd, REQUEST, 0) == old[:REQUEST]
    shrink(name, ino, 250000)
    repeat(name, lambda: os.pread(fd, 600000, REQUEST), lambda d: d in (old[REQUEST:], b''), b'')
    done(name, fd, old[:250000])

    name = 'aligned'
    old, fd, ino = make(name, 600000)
    for _ in range(3):
        assert os.pread(fd, REQUEST, 0) == old[:REQUEST]
    shrink(name, ino, 250000)
    repeat(name, lambda: os.pread(fd, REQUEST, 0), lambda d: d in (old[:REQUEST], old[:250000]), old[:250000])
    done(name, fd, old[:250000])

    for label, s0, s1 in (('s6', 198604, 35114), ('over512k', 600000, 250000), ('longer', 100000, 300000)):
        name = f'rewrite-{label}'
        old, fd, ino = make(name, s0)
        new = content(name + 'new', s1)

        def got():
            return os.pread(fd, max(s0, s1), 0)
        w = os.open(A.path / name, os.O_WRONLY)
        os.ftruncate(w, 0)
        awaited(ino, 0)
        repeat(f'{name} truncated', got, lambda d: d in (old, b''))
        os.pwrite(w, new, 0)
        repeat(f'{name} written', got, lambda d: d == old or partial(d, new))
        os.close(w)
        awaited(ino, s1)
        repeat(f'{name} closed', got, lambda d: d in (old, new) or partial(d, new))
        assert os.fstat(fd).st_size == s1
        d = got()
        assert d == new, f'{name} after fstat: {show(d, old, new)}'
        done(name, fd, new)

    name = 'shrink-grow'
    old, fd, ino = make(name, 600000)
    cut = old[:250000]
    shrink(name, ino, 250000)
    repeat(name, lambda: os.pread(fd, 600000, 0), lambda d: d in (old, cut), cut)
    grown = cut + content(name + 'more', 150000)
    with open(A.path / name, 'ab') as f:
        f.write(grown[250000:])
    awaited(ino, len(grown))
    assert os.fstat(fd).st_size == len(grown)
    d = os.pread(fd, 600000, 0)
    assert d == grown, f'{name} grown: len={len(d)} zeros={d.count(0)}'
    done(name, fd, grown)


def race(A, B):
    rng = random.Random(185)
    spec = {f'r-{label}-{shape}': (s0, s1, shape)
            for label, s0, s1 in (('1chunk', 100000, 35114), ('s6', 198604, 35114), ('over512k', 600000, 250000))
            for shape in ('shrink', 'rewrite')}
    versions = {}
    for name, (s0, s1, shape) in spec.items():
        old = content(name + 'old', s0)
        versions[name] = (old, old[:s1] if shape == 'shrink' else content(name + 'new', s1))
        write(A.path / name, old)
    current, stop, lock = [next(iter(spec))], threading.Event(), threading.Lock()
    reads, failures = [0, 0, 0], []  # reads, =old, =new

    def reader():
        while not stop.is_set():
            name = current[0]
            (s0, _, shape), (old, new) = spec[name], versions[name]
            try:
                if s0 <= REQUEST:
                    fd = os.open(B.path / name, os.O_RDONLY)
                    try:
                        data = os.pread(fd, REQUEST, 0)
                    finally:
                        os.close(fd)
                    ok = data in (old, new) if shape == 'shrink' else data == old or partial(data, new)
                else:
                    data = read_all(B.path / name)
                    ok = True  # K186: several requests may end on old bytes at a request step
                ok = ok and not zeros_past_end(data, old, new)
                why = None if ok else show(data, old, new)
            except OSError as e:
                ok, why = False, f'errno {e.errno}'
                data = None
            with lock:
                reads[0] += 1
                if data is not None:
                    reads[1] += data == versions[name][0]
                    reads[2] += data == versions[name][1]
                if not ok:
                    failures.append(f'{name}: {why}')

    threads = [threading.Thread(target=reader) for _ in range(4)]
    for t in threads:
        t.start()
    end, turn = time.monotonic() + int(os.environ.get('EFS_K185_RACE_S') or 20), 0
    names = list(spec)
    while time.monotonic() < end:
        name = names[turn % len(names)]
        turn += 1
        (_, s1, shape), (old, new) = spec[name], versions[name]
        write(A.path / (name + '.tmp'), old)
        os.rename(A.path / (name + '.tmp'), A.path / name)
        current[0] = name
        time.sleep(rng.uniform(0.005, 0.03))  # let reads land on the old version: spreads the race, judges nothing
        w = os.open(A.path / name, os.O_WRONLY)
        os.ftruncate(w, s1 if shape == 'shrink' else 0)
        if shape == 'rewrite':
            os.pwrite(w, new, 0)
        os.close(w)
        time.sleep(rng.uniform(0.005, 0.03))
    stop.set()
    for t in threads:
        t.join()
    print(f'race: truncates={turn} reads={reads[0]} old={reads[1]} new={reads[2]} bad={len(failures)}', flush=True)
    assert not failures, '\n'.join(failures[:10])
    assert turn >= len(spec) and reads[1] and reads[2], 'the race never saw both versions'


def gone(A):
    k33_daemons.FUSE, normal = TTL_CLIENT, k33_daemons.FUSE
    try:
        B = Mount(c, 2, 'ttl', env=dict(env, EFS_FAULT_MAP_TTL_MS='600000'))
    finally:
        k33_daemons.FUSE = normal
    chunk = 40  # inside the one GETCHUNKS of B's first read, past its 16 chunks of prefetch
    at = chunk * CS
    for shape in ('shrink', 'rewrite'):
        for removed in (False, True):
            name = f'gone-{shape}-{int(removed)}'
            old = content(name + 'old', 64 * CS)
            write(A.path / name, old)
            fd = os.open(B.path / name, os.O_RDONLY)
            ino = os.fstat(fd).st_ino
            assert os.pread(fd, CS, 0) == old[:CS]
            before = [r['path'] for i in (1, 2, 3) for r in b_checks.store_inventory(c.dir / f'n{i}')
                      if r['kind'] == 1 and r['object'] == ino and r['ci'] == chunk]
            assert len(before) == 3, (name, before)
            new = content(name + 'new', CS)  # the whole chunk: nothing of the old object stays referenced
            w = os.open(A.path / name, os.O_WRONLY)
            if shape == 'shrink':
                os.ftruncate(w, CS)
                want = b''
            else:
                os.pwrite(w, new, at)
                want = new[:4096]
            os.close(w)
            awaited(ino, CS if shape == 'shrink' else 64 * CS)
            if removed:
                for path in before:
                    os.unlink(path)
            got = os.pread(fd, 4096, at)
            expect = want if removed else old[at:at + 4096]
            assert got == expect, (f'{name}: len={len(got)} zeros={got.count(0)} old={got == old[at:at + 4096]} '
                                   f'new={got == want}')
            os.close(fd)
            print(f'gone {name}: {"pulled again, new answer" if removed else "fresh mapping, old bytes"} PASS',
                  flush=True)
    B.close()


try:
    c.start(1)
    for i in (2, 3):
        c.start(i, join=1)
    for i in (1, 2, 3):
        c.wait_log(i, r'raft-host: formed: 3 members')
    A = Mount(c, 1, 'a')
    if 'steps' in parts or 'race' in parts:
        B = Mount(c, 2, 'b')
        if 'steps' in parts:
            steps(A, B)
        if 'race' in parts:
            race(A, B)
        B.close()
    if 'gone' in parts:
        gone(A)
    print(f'K185 read/truncate: {",".join(parts)} PASS')
finally:
    c.stop_all()
    shutil.rmtree(work, ignore_errors=True)
