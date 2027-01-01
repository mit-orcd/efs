"""Read the retained evidence without any live cluster access."""
from pathlib import Path
import re, json,statistics as st,collections as cc,math,hashlib,csv,datetime as dt
root=Path(__file__).resolve().parent
evidence=root/'evidence'
client=evidence/'fcstor003'
hosts=['fcstor007','fcstor008','fcstor005']
def read(p):return p.read_text(errors='replace')
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def utc(t):return dt.datetime.fromtimestamp(t,dt.timezone.utc).isoformat(timespec='milliseconds')
def rows(evidence=evidence,reps=3,mixed=0):
 client=evidence/'fcstor003'

 events=[json.loads(l) for l in read(client/'events.jsonl').splitlines()]
 summary=evidence/'member-checks.txt'
 if summary.is_file():
  members=read(summary).split('@ ')[1:]
 else:
  members=[]
  for path in sorted(evidence.glob('fcstor0*/*-*/member.log')):
   with path.open('rb') as f:
    start=f.read(1048576)
    end=f.seek(0,2)
    f.seek(max(len(start),end-65536))
    members.append(str(path.relative_to(evidence))+'\n'+(start+b'\n'+f.read()).decode(errors='replace'))
 gauges={}
 for m in members:
  h,tag,_=m.splitlines()[0].split('/')
  size,tr,w=tag.split('-')
  assert 'shutdown: outcome=orderly rc=0' in m
  assert 'raft-host: formed:' in m and 'direct_io=on' in m and 'quota=68719476736' in m
  assert ('transport rdma: rdma on mlx5_2' if tr=='rdma' else 'transport tcp') in m
  assert ('writers=0 shared' if w=='inline' else 'writers=8 shared') in m
  g=re.search(r'PUT_NS status queue floors held store bytes errors count ([0-9 ]+)',m)
  if not g:continue
  nums=list(map(int,g[1].split()))
  assert len(nums)==8
  gauges[h,tag]=nums
 observations=[];details=[];stats={}
 for tag in dict.fromkeys(r['tag'] for r in events):
  ks,tr,w=tag.split('-');k=int(ks)
  path=client/tag
  arm=[r for r in events if r['tag']==tag]
  if not any('completed' in r for r in arm):
   print('Incomplete',tag,[r for r in arm if 'invalid' in r]);continue
  assert [r['rep'] for r in arm if r.get('success')]==list(range(1,reps+1))
  assert len([r for r in arm if r.get('detached') and not r['rc']])==2*(reps+mixed)
  views=[r['view'] for r in arm if 'view' in r]
  assert len(views)==4*(reps+mixed) and all(v==views[0] and v['leaders']==[0,0] for v in views)
  for f in path.glob('final-s*.log'):
   s=read(f)
   assert all(a in s for a in ('OK (3 up, 0 down)','Protection: full','Degraded chunks: 0','Degraded segments: 0'))
  rates=[];phases=[];observed=[];admit=[];run=[];time_body=[];total_time=0
  for rep in range(1,reps+1):
   d=path/f'r{rep}'
   rs=[r for r in arm if r.get('rep')==rep]
   result,=[r for r in rs if 'ior' in r]
   verified,=[r for r in rs if 'verify' in r]
   sample,=[r['snap'] for r in rs if 'snap' in r]
   assert bytes.fromhex(verified['header'])==b''.join((271828+rep+i).to_bytes(8,'little') for i in range(8))
   assert verified['files']==16 and result['sample']==verified['verified_sample']
   phase_log=json.loads(read(d/'phase.json'))
   assert not any(phase_log[key] for key in ['flags','invalid_rows','skipped_rows'])
   metrics=phase_log['metrics']
   assert all(m[0]==m[1]==m[5] and m[2]==0 for m in metrics)
   assert [m[0] for m in metrics]==[sample['body']]*4+[0,sample['body']]
   assert [m[3] for m in metrics[:3]]==sample['ns']
   network=next((r['network'] for r in rs if 'network' in r),{})
   start=[r for r in arm if r.get('begin')=='write'][rep-1]
   stop=[r for r in arm if r.get('end')=='write'][rep-1]
   assert start['t']<stop['t'] and abs((stop['t']-start['t'])-8192/result['mibs'])<2
   for test in ('write','verify'):
    for edge in ('before','after'):
     for seq,id in enumerate(views[0]['ids'],1):
      view=read(d/f'{test}-{edge}-s{seq}.log')
      assert 'formation_complete=1' in view and 'leaders group0=node1 group2=node1' in view
      assert f'node {id} root=' in view
      for group,term in zip([0,2],views[0]['terms']):
       assert f'group {group} hosted=1 role='+('LEADER' if seq==1 else 'FOLLOWER')+f' leader=0 term={term} ' in view
    mount=read(d/f'{test}.mount.log')
    assert ('transport rdma: rdma on mlx5_2' if tr=='rdma' else 'transport tcp') in mount
    assert 'put tickets outstanding at unmount: 0 (settle rc=0)' in mount
    assert 'requests of 30 s or more at unmount: 0' in mount
    assert mount.count('session uuid=')==1
    assert ('172.16.223.61:26351' if tr=='tcp' else '10.1.223.61:26351') in mount
    if test=='write':assert 'buf-budget hard=268435456 drain=67108864 slab=33554432' in mount
    assert 'degraded acknowledgements at unmount: unreachable=0 no-spare=0 none=0 hard=0 budget=0 busy=0' in mount
    if tr=='rdma':
     assert 'RDMA transport up' in mount
     ctr=re.findall(r'post_setup_tcp=(\d+/\d+) violations=(\d+)',mount)
     assert ctr and set(ctr)=={('0/0','0')},(tag,test,len(ctr),cc.Counter(ctr).most_common(4))
   for kind in ('write','read'):
    log=read(d/f'ior-easy_{kind}.log')
    assert 'Finished' in log and '8192.0' in log and ' -e ' in log and ' -F ' in log
    assert ' -t 2m -b 512m ' in log and ' -n 16 ' in log
    if kind=='read':assert ' -R' in log
    if kind=='write':
     fields=next(l.split() for l in log.split('Summary of all tests:')[1].splitlines() if l.startswith('write'))
     phase=float(fields[1]); duration=float(fields[9])
     assert phase==result['phase'] and abs(phase*duration-8192)<0.3
   body=sample['body']
   times=sample['ns']
   active=times[0]/1e9/duration
   rate=result['mibs']
   rates.append(rate);phases.append(phase);observed.append(active);total_time+=duration
   a=times[1]/1e6/body;u=times[2]/1e6/body;b=times[0]/1e6/body
   admit.append(a);run.append(u);time_body.append(b)
   observations.append(dict(case=tag,rep=rep,KiB=k,transport=tr,writers=0 if w=='inline' else 8,utc=utc(start['t']),client='fcstor003',leader='fcstor007',wall_MiBs=round(rate,3),ior_MiBs=phase,ior_seconds=duration,decimal_GBs=round(rate*2**20/1e9,4),body_count=body,attempts=metrics[3][0],pauses=metrics[4][0],expected_chunks=8192*1024//k,mean_body_ms=round(b,4),mean_admit_ms=round(a,4),mean_frag_ms=round(u,4),mean_bodies_in_flight=round(active,2),failed=sample['failed'],checksum=verified['verified_sample'],files=verified['files'],foreign_start=rs[0]['foreign'],foreign_end=rs[-1]['foreign']))
   trace=read(d/'write.mount.log')
   cpu=next((r.get('mount_cpu_s') for r in rs if 'network' in r),None)
   detach=[r.get('detach_ms') for r in arm if r.get('detach')=='write'][rep-1]
   flush=list(map(int,re.findall(r'fsync-split ino=\d+ flush_ms=(\d+) report_ms=\d+ rc=0',trace)))
   observations[-1].update(mount_cpu_s=cpu,mount_cpu_s_per_GiB=round(cpu/8,4) if cpu else None,
        mount_cpu_cores=round(cpu/(8192/rate),3) if cpu else None,write_detach_ms=detach,
        fsync_trace_count=len(flush),traced_flush_median_ms=st.median(flush) if flush else None,
        traced_flush_max_ms=max(flush,default=None),pressure_lines=trace.count('dcache-pressure '),
        verify_MiBs=round(verified['verify'],3))
   for dev in ['ens10f0np0','ibs1f0']:
    for stat in ['tx_bytes','tx_packets','rx_bytes','rx_packets']:
     observations[-1][dev+'_'+stat]=network.get(dev,{}).get(stat,'')
  holds=[];util=[];status=[];stores=[];q=[]
  for h in hosts:
   if (h,tag) not in gauges:continue
   ns=gauges[h,tag];n=ns[-1]
   assert n>0
   us=[t/n/1e3 for t in ns[:5]]
   if not mixed:assert ns[5]==n*k*512,(ns,k)
   holds.append(us[3]);stores.append(us[4]);status.append(us[0]);q.append(us[1])
   if not mixed:util.append(ns[3]/1e9/total_time)
   details.append(dict(case=tag,member=h,count=n,errors=ns[-2],fragment_bytes=ns[5],ticket_status_us=round(us[0],3),prelock_and_wait_us=round(us[1],3),floor_us=round(us[2],3),guard_us=round(us[3],3),store_us=round(us[4],3),guard_seconds=round(ns[3]/1e9,5),all_ior_write_seconds=round(total_time,5),mean_active_guards=round(util[-1],5) if not mixed else None,mean_active_store_calls=round(ns[4]/1e9/total_time,5) if not mixed else None,includes_mixed=bool(mixed)))
  stats[tag]=dict(rates=rates,phases=phases,active=observed,admit=admit,frag=run,body=time_body,holds=holds,util=util,status=status,store=stores,wait=q)
  print(tag,' '.join(key+'='+str([round(i,3) for i in values]) for key,values in stats[tag].items()))
 return observations,details,stats
