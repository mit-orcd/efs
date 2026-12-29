#!/usr/bin/env python3
"""The rename-only form: TCP, rename1 and rename16 with three times the calls, arms old, new2 and same2 (an A/A copy of
old's binaries). Prepared Dec 29, NOT RUN. Everything else (setup files, second mount, age, leaders) is the full run's.
usage, from the Mac with the five hosts held alone:  rename_only.py run OUT.jsonl      six rounds, one spare
       rename_only.py verdict OUT.jsonl | selftest
The same file is the client part on fcstor004 (rename_only.py RUN ARM T BORN SCALE)."""
import itertools, json, os, subprocess, sys, time

ARMS, ROUNDS, NAME = ('old', 'new2', 'same2'), 6, 'rn1'
ORDERS = list(itertools.permutations(ARMS))       # every arm in every position equally often


def cells(all_cells):
    return [(n, o, p, 3 * c) for n, o, p, c in all_cells if o == 'rename']


def client(argv):
    import speed
    full, setup = {c[0]: c[3] for c in speed.CELLS}, speed.setup
    speed.setup = lambda m, counts, names: setup(m, {**full, **counts}, names)     # the same files as the full run
    speed.CELLS = cells(speed.CELLS)
    speed.main(*argv)


def run(out):
    import series
    real = series.orcd
    series.orcd = lambda h, c: real(h, c.replace(f'{series.H}/speed.py {NAME}/', f'{series.H}/rename_only.py {NAME}/'))
    with open(__file__, 'rb') as f:
        subprocess.run([series.ORCD, 'fcstor004', f'cat > {series.H}/rename_only.py'], stdin=f, check=True, timeout=300)
    rc, text = real('fcstor004', f'cd {series.H} && {{ [ -d bin-same2 ] || cp -r bin-old bin-same2; }} && '
                    'cmp bin-old/efsd bin-same2/efsd && cmp bin-old/efs-fuse bin-same2/efs-fuse')
    assert rc == 0, text[-300:]
    t0 = time.time()
    open(out, 'a').close()
    for rnd in range(1, ROUNDS + 2):
        rows = [json.loads(line) for line in open(out)]
        if rnd > ROUNDS and all(len(series.pairs(rows, 'tcp', 'old', a)) >= ROUNDS for a in ARMS[1:]):
            break
        for arm in ORDERS[(rnd - 1) % len(ORDERS)]:
            if time.time() - t0 > series.LIMIT:
                print('STOPPED at the time limit', flush=True)
                return verdict(out)
            try:
                series.one_run(NAME, rnd, 'tcp', arm, 1, out)
            except (AssertionError, subprocess.TimeoutExpired) as e:
                print(f'{NAME}/tcp-{rnd}-{arm}: lost: {e}', flush=True)
    verdict(out)


def verdict(out):
    import series
    for arm in ARMS[1:]:
        print(f'== {arm} / old' + (' (A/A: the same binaries)' if arm == 'same2' else ''))
        series.verdict(out, 'old', arm)


if __name__ == '__main__':
    cmd = sys.argv[1]
    if cmd == 'run':
        run(sys.argv[2])
    elif cmd == 'verdict':
        verdict(sys.argv[2])
    elif cmd == 'selftest':
        import speed
        assert cells(speed.CELLS) == [('rename1', 'rename', 1, 9000), ('rename16', 'rename', 16, 600)]
        assert all(sum(o[i] == a for o in ORDERS) == 2 for a in ARMS for i in range(3))
        print('selftest: PASS')
    else:
        client(sys.argv[1:])
