#!/usr/bin/env python3
"""read_truncate.py --work EMPTY_DIR [--parts window,gap,race,grow,held,own,unlinked,midwrite] [--race-seconds 60]

K185 (D65): what mount B reads while mount A, on another member, shrinks a file. 3 members, mounts A (node 1) and
B (node 2). Content is random non-zero bytes, so a zero in a read is never file content; each read is printed as its
length and runs of o (the old version's bytes), n (the new one's), z (zeros), x (neither).

  window  A opens, truncates and keeps the file open for 0, 0.1 and 2 s: B's fresh stat and open-read-close and the
          member's own getattr during the hold and after A's close.
  gap     no timing: B holds the file open across A's truncate and close, then reads. Variants: no fstat on B
          before; fstat before; first 512 KiB read before the truncate and the rest after; the first 512 KiB, chunk
          aligned, read before and after; reads at later times; a rewrite (ftruncate 0, write) read between its steps.
  race    B reads the whole file in a loop (open, fstat, read to EOF) from before A's open to after A's close, A
          shrinking or rewriting; every read that is neither exactly the old nor exactly the new version is counted.

  grow    B holds the file open and has read it; A appends and closes. B reads on the held descriptor at later times,
          then after an fstat. STALE = fewer bytes than the member's size on the held descriptor (not part of the verdict).
  held    B holds the file open; A rewrites it shorter (ftruncate 0, write, close). B reads on the held descriptor
          0.3 to 30 s after the close, then through a second open, then after an fstat; with and without a B read
          while A had it open.

  own     B holds 4 KiB of unflushed write; A empties the file, writes 100 KiB and closes. What B reads.
  unlinked  B holds a descriptor; A shrinks or rewrites the file and unlinks it. What B reads for 30 s.
  midwrite  B reads while A is part way through a rewrite whose report goes without one chunk's record (fault client),
          then after the record follows. Each of B's reads is printed between two member queries of size and rows.

Daemons listen on 18900 to 18999 only (EFS_EVIDENCE_PORTS=LOW-HIGH: another range).

A BAD read: longer than the new version, with zeros at or past the new end (D65). VERDICT K185 FAIL if any was seen.
EFS_K185=1 is set on mount B, for a client built with the trace patch (trace.py).
"""
import hashlib, itertools, os, random, socket, subprocess, sys, threading, time
from collections import Counter
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'v1'))
import common as h  # noqa: E402
import k33_daemons  # noqa: E402
from k33_daemons import MGMT  # noqa: E402

LOW, HIGH = map(int, os.environ.get('EFS_EVIDENCE_PORTS', '18900-18999').split('-'))
PORTS = itertools.count(LOW)


def free_port(host=k33_daemons.HOST, udp=False):
    for port in PORTS:
        assert port <= HIGH, f'no free port left in {LOW}..{HIGH}'
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM if udp else socket.SOCK_STREAM) as s:
            try:
                s.bind((host, port))
            except OSError:
                continue
        return port


k33_daemons.free_port = free_port


a = h.parse(__doc__, lambda p: [p.add_argument('--parts', default='window,gap,race'),
                                p.add_argument('--race-seconds', type=int, default=60)])
v = h.Verdicts()
env = h.base_env(a)
env['EFS_FAULT_REPORT_FILE'] = str(Path(a.work).resolve() / 'report-fault')  # absent except in midwrite
c = h.cluster(a, 'k185', [1, 2, 3], env)
assert all(LOW <= p <= HIGH for p in c.ports.values()), c.ports
K = 1024
SIZES = (('1chunk', 100000, 35114), ('s6', 198604, 35114), ('over512k', 600000, 250000),
         ('over1m', 1300000, 290000))
NZ = bytes([1] + list(range(1, 256)))
bad = Counter()
errors = Counter()


def content(seed, n):
    out, i = bytearray(), 0
    while len(out) < n:
        out += hashlib.shake_256(f'{seed}/{i}'.encode()).digest(65536).translate(NZ)
        i += 1
    return bytes(out[:n])


