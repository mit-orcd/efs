#!/usr/bin/env python3
"""Read compact aggregates from bounded owned logs; never copies raw logs."""
import json,subprocess,sys
from pathlib import Path
root=sys.argv[1]
assert root.startswith('/data1/efs/evidence/') and all(c.isalnum() or c in '/-_' for c in root)
script=r'''
from pathlib import Path
import json,re,statistics,time
r=Path(ROOT)
try:diag=json.loads((r/'diag-deep.json').read_text())
except FileNotFoundError:diag={}
callers={p['pid'] for p in diag.get('summary',{}).get('phases',[]) if p['event']=='worker-entry'}
out={'time':time.time(),'scope':'retained bounded log window','logs':{}}
for name in ('client-a','client-b','node'):
 ns_lines=[];rows=[];last=None;files=[];phases=[];batch=None;raft=[];reports=[]
 for p in (r/(name+'.previous.log'),r/(name+'.log')):
  if not p.exists():continue
  files.append({'name':p.name,'bytes':p.stat().st_size})
  with p.open(errors='replace') as f:
   for line in f:
    if 'namespace-prof: mkdir ' in line or 'PATH-PROF ' in line:ns_lines.append(line[:1024])
    if 'CLOSE-PROF ' in line or 'report-split ' in line:rows.append({k:int(v) for k,v in re.findall(r'(\w+)=(\d+)',line)})
    if 'report-phases ' in line:reports.append({k:int(v) for k,v in re.findall(r'(\w+)=(-?\d+)',line)})
    if 'RPC-PROF ' in line:last=line[-1800:].strip()
    if 'batch-obs {' in line:
     try:batch=json.loads(line.split('batch-obs ',1)[1])
     except (ValueError,IndexError):pass
    if 'raft-obs:' in line or 'raft-obs-w77:' in line:
     raft.append(line[-2400:].strip());raft=raft[-16:]
    if 'write-phase-prof ' in line:
     phases.append(line[-2400:].strip());phases=phases[-16:]
 keys=('pack_ms','push_ms','finish_ms') if name=='node' else ('total_ms','wb_ms','append_lock_ms','put_ms','report_ms')
 out['logs'][name]={'files':files,'samples':len(rows),'ms':{k:{'sum':sum(x.get(k,0) for x in rows),'median':statistics.median([x.get(k,0) for x in rows]) if rows else 0,'max':max([x.get(k,0) for x in rows],default=0)} for k in keys},'rpc_last':last,'write_phase_last16':phases,'batch_last':batch,'raft_last16':raft,'report_phases':{'samples':len(reports),'us':{k:{'sum':sum(x.get(k,0) for x in reports),'max':max((x.get(k,0) for x in reports),default=0)} for k in ('total_us','admit_us','pack_push_us','submit_us','sync_us','wait_us','units_us','resolve_us')},'errors':sum(x.get('rc',0)!=0 for x in reports)},'report_phases_by_nrec':{label:{'samples':len(group),'us':{k:sum(x.get(k,0) for x in group) for k in ('total_us','admit_us','pack_push_us','submit_us','sync_us','wait_us','units_us','resolve_us')},'errors':sum(x.get('rc',0)!=0 for x in group)} for label,group in [('single',[x for x in reports if x.get('nrec')==1]),('multi',[x for x in reports if x.get('nrec',0)>1])]}}
 out['logs'][name]['mkdir_profile']=summarize(ns_lines,callers)
print(json.dumps(out))
'''
out={}
for host in sys.argv[2:]:
 p=subprocess.run(['ssh','-o','ConnectTimeout=6',host,'sudo -n -u efs python3 -'],input=('ROOT='+repr(root)+'\n'+Path(__file__).with_name('mkdir_profile.py').read_text()+'\n'+script).encode(),capture_output=True,check=True,timeout=20)
 out[host]=json.loads(p.stdout)
print(json.dumps(out,indent=2))
