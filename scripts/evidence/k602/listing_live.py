#!/usr/bin/env python3
"""Mounted proof of the large-directory listing (row K602) on a private three-member cluster.

One host, three efsd members, two mounts (members 1 and 2). Needs EFS_STORE_ROOT and TMPDIR on local disk;
EFS_TRANSPORT=rdma with EFS_RDMA_DEV and --bind <the card's address> for RDMA. Removes only the files its
own workload creates through the mount. --base reports the counts of a build without the repair.
"""
import argparse
import ctypes
import os
import re
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / 'tests'))
import k33_daemons as k

LIBC = ctypes.CDLL(None, use_errno=True)


def getdents(fd):
    """One getdents64 call: [(name, d_off)] without the dot entries, None at end of directory."""
    buf = ctypes.create_string_buffer(32768)
    n = LIBC.syscall(217, fd, buf, len(buf))  # x86_64 SYS_getdents64
    if n < 0:
        raise OSError(ctypes.get_errno(), 'getdents64')
    if n == 0:
        return None
    out, p, raw = [], 0, buf.raw
    while p < n:
        off = int.from_bytes(raw[p + 8:p + 16], 'little', signed=True)
        reclen = int.from_bytes(raw[p + 16:p + 18], 'little')
        name = raw[p + 19:raw.index(b'\0', p + 19)].decode()
        if name not in ('.', '..'):
            out.append((name, off))
        p += reclen
    return out


def drain(fd):
    names = []
    while (got := getdents(fd)) is not None:
        names += [n for n, _ in got]
    return names


def rss_kb(pid):
    return int(re.search(r'VmRSS:\s+(\d+)', Path(f'/proc/{pid}/status').read_text()).group(1))


