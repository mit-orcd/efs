#!/usr/bin/env python3
"""K183 long run: the decision rule, as written on the soak page before launch.

    judge.py OUT                    OUT = the run's soak --out directory
    judge.py --dry samples.jsonl    format and power check on earlier data;
                                    decides nothing (60 min warm-up)
    judge.py --self-test

Each efsd is judged on two once-a-minute series, VmRSS and heap in use
(mallinfo2 uordblks + hblkhd), both as medians of 10 minute blocks. Whole fit:
load hour 2 to load end. Late fit: the second half of that window. Slopes in
MiB/h with the 95 % interval of scripts/evidence/s8/slopes.py fit()."""
import collections, json, random, re, statistics as st, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 's8'))
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from slopes import fit

LIMIT = 0.5          # MiB/h
WARM = 2 * 3600      # s of load before the judged window
BLOCK = 600          # s per median
DROP = 5.0           # MiB fall across a rotation: the series follows raft.log
GAP, SPAN = 300, 1800  # s: before/after medians use [R-35,R-5] and [R+5,R+35] min
MIN_LOAD = 12 * 3600
MISSING = 0.10


def medians(points, start, end):
    """[(seconds from start, median)] of blocks with at least half their samples."""
    got = collections.defaultdict(list)
    for t, v in points:
        if start <= t < end:
            got[int((t - start) // BLOCK)].append(v)
    return [((k + .5) * BLOCK, st.median(v)) for k, v in sorted(got.items()) if len(v) >= 5]


def span(points, a, b):
    got = [v for t, v in points if a <= t <= b]
    return st.median(got) if len(got) >= 15 else None


def judge(points, load, end, rotation=None, warm=WARM):
    """Verdict of one series [(epoch, MiB)]: dict(verdict flat|growing|undecided,
    whole, late, drop, retained). `rotation` is the member's raft.log rotation."""
    start = load + warm
    whole = medians(points, start, end)
    late = [p for p in whole if p[0] >= (end - start) / 2]
    r = dict(whole=None, late=None, drop=None, retained=None, verdict='undecided')
    if len(late) < 3:
        return r
    r['whole'], r['late'] = w, h = fit(whole), fit(late)
    if rotation is not None and rotation + GAP + SPAN <= end:
        before = span(points, rotation - GAP - SPAN, rotation - GAP)
        after = span(points, rotation + GAP, rotation + GAP + SPAN)
        base = span(points, start, start + 3600)
        if before is not None and after is not None:
            r['drop'] = before - after
        if r['drop'] is not None and r['drop'] >= DROP:
            # Follows raft.log: slopes span the fall. Compare what stays after it.
            if base is not None:
                hours = (rotation + GAP + SPAN / 2 - (start + 1800)) / 3600
                r['retained'] = (after - base) / hours
                r['verdict'] = ('flat' if r['retained'] <= LIMIT else
                                'growing' if r['retained'] > 2 * LIMIT else 'undecided')
            return r
    if h[2] < LIMIT or (w[2] < LIMIT and h[2] < 2 * LIMIT):
        r['verdict'] = 'flat'
    elif h[1] > LIMIT or (w[1] > LIMIT and h[1] > 0):
        r['verdict'] = 'growing'
    return r


def overall(invalid, verdicts):
    """verdicts: {(role, series): judge() result} of the efsd processes."""
    if invalid:
        return 'INCOMPLETE'
    if any(v['verdict'] == 'growing' for v in verdicts.values()):
        return 'LEAK'
    return 'BOUNDED' if all(v['verdict'] == 'flat' for v in verdicts.values()) else 'INCOMPLETE'


def raft_view(rows, start, end):
    """(leadership problems, capacity problems) of raft-status rows in the window."""
    seen = collections.defaultdict(set)  # group -> {(leader node, term)}
    low = []
    for r in rows:
        if not start <= r['t'] < end or r.get('rc') != 0:
            continue
        for group, role, term in re.findall(r'^\s+group (\d+) hosted=1 role=(\S+) leader=\S+ term=(\d+)', r['text'], re.M):
            if role == 'LEADER':
                seen[group].add((r['node'], int(term)))
            else:
                seen[group].add((None, int(term)))
        if re.search(r'(low_capacity|capacity_stepdowns)=[1-9]', r['text']):
            low.append(f"node {r['node']} at {r['t']:.0f}")
    change = []
    if not seen:
        change.append('no raft-status sample')
    for group, v in sorted(seen.items()):
        leaders, terms = {n for n, _ in v if n}, {t for _, t in v}
        if len(leaders) != 1 or len(terms) != 1:
            change.append(f'group {group}: leaders {sorted(leaders)} terms {sorted(terms)}')
    return change, low[:3]


def read(out):
    """(rows of k183.jsonl, {pid: [(epoch, in_use+mmapped, arena, mmapped, free)] MiB})"""
    rows = [json.loads(line) for line in open(out / 'k183.jsonl')]
    heap = {}
    for path in (out / 'heap').glob('*.tsv'):
        got = []
        for line in open(path):
            f = line.split()
            if f and f[0].isdigit() and len(f) == 5:
                t, use, mapped, arena, free = (int(x) for x in f)
                got.append((t, (use + mapped) / 2**20, arena / 2**20, mapped / 2**20, free / 2**20))
        heap[int(path.stem)] = got
    return rows, heap


def rotations(rows):
    """{node: [epoch of each raft.log inode change]}"""
    last, out = {}, collections.defaultdict(list)
    for r in rows:
        if r.get('kind') == 'raftlog' and r['ino'] is not None:
            if r['node'] in last and last[r['node']] != r['ino']:
                out[r['node']].append(r['t'])
            last[r['node']] = r['ino']
    return out


def evaluate(rows, heap, load, end, warm=WARM):
    """(invalid reasons, {(role, series): result}, {role: attribution}, rotations)"""
    start = load + warm
    procs = collections.defaultdict(list)
    for r in rows:
        if r.get('kind') == 'proc' and load <= r['t'] < end:
            procs[(r['role'], r['pid'])].append(r)
    invalid, verdicts, where = [], {}, {}
    if end - load < MIN_LOAD:
        invalid.append(f'load lasted {(end - load) / 3600:.2f} h, under 12 h')
    nodes = sorted({role for role, _ in procs if role.startswith('node-')})
    if nodes != [f'node-{i}' for i in range(1, 6)]:
        invalid.append(f'servers sampled: {nodes}')
    for role in nodes:
        pids = [p for r_, p in procs if r_ == role]
        if len(pids) != 1:
            invalid.append(f'{role} restarted: PIDs {pids}')
    if any(r.get('kind') == 'gone' and r['role'].startswith('node-') and load <= r['t'] < end for r in rows):
        invalid.append('a server process disappeared')
    turns = rotations(rows)
    if not any(r + GAP + SPAN <= end for v in turns.values() for r in v):
        invalid.append('no raft.log rotation with 35 minutes of load after it')
    change, low = raft_view([r for r in rows if r.get('kind') == 'raft'], start, end)
    if change:
        invalid.append('leadership not stable after warm-up: ' + '; '.join(change))
    if low:
        invalid.append('low_capacity or capacity_stepdowns: ' + ', '.join(low))
    for (role, pid), got in sorted(procs.items()):
        node = int(role[5:]) if role.startswith('node-') else None
        first = turns.get(node, [None])[0] if node else None
        h = heap.get(pid, [])
        series = dict(rss=[(r['t'], r['rss'] / 1024) for r in got], heap=[(x[0], x[1]) for x in h])
        for name, points in series.items():
            have = sum(start <= t < end for t, _ in points)
            if node and have < (1 - MISSING) * (end - start) / 60:
                invalid.append(f'{role} {name}: {have} samples in the window')
            verdicts[(role, name)] = judge(points, load, end, first, warm)
        # Where growth sits, MiB/h over the whole window (reported, decides nothing).
        outside = []
        for r in got:
            near = min(h, key=lambda x: abs(x[0] - r['t']), default=None)
            if near and abs(near[0] - r['t']) <= 90:
                outside.append((r['t'], r['anon'] / 1024 - near[2] - near[3]))
        parts = dict(anon=[(r['t'], r['anon'] / 1024) for r in got], live_heap=series['heap'],
                     allocator_free=[(x[0], x[4]) for x in h], outside_malloc=outside)
        where[role] = {k: (fit(m)[0] if len(m := medians(v, start, end)) >= 3 else None) for k, v in parts.items()}
    # A server that never rotated cannot be told from a raft.log follower if another one follows it.
    followers = {name for (role, name), v in verdicts.items() if v['drop'] is not None and v['drop'] >= DROP}
    for (role, name), v in verdicts.items():
        if v['verdict'] == 'growing' and name in followers and role.startswith('node-') and not turns.get(int(role[5:])):
            v['verdict'] = 'undecided'
    return invalid, verdicts, where, turns


def show(invalid, verdicts, where, turns, load):
    interval = lambda f: '-' if f is None else f'{f[0]:+.2f} [{f[1]:+.2f}, {f[2]:+.2f}]'
    number = lambda x: '-' if x is None else f'{x:+.2f}'
    for servers in (True, False):
        print(f"\n## {'efsd (decides)' if servers else 'efs-fuse (reported, decides nothing)'}, MiB/h [95 %]")
        print('| process | series | whole | late half | drop at rotation MiB | retained | verdict |')
        print('| --- | --- | --- | --- | --- | --- | --- |')
        for (role, name), v in verdicts.items():
            if role.startswith('node-') == servers:
                print(f"| {role} | {name} | {interval(v['whole'])} | {interval(v['late'])} | {number(v['drop'])} "
                      f"| {number(v['retained'])} | {v['verdict']} |")
    print('\n## Where growth sits, whole-window slope MiB/h')
    print('| process | anonymous | live heap | allocator free | outside malloc |')
    print('| --- | --- | --- | --- | --- |')
    for role, w in where.items():
        print(f'| {role} | ' + ' | '.join(number(w[k]) for k in ('anon', 'live_heap', 'allocator_free', 'outside_malloc')) + ' |')
    print('\nraft.log rotations, load hours: ' + (', '.join(
        f'member {n}: ' + '/'.join(f'{(t - load) / 3600:.2f}' for t in v) for n, v in sorted(turns.items())) or 'none'))
    for reason in invalid:
        print('run condition not met: ' + reason)


def self_test():
    def series(shape, sd, seed, hours=12.5):
        rnd, noise, out = random.Random(seed), 0.0, []
        for minute in range(int(hours * 60)):
            if minute % 10 == 0:  # block-to-block noise, lag-1 correlation 0.5
                noise = .5 * noise + rnd.gauss(0, sd * .75 ** .5)
            out.append((minute * 60, 50 + shape(minute / 60) + noise + rnd.gauss(0, .3)))
        return out

    end = 12.5 * 3600
    def share(shape, sd, want, rotation=None, n=200):
        return sum(judge(series(shape, sd, s), 0, end, rotation)['verdict'] == want for s in range(n)) / n

    saw = lambda rate: (lambda t: rate * t if t < 10 else rate * (t - 10))
    for sd in (.7, 1.1):
        got = dict(flat=share(lambda t: 0, sd, 'flat'), one=share(lambda t: t, sd, 'growing'),
                   late=share(lambda t: 2 * max(0, t - 7), sd, 'growing'),
                   follows=share(saw(2), sd, 'flat', 36000),
                   keeps=share(lambda t: 3 * t - (12 if t >= 10 else 0), sd, 'growing', 36000))
        assert min(got.values()) >= .95, (sd, got)
        assert share(lambda t: t, sd, 'flat') == 0 and share(lambda t: 0, sd, 'growing') == 0
    flat, grow = dict(verdict='flat'), dict(verdict='growing')
    assert overall([], {1: flat}) == 'BOUNDED' and overall([], {1: flat, 2: grow}) == 'LEAK'
    assert overall(['x'], {1: grow}) == 'INCOMPLETE'
    assert overall([], {1: flat, 2: dict(verdict='undecided')}) == 'INCOMPLETE'
    line = '  group 0 hosted=1 role={} leader=0 term={} commit=1 low_capacity={}\n'
    row = lambda node, role, term, low=0: dict(t=1, node=node, rc=0, text=line.format(role, term, low))
    assert raft_view([row(1, 'LEADER', 1), row(2, 'FOLLOWER', 1)], 0, 2) == ([], [])
    assert raft_view([row(1, 'LEADER', 1), row(2, 'LEADER', 2)], 0, 2)[0]
    assert raft_view([row(1, 'LEADER', 1, 3)], 0, 2)[1]
    assert rotations([dict(kind='raftlog', node=1, ino=i, t=t) for t, i in enumerate((5, 5, 6))]) == {1: [2]}


def main(argv):
    self_test()
    if argv == ['--self-test']:
        return print('self-test passed')
    if argv[0] == '--dry':
        rows = []
        for line in open(argv[1]):
            r = json.loads(line)
            if r.get('kind', 'proc') == 'proc' and r['role'].startswith('n'):
                r.update(kind='proc', role='node-' + r['role'].lstrip('node-'))
            rows.append(r)
        heap = read(Path(argv[1]).parent)[1] if (Path(argv[1]).parent / 'heap').is_dir() else {}
        times = [r['t'] for r in rows if r.get('kind') == 'proc']
        load, end = min(times), max(times)
        got = evaluate(rows, heap, load, end, warm=min(3600, (end - load) / 4))
        show(*got, load)
        return print('\nDRY RUN: decides nothing')
    out = Path(argv[0])
    rows, heap = read(out)
    events = [json.loads(line) for line in open(out / 'timeline.jsonl')]
    load = next(e['epoch'] for e in events if e['kind'] == 'warmup-complete')
    config = json.loads((out / 'result.json').read_text())['config']
    # The load ends at its declared duration, or earlier at a recorded failure.
    stop = [e['epoch'] for e in events if e['kind'] in ('first-failure', 'failure')]
    end = min([load + config['seconds']] + stop)
    invalid, verdicts, where, turns = evaluate(rows, heap, load, end)
    show(invalid, verdicts, where, turns, load)
    servers = {k: v for k, v in verdicts.items() if k[0].startswith('node-')}
    print(f'\nload {(end - load) / 3600:.2f} h; K183 verdict: {overall(invalid, servers)}')


if __name__ == '__main__':
    main(sys.argv[1:])