def run_len(data, i, ref):
    hi = min(len(data), len(ref)) - i
    if hi <= 0:
        return 0
    if data[i:i + hi] == ref[i:i + hi]:
        return hi
    lo = 0
    while hi - lo > 1:
        mid = (lo + hi) // 2
        if data[i:i + mid] == ref[i:i + mid]:
            lo = mid
        else:
            hi = mid
    return lo


def classify(data, old, new, at=0):
    """Runs of a read that started at file offset `at`."""
    o, n, z = old[at:], new[at:], bytes(len(data))
    segs, i = [], 0
    while i < len(data):
        lens = {'o': run_len(data, i, o), 'n': run_len(data, i, n), 'z': run_len(data, i, z)}
        lab = max(lens, key=lens.get)
        step = lens[lab]
        if not step:
            lab, step = 'x', 4096 - (at + i) % 4096
        if segs and segs[-1][0] == lab:
            segs[-1][2] = at + i + step
        else:
            segs.append([lab, at + i, at + i + step])
        i += step
    return segs


def is_bad(segs, new):
    return any(lab == 'z' and e > len(new) for lab, _, e in segs)


def show(data, old, new, at=0, kind=None):
    segs = classify(data, old, new, at)
    flag = ''
    if is_bad(segs, new):
        flag = ' BAD'
        if kind:
            bad[kind] += 1
    whole = ' =OLD' if not at and data == old else ' =NEW' if not at and data == new else ''
    return f'len={len(data)}@{at} ' + ' '.join(f'{l}:{s}-{e}' for l, s, e in segs) + whole + flag


def write(path, data):
    with open(path, 'wb') as f:
        f.write(data)


def read_all(path_or_fd):
    """open, fstat, pread to EOF, as CPython's read() does; -> (fstat size, bytes, [(offset, got)], inode)"""
    fd = os.open(path_or_fd, os.O_RDONLY)
    try:
        st = os.fstat(fd)
        size = st.st_size
        out, calls = bytearray(), []
        while True:
            b = os.pread(fd, max(size - len(out) + 1, 65536), len(out))
            calls.append((len(out), len(b)))
            if not b:
                return size, bytes(out), calls, st.st_ino
            out += b
    finally:
        os.close(fd)


def member_size(ino):
    for i in (1, 2, 3):
        p = subprocess.run([str(MGMT), 'raft-getattr', c.ep(i), str(ino)], capture_output=True, text=True, env=env,
                           timeout=30)
        if 'status=0 ' in p.stdout:
            return int(p.stdout.split(' size=')[1].split()[0])
    return None


def window(A, B):
    for label, s0, s1 in SIZES:
        for shape in ('shrink', 'rewrite'):
            for hold in (0, 0.1, 2.0):
                name = f'w-{label}-{shape}-{int(hold * 1000)}'
                old = content(name + 'old', s0)
                new = old[:s1] if shape == 'shrink' else content(name + 'new', s1)
                write(A.path / name, old)
                assert read_all(B.path / name)[1] == old, name
                ino = os.stat(B.path / name).st_ino
                fd = os.open(A.path / name, os.O_WRONLY)
                os.ftruncate(fd, s1 if shape == 'shrink' else 0)
                if shape == 'rewrite':
                    os.pwrite(fd, new, 0)

                def look(when):
                    st = os.stat(B.path / name).st_size
                    size, data = read_all(B.path / name)[:2]
                    print(f'window {name} {when}: B stat={st} fstat={size} {show(data, old, new, kind="window")} '
                          f'member={member_size(ino)}', flush=True)
                look('A-open')
                if hold:
                    time.sleep(hold)
                    look('A-open-after-hold')
                os.close(fd)
                look('A-closed')


def shrink(path, s1):
    fd = os.open(path, os.O_WRONLY)
    os.ftruncate(fd, s1)
    os.close(fd)


