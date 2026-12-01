#!/usr/bin/env python3
"""Rows of tests/budgets.tsv far above anything the merge gates recorded, and what lowering
them would take off the modeled gate total. Reads only; writes nothing.

  headroom.py collect BUDGETS HOST=GLOB...   on the artifact host: every run of a test-long
                    row, and median/max since wave 150 of every other command. A glob names
                    gate directories (timings.tsv inside) or log archives (*/timings.tsv).
  headroom.py rank RUNS.tsv.gz   from the repository root: candidates per margin, the modeled
                    total, the shortest list that frees 40 s, and the 1 s default's real cost.
                    A row whose slowest gate run moved in wave MOVED or later keeps its value
                    (ruling of Dec 1). Run it on the tree whose rows are still the old ones.
"""
import contextlib, glob, gzip, heapq, io, math, os, re, runpy, statistics as st, subprocess, sys, tarfile

GATE = ('node9900', 'fstor007')
RECENT, MIN_RUNS, WANT = 150, 6, 40
MOVED = 191
# Read by hand in the notes of the candidate rows (tests/budgets.tsv, devel b471fcad3): the slowest time
# each note records on any host or load. A new row must be at least 1.25 times it. A new candidate row
# needs its note read before it is proposed.
NOTED = {
    'test_k201_twoends.py': 90.6, 'test_k188_held_append.py rewrite': 11.2, 'test_k188_held_append.py cut': 10.8,
    'test_k188_held_append.py open closed': 27.6, 'test_d39_model.py --shard 0/3': 36.3,
    'test_d39_model.py --shard 1/3': 20.6, 'test_k122_same_chunk.py': 20.4, 'test_k122_same_chunk.py 4k-same': 8.6,
    'test_k122_same_chunk.py 4k-disjoint': 15, 'test_k122_same_chunk.py multi8': 19,
    'test_k122_same_chunk.py multi2': 21, 'test_k137_shared_append.py': 12, 'test_k192_mknod_burst.py': 14.8,
    'test_k189_mkdir_exclusive.py': 8, 'test_k184_create_stale.py': 6.9, 'test_k193_kind_errnos.py': 8.3,
    'test_k120_flock_resend.py leader': 8.2,
    'test_k171_idle_kick.py': 16,  # not a time: the note keeps 20 s so a failing run reaches its own 10 s bound
}


def noted(c):
    found = [k for k in NOTED if 'tests/' + k in c]
    return NOTED[max(found, key=len)] if found else 0


def collect(budgets, specs):
    long_rows = {f[0].strip()[:150] for f in (l.split('\t') for l in open(budgets))
                 if len(f) >= 7 and f[4] == 'test-long'}
    other = {}

    def one(host, name, mtime, text):
        wave = re.search(r'merge-wave(\d+)', name)
        for line in text.split('\n')[1:]:
            f = line.split('\t')
            if len(f) < 4:
                continue
            key = f[3].strip()
            if key in long_rows:
                print('R\t%s\t%s\t%d\t%s\t%s\t%s' % (host, name, mtime, f[1], f[2], key))
            elif wave and int(wave.group(1)) >= RECENT and f[2] == '0':
                other.setdefault((host, key), []).append(float(f[1]))

    for spec in specs:
        host, pattern = spec.split('=', 1)
        for path in sorted(glob.glob(os.path.expanduser(pattern))):
            if path.endswith('.tar.gz'):
                with tarfile.open(path) as t:
                    for m in t.getmembers():
                        if m.name.endswith('timings.tsv'):
                            one(host, os.path.basename(path) + ':' + m.name, m.mtime,
                                t.extractfile(m).read().decode(errors='replace'))
            elif os.path.exists(path + '/timings.tsv'):
                p = path + '/timings.tsv'
                one(host, os.path.basename(path), os.path.getmtime(p), open(p, errors='replace').read())
    for (host, key), v in sorted(other.items()):
        print('F\t%s\t%d\t%.2f\t%.1f\t%s' % (host, len(v), st.median(v), max(v), key))


