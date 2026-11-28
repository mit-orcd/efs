#!/usr/bin/env python3
"""K189 family C: what the extra directory-row read costs. Directories stay LOCAL (product spread threshold), no fault
or hold armed. Run from the tree under test, once per tree and in turns:
../k184/run.py scripts/evidence/k189/familyc_rates.py

One mount, 8 threads, CALLS calls of each kind; one K189R line per kind:
  mkdir   new subdirectories of one directory (the child is placed away from it: a transaction)
  rmdir   remove them
  link    a second name, in another directory, of each file made by `create` (a transaction)
  unlink  remove one of the two names of each file (the inode keeps a link: a transaction)
  rename  the other name into a third directory (a transaction across two directories)
  create  open(O_CREAT|O_EXCL)+close in a LOCAL directory (one log entry: no new read; the control)
"""
import os, sys, tempfile, threading, time
from pathlib import Path

sys.path.insert(0, os.getcwd() + '/tests')
import k33_daemons as k

CALLS, THREADS = 800, 8


def rate(name, call):
    took, failed = [], []

    def run(first):
        for n in range(first, CALLS, THREADS):
            t = time.monotonic()
            try:
                call(n)
            except OSError as e:
                failed.append(e.errno)
                continue
            took.append(time.monotonic() - t)

    begun = time.monotonic()
    workers = [threading.Thread(target=run, args=(i,)) for i in range(THREADS)]
    for w in workers:
        w.start()
    for w in workers:
        w.join()
    all_s = time.monotonic() - begun
    took.sort()
    print(f'K189R {name}: ok {len(took)} errors {sorted(set(failed))} {len(took) / all_s:.0f}/s p50 '
          f'{took[len(took) // 2] * 1000:.2f} ms p99 {took[len(took) * 99 // 100] * 1000:.2f} ms', flush=True)


def main():
    work = Path(tempfile.mkdtemp(prefix='efs-k189r-', dir=os.environ.get('TMPDIR')))
    env = {x: v for x, v in os.environ.items() if not x.startswith(('EFS_FAULT_', 'EFS_TEST_'))}
    env['EFS_TRANSPORT'] = 'tcp'
    c = k.Cluster(work, 'c', (1, 2, 3), env)
    try:
        for i in (1, 2, 3):
            c.start(i, join=None if i == 1 else 1, quota='4G')
        c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
        k.place_leaders(c, 1, groups=(0, 2), timeout=15)
        m = k.Mount(c, 1, 'a')
        d = {x: m.path / x for x in ('dirs', 'files', 'links', 'moved')}
        for p in d.values():
            p.mkdir()

        def create(n):
            os.close(os.open(d['files'] / f'f{n}', os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644))

        rate('mkdir', lambda n: os.mkdir(d['dirs'] / f'd{n}'))
        rate('rmdir', lambda n: os.rmdir(d['dirs'] / f'd{n}'))
        rate('create', create)
        rate('link', lambda n: os.link(d['files'] / f'f{n}', d['links'] / f'l{n}'))
        rate('unlink', lambda n: os.unlink(d['files'] / f'f{n}'))
        rate('rename', lambda n: os.rename(d['links'] / f'l{n}', d['moved'] / f'm{n}'))
        assert len(os.listdir(d['moved'])) == CALLS and not os.listdir(d['files']) and not os.listdir(d['links'])
        m.close()
        c.check_alive()
    finally:
        c.stop_all()
        print(f'K189R work {work}', flush=True)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
