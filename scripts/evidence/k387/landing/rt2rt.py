# per round: two-copy chunks by member, reason, marks and time from "node 3 listening" after the restart
import glob, os, re, sys, collections, datetime as D
ts = lambda l: D.datetime.strptime(l[:23] + '+0000', '%Y-%m-%dT%H:%M:%S.%f%z').timestamp()
root = sys.argv[1]
find = lambda pat: glob.glob(root + '/**/' + pat, recursive=True)
T = [ts(l) for l in open(find('n3.log')[0], errors='replace') if 'node 3 listening on' in l][-1]
tot, by, supp, n, calls = collections.Counter(), collections.Counter(), 0, 0, 0
for f in find('w*.log'):
    for l in open(f, errors='replace'):
        m = re.search(r'(\d+) more degraded ack', l)
        if m: supp += int(m[1])
        if 'degraded acknowledgements at unmount:' in l:
            for kv in l.split('unmount:')[1].split():
                k, v = kv.split('='); tot[k] += int(v)
        m = re.search(r'degraded acknowledgement, fragment \d+ for node (\d+) .*why=(\S+) marks=([^)]*)\)', l)
        if m:
            dt = ts(l) - T
            when = 'before-listen' if dt < 0 else '0-2s' if dt < 2 else '2-10s' if dt < 10 else '10-30s' if dt < 30 else 'after-30s'
            by[(m[1], m[2], m[3], when)] += 1; n += 1
for l in open(root + '.log', errors='replace'):
    m = re.search(r'"writer_calls": (\d+), "writer_failed_calls": (\d+)', l)
    if m: calls, failed = int(m[1]), int(m[2])
gib = calls / 5 / 1024
print('two-copy=%d per GiB=%.0f GiB=%.1f failed=%d totals=%s lines=%d suppressed=%d' % (
    sum(tot.values()), sum(tot.values()) / gib, gib, failed, {k: v for k, v in tot.items() if v}, n, supp))
for k, v in by.most_common(10):
    print('   missing node=%s why=%s marks=%s when=%s: %d' % (*k, v))
