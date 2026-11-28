#!/usr/bin/env python3
"""K189 family C at the product spread threshold: how many names are made twice when a directory starts to split.
No faults and no holds. Run from the tree under test: run.py scripts/evidence/k189/split_rate.py. Each directory is
filled to SEED entries; then PAIRS pairs of threads (one per mount) make ROUNDS shared names each, one at a time: even
pairs link() against link(), odd pairs link() against symlink(). The entry that passes 65,536 starts the split among
those calls. The fill uses symlink(): mknod() runs out of client slots (mknod_enomem.py). A name both calls made is wrong. Directories are crossed one after another until BUDGET seconds.
Prints one K189R line per directory and a total; exit 0 whatever the count, 1 if a call failed in another way."""
import collections, errno, itertools, os, sys, tempfile, threading, time
from pathlib import Path

sys.path.insert(0, os.getcwd() + '/tests')
import k33_daemons as k

THRESHOLD, PAIRS, ROUNDS, SEEDERS = 1 << 16, 16, 40, 32
SEED = THRESHOLD - PAIRS * ROUNDS // 2
BUDGET = float(os.environ.get('K189R_BUDGET', 230))


def attempt(op):
    try:
        op()
        return 'ok'
    except OSError as e:
        return errno.errorcode.get(e.errno, str(e.errno))


def together(threads):
    for t in threads:
        t.start()
    for t in threads:
        t.join(200)
        assert not t.is_alive(), 'a call did not return'


def main():
    started = time.monotonic()
    work = Path(tempfile.mkdtemp(prefix='efs-k189r-', dir=os.environ.get('TMPDIR')))
    env = {x: v for x, v in os.environ.items() if not x.startswith(('EFS_FAULT_', 'EFS_TEST_'))}
    env['EFS_TRANSPORT'] = 'tcp'
    c = k.Cluster(work, 'c', (1, 2, 3), env)
    total, other, longest = collections.Counter(), collections.Counter(), 0.0
    try:
        for i in (1, 2, 3):
            c.start(i, join=None if i == 1 else 1, quota='4G')
        c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
        k.place_leaders(c, 1, groups=(0, 2), timeout=15)
        mounts = [k.Mount(c, 1, 'a'), k.Mount(c, 2, 'b')]
        for d in itertools.count():
            if time.monotonic() - started + longest > BUDGET:
                break
            begun = time.monotonic()
            for m in mounts[:1]:
                (m.path / f'd{d}').mkdir()
                (m.path / f's{d}').mkdir()
            sources = [mounts[0].path / f's{d}' / f'src{j}' for j in range(2 * PAIRS)]
            for s in sources:
                s.write_bytes(b'')

            def seed(w):
                for n in range(w, SEED, SEEDERS):
                    os.symlink('x', mounts[w % 2].path / f'd{d}' / f'seed{n}')
                    if w == 0 and n % (SEEDERS * 256) == 0:
                        print(f'K189R d{d} seed {n} at {time.monotonic() - begun:.1f}s', flush=True)

            together([threading.Thread(target=seed, args=(w,), daemon=True) for w in range(SEEDERS)])
            filled = time.monotonic() - begun
            results = {}

            def pair(p):
                gate = threading.Barrier(2, timeout=120)

                def side(s):
                    for n in range(ROUNDS):
                        name = mounts[s].path / f'd{d}' / f'r{p}-{n}'
                        source = mounts[s].path / f's{d}' / f'src{2 * p + s}'
                        gate.wait()
                        op = (lambda: os.symlink('y', name)) if s and p % 2 else (lambda: os.link(source, name))
                        results[p, n, s] = attempt(op)

                return [threading.Thread(target=side, args=(s,), daemon=True) for s in (0, 1)]

            together([t for p in range(PAIRS) for t in pair(p)])
            twice = collections.Counter('link+symlink' if p % 2 else 'link+link' for p in range(PAIRS)
                                        for n in range(ROUNDS) if results[p, n, 0] == results[p, n, 1] == 'ok')
            other.update(v for v in results.values() if v not in ('ok', 'EEXIST'))
            none = sum('ok' not in (results[p, n, 0], results[p, n, 1]) for p in range(PAIRS) for n in range(ROUNDS))
            entries = len(os.listdir(mounts[1].path / f'd{d}'))
            longest = max(longest, time.monotonic() - begun)
            total.update(twice)
            total['directories'] += 1
            total['rounds'] += PAIRS * ROUNDS
            total['no_winner'] += none
            print(f'K189R d{d} entries {entries} filled in {filled:.1f}s all {time.monotonic() - begun:.1f}s '
                  f'rounds {PAIRS * ROUNDS} twice {dict(twice)} no winner {none}', flush=True)
            assert entries > THRESHOLD, f'd{d} did not pass the threshold: {entries}'
        for m in mounts:
            m.close()
        k.assert_replicas_identical(c)
        print('K189R replicas identical', flush=True)
    finally:
        c.stop_all()
        print(f'K189R total {dict(total)} other results {dict(other)} work {work}', flush=True)
    return 1 if other else 0


if __name__ == '__main__':
    raise SystemExit(main())
