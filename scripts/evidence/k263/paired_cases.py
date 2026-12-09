#!/usr/bin/env python3
"""K263 step 1: mounted cases for the paired read view, on a private three-member cluster with two mounts.

  python3 scripts/evidence/k263/paired_cases.py CASE...     from a built tree (make all tests/faults/efsd)

CASE: posix  posix_suite.py --suite core on mount A
      two    posix_2client.py --local A B
      a      32 readers of one file at once on mount B (own descriptors, then one shared descriptor)
      b      random 4 KiB pread()s on mount B, one thread and 16
      c      a member SIGSTOPped under a cached read: left stopped, resumed after 3 s, killed after 3 s and restarted
      d      mount A truncates, appends and rewrites while mount B reads through one held descriptor
      t      mount A shrinks the file with path truncate() while mount B reads it
      h      mount B opens, reads a window twelve times (the mappings are then held), mount A
             changes it (pwrite() in place + fsync(), every 8th round ftruncate()), B reads a later window ten times, then the first again: EFS_K263_H_ROUNDS
             (default 1000); then small files B read, the packer moved (it skips open files), B reads and A rewrites.
             Prints B's GETCHUNKS count beside its read count
      dd     dd bs=1M of an EFS_K263_GIB file (default 2) from mount B, three times
Reads on B use O_DIRECT (4 KiB-aligned offsets) so that each one reaches efs-fuse. Environment: TMPDIR (a disk, never tmpfs), EFS_TRANSPORT
(default tcp), EFS_RDMA_DEV, EFS_K263_IP (member address; rxe0 needs the netdev's), EFS_K263_QUOTA (default 8G).
EFS_K263_C_ROUNDS (default 1) repeats case c, EFS_K263_C_HOW picks its variants. A cluster of its own per case; stores are removed afterwards, logs stay in the printed work directory. Exit 1 on a
wrong result of a read or a failed suite; case c only records what the calls did."""
import hashlib, mmap, os, random, re, shutil, signal, subprocess, sys, tempfile, threading, time
from pathlib import Path

TREE = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(TREE / 'tests'))
from k33_daemons import Cluster, Mount, HOST, place_leaders  # noqa: E402

env = {k: v for k, v in os.environ.items() if not k.startswith('EFS_FAULT_')}
env.setdefault('EFS_TRANSPORT', 'tcp')
env.setdefault('EFS_RPC_PROF', '1')  # case h reads the GETCHUNKS count
IP = os.environ.get('EFS_K263_IP', HOST)
QUOTA = os.environ.get('EFS_K263_QUOTA', '8G')
work = Path(tempfile.mkdtemp(prefix='efs-k263g-', dir=os.environ.get('TMPDIR')))
M = 1 << 20
POOL = bytes(1 + b % 255 for b in random.Random(263).randbytes(M)) * 6  # no zero byte
bad = []


def content(version, off, n):
    start = (off + version * 4099) % M
    return POOL[start:start + n]


def fail(text):
    bad.append(text)
    print('BAD', text, flush=True)


def write_file(path, size, version=0):
    with open(path, 'wb') as f:
        for off in range(0, size, M):
            f.write(content(version, off, min(M, size - off)))


class Direct:
    """pread() with O_DIRECT into one aligned buffer (one per thread)."""

    def __init__(self, path=None, fd=None):
        self.fd = os.open(path, os.O_RDONLY | os.O_DIRECT) if fd is None else fd
        self.buf = mmap.mmap(-1, 2 * M)

    def pread(self, n, off):
        got = os.preadv(self.fd, [memoryview(self.buf)[:n]], off)
        return self.buf[:got]


def cluster(name):
    c = Cluster(work, name, [1, 2, 3], env, hosts={i: IP for i in (1, 2, 3)})
    c.start(1, quota=QUOTA)
    for i in (2, 3):
        c.start(i, join=1, quota=QUOTA)
    for i in (1, 2, 3):
        c.wait_log(i, r'raft-host: formed: 3 members')
    return c


def case_posix(c, a, b):
    rc = subprocess.run([sys.executable, str(TREE / 'tests/posix/posix_suite.py'), str(a.path), '--suite', 'core']).returncode
    if rc:
        fail(f'posix_suite core rc={rc}')