def gap(A, B):
    for label, s0, s1 in SIZES:
        for before in ('open', 'fstat'):
            name = f'g-{label}-{before}'
            old = content(name + 'old', s0)
            new = old[:s1]
            write(A.path / name, old)
            time.sleep(0.3)
            fd = os.open(B.path / name, os.O_RDONLY)
            if before == 'fstat':
                os.fstat(fd)
            ino = os.fstat(fd).st_ino if before == 'fstat' else None
            shrink(A.path / name, s1)
            for wait in (0, 1, 4):
                time.sleep(wait)
                got = os.pread(fd, s0, 0)
                print(f'gap {name} ino={ino} +{wait}s: {show(got, old, new, kind="gap-held")}', flush=True)
            print(f'gap {name} then fstat={os.fstat(fd).st_size}: {show(os.pread(fd, s0, 0), old, new, kind="gap-held")}',
                  flush=True)
            os.close(fd)
            print(f'gap {name} new open: {show(read_all(B.path / name)[1], old, new, kind="gap-new-open")}', flush=True)
            print(f'gap {name} was ino={os.stat(B.path / name).st_ino}', flush=True)
        if s0 > 512 * K:
            name = f'g-{label}-split'
            old = content(name + 'old', s0)
            new = old[:s1]
            write(A.path / name, old)
            time.sleep(0.3)
            fd = os.open(B.path / name, os.O_RDONLY)
            first = os.pread(fd, 512 * K, 0)
            shrink(A.path / name, s1)
            rest = os.pread(fd, s0, 512 * K)
            print(f'gap {name} first: {show(first, old, new)}', flush=True)
            print(f'gap {name} rest: {show(rest, old, new, 512 * K, kind="gap-split")}', flush=True)
            os.close(fd)
            print(f'gap {name} was ino={os.stat(B.path / name).st_ino}', flush=True)
        if s0 > 512 * K:
            name = f'g-{label}-aligned'   # chunk-aligned 512 KiB: ll_read's zero-copy path may answer it
            old = content(name + 'old', s0)
            new = old[:s1]
            write(A.path / name, old)
            time.sleep(0.3)
            fd = os.open(B.path / name, os.O_RDONLY)
            for _ in range(3):
                assert os.pread(fd, 512 * K, 0) == old[:512 * K], name
            shrink(A.path / name, s1)
            for wait in (0, 1):
                time.sleep(wait)
                print(f'gap {name} +{wait}s: '
                      f'{show(os.pread(fd, 512 * K, 0), old, new, kind="gap-aligned")}', flush=True)
            os.close(fd)
            print(f'gap {name} was ino={os.stat(B.path / name).st_ino}', flush=True)
        name = f'g-{label}-rewrite'
        old = content(name + 'old', s0)
        new = content(name + 'new', s1)
        write(A.path / name, old)
        time.sleep(0.3)
        fd = os.open(B.path / name, os.O_RDONLY)
        os.fstat(fd)
        w = os.open(A.path / name, os.O_WRONLY)
        os.ftruncate(w, 0)
        print(f'gap {name} after ftruncate(0): {show(os.pread(fd, s0, 0), old, new, kind="gap-rewrite")}', flush=True)
        os.pwrite(w, new, 0)
        time.sleep(0.3)
        print(f'gap {name} after write: {show(os.pread(fd, s0, 0), old, new, kind="gap-rewrite")}', flush=True)
        os.close(w)
        time.sleep(0.3)
        print(f'gap {name} after close: {show(os.pread(fd, s0, 0), old, new, kind="gap-rewrite")}', flush=True)
        os.close(fd)


