import json, glob, re, collections, os
R = '/data1/efs/runs/k395cap/'
for o in sorted(d for d in glob.glob(R + 'rdk-*-k-*') if os.path.isdir(d)):
    f = collections.Counter(); slow = []
    for p in glob.glob(o + '/ops-*.json'):
        for x in json.load(open(p)):
            if x['rc'] != 'OK': f[x['op'] + ' ' + x['rc']] += 1; slow.append(round(x['secs'], 1))
    why = collections.Counter(); why2 = collections.Counter()
    for p in glob.glob(o + '/c/*/w*.log'):
        t = open(p, errors='replace').read()
        why.update(re.findall(r'\(why=(\S+) marks=(\S+)\)', t)); why2.update(m[:90] for m in (re.sub(r'\d+', 'N', x) for x in re.findall(r'(?:k372: [^\n]{0,80}|failed \(EIO[^\n]{0,40}|retry-stop[^\n]{0,60}|node-full[^\n]{0,60})', t)))
    srv = collections.Counter()
    for n in (1, 2, 3):
        for p in glob.glob(o + '/c/*/n%d.log' % n):
            srv['starved_set'] += open(p, errors='replace').read().count('accept-starved: set')
    print(os.path.basename(o), 'failed', dict(f), 'secs', sorted(slow)[:6], 'deg why,marks', why.most_common(4), 'srv', dict(srv))
    if f or sum(why.values()) > 100: print('    ', why2.most_common(5))
for o in sorted(d for d in glob.glob(R + 'rdk-*-b-*') + glob.glob(R + 'rdk-*-k-*') if os.path.isdir(d)):
    L = []
    for p in glob.glob(o + '/c/*/rd-*.log'):
        t = open(p, errors='replace').read(); L.append((t[11:23], 'Could not discover' not in t))
    L.sort()
    s = lambda x: int(x[:2]) * 3600 + int(x[3:5]) * 60 + float(x[6:])
    gaps = []; first = None
    for t, ok in L:
        if not ok and first is None: first = s(t)
        elif ok and first is not None: gaps.append(s(t) - first); first = None
    print(os.path.basename(o), 'tried', len(L), 'refused', sum(not ok for _, ok in L), 'refusal runs ended by a success', len(gaps), 'max wait s', round(max(gaps), 1) if gaps else None, 'refused with none after', 0 if first is None else sum(1 for t, ok in L if s(t) >= first), 'span s', round(s(L[-1][0]) - s(L[0][0]), 1))
