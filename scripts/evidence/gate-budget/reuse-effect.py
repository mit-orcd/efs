#!/usr/bin/env python3
"""reuse-effect.py FIRST_NEW WAVE...: a merge gate wave with the Nov 30 harness reuse and sanitizer supervisor
against earlier waves, from ~/efs-artifacts/merge-wave<N>-*-<host>/ (Python 3.9, reads only): gate seconds, the
seconds of the commands that build their harness through tests/harness_build.py, the sum over the commands every
listed wave ran, and the ASan and TSan run seconds with their longest entries."""
import glob, os, re, statistics as st, sys

HARNESS = re.compile(r'tests/test_(node_waiter_cut|put_window_callers)\.py')
new = int(sys.argv[1])
waves = [int(x) for x in sys.argv[2:]]


def dirs(w, host):
    return sorted(glob.glob(os.path.expanduser('~/efs-artifacts/merge-wave%d-*-%s' % (w, host))))


def timings(d):
    out = {}
    for line in open(d + '/timings.tsv', errors='replace').read().split('\n')[1:]:
        f = line.split('\t')
        if len(f) >= 4:
            out[f[3].strip()] = float(f[1])
    return out


for host in ('fstor007', 'node9900'):
    runs = {}
    for w in waves:
        for d in dirs(w, host)[-1:]:
            if os.path.exists(d + '/timings.tsv'):
                head = open(d + '/summary.txt').readline()
                runs[w] = (timings(d), head)
    common = set.intersection(*(set(t) for t, _ in runs.values()))
    harness = [c for c in common if HARNESS.search(c)]
    print('== %s: %d commands in every listed wave, %d of them harness-build commands' % (host, len(common), len(harness)))
    for w, (t, head) in sorted(runs.items()):
        wall = re.search(r'\((\d+)s\)', head)
        print('  wave %d%s: gate %s s, FAIL %s | harness %.1f s | common sum %.0f s | all %d commands %.0f s' % (
            w, ' (new)' if w >= new else '', wall.group(1) if wall else '?', re.search(r'FAIL (\d+)', head).group(1),
            sum(t[c] for c in harness), sum(t[c] for c in common), len(t), sum(t.values())))
    old = [t for w, (t, _) in runs.items() if w < new]
    for w, (t, _) in sorted(runs.items()):
        if w >= new:
            ratio = sorted(((t[c] - st.median(o[c] for o in old), c) for c in harness), key=lambda x: x[0])
            if ratio:
                print('  wave %d harness commands against the earlier median: sum of differences %+.1f s, from %+.2f to %+.2f s' % (
                    w, sum(x[0] for x in ratio), ratio[0][0], ratio[-1][0]))
for kind in ('asan', 'tsan'):
    print('== %s' % kind)
    per = {}
    for w in waves:
        for d in sorted(glob.glob(os.path.expanduser('~/efs-artifacts/merge-wave%d-*' % w))):
            p = '%s/%s.log' % (d, kind)
            if not os.path.exists(p):
                continue
            s = open(p, errors='replace').read()
            v = re.search(r'VERDICT: (\w+) \((\d+) run, (\d+) failed, (\d+)s\)', s)
            b = re.search(r'built \w+ tree .*\((\d+)s\)', s)
            e = {m[1]: int(m[2]) for m in re.finditer(r'^PASS (\S+) \((\d+)s\)', s, re.M)}
            if not v:
                continue
            per[w] = e
            print('  wave %d %s%s: %s, %s run, %s s, build %s s, sum of passing entries %d s' % (
                w, d.rsplit('-', 1)[1], ' (new)' if w >= new else '', v[1], v[2], v[4], b.group(1) if b else '?', sum(e.values())))
    old = [e for w, e in per.items() if w < new]
    for w, e in sorted(per.items()):
        if w >= new and old:
            names = [n for n in e if all(n in o for o in old)]
            d = sorted(((e[n] - st.median(o[n] for o in old), n) for n in names))
            print('  wave %d, %d common entries against the earlier median: sum %+.0f s; down: %s; up: %s' % (
                w, len(names), sum(x[0] for x in d), ', '.join('%s %+.0f' % (n, x) for x, n in d[:4]),
                ', '.join('%s %+.0f' % (n, x) for x, n in d[-4:])))
