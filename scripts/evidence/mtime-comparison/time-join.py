"""Check unique FUSE matches in the worker syscall interval and mount connection."""
from pathlib import Path
import collections
import json
import re
import statistics
import sys

p=Path(sys.argv[1])
windows=[json.loads(line) for line in (p/'trace-windows.jsonl').read_text().splitlines()]
offsets=[(w['realtime_ns']-w['mono_ns'])/1e9 for w in windows]
delta=statistics.mean(offsets)
print('epoch offset spread (us)',(max(offsets)-min(offsets))*1e6)
L=re.compile(r'^\s*.+?-(\d+)\s+\[\d+\].*?\s(\d+\.\d+):\s+(\w+):\s+(.*)$')
F=re.compile(r'connection (\d+) req (\d+)(?: opcode \d+ \(FUSE_(\w+)\))?')
S=re.compile(r'^(\d+\.\d+) (\w+)\(.* <(\d+\.\d+)>$')
A=re.compile(r'(\w+)=(-?0x[0-9a-f]+|-?\d+)')
settings=json.loads((p/'result.json').read_text())['mount_settings']
events=[]
sends={}
ends={}
callback=[]
for line in (p/'kernel-trace.txt').read_text().splitlines():
    if (m:=L.match(line)) is None:
        continue
    tid,ts,kind,body=m.groups()
    tid,ts=int(tid),float(ts)
    fields={k:int(v,0) for k,v in A.findall(body)}
    events.append((tid,ts,kind,fields,body))
    if (q:=F.match(body)) is not None:
        key=(int(q[1]),int(q[2]))
        if kind=='fuse_request_send':
            sends[key]=(tid,ts,q[3])
        elif kind=='fuse_request_end':
            ends[key]=ts
    if kind.startswith('p_ll_'):
        callback.append((tid,ts,kind,fields))
targets={'openat':{'OPEN','CREATE'},'write':{'WRITE'},'close':{'FLUSH','RELEASE'},'newfstatat':{'GETATTR','LOOKUP','STATX'}}
for lane,mount in (('basic-a','main-a0'),('basic-b','main-a1')):
    conn=int(settings[mount+'-before']['mountinfo'][2].split(':')[1])
    trace,=list((p/'mtime-trace').glob(lane+'.*'))
    byop=collections.defaultdict(list)
    tids=collections.Counter()
    inodes=collections.Counter()
    used={}
    for line in trace.read_text().splitlines():
        if '/mtime_monotonic_many_writes/f' not in line or (m:=S.match(line)) is None:
            continue
        start,call,length=m.groups()
        start,length=float(start)-delta,float(length)
        end=start+length
        if call not in targets:
            continue
        keys=[k for k,(tid,ts,op) in sends.items() if k[0]==conn and op in targets[call]
              and start-0.0001 <= ts <= end+0.0001 and k in ends and ends[k]<=end+0.0001]
        for op in targets[call]:
            found=[k for k in keys if sends[k][2]==op]
            if len(found)!=1:
                continue
            k,=found
            tid,ts,_=sends[k]
            used[k]=(start,end,length)
            tids[tid]+=1
            byop[op].append((ends[k]-ts,length,k[1],ts))
            for _,c_ts,_,f in callback:
                if f.get('req')==k[1] and ts<=c_ts<=ends[k]:
                    inodes[f.get('ino')]+=1
    print(lane,'trace',trace.name,'connection',conn,'kernel pid candidates',tids,'inode candidates',inodes)
    for op, rows in sorted(byop.items()):
        print(' ',op,len(rows),'sum_ms',round(sum(r[0] for r in rows)*1000,3),'max',max(rows))
    client={}
    owner={}
    for tid,ts,kind,f,body in events:
        inode=next(iter(inodes)) if len(inodes)==1 else None
        if inode is None or inode not in (f.get('data_ino'),f.get('size_ino')):
            continue
        key=(f.get('pub_mint'),f.get('pub_seq'))
        if kind=='p_efs_client_rpc_report_dirty_pub':
            client[key]=(tid,ts)
        elif kind=='p_server_raft_host_report_receipted':
            owner[key]=(tid,ts)
    for key in sorted(client.keys() & owner.keys()):
        ct,cs=client[key];ot,os=owner[key]
        ce=next((e[1] for e in events if e[0]==ct and e[1]>=cs and e[2]=='r_efs_client_rpc_report_dirty_pub'),None)
        oe=next((e[1] for e in events if e[0]==ot and e[1]>=os and e[2]=='r_server_raft_host_report_receipted'),None)
        parents=[(sends[k][2],k[1]) for k in used if sends[k][1]<=cs and ce and ce<=ends[k]]
        def ms(end,start):
            return round((end-start)*1000,3) if end is not None else None
        print('  report pubid',key,'owner',ot,'client_ms',ms(ce,cs),'owner_ms',ms(oe,os),'in_request',parents)
