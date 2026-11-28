#!/usr/bin/env python3
"""scripts/soak/memory_rule.py on synthetic sample series: what it detects, from
which run length, and that a run too short to judge reads NOTRUN. And on five
saved soak runs, reduced into memory_rule_saved.json.

    test_memory_rule.py            the checks
    test_memory_rule.py --table    detection by run length and noise (slower)"""
import functools
import importlib.util
import json
from pathlib import Path
import random
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts/soak'))
import memory_rule as M

H = 3600
SERVER_NOISE = (.7, 1.1, 2.8)  # MiB between block medians; the K183 power levels (saved 12.5 h runs: 0.1 to 0.6)
CLIENT_NOISE = (.3, 1.0)       # outside the bounded regions (saved runs after the table filled: 0.03 to 1.0)
CAP = 800.0
level = lambda t: 0
leak = lambda t: t             # 1 MiB per hour, t in hours


def series(shape, sd, seed, hours, base=50):
    """[(seconds, MiB)] once a minute: base + shape(hour) + noise that differs
    between 10 minute blocks (lag-1 correlation 0.5) and between samples."""
    rnd, noise, out = random.Random(seed), 0.0, []
    for minute in range(round(hours * 60)):
        if minute % 10 == 0:
            noise = .5 * noise + rnd.gauss(0, sd * .75 ** .5)
        out.append((minute * 60, base + shape(minute / 60) + noise + rnd.gauss(0, .3)))
    return out


def server(shape=level, sd=.7, seed=0, hours=12):
    return dict(role='node-1', rss=series(shape, sd, seed, hours))


def client(rest=level, large=level, sd=.3, seed=0, hours=12, cap=CAP):
    r, big = series(rest, sd, seed, hours, 20), series(large, sd, seed + 10**6, hours, 150)
    return dict(role='client-0', cap=cap, rss=[(t, v + w + 45) for (t, v), (_, w) in zip(r, big)],
                regions=[(t, v, w) for (t, v), (_, w) in zip(r, big)])


def run(procs, hours):
    return M.evaluate({i: p for i, p in enumerate(procs, 1)}, 0, hours * H)


def one(proc, hours):
    return run([proc], hours)['judged'][0]


@functools.lru_cache(None)
def shares(kind, grows, sd, hours, large_rate=0, trials=200):
    """{verdict: share} of `trials` seeded series of one process."""
    got = []
    for seed in range(trials):
        shape = leak if grows else level
        p = (server(shape, sd, seed, hours) if kind == 'efsd' else
             client(shape, lambda t: large_rate * t, sd, seed, hours))
        got.append(one(p, hours)['verdict'])
    return {v: got.count(v) / trials for v in ('PASS', 'FAIL', 'NOTRUN')}


def detection():
    # A 1 MiB/h leak at the shortest judged length: found (the noisiest level needs
    # 20 h for that), passed at most once in 200 series, and a level one never failed.
    for kind, noises in (('efsd', SERVER_NOISE), ('efs-fuse', CLIENT_NOISE)):
        for sd in noises:
            bad, good = shares(kind, True, sd, 12), shares(kind, False, sd, 12)
            assert bad['PASS'] <= .005 and good['FAIL'] == 0, (kind, sd, bad, good)
            if sd < 2:
                assert bad['FAIL'] >= .95 and good['PASS'] >= .95, (kind, sd, bad, good)
    assert shares('efsd', True, 2.8, 20)['FAIL'] >= .95 and shares('efsd', False, 2.8, 20)['PASS'] >= .95
    # Large mappings that grow with it hide a client leak from FAIL, never into PASS.
    got = shares('efs-fuse', True, .3, 12, large_rate=5)
    assert got['NOTRUN'] == 1, got


def short_runs():
    for hours in (.25, 4, 11.9):
        for grows in (level, leak):
            report = run([server(grows, hours=hours), client(grows, hours=hours)], hours)
            assert report['verdict'] == 'NOTRUN', (hours, report)
            assert all('under 12 h' in r['reason'] for r in report['judged']), report
    assert run([server(), client()], 12)['verdict'] == 'PASS'
    assert run([server(leak), client()], 12)['verdict'] == 'FAIL'
    assert run([server(), client(leak)], 12)['verdict'] == 'FAIL'


