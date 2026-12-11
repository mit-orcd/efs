#!/usr/bin/env python3
"""race.py (--local EMPTY_DIR | --work EMPTY_DIR [--parts race,requests,bench]) [--seconds 60]

K186: one read() of 4 MiB against another process's truncate. --local runs the race in one directory of a local file
system. --work forms 3 members (ports 18900 to 18999) and runs the same race with the writer on mount A (node 1) and
the readers on mount B (node 2).

  race      writer: puts the 4 MiB old version under a name by rename, then either shrinks it (ftruncate 100000) or
            rewrites it (ftruncate 0, pwrite 4 MiB of new bytes). 4 reader processes: open, ONE preadv of 4 MiB at
            offset 0, close. Buffer: page aligned; page + 16 bytes; (--local only) O_DIRECT.
            shrink: the only lengths the file ever has are 4194304 and 100000.
            rewrite: lengths between 0 and 4194304 exist while the writer writes; "old then new" never does.
  requests  (efs-fuse built after patch_devel.py) the FUSE requests of one read; whether the second is sent while
            the first is unanswered; two adjacent 1 MiB preads beside one 2 MiB pread.
  bench     (same build) read throughput on B with max_read 524288 and 1048576, alternating.

Nothing here judges a fix.
"""
import argparse, hashlib, itertools, mmap, multiprocessing, os, random, socket, sys, threading, time
from collections import Counter
from pathlib import Path

K = 1024
FULL, CUT = 4 * K * K, 100000
NZ = bytes([1] + list(range(1, 256)))


def content(seed, n):
    out, i = bytearray(), 0
    while len(out) < n:
        out += hashlib.shake_256(f'{seed}/{i}'.encode()).digest(65536).translate(NZ)
        i += 1
    return bytes(out[:n])


OLD, NEW = content('old', FULL), content('new', FULL)


def shape_of(data):
    """4 KiB blocks of a rewrite read as a string of o, n, z, x with repeats removed."""
    segs = ''
    for i in range(0, len(data), 4 * K):
        b = data[i:i + 4 * K]
        lab = 'o' if b == OLD[i:i + len(b)] else 'n' if b == NEW[i:i + len(b)] else 'z' if not any(b) else 'x'
        if not segs.endswith(lab):
            segs += lab
    return segs


def judge(shape, data):
    n = len(data)
    if n == FULL and data == OLD:
        return 'old, whole'
    if n == 0:
        return 'empty'
    if shape == 'shrink':
        if data == OLD[:n]:
            return 'new, whole' if n == CUT else 'NEVER-A-LENGTH old bytes'
        return f'BYTES-WRONG len {"full" if n == FULL else "other"} {shape_of(data)}'
    if n == FULL and data == NEW:
        return 'new, whole'
    s = shape_of(data)
    if 'o' in s and 'n' in s:
        return f'MIX old+new {s[:6]}'
    return f'partial or odd: {s[:6]} len {"full" if n == FULL else "short"}'


def reader(path, shape, mode, stop, out):
    buf = mmap.mmap(-1, FULL + 4 * K)
    view = memoryview(buf)[16 if mode == 'unaligned' else 0:][:FULL]
    flags = os.O_RDONLY | (os.O_DIRECT if mode == 'direct' else 0)
    seen, lengths = Counter(), Counter()
    while not stop.is_set():
        try:
            fd = os.open(path, flags)
            try:
                n = os.preadv(fd, [view], 0)
            finally:
                os.close(fd)
        except OSError as e:
            seen[f'error errno {e.errno}'] += 1
            continue
        key = judge(shape, bytes(view[:n]))
        seen[key] += 1
        if key.startswith('NEVER'):
            lengths[n] += 1
    out.put((seen, lengths))


def put(path, data):
    with open(path, 'wb') as f:
        f.write(data)


