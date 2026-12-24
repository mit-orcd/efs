import glob, os, re, datetime as dt
def t(l): return dt.datetime.strptime(l[:23], '%Y-%m-%dT%H:%M:%S.%f')
def show(d):
    print('##', d)
    for f in sorted(glob.glob(d + '/**/*.log', recursive=True)):
        L = [l for l in open(f, errors='replace') if re.match(r'\d{4}-\d\d-\d\dT', l)]
        if not L or not any('efs-fuse' in l or 'efs:' in l for l in L[:20]): continue
        t0 = t(L[0])
        rtr = next((l for l in L if 'RDMA transport up' in l), None)
        ev = [(round((t(l) - t0).total_seconds(), 1), re.sub(r'^.*?node-mark: ', '', l.strip())) for l in L if 'node-mark:' in l]
        peers = [round((t(l) - t0).total_seconds(), 1) for l in L if 'peers live' in l]
        full = [l for l in L if 'cannot reach EC quorum' in l]
        if ev or peers:
            print(os.path.basename(f), 'start', L[0][11:19], 'marks', ev, 'peers-live lines', len(peers), 'first', peers[:1], 'failfast', len(full))
import sys
for d in sys.argv[1:]: show(d)