def client_cap():
    over = lambda t: 600 if t > .2 else 0  # resident ends near 815 MiB
    for hours in (.25, 12):
        got = one(client(large=over, hours=hours), hours)
        assert got['verdict'] == 'FAIL' and 'over the cap' in got['reason'], got
    # one sample is enough, in or out of the load window; no cap is not a pass
    p = client(hours=12)
    p['rss'].append((13 * H, CAP + 1))
    assert one(p, 12)['verdict'] == 'FAIL'
    got = one(client(cap=None), 12)
    assert got['verdict'] == 'NOTRUN' and 'no cap' in got['reason'], got
    assert run([server(), client(cap=None)], 12)['verdict'] == 'NOTRUN'


def restarts_and_gaps():
    def part(p, a, b):
        return dict(p, rss=[x for x in p['rss'] if a * H <= x[0] < b * H],
                    **({'regions': [x for x in p['regions'] if a * H <= x[0] < b * H]} if 'regions' in p else {}))
    old, new = part(server(leak, hours=26), 0, 13), part(server(leak, hours=26), 13, 26)
    two = dict(server(hours=26), role='node-2')
    report = run([old, new, two, client(hours=26)], 26)
    assert report['verdict'] == 'PASS', report  # a restarted member is listed and not judged, however long
    assert [r['counts'] for r in report['judged']] == [False, False, True, True]
    assert all('restarted' in r['reason'] for r in report['judged'][:2])
    assert run([old, new, client(hours=26)], 26)['verdict'] == 'NOTRUN'  # no member left to judge
    # a restarted mount: each process long enough is judged, the cap holds for all
    first, second = part(client(leak, hours=14), 0, 13), part(client(hours=14), 13, 14)
    report = run([server(hours=14), first, second], 14)
    assert report['verdict'] == 'FAIL' and report['judged'][1]['verdict'] == 'FAIL', report
    assert not report['judged'][2]['counts']
    second['rss'][-1] = (second['rss'][-1][0], CAP + 1)
    assert run([server(hours=14), part(client(hours=14), 0, 13), second], 14)['verdict'] == 'FAIL'
    # a member that joined late is judged only if it still lived long enough
    late = dict(part(server(hours=14), 3, 14), role='node-6')
    assert run([server(hours=14), late, client(hours=14)], 14)['verdict'] == 'NOTRUN'
    # missing samples never pass
    for p in (server(), client()):
        gap = part(p, 0, 7)
        gap['rss'] += part(p, 9, 12)['rss']
        if 'regions' in gap:
            gap['regions'] += part(p, 9, 12)['regions']
        got = one(gap, 12)
        assert got['verdict'] == 'NOTRUN' and 'samples in' in got['reason'], got
    got = one(dict(client(), regions=[]), 12)
    assert got['verdict'] == 'NOTRUN' and 'samples in 0' in got['reason'], got


SMAPS = '''\
55d000000000-55d000010000 r-xp 00000000 08:01 1 /x/efs-fuse
Rss: 64 kB
55d000010000-55d000011000 rw-p 00010000 08:01 1 /x/efs-fuse
Rss: 4 kB
55d000011000-55d000211000 rw-p 00000000 00:00 0
Rss: 2048 kB
55d000211000-55d002e11000 rw-p 00000000 00:00 0
Rss: 40960 kB
55d010000000-55d010400000 rw-p 00000000 00:00 0                          [heap]
Rss: 3072 kB
7f0000000000-7f0000300000 rw-p 00000000 00:00 0
Rss: 2048 kB
7f0000300000-7f0004000000 ---p 00000000 00:00 0
Rss: 0 kB
7f0008000000-7f000a000000 rw-p 00000000 00:00 0
Rss: 32768 kB
7f000b000000-7f000b001000 ---p 00000000 00:00 0
Rss: 0 kB
7f000b001000-7f000b801000 rw-p 00000000 00:00 0
Rss: 16 kB
7f000c000000-7f000c010000 rw-p 00000000 00:00 0
Rss: 8 kB
'''


def inputs():
    got = M.regions(SMAPS)
    # static: the two anonymous mappings after the binary's rw segment; large: the
    # 32 MiB slab only; the arena heap, the thread stack and small mappings are rest
    assert got == dict(static_size=(0x2e11000 - 0x11000) / 2**20, static=43008 / 1024, large=32.0,
                       total=(64 + 4 + 2048 + 40960 + 3072 + 2048 + 32768 + 16 + 8) / 1024,
                       rest=(64 + 4 + 3072 + 2048 + 16 + 8) / 1024), got
    try:
        M.regions('7f0000000000-7f0000300000 rw-p 00000000 00:00 0\nRss: 4 kB\n')
    except ValueError:
        pass
    else:
        raise AssertionError('a process without static variables accepted')
    text = ''.join(f'{n}\t{v}\t{v}\tdefault\tclient\n' for n, v in (
        ('EFS_CLIENT_META_MB', 100), ('EFS_DCACHE_BYTES', 999 << 20), ('EFS_DCACHE_HARD_BYTES', 32 << 20),
        ('EFS_DCACHE_DRAIN_BYTES', 16 << 20), ('EFS_DCACHE_READ_BYTES', 8 << 20)))
    assert M.cap(text, 40) == 100 + 32 + 16 + 8 + 40 + M.ALLOWANCE
    for name in ('EFS_CLIENT_META_MB',) + M.POOLS:
        try:
            M.cap(''.join(l for l in text.splitlines(True) if not l.startswith(name + '\t')), 40)
        except KeyError:
            pass
        else:
            raise AssertionError(f'cap without {name}')


