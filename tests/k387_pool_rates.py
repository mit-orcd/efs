#!/usr/bin/env python3
"""K387: write and read rate by client pool size, BY HAND. 3 members, MOUNTS mounts x WRITERS writers, each writer one
file of SIZE_MB MiB in 1 MiB writes then fsync; rate = all bytes / (first start to last end). Then fresh mounts read
the files back. Run from the tree root: python3 tests/k387_pool_rates.py ROUND OUTDIR MOUNTS WRITERS SIZE_MB."""
import errno, json, os, re, subprocess, sys, threading, time
from pathlib import Path
sys.path.insert(0, 'tests')
from k33_daemons import Cluster, Mount, fuse_ok

if not fuse_ok():
    print('RATE: NOTRUN (FUSE unavailable)')
    raise SystemExit(2)
ROUND, OUT, MOUNTS, WRITERS, MB = int(sys.argv[1]), Path(sys.argv[2]), int(sys.argv[3]), int(sys.argv[4]), int(sys.argv[5])
OUT.mkdir(parents=True, exist_ok=True)
env = {k: v for k, v in os.environ.items() if not k.startswith(('EFS_FAULT_', 'EFS_TEST_'))}
BLOCK = 1 << 20


def run(mounts, op):
    errs, spans, gate = [], [], threading.Barrier(MOUNTS * WRITERS)
    lat = {'call': [], 'fsync': []}

    def one(i, w):
        data = bytes([65 + (i * WRITERS + w) % 26]) * BLOCK
        path = mounts[i].path / f'm{i}w{w}.dat'
        gate.wait()
        t = time.monotonic()
        try:
            if op == 'write':
                fd = os.open(path, os.O_CREAT | os.O_WRONLY | os.O_TRUNC, 0o644)
                for _ in range(MB):
                    a = time.monotonic()
                    if os.write(fd, data) != BLOCK:
                        raise OSError(errno.EIO, 'short write')
                    lat['call'].append(time.monotonic() - a)
                a = time.monotonic()
                os.fsync(fd)
                lat['fsync'].append(time.monotonic() - a)
            else:
                fd = os.open(path, os.O_RDONLY)
                for _ in range(MB):
                    a = time.monotonic()
                    got = os.read(fd, BLOCK)
                    lat['call'].append(time.monotonic() - a)
                    if len(got) != BLOCK or got[0] != data[0] or got[-1] != data[0]:
                        raise OSError(errno.EILSEQ, 'bytes differ')
            os.close(fd)
        except OSError as e:
            errs.append(errno.errorcode.get(e.errno, str(e.errno)))
        spans.append((t, time.monotonic()))
    ts = [threading.Thread(target=one, args=(i, w)) for i in range(MOUNTS) for w in range(WRITERS)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    secs = max(b for _, b in spans) - min(a for a, _ in spans)
    p99 = {k: round(sorted(v)[(99 * len(v) + 99) // 100 - 1] * 1000, 1) for k, v in lat.items() if v}   # ms
    return round(MOUNTS * WRITERS * MB / secs, 1), errs, p99   # MiB/s


def main():
    (OUT / 'c').mkdir(parents=True, exist_ok=True)
    c = Cluster(OUT / 'c', f'k387rate-{ROUND}', [1, 2, 3], env)
    c.start(1, quota='400G')
    c.start(2, join=1, quota='400G')
    c.start(3, join=1, quota='400G')
    for n in (1, 2, 3):
        c.wait_log(n, r'raft-host: formed: 3 members')
    c.wait_members([1, 2, 3], 3)
    res, logs = {'mounts': MOUNTS, 'writers': WRITERS, 'mb': MB, 'round': ROUND}, []
    try:
        for op in ('write', 'read'):
            mounts = [Mount(c, 1 + i % 3, f'{op}{i}-rate-{ROUND}', env=env) for i in range(MOUNTS)]
            res[op + '_MiBps'], errs, res[op + '_p99_ms'] = run(mounts, op)
            res[op + '_errors'] = sorted(set(errs)) and {e: errs.count(e) for e in set(errs)}
            for m in mounts:
                logs.append(m.logp)
                m.close()
        text = ''.join(Path(p).read_text(errors='replace') for p in logs)
        res['rdma'] = sorted(set(re.findall(r'RDMA transport up \S+ on (\S+)', text)))
        res['pool_timeouts'] = len(re.findall(r'checkout deadline reached', text))
        # per kind of caller: checkouts, how many queued for a slot, median and longest wait in ms
        exe, names, tot, waits = str(Path('efs-fuse').resolve()), {}, {}, {}

        def kind(addr):
            if addr not in names:
                fn = subprocess.run(['addr2line', '-f', '-e', exe, hex(int(addr, 16) - 1)], capture_output=True,
                                    text=True).stdout.split('\n')[0]
                names[addr] = 'data' if fn.startswith(('put_fragments', 'get_pair')) or 'get_frag' in fn else 'metadata'
                tot.setdefault('callers', {}).setdefault(names[addr], set()).add(fn)
            return names[addr]
        for line in text.split('\n'):
            if ' PWC ' in line:
                f = line.split(' PWC ')[1].split()
                tot[kind(f[0])] = tot.get(kind(f[0]), 0) + int(f[1])
            elif ' PWS ' in line:
                f = line.split(' PWS ')[1].split()
                waits.setdefault(kind(f[0]), []).extend(int(x) for x in f[1:])
        res['pool_wait'] = {k: {'checkouts': tot.get(k, 0), 'waited': len(waits.get(k, [])),
                                'median_ms': round(sorted(waits[k])[len(waits[k]) // 2] / 1000, 2) if waits.get(k) else 0,
                                'max_ms': round(max(waits.get(k, [0])) / 1000, 1)} for k in ('data', 'metadata')}
        res['pool_callers'] = {k: sorted(v) for k, v in tot.get('callers', {}).items()}
        print('RATE', json.dumps(res))
    finally:
        c.stop_all()


main()
