#!/usr/bin/env python3
"""Mounted proof of the large-directory listing (row K602) on a private three-member cluster.

One host, three efsd members, two mounts (members 1 and 2); every name set is compared exactly. Needs EFS_STORE_ROOT and TMPDIR on local disk;
EFS_TRANSPORT=rdma with EFS_RDMA_DEV and --bind <the card's address> for RDMA. Removes only the files its
own workload creates through the mount. --base reports the counts of a build without the repair.
"""
import argparse
import ctypes
import errno
import os
import re
import signal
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


def raft_names(env, c, node, ino):
    """Walk the listing on one member; (names, None) at done, (None, reply) when the member refuses."""
    src, cookie, names = '0', '', []
    while True:
        rc, text = k.mgmt(env, 'raft-readdir', c.ep(node), str(ino), src, cookie)
        m = re.search(r'count=(\d+) src=(\d+) done=(\d+) cookie=(.*?) names=(.*)', text.strip())
        if rc or 'status=0 ' not in text or not m:
            return None, text.strip()[:200]
        names += m[5].split(',') if m[5] else []
        if m[3] == '1':
            return names, None
        src, cookie = m[2], m[4]


def mid_listing(c, env, m1, m2, pages, fill, check, stable):
    """What happens between two pages of one listing. All on a handle that is read in steps."""
    def opened(d):
        return os.open(d, os.O_RDONLY | os.O_DIRECTORY)

    def read_some(fd, seen, count):
        while len(seen) < count:
            got = getdents(fd)
            if got is None:
                return
            seen += [n for n, _ in got]

    def once(seen, keep):
        return len(seen) == len(set(seen)) and keep <= set(seen)

    d = m1.path / 'mid-churn'
    fill(d, stable)
    other = m2.path / 'mid-churn'
    fd, seen, touched, cursors, round_, at = opened(d), [], set(), 0, 0, 0
    while (got := getdents(fd)) is not None:
        seen += [n for n, _ in got]
        lines = pages(d)
        if len(lines) == at:
            continue
        at = len(lines)
        cur = re.search(r' next=\d+/(\S*) done=0 ', lines[-1])
        if cur and cur[1] in stable and cur[1] not in touched:
            os.unlink(other / cur[1])          # the name the next page continues after
            touched.add(cur[1])
            cursors += 1
        e, r = stable[(round_ * 613) % len(stable)], stable[(round_ * 397 + 1) % len(stable)]
        if e not in touched:
            os.unlink(other / e)
            touched.add(e)
        if r not in touched:
            os.rename(other / r, other / ('z' + r))
            touched.add(r)
        os.close(os.open(other / f'a{round_:07d}', os.O_CREAT | os.O_WRONLY, 0o644))
        round_ += 1
    os.close(fd)
    keep = set(stable) - touched
    check('create, remove, rename and remove the continuation name between pages', cursors > 10 and once(seen, keep),
          f'{len(seen)} names, {cursors} continuation names removed, missing {len(keep - set(seen))}')

    big = m1.path / 'big'
    want = set(os.listdir(big))

    fd, seen = opened(big), []
    read_some(fd, seen, len(want) // 3)
    k.place_leaders(c, 2, groups=(0, 2), timeout=30)
    read_some(fd, seen, 2 * len(want) // 3)
    k.place_leaders(c, 3, groups=(0, 2), timeout=30)
    read_some(fd, seen, 1 << 30)
    os.close(fd)
    check('leader changes between pages', once(seen, want) and len(seen) == len(want), f'{len(seen)} of {len(want)}')

    fd, seen = opened(big), []
    read_some(fd, seen, len(want) // 2)
    peer = int(re.findall(r' peer=(\d+) ', pages(big)[-1])[0])
    before = len(pages(big))
    c.procs[peer].send_signal(signal.SIGSTOP)
    try:
        read_some(fd, seen, 1 << 30)
    finally:
        c.procs[peer].send_signal(signal.SIGCONT)
    os.close(fd)
    others = {int(re.findall(r' peer=(\d+) ', ln)[0]) for ln in pages(big)[before:]}
    check('next page from another member', once(seen, want) and len(seen) == len(want) and others and peer not in others,
          f'member {peer} stopped, later pages from {sorted(others)}')
    c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})

    fd, seen, failed_with = opened(big), [], None
    read_some(fd, seen, len(want) // 4)
    for i in (2, 3):
        c.procs[i].send_signal(signal.SIGSTOP)
    t = time.monotonic()
    try:
        read_some(fd, seen, 1 << 30)
    except OSError as e:
        failed_with = e.errno
    finally:
        for i in (2, 3):
            c.procs[i].send_signal(signal.SIGCONT)
    dt = time.monotonic() - t
    held = len(seen)
    c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
    read_some(fd, seen, 1 << 30)
    os.close(fd)
    check('a later page fails with an errno, then the handle continues',
          failed_with not in (None, errno.ENOENT) and held < len(want) and once(seen, want) and len(seen) == len(want),
          f'errno {errno.errorcode.get(failed_with)} after {held} names and {dt:.1f} s')

    behind = m1.path / 'behind'
    behind.mkdir()
    c.procs[3].send_signal(signal.SIGSTOP)
    try:
        with ThreadPoolExecutor(32) as pool:
            list(pool.map(lambda n: os.close(os.open(behind / n, os.O_CREAT | os.O_WRONLY, 0o644)), stable[:3000]))
    finally:
        c.procs[3].send_signal(signal.SIGCONT)
    names, refused = raft_names(env, c, 3, os.stat(behind).st_ino)
    got = os.listdir(behind)
    check('a member that is behind does not end the listing early',
          (names is None or sorted(names) == stable[:3000]) and sorted(got) == stable[:3000],
          f'member 3: {len(names) if names is not None else refused}, mount: {len(got)}')

    fd, parts = opened(big), [[], []]
    def reader(out):
        while (got := getdents(fd)) is not None:
            out += [n for n, _ in got]
    threads = [threading.Thread(target=reader, args=(p,)) for p in parts]
    for th in threads:
        th.start()
    for th in threads:
        th.join(600)
    os.close(fd)
    both = parts[0] + parts[1]
    check('two threads on one descriptor', once(both, want) and len(both) == len(want),
          f'{len(parts[0])} + {len(parts[1])} names')

    for x in (d, behind):
        subprocess.run(['rm', '-r', str(x)], check=True, timeout=900)


def rdma_proof(c, check):
    """Every connection of every process, or the run is not an RDMA run."""
    for log in sorted(c.dir.glob('*.log')):
        text = log.read_text(errors='replace')
        counters = re.findall(r'app_tx=(\d+)/(\d+) app_rx=(\d+)/(\d+).*?tcp_measured=(\d+).*?'
                              r'post_setup_tcp=(\d+)/(\d+) violations=(\d+)', text)
        frames = sum(int(x[0]) + int(x[2]) for x in counters)
        tcp = sum(int(x[5]) + int(x[6]) + int(x[7]) for x in counters)
        check(f'rdma proof {log.name}', 'RDMA transport up' in text and frames and not tcp,
              f'{len(counters)} connections, {frames} frames, tcp after setup/violations {tcp}')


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

        t = time.monotonic()
        out = subprocess.run(f'ls -f {big} | head -1', shell=True, capture_output=True, text=True, timeout=600)
        print('TIME ls -f | head -1: %.3f s' % (time.monotonic() - t), flush=True)
        fd = os.open(big, os.O_RDONLY | os.O_DIRECTORY)
        t = time.monotonic()
        got = getdents(fd)
        print('TIME first entry %.3f s' % (time.monotonic() - t), end='', flush=True)
        drain(fd)
        print(', last entry %.3f s' % (time.monotonic() - t), flush=True)
        os.close(fd)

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

        if not a.base:
            mid_listing(c, env, m1, m2, pages, fill, check, stable[:20000])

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

        for x in (big, mid, small):
            t = time.monotonic()
            out = subprocess.run(['rm', '-r', str(x)], capture_output=True, text=True, timeout=1800)
            check(f'rm -r {x.name}', out.returncode == 0 and not x.exists(),
                  f'{time.monotonic() - t:.1f} s {out.stderr[:300]}')
    finally:
        c.stop_all()
        if env['EFS_TRANSPORT'] == 'rdma':
            rdma_proof(c, check)
    print('RESULT', 'FAIL ' + ', '.join(failed) if failed else 'PASS', flush=True)
    sys.exit(1 if failed else 0)


if __name__ == '__main__':
    main()
