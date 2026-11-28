#!/usr/bin/env python3
"""The soak's memory rule, one implementation for scripts/soak.py and
scripts/evidence/k183/judge.py. Standard library, Python 3.9.

Trend (the K183 rule): medians of 10 minute blocks of one process, from WARM
after the start of its judged life to its end; least-squares slope of that whole
window and of its second half, 95 % intervals widened for lag-1 autocorrelation.
flat if the late upper bound is under LIMIT, or the whole upper bound is and the
late one is under twice LIMIT; growing if the late lower bound is over LIMIT, or
the whole lower bound is and the late one is over zero; else undecided. A trend
is judged only for a process that lived MIN_LOAD inside the load window.

efsd: trend of VmRSS. A member with more than one process in the window was
restarted: it is listed and not judged.

efs-fuse, every process: any VmRSS sample over cap() is FAIL at any run length.
Trend of the part outside the bounded regions ("rest": all but the static
variables and the large anonymous mappings). Staging table rows live in rest and
cannot be told from other heap use, so a growing rest is FAIL only while the
large mappings (chunk array, buffer pool) are level; otherwise NOTRUN.

Verdict of a run: FAIL if any process is; PASS if every process that counts is,
with at least one efsd and one efs-fuse among them; else NOTRUN."""
import collections, math, re, statistics as st

LIMIT = 0.5            # MiB/h
WARM = 2 * 3600        # s of a process's judged life before the trend window
BLOCK = 600            # s per median
DROP = 5.0             # MiB fall across a rotation: the series follows raft.log
GAP, SPAN = 300, 1800  # s: before/after medians use [R-35,R-5] and [R+5,R+35] min
MIN_LOAD = 12 * 3600   # s inside the load window before a trend is judged
EDGE = 60              # s: a process sampled this close to a window end covers it
COVERAGE = 0.9         # share of the trend window's blocks that must have samples
# MiB of the client cap no setting covers: put-ID table 13, plus code, heap,
# arenas and thread stacks at most 50 in the saved runs, doubled and rounded up.
ALLOWANCE = 128
POOLS = ('EFS_DCACHE_HARD_BYTES', 'EFS_DCACHE_DRAIN_BYTES', 'EFS_DCACHE_READ_BYTES')
METHOD = (f'slope of {BLOCK} s medians from {WARM // 3600} h after start, level under {LIMIT} MiB/h; '
          f'{MIN_LOAD // 3600} h of load needed; efs-fuse also capped at settings + static + {ALLOWANCE} MiB')

T95 = [12.71, 4.30, 3.18, 2.78, 2.57, 2.45, 2.36, 2.31, 2.26, 2.23, 2.20, 2.18, 2.16,
       2.14, 2.13, 2.12, 2.11, 2.10, 2.09, 2.09, 2.08, 2.07, 2.07, 2.06, 2.06, 2.06,
       2.05, 2.05, 2.05, 2.04]


def fit(points):
    """(slope per hour, low, high) of [(seconds, MiB)], at least three points."""
    xs, ys = [t / 3600 for t, _ in points], [v for _, v in points]
    mx, my = st.mean(xs), st.mean(ys)
    sxx = sum((x - mx) ** 2 for x in xs)
    slope = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / sxx
    res = [y - my - slope * (x - mx) for x, y in zip(xs, ys)]
    square = sum(r * r for r in res)
    rho = sum(a * b for a, b in zip(res, res[1:])) / square if square else 0
    rho = min(0.9, max(0.0, rho))
    df = len(points) - 2
    half = ((T95[df - 1] if df <= len(T95) else 1.96) * math.sqrt(square / df / sxx)
            * math.sqrt((1 + rho) / (1 - rho)))
    return slope, slope - half, slope + half