def case_two(c, a, b):
    rc = subprocess.run([sys.executable, str(TREE / 'tests/posix/posix_2client.py'), '--local', str(a.path), str(b.path)]).returncode
    if rc:
        fail(f'posix_2client rc={rc}')


def case_a(c, a, b):
    size = 128 * M
    write_file(a.path / 'f', size)
    shared = os.open(b.path / 'f', os.O_RDONLY | os.O_DIRECT)
    for label, fd, step in (('own-fd', None, M // 8), ('own-fd', None, M), ('shared-fd', shared, M // 8)):
        errors, count = [], [0]

        def reader(k):
            r = Direct(b.path / 'f', fd)
            # each thread starts at its own place and reads sequentially, wrapping
            for j in range(size // step):
                off = ((j + k * (size // step) // 32) * step) % size
                try:
                    got = r.pread(step, off)
                except OSError as e:
                    errors.append(f'off={off} errno={e.errno}')
                    return
                if got != content(0, off, step):
                    errors.append(f'off={off} len={len(got)} zeros={got.count(0)}')
                    return
                count[0] += 1

        t0 = time.monotonic()
        ts = [threading.Thread(target=reader, args=(k,)) for k in range(32)]
        for t in ts:
            t.start()
        for t in ts:
            t.join()
        print(f'a {label} step={step} threads=32 reads~{count[0]} s={time.monotonic() - t0:.2f} errors={len(errors)}')
        if errors:
            fail(f'a {label}: {errors[:5]}')
    os.close(shared)


def case_b(c, a, b):
    size = 256 * M - 1000
    write_file(a.path / 'f', size)
    for threads, each in ((1, 5000), (16, 2000)):
        errors = []

        def reader(k):
            r, rnd = Direct(b.path / 'f'), random.Random(k)
            for j in range(each):
                off = rnd.randrange(size // 4096) * 4096
                if j % 500 == 7:
                    off = size - size % 4096  # the last block: a short read
                want = content(0, off - off % M, M)[off % M:] + content(0, off - off % M + M, 4096)
                want = want[:min(4096, size - off)]
                try:
                    got = r.pread(4096, off)
                except OSError as e:
                    errors.append(f'off={off} errno={e.errno}')
                    return
                if got != want:
                    errors.append(f'off={off} len={len(got)} want={len(want)} zeros={got.count(0)}')
                    return
            os.close(r.fd)

        t0 = time.monotonic()
        ts = [threading.Thread(target=reader, args=(k,)) for k in range(threads)]
        for t in ts:
            t.start()
        for t in ts:
            t.join()
        dt = time.monotonic() - t0
        print(f'b threads={threads} reads={threads * each} s={dt:.2f} reads/s={threads * each / dt:.0f} errors={len(errors)}')
        if errors:
            fail(f'b threads={threads}: {errors[:5]}')


def case_c(c, a, b):
    size, step = 64 * M, M // 8
    write_file(a.path / 'f', size)
    a.close()
    b.close()
    print('c leaders {group: node}', c.leader_placement(1))
    hows = os.environ.get('EFS_K263_C_HOW', 'left-stopped resumed-3s restarted-3s').split()
    rounds = int(os.environ.get('EFS_K263_C_ROUNDS', '1'))
    for round_no, member in ((n, m) for n in range(rounds) for m in (1, 2, 3)):  # member leads both metadata groups
        for how in hows:
            place_leaders(c, member)
            m = Mount(c, 1, f'c-{round_no}-{member}-{how}')
            r = Direct(m.path / 'f')
            for j in range(64):
                r.pread(step, j * step)
            before, leaders = len(m.text()), c.leader_placement(1)
            nid = c.node_id(member)
            c.procs[member].send_signal(signal.SIGSTOP)
            out = []

            def reads():
                for j in range(64, 70):
                    t0 = time.monotonic()
                    try:
                        got = r.pread(step, j * step)
                        res = 'ok' if got == content(0, j * step, step) else f'WRONG len={len(got)} zeros={got.count(0)}'
                    except OSError as e:
                        res = f'errno={e.errno}'
                    out.append((round(time.monotonic() - t0, 2), res))

            t = threading.Thread(target=reads)
            t.start()
            t.join(3 if how != 'left-stopped' else 120)
            if how == 'restarted-3s':
                c.expect_exit(member)
                c.procs[member].kill()
                c.procs.pop(member).wait()
                c.restart(member, quota=QUOTA)
            else:
                c.procs[member].send_signal(signal.SIGCONT)
            t.join(240)
            if t.is_alive():
                fail(f'c member={member} {how}: pread did not return in 240 s')
                return
            print(f'c member={member} node={nid} leads={[g for g, n in leaders.items() if n == nid]} {how}: '
                  f'(seconds, result) {out}')
            if any('WRONG' in res for _, res in out):
                fail(f'c member={member} {how}: {out}')
            said = [line for line in m.text()[before:].splitlines() if 'cut' in line or 'retry' in line or 'k263gate slow' in line]
            for line in said[:8]:
                print('   ', line[:200])
            os.close(r.fd)
            m.close()
            c.wait_members([1, 2, 3], 3)
            end = time.monotonic() + 60
            while time.monotonic() < end and any(s != 'up' for _, s in c.members(1).values()):
                time.sleep(0.3)
            c.leader_placement(1)


def case_d(c, a, b):
    for held in (False, True):
        name = f'f{int(held)}'
        model = bytearray(content(1, 0, 4 * M))
        write_file(a.path / name, len(model), 1)
        wfd = os.open(a.path / name, os.O_RDWR) if held else None
        rnd = random.Random(99)

        def mutate(version):
            op = rnd.choice(('append', 'truncate', 'rewrite', 'trunc+append'))
            fd = wfd if held else os.open(a.path / name, os.O_RDWR)
            n = rnd.randrange(1, 300000)
            if op == 'truncate' or op == 'trunc+append':
                new = max(1, len(model) - rnd.randrange(1, M))
                os.ftruncate(fd, new)
                del model[new:]
            if op == 'append' or op == 'trunc+append' or len(model) < M:
                data = content(version, len(model), n)
                os.pwrite(fd, data, len(model))
                model.extend(data)
            if op == 'rewrite':
                off = rnd.randrange(len(model))
                data = content(version, off, min(n, len(model) - off))
                os.pwrite(fd, data, off)
                model[off:off + len(data)] = data
            if held:
                os.fsync(fd)
            else:
                os.close(fd)
            if len(model) > 8 * M:
                os.truncate(a.path / name, 4 * M)
                del model[4 * M:]
            return op

        r = Direct(b.path / name)

        def check(off, n, label):
            off -= off % 4096
            try:
                got = r.pread(n, off)
            except OSError as e:
                fail(f'd held={held} {label} off={off} n={n} errno={e.errno}')
                return
            want = bytes(model[off:off + n])
            if got != want:
                fail(f'd held={held} {label} off={off} n={n} size={len(model)} got={len(got)} want={len(want)} '
                     f'zeros={got.count(0)}')

        # 1. In turn: B proves a size, A changes the file and returns, B reads around the old and the new end.
        for i in range(200):
            old = len(model)
            check(max(0, old - 200000), 131072, 'prime')
            check(0, 4096, 'prime')
            op = mutate(2 + i)
            new = len(model)
            for off in (max(0, min(old, new) - 131072), max(0, new - 65536), max(0, old - 4096), old, rnd.randrange(new)):
                check(off, 131072, f'after {op} #{i}')
            if len(bad) > 20:
                return
        print(f'd held={held} in-turn: 200 changes checked, bad={len(bad)}')
        # 2. At once: no byte of this file is ever zero; a read between two changes must match exactly.
        seq, stop, counts = [0], [False], {'exact': 0, 'overlapped': 0}
        snapshot = [bytes(model)]

        def reader(k):
            rr, rnd2 = Direct(b.path / name), random.Random(k)
            while not stop[0] and len(bad) <= 20:
                s0, want = seq[0], snapshot[0]
                size = len(want)
                off = max(0, size - rnd2.randrange(1, 600000)) if rnd2.random() < 0.7 else rnd2.randrange(size)
                off -= off % 4096
                try:
                    got = rr.pread(131072, off)
                except OSError as e:
                    fail(f'd held={held} at-once off={off} errno={e.errno}')
                    return
                if s0 % 2 == 0 and seq[0] == s0:
                    counts['exact'] += 1
                    if got != want[off:off + 131072]:
                        fail(f'd held={held} at-once quiet off={off} size={size} got={len(got)} zeros={got.count(0)}')
                else:
                    counts['overlapped'] += 1
                    if got.count(0):
                        fail(f'd held={held} at-once overlapped off={off} got={len(got)} zeros={got.count(0)} '
                             f'first={got.find(0)}')

        ts = [threading.Thread(target=reader, args=(k,)) for k in range(4)]
        for t in ts:
            t.start()
        for i in range(200):
            seq[0] += 1
            mutate(1000 + i)
            snapshot[0] = bytes(model)
            seq[0] += 1
            time.sleep(0.02)  # a quiet window, so that exact checks happen
        stop[0] = True
        for t in ts:
            t.join()
        print(f'd held={held} at-once: 200 changes, reads exact={counts["exact"]} overlapped={counts["overlapped"]} bad={len(bad)}')
        os.close(r.fd)
        if held:
            os.close(wfd)


def case_t(c, a, b):
    """Path truncate(): the change that reaches B without A ever opening the file."""
    model = bytearray(b''.join(content(1, off, M) for off in range(0, 40 * M, M)))
    write_file(a.path / 'f', len(model), 1)
    r, rnd = Direct(b.path / 'f'), random.Random(7)

    def check(off, n):
        off = max(0, off - off % 4096)
        try:
            got = r.pread(n, off)
        except OSError as e:
            fail(f't off={off} n={n} size={len(model)} errno={e.errno}')
            return
        if got != bytes(model[off:off + n]):
            fail(f't off={off} n={n} size={len(model)} got={len(got)} zeros={got.count(0)}')

    for i in range(200):
        for k in range(4):
            check(len(model) - 600000 + k * 131072, 131072)
        new = len(model) - rnd.randrange(1, 250000)
        os.truncate(a.path / 'f', new)
        del model[new:]
        # first the read that lies inside B's old size but crosses the new end, then others
        for off in (new - 65536, new - 8192, new, new + 8192, 0):
            check(off, 131072)
        if len(bad) > 20:
            break
    print(f't in-turn: 200 path truncates, bad={len(bad)} final size={len(model)}')
    os.close(r.fd)


def getchunks_of(m):
    found = re.findall(r'getchunks=(\d+)/', m.text())
    return int(found[-1]) if found else 0


def case_h(c, a, b):
    rnd, size, reads = random.Random(2630), 4 * M, [0]
    model = bytearray(content(1, 0, size))
    write_file(a.path / 'f', size, 1)

    def check(fd, want, off, n, label):
        reads[0] += 1
        try:
            got = fd.pread(n, off)
        except OSError as e:
            fail(f'h {label} off={off} n={n} errno={e.errno}')
            return
        if got != bytes(want[off:off + n]):
            fail(f'h {label} off={off} n={n} size={len(want)} got={len(got)} want={len(want[off:off + n])} zeros={got.count(0)}')

    for i in range(int(os.environ.get('EFS_K263_H_ROUNDS', '1000'))):
        n = rnd.choice((131072, M))
        off = rnd.randrange(M // n) * n
        # a fresh open per round: A's write recalls B's cache rights (K236), and a descriptor that lost them asks
        # again only after 3 << losses reads
        r = Direct(b.path / 'f')
        for k in range(12):  # a descriptor's first reads can be shared ones: end on reads that hold the mappings
            check(r, model, off, n, f'held #{i} read {k}')
        # opened and closed per round: while A holds the file open for writing, B's reads are shared and serial
        wfd = os.open(a.path / 'f', os.O_RDWR)
        if i % 8 == 7:
            new = rnd.randrange(size // 2, len(model))
            os.ftruncate(wfd, new)
            del model[new:]
            if i % 16 == 15:
                os.ftruncate(wfd, size)
                model.extend(bytes(size - new))
            else:
                data = content(i + 2, new, size - new)
                os.pwrite(wfd, data, new)
                model.extend(data)
            os.fsync(wfd)
        else:
            at = off + rnd.randrange(n // 2)
            data = content(i + 2, at, rnd.randrange(1, n // 2))
            os.pwrite(wfd, data, at)
            model[at:at + len(data)] = data
            os.fsync(wfd)
        os.close(wfd)
        # ten reads of a LATER window: shared first, then B has its rights back. A pull returns every row from its
        # first chunk on, so an earlier or the same window would replace the older mappings the last reads must not use
        for k in range(10):
            check(r, model, 3 * M, 131072, f'later window #{i} read {k}')
        check(r, model, off, n, f'after change #{i}')
        check(r, model, off, n, f'after change #{i} again')
        os.close(r.fd)
        if len(bad) > 20:
            break
    time.sleep(2.5)  # the next request prints the totals
    r = Direct(b.path / 'f')
    check(r, model, 0, 4096, 'last')
    print(f'h in-place and truncate: B reads={reads[0]} GETCHUNKS={getchunks_of(b)} bad={len(bad)}')
    os.close(r.fd)

    small = {f's{k}': bytearray(content(3 + k, 0, 8192)) for k in range(32)}
    for name, data in small.items():
        (a.path / name).write_bytes(bytes(data))
    for name, data in small.items():  # B holds the mappings, then closes: the packer skips a file anyone has open
        fd = Direct(b.path / name)
        check(fd, data, 0, 8192, f'small {name}')
        check(fd, data, 0, 8192, f'small {name}')
        os.close(fd.fd)
    packed = lambda: sum(max([int(x) for x in re.findall(r'packer: group=\d+ .*?packed_total=(\d+)',
                         (c.dir / f'n{i}.log').read_text(errors='replace'))] or [0]) for i in c.ports)
    end = time.monotonic() + 180
    while time.monotonic() < end and packed() < len(small):
        time.sleep(1)
    fds = {name: Direct(b.path / name) for name in small}
    for name, data in small.items():
        check(fds[name], data, 0, 8192, f'after pack {name}')
        check(fds[name], data, 0, 8192, f'after pack, held {name}')
    for k, (name, data) in enumerate(small.items()):
        fd = os.open(a.path / name, os.O_RDWR)
        piece = content(100 + k, 100, 200)
        os.pwrite(fd, piece, 100)
        os.fsync(fd)
        os.close(fd)
        data[100:300] = piece
        check(fds[name], data, 0, 8192, f'rewrite of packed {name}')
    print(f'h pack switch: files_packed={packed()} bad={len(bad)}')
    for fd in fds.values():
        os.close(fd.fd)


def case_dd(c, a, b):
    mib = int(os.environ.get('EFS_K263_GIB', '2')) * 1024
    h = hashlib.sha256()
    with open(a.path / 'f', 'wb') as f:
        for i in range(mib):
            block = content(i, 0, M)
            h.update(block)
            f.write(block)
        os.fsync(f.fileno())
    for k in range(3):
        p = subprocess.run(['dd', f'if={b.path / "f"}', 'of=/dev/null', 'bs=1M', 'iflag=fullblock'], capture_output=True, text=True)
        print(f'dd run{k + 1} rc={p.returncode}', p.stderr.strip().splitlines()[-1])
        if p.returncode:
            fail('dd failed')
    p = subprocess.run(['sha256sum', str(b.path / 'f')], capture_output=True, text=True)
    same = p.stdout.split()[:1] == [h.hexdigest()]
    print(f'dd sha256 of {mib} MiB read on B matches the source: {same}')
    if not same:
        fail('dd sha256')


print('work', work, 'transport', env['EFS_TRANSPORT'], env.get('EFS_RDMA_DEV', ''), flush=True)
for case in sys.argv[1:]:
    before = len(bad)
    c = cluster(case)
    try:
        a = Mount(c, 1, 'a')
        b = Mount(c, 2, 'b')
        globals()[f'case_{case}'](c, a, b)
        for m in (a, b):
            if m in c.mounts:  # case c closes both itself
                pairs = [line for line in m.text().splitlines() if ' k263gate pair ' in line]
                if pairs:  # only a probe build prints these
                    print(f'probe {case} mount {m.path.name}: pairs={len(pairs)} used={sum("ok=1" in p for p in pairs)}')
        if case == 'c':
            logs = [p.read_text(errors='replace') for p in c.mount_logs]
            pairs = [line for text in logs for line in text.splitlines() if ' k263gate pair ' in line]
            if pairs:
                print(f'probe c: pairs={len(pairs)} used={sum("ok=1" in p for p in pairs)}')
        said = sorted({line for p in [c.dir / f'n{i}.log' for i in c.ports] + c.mount_logs
                       for line in p.read_text(errors='replace').splitlines() if ': transport ' in line})
        print('transport lines:', said[:3])
    finally:
        c.stop_all()
        for i in c.ports:
            shutil.rmtree(c.dir / f'n{i}', ignore_errors=True)
    print(f'RESULT {case} {"FAIL" if len(bad) > before else "PASS"}', flush=True)
sys.exit(1 if bad else 0)