def race(A, B):
    """A: put a full file under the name by rename (a new inode, so nothing but the truncate shortens or extends it),
    then shrink it in place (shrink) or rewrite it shorter (rewrite). B: 4 threads read the name all the time."""
    rng, end, it = random.Random(185), time.time() + a.race_seconds, 0
    seen, examples, versions = Counter(), Counter(), {}
    stop, lock = threading.Event(), threading.Lock()
    names = [f'r-{label}-{shape}' for label, _, _ in SIZES for shape in ('shrink', 'rewrite')]
    spec = {f'r-{label}-{shape}': (s0, s1, shape) for label, s0, s1 in SIZES for shape in ('shrink', 'rewrite')}
    for name, (s0, s1, shape) in spec.items():
        old = content(name + 'old', s0)
        versions[name] = (old, old[:s1] if shape == 'shrink' else content(name + 'new', s1))
        write(A.path / name, old)
    current = [names[0]]

    def reader():
        while not stop.is_set():
            name = current[0]
            try:
                at = time.time()
                size, data, calls, ino = read_all(B.path / name)
            except OSError as e:
                with lock:
                    seen[f'error errno={e.errno}'] += 1
                continue
            old, new = versions[name]
            shape = spec[name][2]
            if data == old or data == new:
                key = f'{shape} =OLD' if data == old else f'{shape} =NEW'
                segs = []
            else:
                segs = classify(data, old, new)
                length = 'oldlen' if len(data) == len(old) else 'newlen' if len(data) == len(new) else \
                    'empty' if not data else 'otherlen'
                key = (f'{shape} {length} {"".join(l for l, _, _ in segs) or "-"}'
                       f'{" BAD" if is_bad(segs, new) else ""}')
            with lock:
                seen[key] += 1
                if segs and is_bad(segs, new):
                    bad['race'] += 1
                if segs and examples[key] < 2:
                    examples[key] += 1
                    print(f'race {name} t={at:.6f} until={time.time():.6f} ino={ino} {key}: fstat={size} calls={calls} {show(data, old, new)}', flush=True)
    threads = [threading.Thread(target=reader) for _ in range(4)]
    for t in threads:
        t.start()
    while time.time() < end:
        name = names[it % len(names)]
        it += 1
        s0, s1, shape = spec[name]
        old, new = versions[name]
        write(A.path / (name + '.tmp'), old)
        os.rename(A.path / (name + '.tmp'), A.path / name)
        current[0] = name
        time.sleep(rng.uniform(0.005, 0.03))
        fd = os.open(A.path / name, os.O_WRONLY)
        os.ftruncate(fd, s1 if shape == 'shrink' else 0)
        if shape == 'rewrite':
            os.pwrite(fd, new, 0)
        time.sleep(rng.uniform(0, 0.01))
        os.close(fd)
        time.sleep(rng.uniform(0.005, 0.03))
    stop.set()
    for t in threads:
        t.join()
    print(f'race truncates={it}', flush=True)
    for k, n in sorted(seen.items()):
        print(f'race count {n:6d} {k}', flush=True)


def grow(A, B):
    for label, s0, s1 in SIZES[:2]:
        name = f'grow-{label}'
        old = content(name + 'old', s0)
        full = old + content(name + 'more', s0)
        write(A.path / name, old)
        fd = os.open(B.path / name, os.O_RDONLY)
        first = os.pread(fd, len(full), 0)
        ino = os.fstat(fd).st_ino
        print(f'grow {name} before: len={len(first)} member={member_size(ino)}', flush=True)
        with open(A.path / name, 'ab') as f:
            f.write(full[s0:])
        start = time.time()
        for at in (0, 1, 4, 10, 30):
            time.sleep(max(0, start + at - time.time()))
            got = os.pread(fd, len(full), 0)
            tail = os.pread(fd, s0, s0)
            state = 'STALE' if len(got) < len(full) else 'CURRENT'
            print(f'grow {name} +{at}s held: len={len(got)} past_old_end={len(tail)} prefix_ok={got == full[:len(got)]} '
                  f'member={member_size(ino)} {state}', flush=True)
        size = os.fstat(fd).st_size
        got = os.pread(fd, len(full), 0)
        print(f'grow {name} after fstat={size}: len={len(got)} full={got == full}', flush=True)
        os.close(fd)


