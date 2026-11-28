#!/usr/bin/env python3
"""K192 measurements: how long mknod() of regular files stays refused, and what a mknod() costs. No faults or holds.
Run from the tree under test: ../k184/run.py scripts/evidence/k192/refusal.py. Prints K192R lines:

  refused   one thread: calls that succeed before the first error, and what one open(O_CREAT|O_EXCL) answers right
            then; then, calling again at once and without pause for 10 s, the time to the first success and how many succeed and fail
  quiet     after 30 s without a call: how many succeed in a row before the next error (at most 600)
  cost      new mounts, 120 calls each (under the 128 slots): p50, p99 and rate of mknod() and of
            open(O_CREAT|O_EXCL)+close(), on 1 and on 8 threads (8 threads: 15 calls each)
"""
import errno, os, stat, sys, tempfile, threading, time
from pathlib import Path

sys.path.insert(0, os.getcwd() + '/tests')
import k33_daemons as k


def mknod(path):
    os.mknod(path, stat.S_IFREG | 0o644)


def create(path):
    os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644))


def attempt(call, path):
    try:
        call(path)
        return None
    except OSError as e:
        return errno.errorcode.get(e.errno, str(e.errno))


def until_error(d, tag, limit):
    for n in range(limit):
        failed = attempt(mknod, d / f'{tag}{n}')
        if failed:
            return n, failed
    return limit, None


def cost(m, name, call, threads, calls=120):
    d = m.path / f'{name}{threads}'
    d.mkdir()
    call(d / 'warm')  # session establishment is not part of a call's cost
    took, failed = [], []

    def run(i):
        for n in range(i, calls, threads):
            t = time.monotonic()
            e = attempt(call, d / f'f{n}')
            if e:
                failed.append(e)
            else:
                took.append(time.monotonic() - t)

    begun = time.monotonic()
    workers = [threading.Thread(target=run, args=(i,)) for i in range(threads)]
    for w in workers:
        w.start()
    for w in workers:
        w.join()
    all_s = time.monotonic() - begun
    took.sort()
    print(f'K192R cost {name} threads {threads}: ok {len(took)} errors {len(failed)} p50 '
          f'{took[len(took) // 2] * 1000:.2f} ms p99 {took[len(took) * 99 // 100] * 1000:.2f} ms '
          f'{len(took) / all_s:.0f}/s', flush=True)


def main():
    work = Path(tempfile.mkdtemp(prefix='efs-k192r-', dir=os.environ.get('TMPDIR')))
    env = {x: v for x, v in os.environ.items() if not x.startswith(('EFS_FAULT_', 'EFS_TEST_'))}
    env['EFS_TRANSPORT'] = 'tcp'
    c = k.Cluster(work, 'c', (1, 2, 3), env)
    try:
        for i in (1, 2, 3):
            c.start(i, join=None if i == 1 else 1, quota='4G')
        c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
        k.place_leaders(c, 1, groups=(0, 2), timeout=15)
        m = k.Mount(c, 1, 'a')
        d = m.path / 'd'
        d.mkdir()
        begun = time.monotonic()
        first, error = until_error(d, 'a', 600)
        print(f'K192R refused: {first} succeeded in {time.monotonic() - begun:.2f}s, then {error}', flush=True)
        print(f'K192R at that moment open(O_CREAT|O_EXCL) on the same mount: {attempt(create, d / "o0") or "ok"}',
              flush=True)
        begun, ok, bad, gaps, last, n = time.monotonic(), 0, {}, [], None, 0
        while time.monotonic() - begun < 10:
            e = attempt(mknod, d / f'b{n}')
            n += 1
            now = time.monotonic()
            if e:
                bad[e] = bad.get(e, 0) + 1
                continue
            if last is None:
                print(f'K192R refused: first success {(now - begun) * 1000:.0f} ms after the first error '
                      f'probe began', flush=True)
            else:
                gaps.append(now - last)
            last, ok = now, ok + 1
        gaps.sort()
        print(f'K192R refused 10s: ok {ok} errors {bad} gap between successes p50 '
              f'{gaps[len(gaps) // 2] * 1000 if gaps else 0:.0f} ms max {gaps[-1] * 1000 if gaps else 0:.0f} ms',
              flush=True)
        time.sleep(30)  # the measured quiet period
        got, error = until_error(d, 'c', 600)
        print(f'K192R quiet 30s: {got} succeeded in a row, then {error}', flush=True)
        m.close()
        for threads in (1, 8):
            for name, call in (('mknod', mknod), ('open', create)):
                m = k.Mount(c, 1, f'{name}{threads}')
                cost(m, name, call, threads)
                m.close()
        c.check_alive()
    finally:
        c.stop_all()
        print(f'K192R work {work}', flush=True)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