def main():
    a = argparse.ArgumentParser(description=__doc__)
    a.add_argument('--work', type=Path, required=True)
    a.add_argument('--bind', default='127.0.0.1')
    a.add_argument('--names', type=int, default=100000)
    a.add_argument('--base', action='store_true')
    a = a.parse_args()
    a.work.mkdir(parents=True, exist_ok=False)
    env = {key: v for key, v in os.environ.items() if not key.startswith('EFS_FAULT_')}
    env.setdefault('EFS_TRANSPORT', 'tcp')
    c = k.Cluster(a.work, 'c', (1, 2, 3), env, hosts={i: a.bind for i in (1, 2, 3)})
    failed = []

    def check(name, ok, detail=''):
        print('CHECK', 'PASS' if ok else 'FAIL', name, detail, flush=True)
        if not ok:
            failed.append(name)

    try:
        for i in (1, 2, 3):
            c.start(i, join=None if i == 1 else 1)
        c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
        m1 = k.Mount(c, 1, 'mnt', env=dict(env, EFS_TRACE_READDIR='1'))
        m2 = k.Mount(c, 2, 'mnt2')

        def pages(path):
            ino = os.stat(path).st_ino
            return [ln for ln in m1.text().splitlines()
                    if 'readdir-trace client' in ln and f' parent={ino} ' in ln and ' rc=0 ' in ln]

        def fill(d, names):
            d.mkdir()
            with ThreadPoolExecutor(32) as pool:
                list(pool.map(lambda n: os.close(os.open(d / n, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)), names))

        t = time.monotonic()
        big, mid, small = m1.path / 'big', m1.path / 'mid', m1.path / 'small'
        stable = [f'f{i:07d}' for i in range(a.names)]
        fill(big, stable)
        fill(mid, stable[:10000])
        fill(small, stable[:200])
        print('created in %.0f s' % (time.monotonic() - t), flush=True)
        want = set(stable)

        # Requests before the first entry, and a handle closed in the middle of the listing.
        before = len(pages(big))
        fd = os.open(big, os.O_RDONLY | os.O_DIRECTORY)
        t = time.monotonic()
        first = getdents(fd)
        dt = time.monotonic() - t
        n1 = len(pages(big)) - before
        os.close(fd)
        check('requests before the first entry', first and (a.base or n1 == 1), f'{n1} requests, {dt:.3f} s')

        before = len(pages(big))
        t = time.monotonic()
        got = os.listdir(big)
        dt = time.monotonic() - t
        lines = pages(big)[before:]
        srcs = [int(re.search(r' next=(\d+)/', ln).group(1)) for ln in lines]
        check('every name once', len(got) == len(set(got)) and set(got) == want,
              f'{len(got)} names, {len(lines)} requests, {dt:.2f} s, highest source {max(srcs)}')

        before = len(pages(small))
        got = os.listdir(small)
        n1 = len(pages(small)) - before
        check('small directory', sorted(got) == stable[:200] and n1 == 1, f'{n1} requests')

        for argv in (['ls', '-f', str(big)], ['find', str(big), '-type', 'f']):
            t = time.monotonic()
            out = subprocess.run(argv, capture_output=True, text=True, timeout=600)
            names = [os.path.basename(x) for x in out.stdout.split() if os.path.basename(x) not in ('.', '..')]
            check(argv[0], out.returncode == 0 and len(names) == len(want) and set(names) == want,
                  f'{len(names)} names, {time.monotonic() - t:.2f} s')

        # telldir()/seekdir(): the offset after a name leads to the next name, also back.
        fd = os.open(mid, os.O_RDONLY | os.O_DIRECTORY)
        seq = []
        for _ in range(40):
            seq += getdents(fd) or []
            if len(seq) > 1000:
                break
        os.lseek(fd, seq[500][1], os.SEEK_SET)
        check('seekdir back', getdents(fd)[0][0] == seq[501][0])
        os.lseek(fd, 2 + 9000, os.SEEK_SET)
        check('seekdir forward', len(drain(fd)) == 1000)
        os.close(fd)

        # rewinddir() after names were removed and added through the other mount (K522).
        rw = m1.path / 'rw'
        fill(rw, stable[:2000])
        fd = os.open(rw, os.O_RDONLY | os.O_DIRECTORY)
        old = drain(fd)
        for n in stable[:2000:2]:
            os.unlink(m2.path / 'rw' / n)
        os.close(os.open(m2.path / 'rw' / 'new', os.O_CREAT | os.O_WRONLY, 0o644))
        os.lseek(fd, 0, os.SEEK_SET)
        new = drain(fd)
        os.close(fd)
        check('rewinddir', a.base or (len(old) == 2000 and sorted(new) == sorted(stable[1:2000:2] + ['new'])),
              f'{len(old)} then {len(new)} names')

        # The other mount adds and removes names while this one lists.
        stop, ops, errors = threading.Event(), [0], []
        doomed = stable[5::50]
        keep = want - set(doomed)

        def churn():
            try:
                i = 0
                while not stop.is_set():
                    p = m2.path / 'big' / f'vol{i:07d}'
                    os.close(os.open(p, os.O_CREAT | os.O_WRONLY, 0o644))
                    if i >= 20:
                        os.unlink(m2.path / 'big' / f'vol{i - 20:07d}')
                    if i % 2 == 0 and i // 2 < len(doomed):
                        os.unlink(m2.path / 'big' / doomed[i // 2])
                    i += 1
                    ops[0] = i
            except OSError as e:
                errors.append(repr(e))

        writer = threading.Thread(target=churn)
        writer.start()
        while not ops[0] and not errors:
            time.sleep(0.01)
        for round_ in range(3):
            start = ops[0]
            got = os.listdir(big)
            check(f'churn listing {round_}', len(got) == len(set(got)) and keep <= set(got),
                  f'{len(got)} names, {ops[0] - start} changes meanwhile, missing {len(keep - set(got))}')
        stop.set()
        writer.join(60)
        check('churn writer', not writer.is_alive() and not errors, str(errors))

        # Many directories open at once, each read once.
        base_rss = rss_kb(m1.p.pid)
        fds = [os.open(mid, os.O_RDONLY | os.O_DIRECTORY) for _ in range(32)]
        for fd in fds:
            getdents(fd)
        print('MEMORY 32 open handles on 10000 names, one reply each: efs-fuse VmRSS +%d kB' % (rss_kb(m1.p.pid) - base_rss))
        for fd in fds:
            os.close(fd)

        for flt in ('dir', 'readdir'):
            out = subprocess.run([sys.executable, str(ROOT / 'tests/posix/posix_suite.py'), str(m1.path),
                                  '--suite', 'all', '--filter', flt, '--keep', '--jobs', '4', '--timeout-s', '60',
                                  '--results', str(a.work / f'posix-{flt}.tsv')],
                                 capture_output=True, text=True, timeout=900, env=env)
            (a.work / f'posix-{flt}.log').write_text(out.stdout + out.stderr)
            check(f'posix --filter {flt}', out.returncode == 0, out.stdout.strip().splitlines()[-1] if out.stdout else '')

        t = time.monotonic()
        out = subprocess.run(['rm', '-r', str(big), str(mid), str(rw), str(small)], capture_output=True, text=True, timeout=1800)
        check('rm -r', out.returncode == 0 and not any(p.exists() for p in (big, mid, rw, small)),
              f'{time.monotonic() - t:.0f} s {out.stderr[:300]}')
        if env['EFS_TRANSPORT'] == 'rdma':
            check('rdma up', 'RDMA transport up' in m1.text())
    finally:
        c.stop_all()
    print('RESULT', 'FAIL ' + ', '.join(failed) if failed else 'PASS', flush=True)
    sys.exit(1 if failed else 0)


if __name__ == '__main__':
    main()
