#!/usr/bin/env python3
"""read_split.py --work EMPTY_DIR [--parts split,maxread,overlap,life]   (efs-fuse built after patch.py)

K186 facts, 3 members (ports 18900 to 18999), mounts A (node 1) and B (node 2). Nothing here judges a fix.

  split    the FUSE requests one pread() on B becomes (aligned buffer, unaligned, 1024 buffers of 1 KiB), two 512 KiB
           preads beside one 1 MiB pread, and what pread() returns when a later request fails or comes back short
  overlap  one 1 MiB pread() on B whose second request waits while A shrinks or rewrites the file (and B fstats)
  maxread  the request sizes with max_read=4 MiB asked at mount
  life     B pins a chunk's mapping (600 s freshness, no read cache) and reads it every 100 ms while A truncates or
           rewrites: until when does the member still give the old bytes, and what comes next
"""
import hashlib, itertools, mmap, os, socket, sys, threading, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'v1'))
import common as h  # noqa: E402
import k33_daemons  # noqa: E402

PORTS = itertools.count(18900)


def free_port(host=k33_daemons.HOST, udp=False):
    for port in PORTS:
        assert port <= 18999, 'no free port left in 18900..18999'
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM if udp else socket.SOCK_STREAM) as s:
            try:
                s.bind((host, port))
            except OSError:
                continue
        return port


k33_daemons.free_port = free_port

a = h.parse(__doc__, lambda p: p.add_argument('--parts', default='split,maxread,overlap,life'))
v = h.Verdicts()
env = h.base_env(a)
c = h.cluster(a, 'k186', [1, 2, 3], env)
assert all(18900 <= p <= 18999 for p in c.ports.values()), c.ports
K = 1024
CS = 128 * K
NZ = bytes([1] + list(range(1, 256)))


def content(seed, n):
    out, i = bytearray(), 0
    while len(out) < n:
        out += hashlib.shake_256(f'{seed}/{i}'.encode()).digest(65536).translate(NZ)
        i += 1
    return bytes(out[:n])


def write(path, data):
    with open(path, 'wb') as f:
        f.write(data)


def requests(mount, mark):
    return [line.split('K186 req ', 1)[1] for line in mount.text()[mark:].splitlines() if 'K186 req ' in line]


def split(A, ctl):
    data = content('split', 3 * K * K)
    write(A.path / 'split', data)
    B = h.Mount(c, 2, 'b', env=dict(env, EFS_K186_CTL=str(ctl)))
    fd = os.open(B.path / 'split', os.O_RDONLY)

    def call(label, size, shift=0, off=0):
        buf = mmap.mmap(-1, size + 4096)
        mark = len(B.text())
        try:
            n = os.preadv(fd, [memoryview(buf)[shift:shift + size]], off)
            out = f'returned {n} content_ok={buf[shift:shift + n] == data[off:off + n]}'
        except OSError as e:
            out = f'errno {e.errno}'
        time.sleep(0.2)
        print(f'split {label}: pread(off={off}, size={size}, buffer+{shift}) {out}', flush=True)
        for r in requests(B, mark):
            print(f'split {label}:   request {r}', flush=True)

    call('aligned', 2 * K * K)
    call('unaligned', 2 * K * K, shift=16)
    call('one-1MiB', K * K)
    call('two-512KiB-first', 512 * K)
    call('two-512KiB-second', 512 * K, off=512 * K)
    buf = mmap.mmap(-1, K * K)
    mark = len(B.text())
    n = os.preadv(fd, [memoryview(buf)[i:i + K] for i in range(0, K * K, K)], 0)
    time.sleep(0.2)
    print(f'split iovecs: preadv(1024 x 1 KiB) returned {n} content_ok={buf[:n] == data[:n]}; request sizes '
          f'{[r.split("size=")[1].split()[0] for r in requests(B, mark)]}', flush=True)
    for rule in (f'fail {512 * K}', f'fail {1024 * K}', 'fail 0', f'short {512 * K}'):
        ctl.write_text(rule)
        call(rule.replace(' ', '-'), 2 * K * K)
        ctl.write_text('')
    os.close(fd)
    B.close()