def medians(points, start, end, need=5):
    """[(seconds from start, median)] of blocks with at least `need` samples."""
    got = collections.defaultdict(list)
    for t, v in points:
        if start <= t < end:
            got[int((t - start) // BLOCK)].append(v)
    return [((k + .5) * BLOCK, st.median(v)) for k, v in sorted(got.items()) if len(v) >= need]


def span(points, a, b):
    got = [v for t, v in points if a <= t <= b]
    return st.median(got) if len(got) >= 15 else None


def judge(points, load, end, rotation=None, warm=WARM, need=5):
    """Verdict of one series [(epoch, MiB)]: dict(verdict flat|growing|undecided,
    whole, late, drop, retained). `rotation` is the member's raft.log rotation."""
    start = load + warm
    whole = medians(points, start, end, need)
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


MAPPING = re.compile(r'^([0-9a-f]+)-([0-9a-f]+) (\S+) \S+ \S+ \d+ *(.*)$')


def regions(smaps):
    """MiB of an efs-fuse from its /proc/PID/smaps text: static_size (virtual size
    of the anonymous mappings that continue the binary's writable segment), and
    resident total = static + large + rest."""
    maps = []  # [start, end, permissions, path, resident KiB]
    for line in smaps.splitlines():
        m = MAPPING.match(line)
        if m:
            maps.append([int(m[1], 16), int(m[2], 16), m[3], m[4].strip(), 0])
        elif line.startswith('Rss:'):
            maps[-1][4] = int(line.split()[1])
    total = static = large = size = 0
    chain = None  # end of the static run, while it continues
    for i, (a, b, perms, path, rss) in enumerate(maps):
        total += rss
        if path:
            chain = b if path.endswith('/efs-fuse') and perms.startswith('rw') else None
            continue
        if chain == a and perms.startswith('rw'):
            static, size, chain = static + rss, size + (b - a), b
            continue
        chain = None
        after = maps[i + 1] if i + 1 < len(maps) else None
        guard_before = i > 0 and maps[i - 1][2].startswith('---') and maps[i - 1][1] == a
        # a malloc arena heap: 64 MiB aligned, its unused tail reserved without access
        arena = (a % (64 << 20) == 0 and after is not None and after[0] == b and after[2].startswith('---')
                 and after[1] - a == 64 << 20)
        stack = guard_before and 8 << 20 <= b - a <= 9 << 20
        if b - a >= 1 << 20 and not arena and not stack:
            large += rss
    if not size:
        raise ValueError('no static variables found in smaps: not an efs-fuse, or its layout changed')
    return dict(static_size=size / 2**20, total=total / 1024, static=static / 1024,
                large=large / 1024, rest=(total - static - large) / 1024)


def cap(settings, static_size):
    """A mount's resident-memory cap in MiB, from `efs-mgmt settings --mount` text
    and regions()['static_size']. A missing row raises: no default is assumed."""
    rows = dict(line.split('\t')[:2] for line in settings.splitlines() if '\t' in line)
    return int(rows['EFS_CLIENT_META_MB']) + sum(int(rows[n]) for n in POOLS) / 2**20 + static_size + ALLOWANCE


def _slopes(r):
    return 'slope MiB/h ' + ', '.join(f'{name} {r[name][0]:+.2f} [{r[name][1]:+.2f}, {r[name][2]:+.2f}]'
                                      for name in ('whole', 'late') if r[name])


def _trend(role, p, a, b, need):
    """(verdict, reason) of a process alive from a to b in the load window."""
    server = role.startswith('node-')
    if b - a < MIN_LOAD:
        return 'NOTRUN', f'trend not judged: {(b - a) / 3600:.2f} h in the load window, under {MIN_LOAD // 3600} h'
    if server:
        points, need = p['rss'], 5
    else:
        points = [(t, rest) for t, rest, _ in p['regions']]
    wanted = (b - a - WARM) / BLOCK
    got = len(medians(points, a + WARM, b, need))
    if got < COVERAGE * wanted:
        return 'NOTRUN', f'trend not judged: samples in {got} of {wanted:.0f} blocks'
    r = judge(points, a, b, need=need)
    what = 'resident' if server else 'outside the bounded regions'
    if r['verdict'] == 'flat':
        return 'PASS', f'{what} level, {_slopes(r)}'
    if r['verdict'] == 'undecided':
        return 'NOTRUN', f'{what} undecided, {_slopes(r)}'
    if server:
        return 'FAIL', f'{what} growing, {_slopes(r)}'
    large = judge([(t, v) for t, _, v in p['regions']], a, b, need=need)
    if large['verdict'] == 'flat':
        return 'FAIL', f'{what} growing with level large mappings, {_slopes(r)}'
    return 'NOTRUN', (f'{what} growing while the large mappings are {large["verdict"]}: table growth and a leak '
                      f'cannot be told apart, {_slopes(r)}')


def evaluate(procs, load, end, need=5):
    """The memory report of a run whose load window is [load, end] (epoch s).
    procs: {pid: dict(role 'node-N'|'client-N', rss [(epoch, MiB)],
    regions [(epoch, rest, large)], cap MiB or None)}; the last two for clients.
    need: region samples a block needs (1 to replay 10 minute snapshots)."""
    windows = {pid: [t for t, _ in p['rss'] if load <= t < end] for pid, p in procs.items()}
    lives = collections.Counter(p['role'] for pid, p in procs.items() if windows[pid])
    rows = []
    for pid, p in procs.items():
        role, seen = p['role'], windows[pid]
        server, restarted = role.startswith('node-'), lives[role] > 1
        a = b = load
        if seen:
            a = load if seen[0] - load <= EDGE else seen[0]
            b = end if end - seen[-1] <= EDGE else seen[-1]
        counts = bool(seen) and (not restarted or (not server and b - a >= MIN_LOAD))
        if not seen:
            verdict, why = 'NOTRUN', 'trend not judged: no sample in the load window'
        elif server and restarted:
            verdict, why = 'NOTRUN', f'trend not judged: restarted, {lives[role]} processes in the load window'
        else:
            verdict, why = _trend(role, p, a, b, need)
        row = dict(pid=str(pid), role=role, hours=round((b - a) / 3600, 3), counts=counts)
        if not server:
            peak = max(v for _, v in p['rss'])
            row.update(peak_mib=round(peak, 1), cap_mib=p['cap'] and round(p['cap'], 1))
            if p['cap'] is None:
                verdict, why = 'NOTRUN', f'no cap: settings not read; {why}'
            elif peak > p['cap']:
                verdict, why = 'FAIL', f'resident {peak:.1f} MiB over the cap {p["cap"]:.1f} MiB; {why}'
            else:
                why = f'peak {peak:.1f} MiB within cap {p["cap"]:.1f} MiB; {why}'
        rows.append(dict(row, verdict=verdict, reason=why))
    counted = [r for r in rows if r['counts']]
    kinds = {r['role'].split('-')[0] for r in counted if r['verdict'] == 'PASS'}
    verdict = ('FAIL' if any(r['verdict'] == 'FAIL' for r in rows) else
               'PASS' if kinds == {'node', 'client'} and all(r['verdict'] == 'PASS' for r in counted) else 'NOTRUN')
    return dict(verdict=verdict, load_hours=round((end - load) / 3600, 3), method=METHOD, judged=rows)


def lines(report):
    """One line per process. No line starts the way candidate_run.py's NOTRUN
    scan reads: a memory NOTRUN is not the soak's."""
    return [f'MEMORY {r["role"]} pid={r["pid"]} {r["verdict"]}: {r["reason"]}'
            for r in sorted(report['judged'], key=lambda r: (r['role'], int(r['pid'].rsplit('-', 1)[-1])))]
