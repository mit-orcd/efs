#!/usr/bin/env python3
"""raftpump: the pump thread's own fdatasync() calls on one member (obs.patch lines) inside the load window.

Usage: python3 scripts/evidence/raftpump/leader_syncs.py <dir>/obs-n1.txt [...]   (load.txt beside each file)
Used to check that the prototype does not make the leader's pump sync (devel: 0 calls)."""
import re, statistics, sys

pat=re.compile(r'(\w+)=(-?\d+)')
for f in sys.argv[1:]:
    rows=[{k:int(v) for k,v in pat.findall(l)} for l in open(f) if l.startswith('pass ')]
    ld=open(f.rsplit('/',1)[0]+'/load.txt').read()
    s=int(re.search(r'load start (\d+)',ld).group(1)); e=int(re.search(r'load end (\d+)',ld).group(1))
    rows=[r for r in rows if s<=r['t']<=e]
    fs=sum(r['fsyncs'] for r in rows); t=sum(r['f1']+r['frest'] for r in rows)
    w=[r for r in rows if r['fsyncs']]
    print(f, 'passes',len(rows),'passes with fsync',len(w),'fdatasync calls',fs,'fdatasync ms total %.0f'%(t/1000),'median us', statistics.median([r['f1'] for r in w]) if w else 0)