def overlap(A, ctl):
    B = h.Mount(c, 2, 'o', env=dict(env, EFS_K186_CTL=str(ctl)))
    for shape in ('shrink', 'rewrite'):
        name = f'overlap-{shape}'
        old = content(name + 'old', K * K)
        new = old[:100000] if shape == 'shrink' else content(name + 'new', K * K)
        write(A.path / name, old)
        fd = os.open(B.path / name, os.O_RDONLY)
        mark = len(B.text())
        ctl.write_text(f'hold {512 * K}')
        got = []
        t = threading.Thread(target=lambda: got.append(os.pread(fd, K * K, 0)))
        t.start()
        deadline = time.monotonic() + 20
        while f'off={512 * K} ' not in B.text()[mark:]:
            assert time.monotonic() < deadline, 'second request never arrived'
            time.sleep(0.02)
        w = os.open(A.path / name, os.O_WRONLY)
        os.ftruncate(w, 100000 if shape == 'shrink' else 0)
        if shape == 'rewrite':
            os.pwrite(w, new, 0)
        os.close(w)
        time.sleep(0.5)  # past B's 200 ms mapping freshness
        size = os.fstat(fd).st_size
        ctl.write_text('')
        t.join(20)
        r = got[0]
        head, tail = r[:512 * K], r[512 * K:]
        part = 'old' if tail and tail == old[512 * K:len(r)] else \
            'new' if tail and tail == new[512 * K:len(r)] else 'zeros' if tail and not any(tail) else \
            'none' if not tail else 'other'
        print(f'overlap {shape}: B fstat while held = {size}; pread(1 MiB) returned {len(r)}; first 512 KiB '
              f'old={head == old[:512 * K]}; the rest: {part}', flush=True)
        os.close(fd)
    B.close()


def maxread(A, ctl):
    B = h.Mount(c, 2, 'm', env=dict(env, EFS_K186_CTL=str(ctl), EFS_K186_MAXREAD=str(4 * K * K)))
    opts = [line for line in Path('/proc/mounts').read_text().splitlines() if f' {B.path} fuse' in line]
    print(f'maxread mount: {opts}', flush=True)
    fd = os.open(B.path / 'split', os.O_RDONLY)
    for shift in (0, 16):
        buf = mmap.mmap(-1, 3 * K * K + 4096)
        mark = len(B.text())
        n = os.preadv(fd, [memoryview(buf)[shift:shift + 3 * K * K]], 0)
        time.sleep(0.2)
        print(f'maxread buffer+{shift}: returned {n}; request sizes '
              f'{[r.split("size=")[1].split()[0] for r in requests(B, mark)]}', flush=True)
    os.close(fd)
    B.close()


def what(fd, off, old, new):
    try:
        got = os.pread(fd, 4096, off)
    except OSError as e:
        return f'errno {e.errno}'
    if got == old[off:off + 4096]:
        return 'old'
    if got == new[off:off + 4096]:
        return 'new'
    if got == bytes(len(got)):
        return f'zeros len={len(got)}'
    return f'other len={len(got)}'


def life(A, ctl):
    B = h.Mount(c, 2, 'p', env=dict(env, EFS_K186_TTL_S='600', EFS_K186_NOCACHE='1'))
    for run, shape in enumerate(('shrink', 'shrink', 'shrink', 'rewrite', 'rewrite', 'rewrite')):
        name = f'life-{shape}-{run}'
        old = content(name + 'old', 600000)
        new = old[:100000] if shape == 'shrink' else content(name + 'new', 600000)
        write(A.path / name, old)
        fd = os.open(B.path / name, os.O_RDONLY)
        probes = {'chunk3 (wholly past the cut)': 3 * CS + 4096, 'chunk0 past the cut': 110000}
        for label, off in probes.items():
            assert what(fd, off, old, b'') == 'old', (name, label)
        w = os.open(A.path / name, os.O_WRONLY)
        t0 = time.monotonic()
        os.ftruncate(w, 100000 if shape == 'shrink' else 0)
        t_cut = time.monotonic() - t0
        if shape == 'rewrite':
            os.pwrite(w, new, 0)
        os.close(w)
        done = time.monotonic() - t0
        print(f'life {name}: ftruncate returned at {t_cut:.3f} s, A closed at {done:.3f} s', flush=True)
        pending = dict(probes)
        last_old = {}
        while pending and time.monotonic() - t0 < 15:
            for label, off in list(pending.items()):
                at = time.monotonic() - t0
                got = what(fd, off, old, new)
                if got == 'old':
                    last_old[label] = at
                else:
                    print(f'life {name} {label}: old until {last_old.get(label, -1):.3f} s, '
                          f'then {got} at {time.monotonic() - t0:.3f} s', flush=True)
                    del pending[label]
            time.sleep(0.1)
        for label in pending:
            print(f'life {name} {label}: still old at {last_old[label]:.3f} s (probe ends at 15 s)', flush=True)
        os.close(fd)
    B.close()


def body():
    h.form(c)
    A = h.Mount(c, 1, 'a')
    ctl = c.dir / 'ctl'
    ctl.write_text('')
    for part in a.parts.split(','):
        {'split': split, 'maxread': maxread, 'overlap': overlap, 'life': life}[part](A, ctl)
    v.row('K186-facts', True, f'measured: {a.parts} (no behaviour is judged)')


sys.exit(h.main(body, v, [c]))
