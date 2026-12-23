# per round: stores on two for member 3 before/after each mount's first successful background probe, and the unmount totals
import glob, re, datetime as D
ts = lambda l: D.datetime.strptime(l[:23] + '+0000', '%Y-%m-%dT%H:%M:%S.%f%z').timestamp()
for run in ('base-1', 'head-1', 'head-2', 'base-2', 'base-3', 'head-3'):
    root = '/data1/efs/runs/k387land/rt/' + run
    n3 = glob.glob(root + '/**/n3.log', recursive=True)
    if not n3:
        print(run, 'NO LOGS'); continue
    T = [ts(l) for l in open(n3[0], errors='replace') if 'node 3 listening on' in l][-1]
    before = after = supp = noprobe = down = 0; last = []; probes = []; tot = {}
    logs = glob.glob(n3[0].rsplit('/', 1)[0] + '/w*.log')
    for f in logs:
        deg = []; probe = None
        for l in open(f, errors='replace'):
            m = re.search(r'(\d+) more degraded ack', l)
            if m: supp += int(m[1])
            if 'marked down' in l and 'not marked down' not in l: down += 1
            if 'degraded acknowledgements at unmount:' in l:
                for kv in l.split('unmount:')[1].split():
                    k, v = kv.split('='); tot[k] = tot.get(k, 0) + int(v)
            if l[:2] != '20': continue
            t = ts(l) - T
            if 'degraded acknowledgement, fragment' in l and 'for node 3 ' in l: deg.append(t)
            if 'K395D node=3 by=probe r=ok' in l and t > 0 and probe is None: probe = t
        after_listen = [t for t in deg if t > 0]
        if probe is None:
            noprobe += len(after_listen)
        else:
            probes.append(probe); before += sum(t <= probe for t in after_listen); after += sum(t > probe for t in after_listen)
        if after_listen: last.append(max(after_listen))
    print(run, 'mounts=%d stores on two after listen: before probe ok=%d after=%d (mounts with no probe line: their lines=%d) suppressed=%d '
          'probe ok at %s..%s s, last store on two %s s, down_marks=%d unmount=%s' % (len(logs), before, after, noprobe, supp,
          '%.2f' % min(probes) if probes else '-', '%.2f' % max(probes) if probes else '-', '%.2f' % max(last) if last else '-', down, tot))
