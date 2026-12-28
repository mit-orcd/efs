#!/usr/bin/env python3
"""K595 on a mount over TCP: three members and a mount on one host (tests/k33_daemons.py).

usage: run.py counts | stopped        (EFS_STORE_ROOT, TMPDIR and EFS_EVIDENCE_PORTS set by the caller)
TCP unless EFS_TRANSPORT=rdma, with EFS_RDMA_DEV and EFS_TEST_HOST (that card's IPv4 address).
counts   one writer, eight writers with 1 MiB blocks, many small files; a new mount each, so a test build of
         count.py prints its totals per load.
stopped  eight writers of 512 MiB; member 3 is stopped (SIGSTOP) 1 s in, for 5 s, and goes on; then every file is
         read back and compared through a second mount, the fragment files are counted (three per 128 KiB written)
         and `efs-mgmt status` is asked until its "Degraded chunks" is 0."""
import hashlib, os, re, signal, sys, tempfile, threading, time

STOP_AT, STOP_S, MIB = 1.0, 5.0, 512
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'tests'))
import k33_daemons as k  # noqa: E402

BLOCK = 1 << 20


def write_file(path, blocks, errors, tag):
    h = hashlib.sha256()
    try:
        with open(path, 'wb', buffering=0) as f:
            for i in range(blocks):
                d = hashlib.sha256(f'{tag}.{i}'.encode()).digest() * (BLOCK // 32)
                f.write(d)
                h.update(d)
            os.fsync(f.fileno())
    except OSError as e:
        errors.append(f'{path.name}: {e}')
    return h.hexdigest()


def writers(mount, name, n, blocks, during=None):
    errors, sums, ts, done = [], {}, [], []
    for j in range(n):
        def one(j=j):
            sums[f'{name}{j}'] = write_file(mount / f'{name}{j}', blocks, errors, f'{name}{j}')
            done.append(round(time.monotonic() - t0, 1))
        ts.append(threading.Thread(target=one))
    t0 = time.monotonic()
    for t in ts:
        t.start()
    if during:
        during()
    for t in ts:
        t.join()
    print(f'REC {name}: {n} x {blocks} MiB in {time.monotonic() - t0:.1f} s, errors={errors}, writers done at {sorted(done)} s', flush=True)
    assert not errors
    return sums


def small(mount):
    t0 = time.monotonic()
    for i in range(2000):
        with open(mount / f's{i}', 'wb') as f:
            f.write(b'x' * 4096)
    os.sync()
    print(f'REC small: 2000 x 4 KiB in {time.monotonic() - t0:.1f} s', flush=True)


def report(m, load):
    print(f'REC {load}: mount says:', [x[25:120] for x in m.text().splitlines() if 'rdma' in x.lower()][:2])
    lines = [x for x in m.text().splitlines() if 'K595' in x]
    waits = [x for x in lines if 'K595 wait' in x]
    print(f'REC {load}: {lines[-1][lines[-1].index("K595"):] if lines else "no K595 lines"}; wait lines={len(waits)}')
    for x in lines[-4:-1]:
        print('   ', x[x.index('K595'):])
    for x in waits[:5] + waits[-5:]:
        print('   ', x)
    for x in m.text().splitlines():
        if re.search(r'degraded|giving up|peers live', x):
            print('    LOG', x[:200])
            break


def main():
    what = sys.argv[1]
    env = {n: v for n, v in os.environ.items() if not n.startswith('EFS_FAULT_')}
    env.setdefault('EFS_TRANSPORT', 'tcp')
    k.HOST = os.environ.get('EFS_TEST_HOST', k.HOST)
    print(f"REC transport {env['EFS_TRANSPORT']} on {k.HOST}", flush=True)
    work = Path(tempfile.mkdtemp(prefix='k595-', dir=os.environ.get('TMPDIR')))
    c = k.Cluster(work, 'k595', (1, 2, 3), env)
    try:
        c.start(1, quota='20G')
        for i in (2, 3):
            c.start(i, join=1, quota='20G')
        for i in (1, 2, 3):
            c.wait_log(i, r'raft-host: formed: 3 members')

        def frags(i):
            return sum(1 for p in (c.dir / f'n{i}').resolve().glob('data/exports/**/*')
                       if p.is_file() and p.name.count('.') == 2)

        if what == 'counts':
            for load, fn in (('one', lambda d: writers(d, 'one', 1, 1024)), ('eight', lambda d: writers(d, 'eight', 8, 128)),
                             ('small', small)):
                m = k.Mount(c, 1, load)
                fn(m.path)
                m.close()
                report(m, load)
        else:
            m = k.Mount(c, 1, 'a')

            def stop():
                time.sleep(STOP_AT)
                c.procs[3].send_signal(signal.SIGSTOP)
                t, at_stop = time.monotonic(), {i: frags(i) - before[i] for i in (1, 2)}
                print(f'REC member 3 stopped {STOP_AT} s in; fragments so far {at_stop}', flush=True)
                time.sleep(STOP_S)
                during = {i: frags(i) - before[i] - at_stop[i] for i in (1, 2)}
                c.procs[3].send_signal(signal.SIGCONT)
                print(f'REC member 3 goes on after {time.monotonic() - t:.1f} s; stored during the stop {during}', flush=True)

            before = {i: frags(i) for i in (1, 2, 3)}
            sums = writers(m.path, 'st', 8, MIB, during=stop)
            m.close()
            report(m, 'stopped')
            m = k.Mount(c, 1, 'b')
            bad = [n for n, want in sums.items() if hashlib.sha256((m.path / n).read_bytes()).hexdigest() != want]
            print(f'REC read back through a second mount: {len(sums)} files, differing={bad}', flush=True)
            assert not bad
            m.close()
            want = 8 * MIB * 8  # 128 KiB per chunk
            end = time.monotonic() + 180
            while True:
                got = {i: frags(i) - before[i] for i in (1, 2, 3)}
                if all(v >= want for v in got.values()) or time.monotonic() > end:
                    break
                time.sleep(5)
            print(f'REC fragment files per member: {got}, chunks written {want}', flush=True)
            assert all(v >= want for v in got.values()), 'not three copies'
            seen = []
            end = time.monotonic() + 180
            while True:
                rc, out = k.mgmt(c.env, 'status', c.ep(1))
                found = re.search(r'^Degraded chunks: (\d+) ', out, re.M)
                n = int(found.group(1)) if found else None
                if not seen or seen[-1] != n:
                    seen.append(n)
                if n == 0 or time.monotonic() > end:
                    break
                time.sleep(1)
            print(f'REC status "Degraded chunks" from the unmount on: {seen}', flush=True)
            assert seen[-1] == 0, f'degraded chunks left\n{out}'
        print('K595 run PASS', flush=True)
    finally:
        try:
            c.procs[3].send_signal(signal.SIGCONT)
        except (KeyError, OSError):
            pass
        c.stop_all()
        print('left in', work)


if __name__ == '__main__':
    main()
