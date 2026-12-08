#!/usr/bin/env python3
"""K263 step 2: budget of one in-callback GETCHUNKS from probe.py logs. usage: analyze.py CLIENT_LOG MEMBER_LOG...

Means over the demand reads (1 MiB read views whose own thread did a pull); times in microseconds."""
import collections, re, statistics, sys

KV = re.compile(r'(\w+)=([^ ]*)')


def lines(path, tag):
    for line in open(path, errors='replace'):
        if line.startswith(tag + ' '):
            yield dict(KV.findall(line))


server = collections.defaultdict(list)
for path in sys.argv[2:]:
    for s in lines(path, 'k263s'):
        server[s['id']].append(s)

pend = collections.defaultdict(lambda: ([], []))  # tid -> (rpcs, pulls)
views, in_view, other = [], 0, collections.Counter()
every, gattr = [], collections.defaultdict(list)  # all 1 MiB views; paired GETATTR by node
for line in open(sys.argv[1], errors='replace'):
    tag = line.split(' ', 1)[0]
    if tag == 'k263g':
        d = dict(KV.findall(line))
        gattr[d['node']].append(int(d['since_send']))
    if tag not in ('k263c', 'k263p', 'k263v'):
        continue
    d = dict(KV.findall(line))
    rpcs, pulls = pend[d['tid']]
    if tag == 'k263c':
        rpcs.append(d)
    elif tag == 'k263p':
        pulls.append(d)
    else:
        if int(d['size']) == 1 << 20:
            every.append(int(d['total']))
        if int(d['size']) == 1 << 20 and len(pulls) == 1 and len(rpcs) == 1:
            views.append((d, pulls[0], rpcs[0]))
        else:
            other['views with %d rpcs %d pulls' % (len(rpcs), len(pulls))] += 1
        in_view += len(rpcs)
        del pend[d['tid']]
for rpcs, _ in pend.values():
    for r in rpcs:
        other['rpc outside a view, n=%s' % r['n']] += 1

cols = collections.defaultdict(list)


def add(name, ns):
    cols[name].append(ns / 1000.0)


paths = collections.Counter()
for ns in every:
    add('v  read_open_view, every 1 MiB view', ns)
for node, v in gattr.items():
    for ns in v:
        add('g  paired GETATTR send->collected, node %s' % node, ns)
for v, p, c in views:
    add('c0 read_open_view', int(v['total']))
    add('c1 pull_chunks_range', int(p['total']))
    add('c2   GETCHUNKS call', int(c['rpc']))
    add('c3     connection', int(c['conn']))
    add('c4     send', int(c['send']))
    add('c5     reply wait', int(c['wait']))
    add('c6   snapshot+install+mark', int(p['total']) - int(p['rpc']))
    ss = server.get(c['id'], [])
    first = [s for s in ss if s['node'] == c['node']]
    rest = [s for s in ss if s['node'] != c['node']]
    paths['n=%s ig=%s sent to node %s, forwarded to %s, member logs %d, attempts %s' % (
        c['n'], ss[0]['ig'] if ss else '?', c['node'], first[0]['to'] if first else '?', len(ss),
        '/'.join(s['att'] for s in first + rest))] += 1
    if len(first) != 1 or len(rest) > 1:
        other['unmatched id'] += 1
        continue
    add('t1 client<->first member (wait - its total)', int(c['wait']) - int(first[0]['total']))
    for role, s in [('A', first[0])] + [('B', s) for s in rest]:
        proofs = [tuple(map(int, x.split(':'))) for x in s['proofs'].strip().split(',') if x]
        nested = collections.Counter()
        for i, (ph, g, lead, ns) in enumerate(proofs):
            where = {0: 'initial', 1: 'inside collect 1', 2: 'after collect', 3: 'inside collect 2'}[ph]
            add('%s proof %s g%d (%s)' % (role, where, g, 'leader' if lead else 'follower'), ns)
            nested[ph] += ns
        add('%s total' % role, int(s['total']))
        add('%s reply send' % role, int(s['send']))
        add('%s proofs all' % role, sum(x[3] for x in proofs))
        if int(s['fwd']):
            add('%s forward wait' % role, int(s['fwd']))
        if int(s['c1']):
            add('%s inode authority 1' % role, int(s['a1']))
            add('%s collect 1 without its proof' % role, int(s['c1']) - nested[1])
            add('%s pending recheck' % role, int(s['pr']))
            add('%s collect 2' % role, int(s['c2']) - nested[3])
            add('%s inode authority 2' % role, int(s['a2']))
        add('%s unaccounted' % role, int(s['total']) - sum(x[3] for x in proofs if x[0] in (0, 2))
            - sum(int(s[f]) for f in ('a1', 'c1', 'pr', 'c2', 'a2', 'fwd')))
    if rest and int(first[0]['fwd']):
        add('t2 forward hop (A forward wait - B total)', int(first[0]['fwd']) - int(rest[0]['total']))

print('demand reads used: %d' % len(views))
for k, n in paths.most_common(6):
    print('  path %6d  %s' % (n, k))
for k, n in other.most_common(8):
    print('  other %5d  %s' % (n, k))
print('%-48s %7s %8s %8s %8s' % ('span (us)', 'n', 'mean', 'p50', 'p95'))
for k in sorted(cols):
    v = sorted(cols[k])
    print('%-48s %7d %8.1f %8.1f %8.1f' % (k, len(v), statistics.fmean(v), v[len(v) // 2], v[len(v) * 95 // 100]))
