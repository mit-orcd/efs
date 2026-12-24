# sum-a.py TAG: the figures of one round (run on the mount host; samples from the shared home)
import sys,re,glob,os,collections
tag=sys.argv[1]; O='/data1/efs/runs/'+tag; R=os.path.expanduser('~/orcd/scratch/efs/9f247620a-k516a')
rows=[sum(int(n) for n in re.findall(r'(?:ESTAB|CLOSE-WAIT) 10\.1\.99\.1=(\d+)',l)) for l in open(R+'/'+tag+'.samples')]
sends=collections.Counter(); allsends=0; flush=0; eio=0
for f in glob.glob(O+'/fuse-*.log'):
    for l in open(f,errors='replace'):
        if l.startswith('k516send') or ' k516send ' in l:
            m=re.search(r'k516send ino=(\d+) ci=(\d+) fi=\d+ node=(\d+) gen=(\w+)',l)
            if m:
                allsends+=1
                if m.group(3)=='2': sends[(m.group(1),m.group(2),m.group(4))]+=1
        m=re.search(r'flush_ms=(\d+)',l)
        if m: flush=max(flush,int(m.group(1)))
        eio+='reply-eio' in l
ev=open(O+'/events').read().split('\n')
t=lambda l: l[:12]
start=[l for l in ev if 'write start' in l][0]; done=[l for l in ev if 'write done' in l][0]
deg=[int(m.group(1)) for l in ev for m in [re.search(r'Degraded chunks: (\d+)',l)] if m]
zero=[l for l in ev if 'Degraded chunks: 0 ' in l and l>done]
hist=collections.Counter(sends.values())
print('%s: peak_sockets=%d chunks_to_member2=%d sends_to_member2=%d per_chunk=%s all_sends=%d longest_flush_ms=%d eio=%d writes %s..%s %s degraded_max=%d zero_at=%s %s' % (
    tag,max(rows),len(sends),sum(sends.values()),dict(sorted(hist.items())),allsends,flush,eio,t(start),t(done),done.split()[-1],max(deg),t(zero[0]) if zero else None,[l for l in ev if 'read back' in l][0].split(': ')[1]))