def held(A, B):
    cases = []
    for label, s0, s1 in SIZES:
        for between in ('read', 'quiet'):
            name = f'h-{label}-{between}'
            old, new = content(name + 'old', s0), content(name + 'new', s1)
            write(A.path / name, old)
            time.sleep(0.3)
            fd = os.open(B.path / name, os.O_RDONLY)
            os.fstat(fd)
            w = os.open(A.path / name, os.O_WRONLY)
            os.ftruncate(w, 0)
            if between == 'read':
                print(f'held {name} while A open: {show(os.pread(fd, s0, 0), old, new, kind="held")}', flush=True)
            os.pwrite(w, new, 0)
            os.close(w)
            cases.append((name, fd, old, new, time.time()))
    for at in (0.3, 1, 4, 10, 30):
        for name, fd, old, new, closed in cases:
            time.sleep(max(0, closed + at - time.time()))
            print(f'held {name} close+{at}s: {show(os.pread(fd, len(old), 0), old, new, kind="held")}', flush=True)
    for name, fd, old, new, closed in cases:
        print(f'held {name} second open: {show(read_all(B.path / name)[1], old, new, kind="held")}', flush=True)
        print(f'held {name} held fd after second open: {show(os.pread(fd, len(old), 0), old, new, kind="held")}',
              flush=True)
        size = os.fstat(fd).st_size
        print(f'held {name} after fstat={size}: {show(os.pread(fd, len(old), 0), old, new, kind="held")}', flush=True)
        os.close(fd)


def own(A, B):
    """B holds 4 KiB it has not flushed; A empties the file, writes 100 KiB and closes. Not part of the verdict."""
    name = 'own-1m'
    old, new, mine = content(name + 'old', 1024 * K), content(name + 'new', 100 * K), content(name + 'mine', 4096)
    write(A.path / name, old)
    time.sleep(0.3)
    fd = os.open(B.path / name, os.O_RDWR)
    assert os.pread(fd, len(old), 0) == old
    ino = os.stat(A.path / name).st_ino

    def step(what):
        got = read_all(A.path / name)[1]
        print(f'own step {what}: member={member_size(ino)} A reads len={len(got)} own4k={got[:4096] == mine}', flush=True)

    os.pwrite(fd, mine, 0)
    w = os.open(A.path / name, os.O_WRONLY)  # no query in between: B's 4 KiB must still be unflushed here
    os.ftruncate(w, 0)
    os.pwrite(w, new, 0)
    os.close(w)
    closed = time.time()
    step('A closed')
    time.sleep(2)  # B makes no call
    step('2 s later')
    for at in (0.3, 1, 4, 10):
        time.sleep(max(0, closed + at - time.time()))
        got = os.pread(fd, len(old), 0)
        print(f'own close+{at}s: {show(got[4096:], old, new, 4096)} own4k={got[:4096] == mine} '
              f'fstat={os.fstat(fd).st_size} member={member_size(ino)}', flush=True)
    os.fsync(fd)
    got = os.pread(fd, len(old), 0)
    print(f'own after fsync: {show(got[4096:], old, new, 4096)} own4k={got[:4096] == mine} member={member_size(ino)}')
    os.close(fd)
    for who, mount in (('B', B), ('A', A)):
        got = read_all(mount.path / name)[1]
        print(f'own new open on {who}: {show(got[4096:], old, new, 4096)} own4k={got[:4096] == mine}', flush=True)


def unlinked(A, B):
    """B holds a descriptor; A shrinks or rewrites the file and removes its only name."""
    for label, s0, s1 in (SIZES[1], SIZES[3]):
        for shape in ('shrink-unlink', 'unlink-shrink', 'rewrite-unlink'):
            name = f'u-{label}-{shape}'
            old = content(name + 'old', s0)
            new = content(name + 'new', s1) if shape == 'rewrite-unlink' else old[:s1]
            write(A.path / name, old)
            time.sleep(0.3)
            fd = os.open(B.path / name, os.O_RDONLY)
            assert os.pread(fd, s0, 0) == old
            ino = os.fstat(fd).st_ino
            w = os.open(A.path / name, os.O_WRONLY)
            if shape == 'unlink-shrink':
                os.unlink(A.path / name)
            os.ftruncate(w, 0 if shape == 'rewrite-unlink' else s1)
            if shape == 'rewrite-unlink':
                os.pwrite(w, new, 0)
            os.close(w)
            if shape != 'unlink-shrink':
                os.unlink(A.path / name)
            gone = time.time()
            for at in (0, 0.3, 1, 4, 30):
                time.sleep(max(0, gone + at - time.time()))
                try:
                    seen = show(os.pread(fd, s0, 0), old, new, kind='unlinked')
                except OSError as e:
                    seen = f'errno={e.errno}'
                    errors[f'unlinked errno={e.errno}'] += 1
                print(f'unlinked {name} +{at}s: {seen} member={member_size(ino)}', flush=True)
            st = os.fstat(fd)
            print(f'unlinked {name} fstat size={st.st_size} nlink={st.st_nlink}', flush=True)
            os.close(fd)
    print(f'unlinked read errors: {dict(errors) or 0}', flush=True)