def race(wdir, rdir, seconds, modes):
    ctx = multiprocessing.get_context('fork')
    for shape, mode in itertools.product(('shrink', 'rewrite'), modes):
        name, rng = f'{shape}-{mode}', random.Random(186)
        put(wdir / name, OLD)
        stop, out = ctx.Event(), ctx.Queue()
        readers = [ctx.Process(target=reader, args=(rdir / name, shape, mode, stop, out)) for _ in range(4)]
        for p in readers:
            p.start()
        end, truncates = time.time() + seconds, 0
        while time.time() < end:
            put(wdir / (name + '.tmp'), OLD)
            os.rename(wdir / (name + '.tmp'), wdir / name)
            time.sleep(rng.uniform(0.005, 0.03))
            fd = os.open(wdir / name, os.O_WRONLY)
            os.ftruncate(fd, CUT if shape == 'shrink' else 0)
            if shape == 'rewrite':
                os.pwrite(fd, NEW, 0)
            os.close(fd)
            truncates += 1
            time.sleep(rng.uniform(0.005, 0.03))
        stop.set()
        seen, lengths = Counter(), Counter()
        for _ in readers:
            s, n = out.get(timeout=120)
            seen += s
            lengths += n
        for p in readers:
            p.join()
        print(f'race {shape} {mode}: truncates={truncates} reads={sum(seen.values())}', flush=True)
        for key, count in sorted(seen.items()):
            print(f'race {shape} {mode}:   {count:7d}  {key}', flush=True)
        if lengths:
            n = sum(lengths.values())
            print(f'race {shape} {mode}:   never-a-length: {n} reads, {len(lengths)} distinct counts; '
                  f'multiple of 1 MiB {sum(c for v, c in lengths.items() if v % (K * K) == 0)}, '
                  f'else of 4 KiB {sum(c for v, c in lengths.items() if v % (K * K) and v % 4096 == 0)}, '
                  f'other {sum(c for v, c in lengths.items() if v % 4096)}; '
                  f'most common {lengths.most_common(8)}', flush=True)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    g = p.add_mutually_exclusive_group(required=True)
    g.add_argument('--local', type=Path)
    g.add_argument('--work', type=Path)
    p.add_argument('--parts', default='race')
    p.add_argument('--seconds', type=int, default=60)
    a = p.parse_args()
    d = a.local or a.work
    d.mkdir(parents=True, exist_ok=True)
    assert not any(d.iterdir()), f'{d} is not empty'
    d = d.resolve()
    if a.local:
        race(d, d, a.seconds, ('aligned', 'unaligned', 'direct'))
        return 0
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'v1'))
    import common as h
    import k33_daemons
    ports = itertools.count(18900)

    def free_port(host=k33_daemons.HOST, udp=False):
        for port in ports:
            assert port <= 18999, 'no free port left in 18900..18999'
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM if udp else socket.SOCK_STREAM) as s:
                try:
                    s.bind((host, port))
                except OSError:
                    continue
            return port

    k33_daemons.free_port = free_port
    a.work, a.rdma_dev, a.rdma_ip = d, None, None
    v, env = h.Verdicts(), h.base_env(a)
    c = h.cluster(a, 'k186', [1, 2, 3], env)
    assert all(18900 <= q <= 18999 for q in c.ports.values()), c.ports

    def body():
        h.form(c)
        A = h.Mount(c, 1, 'a')
        for part in a.parts.split(','):
            if part == 'race':
                B = h.Mount(c, 2, 'b')
                race(A.path, B.path, a.seconds, ('aligned', 'unaligned'))
                B.close()
            elif part == 'requests':
                requests(h, c, env, A)
            else:
                bench(h, c, env, A)
        v.row('K186-facts', True, f'measured: {a.parts} (no behaviour is judged)')

    return h.main(body, v, [c])


def requests(h, c, env, A):
    ctl = c.dir / 'ctl'
    ctl.write_text('')
    put(A.path / 'req', OLD)
    B = h.Mount(c, 2, 'q', env=dict(env, EFS_K186_CTL=str(ctl)))
    fd = os.open(B.path / 'req', os.O_RDONLY)

    def lines(mark):
        return [x.split('K186 req ', 1)[1] for x in B.text()[mark:].splitlines() if 'K186 req ' in x]

    def call(label, calls, shift=0):
        mark = len(B.text())
        got = []
        for off, size in calls:
            buf = mmap.mmap(-1, size + 4 * K)
            got.append(os.preadv(fd, [memoryview(buf)[shift:shift + size]], off))
        time.sleep(0.2)
        print(f'requests {label}: returned {got}', flush=True)
        for r in lines(mark):
            print(f'requests {label}:   {r}', flush=True)

    call('one 4 MiB, aligned', [(0, FULL)])
    call('one 4 MiB, buffer+16', [(0, FULL)], 16)
    call('one 2 MiB', [(0, 2 * K * K)])
    call('two adjacent 1 MiB', [(0, K * K), (K * K, K * K)])
    ctl.write_text(f'hold {K * K}')
    mark = len(B.text())
    t = threading.Thread(target=lambda: os.pread(fd, FULL, 0))
    t.start()
    time.sleep(2)
    print(f'requests held: 2 s with the request at 1 MiB unanswered, requests sent so far: '
          f'{[r.split("off=")[1] for r in lines(mark)]}', flush=True)
    ctl.write_text('')
    t.join(20)
    os.close(fd)
    B.close()


def bench(h, c, env, A):
    total = 256 * K * K
    with open(A.path / 'bench', 'wb') as f:
        for _ in range(total // FULL):
            f.write(OLD)
    buf = mmap.mmap(-1, FULL)
    for rep, limit in itertools.product(range(5), (512 * K, K * K)):
        B = h.Mount(c, 2, f'n{rep}-{limit}', env=dict(env, EFS_K186_MAXREAD=str(limit)))
        fd = os.open(B.path / 'bench', os.O_RDONLY)
        for size in (FULL, K * K):
            view = memoryview(buf)[:size]
            for off in range(0, total, size):  # warm pass, not timed
                assert os.preadv(fd, [view], off) == size
            t0, cpu0 = time.monotonic(), cpu(B)
            for _ in range(4):
                for off in range(0, total, size):
                    assert os.preadv(fd, [view], off) == size
            dt = time.monotonic() - t0
            print(f'bench rep={rep} max_read={limit} read={size}: {4 * total / dt / 1e6:.0f} MB/s, '
                  f'efs-fuse cpu {cpu(B) - cpu0:.2f} s per GiB', flush=True)
        os.close(fd)
        B.close()


def cpu(mount):
    f = Path(f'/proc/{mount.p.pid}/stat').read_text().rsplit(') ', 1)[1].split()
    return (int(f[11]) + int(f[12])) / os.sysconf('SC_CLK_TCK')


if __name__ == '__main__':
    sys.exit(main())
