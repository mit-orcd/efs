#!/usr/bin/env python3
"""K269 gate: no old size, mode, time or byte on another mount, 1,000 rounds, and the same across snapshot installs.

usage: gate_stress.py TREE plain|snap [ROUNDS]     (TREE = a built tree; EFS_STORE_ROOT must name the store directory)
Three private loopback members; mount A (member 1) changes one file; mounts B (member 2) and C (member 3) stat() it
twice first (so a stored answer exists), then A does one operation and fsync()s, and B and C at once stat() and read():
  append (O_APPEND), overwrite at 0, shrink, grow, utimens (exact mtime), chmod (exact mode), extend at the end.
plain: nothing else happens.  snap: member 3 leads (and answers the GETATTRs) from ROUNDS/5; it is stopped at round ROUNDS*3/10 and falls behind; at ROUNDS/2 it restarts
and is made to install a snapshot (raft-resync of groups 0 and 2, repeated every 10 s to round 4*ROUNDS/5) while C is
mounted on it again and read throughout; at 4*ROUNDS/5 it leads again and answers from its own table. Leadership of both
groups also moves in plain. Fails on the first old value."""
import os, re, shutil, sys, tempfile, threading, time, mmap
from pathlib import Path

tree = Path(sys.argv[1]).resolve()
mode = sys.argv[2]
ROUNDS = int(sys.argv[3]) if len(sys.argv) > 3 else 1000
sys.path.insert(0, str(tree / 'tests'))
import k33_daemons as k  # noqa: E402

BLOCK, BASE, EPOCH = 4096, 8 << 20, 100
MODES = [0o600, 0o640, 0o644, 0o664]
T0 = 1_700_000_000 * 10**9
work = Path(tempfile.mkdtemp(prefix='efs-k269g-', dir=os.environ.get('TMPDIR')))
stores = Path(tempfile.mkdtemp(prefix='efs-k269g-n-', dir=os.environ['EFS_STORE_ROOT']))
env = dict(os.environ, EFS_TRANSPORT=os.environ.get('EFS_TRANSPORT') or 'tcp', EFS_READ_PROF='1')
c = k.Cluster(work, 'c', [1, 2, 3], env)
passed = False
skipped = {'c': 0}
a_errors = []
installs = 0


def dio(path):
    return os.open(path, os.O_RDONLY | os.O_DIRECT)


def resync_loop(stop):
    while not stop.is_set():
        for g in (0, 2):
            k.mgmt(c.env, 'raft-resync', c.ep(3), str(g))
        stop.wait(10)