def member_state(ino):
    """(size, set of chunk indexes with a row) as the members answer them; one getchunks page, 64 rows."""
    size = member_size(ino)
    for i in (1, 2, 3):
        p = subprocess.run([str(MGMT), 'raft-getchunks', c.ep(i), str(ino)], capture_output=True, text=True, env=env,
                           timeout=30)
        if 'status=0 ' in p.stdout:
            return size, {int(x) for x in p.stdout.split(' cis=')[1].split('\n')[0].split(',') if x}
    return size, None


def ranges(cis):
    out = []
    for i in sorted(cis):
        if out and out[-1][1] == i - 1:
            out[-1][1] = i
        else:
            out.append([i, i])
    return ','.join(f'{x}' if x == y else f'{x}-{y}' for x, y in out) or '-'


def midwrite(A, B):
    """A empties a file, writes 4 MiB and fsyncs while its client leaves the record of one chunk (index 8, the first
    128 KiB of the second MiB) out of its reports: a fault-client stand-in for a report that goes while that write(2)
    is still unpublished. B reads (open, read to EOF) between two queries of the members' size and chunk rows; then
    the record is let through and B reads again, before and after A's close. Needs A's client built EFS_FAULTS=1."""
    cs, n = 128 * K, 32
    ctl = Path(env['EFS_FAULT_REPORT_FILE'])
    for r in range(3):
        name = f'm-{r}'
        old, new = content(name + 'old', 1000), content(name, n * cs)
        write(A.path / name, old)
        assert read_all(B.path / name)[1] == old
        ino = os.stat(B.path / name).st_ino

        def until(want):
            end = time.time() + 5
            while True:
                size, rows = member_state(ino)
                if rows is not None and want(size, rows):
                    return 'reached'
                if time.time() > end:
                    return 'NOT REACHED'

        def look(step):
            before = member_state(ino)
            data = read_all(B.path / name)[1]
            after = member_state(ino)
            m = ' then '.join(f'size={size} rows={ranges(rows)}' for size, rows in (before, after))
            print(f'midwrite {name} {step}: members {m}; B {show(data, old, new)}', flush=True)

        def sync():
            try:
                os.fsync(fd)
                print(f'midwrite {name} A fsync returned 0', flush=True)
            except OSError as e:
                print(f'midwrite {name} A fsync errno={e.errno}', flush=True)

        fd = os.open(A.path / name, os.O_WRONLY)
        os.ftruncate(fd, 0)
        for at in range(0, len(new), 1024 * K):
            os.pwrite(fd, new[at:at + 1024 * K], at)
        ctl.write_text(f'WITHHOLD {ino}:8\n')
        t = threading.Thread(target=sync)
        try:
            t.start()
            look(f'1 chunk 8 withheld ({until(lambda size, rows: size == n * cs and len(rows) == n - 1)})')
        finally:
            ctl.write_text('OFF\n')
            t.join()
        look(f'2 let through, A open ({until(lambda size, rows: len(rows) == n)})')
        os.close(fd)
        look('3 A closed')


def body():
    h.form(c)
    A, B = h.Mount(c, 1, 'a'), h.Mount(c, 2, 'b', env=dict(env, EFS_K185='1'))
    for part in a.parts.split(','):
        {'window': window, 'gap': gap, 'race': race, 'grow': grow, 'held': held,
         'own': own, 'unlinked': unlinked, 'midwrite': midwrite}[part](A, B)
    v.row('K185', not bad, f'reads longer than the new version with zeros past its end: {dict(bad) or 0}')


sys.exit(h.main(body, v, [c]))
