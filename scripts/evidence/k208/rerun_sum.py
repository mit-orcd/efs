#!/usr/bin/env python3
"""Sum the rerun's logs (rerun.sh names them): rerun_sum.py LOGDIR"""
import collections, glob, json, os, re, sys

L = sys.argv[1]
CENSUS = re.compile(r'K209-census (\S+) refused_lines=(\d+) census: (\d+) publication txids, restaged (\d+), retired over a restage (\d+)')
for tree in ('k208m', 'k208d'):
    for kind in ('load', 'solo', 'stress', 'facts'):
        files = sorted(glob.glob(f'{L}/{kind}-{tree}-*.log'))
        if not files:
            continue
        tot = collections.Counter()
        print(f'== {kind} {tree}: {len(files)} logs')
        for f in files:
            t = open(f, errors='replace').read()
            cs = CENSUS.findall(t)
            for _, ref, tx, rs, ret in cs:
                tot.update(clusters=1, tx=int(tx), restaged=int(rs), retired=int(ret), refused=int(ref), refused_runs=int(ref) > 0, retired_runs=int(ret) > 0)
            tot['unreadable'] += t.count('unreadable')
            if 'Traceback' in t:
                tot['traceback'] += 1
                print('  TRACEBACK', os.path.basename(f))
            if kind in ('load', 'solo'):
                fail = t.split('K208 shrink beside fsync: FAIL', 1)
                probs = [x.strip() for x in fail[1].splitlines() if x.startswith('  ')] if len(fail) > 1 else []
                passed = 'K208 shrink beside fsync: PASS' in t
                tot.update(passed=passed, failed=bool(probs), noverdict=not passed and not probs)
                slow = any('ms or more' in p for p in probs)
                tot['slow_runs'] += slow
                errs = [p for p in probs if re.search(r'\(\)|ftruncate\(\d+\):|returned', p) and 'sees size' not in p]
                tot['errno_runs'] += bool(errs)
                tot['errnos'] += len(errs)
                fs = [float(x) for x in re.findall(r'fsync\(\), longest ([0-9.]+) s', t)]
                pulls = [int(x) for x in re.findall(r'longest pull (\d+) ms', t)]
                tot['max_fsync_ms'] = max(tot['max_fsync_ms'], int(max(fs, default=0) * 1000))
                tot['max_pull_ms'] = max(tot['max_pull_ms'], max(pulls, default=0))
                tot['fsyncs'] += sum(int(x) for x in re.findall(r'(\d+) fsync\(\), longest', t))
                if probs or not passed:
                    print(' ', os.path.basename(f), ' | '.join(probs)[:400] or t[-300:])
                for c in cs:
                    if int(c[1]) or int(c[4]):
                        print('   K209', os.path.basename(f), c)
            elif kind == 'stress':
                for line in t.splitlines():
                    if line.startswith(('ran ', '  ', 'K209-census')):
                        print('  ', os.path.basename(f), line[:260])
                m = re.search(r'(\d+) fsync\(\) 0, (\d+) shrinks, (\d+) stale rounds.*stuck lines (\d+)', t)
                if m:
                    tot.update(runs=1, fsyncs=int(m[1]), shrinks=int(m[2]), stale=int(m[3]), stuck_runs=int(m[4]) > 0)
            else:
                for line in re.findall(r'^FACTS truncate (\{.*\})$', t, re.M):
                    d = json.loads(line)
                    print('  ', os.path.basename(f), {k: d[k] for k in ('cell', 'calls', 'rc', 'writes', 'fsyncs', 'writer_errors', 'fsync_ms', 'a_report_stale', 'close', 'units') if k in d})
                for c in cs:
                    print('   census', c)
        if tot['tx']:
            tot['retired_per_1000tx'] = round(1000 * tot['retired'] / tot['tx'], 3)
        print('  TOTAL', dict(tot))