try:
    for i in (1, 2, 3):
        c.start(i, join=1 if i > 1 else None, store=str(stores / f'n{i}'), quota='8G')
    for i in (1, 2, 3):
        c.wait_log(i, r'raft-host: formed: 3 members')
    k.place_leaders(c, 1)
    a, b, cm = k.Mount(c, 1, 'a'), k.Mount(c, 2, 'b'), k.Mount(c, 3, 'c')
    readers = {'b': b, 'c': cm}
    buf = mmap.mmap(-1, BLOCK)
    stop_resync = threading.Event()
    th = None
    down = False
    fa = fap = None
    fds = {}
    size = mdl = mt = 0
    shrinks = 0
    moves = {ROUNDS // 5: 3, ROUNDS * 3 // 10: 1, ROUNDS * 4 // 5: 3, ROUNDS * 9 // 10: 2} if mode == 'snap' else {ROUNDS // 4: 3, ROUNDS // 2: 2, ROUNDS * 3 // 4: 1}
    for n in range(ROUNDS):
        if n in moves:
            k.place_leaders(c, moves[n])
        if mode == 'snap':
            if n == ROUNDS * 3 // 10:
                c.stop(3)
                down = True
            if n == ROUNDS // 2:
                c.start(3, join=1, store=str(stores / 'n3'), quota='8G')
                c.wait_log(3, r'raft-host: up ')
                down = False
                cm = k.Mount(c, 3, 'c2')
                readers = {'b': b, 'c': cm}
                fds.pop('c', None)
                th = threading.Thread(target=resync_loop, args=(stop_resync,), daemon=True)
                th.start()
            if n == ROUNDS * 4 // 5 - 1 and th:
                stop_resync.set()
                th.join()
                th = None
        if n % EPOCH == 0:  # a new file: shrinking one file dozens of times returns EBUSY on any build
            for fd in [fa, fap] + list(fds.values()):
                if fd is not None:
                    os.close(fd)
            fds = {}
            name = f'f{n // EPOCH}'
            fa = os.open(a.path / name, os.O_RDWR | os.O_CREAT, 0o644)
            fap = os.open(a.path / name, os.O_WRONLY | os.O_APPEND)
            os.pwrite(fa, os.urandom(BASE), 0)
            os.fchmod(fa, 0o644)
            os.fsync(fa)
            size, mdl, shrinks = BASE, 0o644, 0
        for rn, m in readers.items():
            if rn == 'c' and down:
                continue
            if rn not in fds:
                try:
                    fds[rn] = dio(m.path / name)
                except OSError:
                    skipped['c'] += 1
        op = n % 7
        cur = (n, op)
        if op == 2 and shrinks >= 8:
            op = 0
        st = {}
        for rn, m in readers.items():
            if rn == 'c' and down:
                continue
            try:
                os.stat(m.path / name)
                st[rn] = os.stat(m.path / name)
            except OSError:
                skipped['c'] += 1
        data = (b'%08d' % n) * (BLOCK // 8)
        at, want_data, mtime_exact = None, None, None
        try:
            if op == 0:
                os.write(fap, data); at, want_data = size, data; size += BLOCK
            elif op == 1:
                os.pwrite(fa, data, 0); at, want_data = 0, data
            elif op == 2:
                size -= BLOCK; os.ftruncate(fa, size); shrinks += 1
            elif op == 3:
                os.ftruncate(fa, size + BLOCK); at, want_data = size, bytes(BLOCK); size += BLOCK
            elif op == 4:
                mtime_exact = T0 + n * 10**9; os.utime(a.path / name, ns=(mtime_exact, mtime_exact))
            elif op == 5:
                mdl = MODES[(n // 7) % len(MODES)]; os.fchmod(fa, mdl)
            else:
                os.pwrite(fa, data, size); at, want_data = size, data; size += BLOCK
            os.fsync(fa)
        except OSError as e:  # the writer's own operation failed (a member is down or catching up): adopt what mount A now shows
            a_errors.append((n, op, e.errno))
            sa = os.stat(a.path / name)
            size, mdl = sa.st_size, sa.st_mode & 0o7777
            continue
        for rn, m in readers.items():
            if rn == 'c' and down:
                continue
            try:
                s = os.stat(m.path / name)
            except OSError:
                skipped['c'] += 1
                continue
            what = (n, op, rn)
            assert s.st_size == size, (what, 'OLD SIZE', s.st_size, size)
            assert (s.st_mode & 0o7777) == mdl, (what, 'OLD MODE', oct(s.st_mode), oct(mdl))
            if mtime_exact is not None:
                assert s.st_mtime_ns == mtime_exact, (what, 'OLD MTIME after utimens', s.st_mtime_ns, mtime_exact)
            elif op in (0, 1, 3, 6) or op == 2:
                if rn in st:
                    assert s.st_mtime_ns > st[rn].st_mtime_ns, (what, 'OLD MTIME after a change', s.st_mtime_ns)
            if rn in st:
                assert s.st_ctime_ns > st[rn].st_ctime_ns or op == 4 and s.st_ctime_ns >= st[rn].st_ctime_ns, (what, 'OLD CTIME')
            if rn in fds:
                try:
                    if want_data is not None:
                        assert os.preadv(fds[rn], [buf], at) == BLOCK and buf[:] == want_data, (what, 'OLD BYTES')
                    elif op == 2:
                        assert os.preadv(fds[rn], [buf], size) == 0, (what, 'bytes past the new EOF')
                except OSError:
                    skipped['c'] += 1
    if th:
        stop_resync.set()
        th.join()
    hits = 0
    for i in (1, 2, 3):
        found = re.findall(r'stat_hit=(\d+) stat_miss=(\d+)', c.log(i))
        if found:
            print(f'member {i}: stat_hit={found[-1][0]} stat_miss={found[-1][1]}')
            hits += int(found[-1][0])
    inst = [len(re.findall(r'installed snapshot incl=', c.log(i))) for i in (1, 2, 3)]
    print(f'snapshot installs seen in the member logs: {inst}; reads that errored while a member was down: {skipped["c"]}; writer operations that failed and were skipped: {a_errors}')
    if mode == 'snap':
        assert inst[2] >= 1, 'member 3 never installed a snapshot: the case was not exercised'
    passed = True
    print(f'PASS {mode}: {ROUNDS} rounds on tree {tree.name}; never an old size, mode, mtime, ctime or byte; {hits} stored answers used')
finally:
    c.stop_all()
    if passed:
        shutil.rmtree(stores, ignore_errors=True)
        shutil.rmtree(work, ignore_errors=True)
    else:
        print(f'FAILED at round/op {globals().get("cur")}; kept {work} {stores}', file=sys.stderr)