def rank(runs_path):
    with contextlib.redirect_stdout(io.StringIO()):
        g = runpy.run_path('tests/test_make_test_recipe.py')
    B, jobs = g['budgets'], g['JOBS']
    cmds = [c.strip() for c in g['cmds'] if g['modeled_runs'](c)]

    def total(rows):
        pool, alone, side = [], 0.0, {'lane': 0.0, 'beside': 0.0}
        for c in cmds:
            b, s = rows.get(c, (g['FAST_DEFAULT_S'], 1))[:2]
            if not g['exclusive'].search(c):
                pool.append((b, min(s, jobs)))
            elif g['lane'].search(c):
                side['lane'] += b
            elif g['beside'].search(c):
                side['beside'] += b
            else:
                alone += b
        pending = sorted(pool, key=lambda x: (-x[1], -x[0]))
        running, free, now = [], jobs, 0.0
        while pending:
            k = next((k for k, x in enumerate(pending) if x[1] <= free), None)
            if k is None:
                now, got = heapq.heappop(running)
                free += got
                continue
            b, s = pending.pop(k)
            heapq.heappush(running, (now + b, s))
            free -= s
        return max(e for e, _ in running) + alone + max(side.values())

    base = total(B)
    assert abs(base - g['total']) < 1e-6, (base, g['total'])
    runs, fast = {}, {}
    for line in gzip.open(runs_path, 'rt', errors='replace'):
        f = line.rstrip('\n').split('\t')
        if f[0] == 'R':
            wave = re.search(r'merge-wave(\d+)', f[2])
            runs.setdefault(f[6], []).append((f[1], int(wave.group(1)) if wave else None, int(f[3]), float(f[4]), f[5]))
        elif f[0] == 'F':
            fast[f[1], f[5]] = (int(f[2]), float(f[3]), float(f[4]))

    def git(*a):
        return subprocess.run(('git',) + a, capture_output=True, text=True, check=True).stdout

    open_files = {}
    for br in git('branch', '--no-merged', 'devel', '--format=%(refname:short)', '--list', 'claude/*').split():
        for p in git('diff', '--name-only', 'devel...' + br, '--', 'tests').split():
            open_files.setdefault(p, []).append(br)

    def script(c):
        m = re.search(r'tests/[\w./-]+\.py', c)
        if m:
            return m.group(0)
        m = re.search(r'\./(tests/[\w/-]+)', c)
        return m.group(1) + '.c' if m else None

    facts = {}
    for c, (b, s, note) in B.items():
        if b <= 5:
            continue
        mine = runs.get(c[:150], [])
        p = script(c)
        changed = int(git('log', '-1', '--format=%ct', 'devel', '--', p).strip() or 0) if p else 0
        gate = [r for r in mine if r[0] in GATE and r[1] is not None]
        fresh = [sum(r[0] == h and r[2] >= changed for r in gate) for h in GATE]
        why = ('no script found' if not p else
               'under %d runs on a gate host since its file changed' % MIN_RUNS if min(fresh) < MIN_RUNS else
               'file changed on an unmerged branch: %s' % ', '.join(open_files[p]) if p in open_files else None)
        facts[c] = dict(b=b, s=s, why=why, n=len(gate), cited=noted(c),
                        ever=max((r[3] for r in gate), default=0),
                        before=max((r[3] for r in gate if r[1] < MOVED), default=0),
                        since=max((r[3] for r in gate if r[1] >= MOVED), default=0),
                        since_n=sum(r[1] >= MOVED for r in gate),
                        other=max((r[3] for r in mine if r[0] == 'node9901'), default=0),
                        fc=max((r[3] for r in mine if r[0] == 'fcstor007'), default=0))
    print('modeled total today %.0f s; rows above 5 s: %d' % (base, len(facts)))
    reasons = {}
    for x in facts.values():
        if x['why']:
            k = x['why'].split(':')[0]
            reasons[k] = reasons.get(k, 0) + 1
    print('left out: %s' % reasons)
    for c, x in facts.items():
        if x['why']:
            print('  %s: %s' % (c[:100], x['why']))
    tiers = []
    for base_key, label in (('ever', 'slowest gate run ever'),):
        for margin in (1.5, 2.0):
            new, dropped = {}, {'note cites slower': [], 'fcstor007 slower': [], 'slowest moved since wave %d' % MOVED: []}
            for c, x in facts.items():
                n = max(5, 5 * math.ceil(margin * x[base_key] / 5))
                if x['why'] or not x[base_key] or n >= x['b']:
                    continue
                if 1.25 * x['cited'] > n:
                    dropped['note cites slower'].append('%s (note %g s, new %d)' % (c[:70], x['cited'], n))
                elif x['since'] > x['before']:
                    dropped['slowest moved since wave %d' % MOVED].append('%s (%.1f s before, %.1f s since)' % (
                        c[:70], x['before'], x['since']))
                elif x['fc'] > n:
                    dropped['fcstor007 slower'].append('%s (%.1f s, new %d)' % (c[:70], x['fc'], n))
                else:
                    new[c] = n

            def lowered(keys):
                rows = dict(B)
                for c in keys:
                    rows[c] = (new[c],) + B[c][1:]
                return rows

            order = sorted(new, key=lambda c: (-(base - total(lowered([c]))),
                                               -(facts[c]['b'] - new[c]) * facts[c]['s']))
            k = next((k for k in range(1, len(order) + 1) if base - total(lowered(order[:k])) >= WANT), None)
            tiers.append(('%s x %g' % (label, margin), new, order))
            print('\n== %s x %g: %d rows, total %.0f (-%.0f)' % (
                label, margin, len(new), total(lowered(new)), base - total(lowered(new))))
            for why, rows in dropped.items():
                for r in rows:
                    print('   left out, %s: %s' % (why, r))
            if k is None:
                print('   does not reach %d s; all rows:' % WANT)
            else:
                print('   shortest list: %d rows, total %.0f (-%.0f)' % (k, total(lowered(order[:k])), base - total(lowered(order[:k]))))
            for c in order[:k]:
                x = facts[c]
                print('   new %d old %g slots %d | slowest %.1f (before wave %d %.1f; since %.1f in %d runs), node9901 %.1f, '
                      'fcstor007 %.1f, runs %d | alone-saving %.1f | %s' % (
                          new[c], x['b'], x['s'], x['ever'], MOVED, x['before'], x['since'], x['since_n'], x['other'], x['fc'],
                          x['n'], base - total(lowered([c])), c[:120]))
    pooled = [c for c in cmds if c not in B and not g['exclusive'].search(c)]
    for h in GATE:
        got = [fast[h, c[:150]] for c in pooled if (h, c[:150]) in fast]
        print('\ncommands modeled at %g s, pooled: %d, measured on %s: %d, sum of medians %.0f s, sum of maxima %.0f s, over 1 s median: %d'
              % (g['FAST_DEFAULT_S'], len(pooled), h, len(got), sum(x[1] for x in got), sum(x[2] for x in got), sum(x[1] > 1 for x in got)))
        print('   mean per command: median %.2f s, maximum %.2f s' % (sum(x[1] for x in got) / len(got), sum(x[2] for x in got) / len(got)))
        for d in (0.75, 0.5):
            default = g['FAST_DEFAULT_S']
            g['FAST_DEFAULT_S'] = d
            print('   default %g s would model %.0f (-%.0f)' % (d, total(B), base - total(B)))
            g['FAST_DEFAULT_S'] = default

    print('\ncombined with a %g s default for commands without a row:' % 0.75)
    g['FAST_DEFAULT_S'] = 0.75
    print('   no row lowered: %.0f (-%.0f)' % (total(B), base - total(B)))
    for label, new, order in tiers:
        def at(k):
            rows = dict(B)
            for c in order[:k]:
                rows[c] = (new[c],) + B[c][1:]
            return total(rows)
        k = next((k for k in range(len(order) + 1) if base - at(k) >= WANT), None)
        print('   %s, all %d rows: %.0f (-%.0f); %d s %s' % (
            label, len(order), at(len(order)), base - at(len(order)), WANT,
            'not reached' if k is None else 'reached by the first %d rows of its list: %.0f' % (k, at(k))))
    g['FAST_DEFAULT_S'] = 1

if sys.argv[1:2] == ['collect']:
    collect(sys.argv[2], sys.argv[3:])
elif sys.argv[1:2] == ['rank']:
    rank(sys.argv[2])
else:
    sys.exit(__doc__)