def candidate_reads():
    """The soak's log is scanned by candidate_run.py: a memory NOTRUN line must
    not turn the whole soak group into NOTRUN or FAIL (its row asks result.json)."""
    spec = importlib.util.spec_from_file_location('candidate_run', ROOT / 'scripts/candidate_run.py')
    cr = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(cr)
    report = run([server(hours=1), client(hours=1)], 1)
    text = '\n'.join(M.lines(report))
    assert len(text.splitlines()) == 2 and text.startswith('MEMORY client-0 pid=2 NOTRUN: '), text
    assert not cr.NOTRUN_LINE.search(text) and not cr.FAIL_LINE.search(text), text


def saved_runs():
    """Two 12.5 h runs, two 4 h and one 15 minute: the reduced samples give the
    lines the full 10 s samples gave (evidence/s8/memory_replay.py --reduce)."""
    got = []
    for r in json.loads((ROOT / 'tests/memory_rule_saved.json').read_text()):
        report = M.evaluate(r['procs'], 0, r['seconds'], need=1)
        assert M.lines(report) == r['lines'] and report['verdict'] == 'NOTRUN', (r['name'], M.lines(report))
        verdicts = [(p['role'].split('-')[0], p['verdict']) for p in report['judged']]
        got.append((r['name'], verdicts.count(('node', 'PASS')), verdicts.count(('client', 'PASS')), sum(v == 'FAIL' for _, v in verdicts),
                    sum('outside the bounded regions undecided' in line for line in r['lines'])))
    # name, members PASS, mounts PASS, FAIL, mounts undecided
    assert got == [('k183-12h-20261127/long', 5, 1, 0, 1), ('k183-stop-20261127/stops', 3, 1, 0, 1),
                   ('run4h/out', 0, 0, 0, 0), ('run4hs4/out', 0, 0, 0, 0), ('run15/out', 0, 0, 0, 0)], got


def table():
    """Share of 200 seeded series by run length (hours of load)."""
    print('| process | noise MiB | hours | 1 MiB/h leak: FAIL | PASS | level: PASS | FAIL |')
    print('| --- | --- | --- | --- | --- | --- | --- |')
    for kind, noises in (('efsd', SERVER_NOISE), ('efs-fuse', CLIENT_NOISE)):
        for sd in noises:
            for hours in (4, 11.9, 12, 16, 20, 24):
                bad, good = shares(kind, True, sd, hours), shares(kind, False, sd, hours)
                print(f"| {kind} | {sd} | {hours} | {bad['FAIL']:.3f} | {bad['PASS']:.3f} "
                      f"| {good['PASS']:.3f} | {good['FAIL']:.3f} |")
    print('\nwithout the 12 h minimum (the slope rule alone):')
    print('| process | noise MiB | hours | 1 MiB/h leak: FAIL | level: PASS | level: FAIL |')
    print('| --- | --- | --- | --- | --- | --- |')
    floor, M.MIN_LOAD = M.MIN_LOAD, 0
    shares.cache_clear()
    for kind, noises in (('efsd', SERVER_NOISE), ('efs-fuse', CLIENT_NOISE)):
        for sd in noises:
            for hours in (4, 6, 8, 10, 12):
                bad, good = shares(kind, True, sd, hours), shares(kind, False, sd, hours)
                print(f"| {kind} | {sd} | {hours} | {bad['FAIL']:.3f} | {good['PASS']:.3f} | {good['FAIL']:.3f} |")
    M.MIN_LOAD = floor


if __name__ == '__main__':
    if sys.argv[1:] == ['--table']:
        table()
    else:
        for check in (inputs, client_cap, short_runs, restarts_and_gaps, detection, candidate_reads, saved_runs):
            check()
        print('memory rule: inputs, client cap, short runs not judged, restarts and gaps, 1 MiB/h detection, saved runs PASS')
