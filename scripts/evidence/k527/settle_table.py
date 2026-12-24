# usage: settle_table.py CLIENT_LOG... : settle and refused-admission lines of an EFS_PUT_TICKET_DBG=1 log, per stream

import re,sys,collections
for f in sys.argv[1:]:
    bad=0; streams=collections.defaultdict(lambda:[0,0,0,None,None]); ref=collections.Counter(); first=None; big=[]
    for l in open(f,errors='replace'):
        m=re.search(r'put-ticket settle shard=(\d+) n=(\d+) first=(\d+) retired=(\d+) rc=(-?\d+)',l)
        if m:
            s,n,fi,r,rc=map(int,m.groups()); v=streams[s]; v[0]+=1; v[1]+=r; v[2]=max(v[2],n); v[3]=v[3] or (l[11:19],fi); v[4]=(l[11:19],fi)
            bad+= r!=n or rc!=0; continue
        m=re.search(r'put-ticket settle batch streams=(\d+) n=(\d+) mask=(\S+) rc=(-?\d+)',l)
        if m:
            n=int(m[2]); bad+= int(m[3],16)!=(1<<n)-1 or m[4]!='0'; continue
        if 'put-ticket admit ino' in l:
            ref[l[11:18]]+=1; first=first or l.strip()[:120]
        if 'put-ticket admit batch' in l: bad+=' rc=0' not in l
    print(f.split('/')[-1],'bad_lines=',bad,'refused_per_10s=',dict(ref))
    for s,v in sorted(streams.items()): print('  shard',s,'cmds',v[0],'retired',v[1],'max_n',v[2],'first',v[3],'last',v[4])
