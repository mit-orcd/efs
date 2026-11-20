#!/usr/bin/env python3
"""Mac watchdog: compact snapshots, expiring write leases, fixed checkpoints."""
import subprocess,time,json,shutil,concurrent.futures,os
from pathlib import Path
from snapshot_ring import record as record_ring
L=Path(__file__).parent
manifest=json.loads((L/'run.json').read_text())
R=manifest['remote_root']
assert R.startswith('/data1/efs/evidence/') and all(c.isalnum() or c in '/-_' for c in R)
assert len(Path(R).parts) == 5 and Path(R).name not in ('.', '..')
USAGE=(L/'store_usage.py').read_text()
def ssh(h,c,data=None):
 r=subprocess.run(['ssh','-o','ConnectTimeout=6','-o','ServerAliveInterval=5','-o','ServerAliveCountMax=1',h,c],input=data,stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=20)
 if r.returncode:raise RuntimeError(r.stderr.decode()[-200:])
 return r.stdout
REMOTE='''import json,shutil,pathlib,subprocess
r=pathlib.Path(REMOTE_ROOT)
d={"free":shutil.disk_usage(r).free,"os_free":shutil.disk_usage("/").free}
d["mem_available_kib"]=int(next(l.split()[1] for l in pathlib.Path("/proc/meminfo").read_text().splitlines() if l.startswith("MemAvailable:")))
d["store_bytes"]=store_bytes(r/"store")
for name in ("node-metrics-run.json","client-a.json","client-b.json","workload/status.json"):
 try:d[name]=json.loads((r/name).read_text())
 except Exception:pass
print(json.dumps(d))
'''
def inspect(h):
 try:return json.loads(ssh(h,'sudo -n -u efs python3 -',('REMOTE_ROOT='+repr(R)+'\n'+USAGE+'\n'+REMOTE).encode()))
 except Exception as e:return {'inspection_error':str(e)}
def write(path,d):
 tmp=path.with_suffix('.tmp');tmp.write_text(json.dumps(d));os.replace(tmp,path)
start=manifest['start'];end=manifest.get('end')
continuous=manifest.get('mode')=='continuous'
assert continuous or end is not None, 'finite run requires end'
if continuous:
 assert end is None, 'continuous run must not masquerade as a finite run'
checkpoints=[5,10,20,40]+list(range(80,1441,80)); recorded=set()
while continuous or time.time()<end+90:
 now=time.time(); free=shutil.disk_usage('/System/Volumes/Data').free
 with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool: hosts=dict(zip(['efs1','efs2','efs3'],pool.map(inspect,['efs1','efs2','efs3'])))
 allow=free>100*1024**3 and all('inspection_error' not in d and d['free']>5*1024**3 and d['os_free']>1024**3 and d['mem_available_kib']>200*1024 and d['store_bytes']<6*1024**3 for d in hosts.values())
 for h in ['efs1','efs2']:
  try:ssh(h,f'sudo -n -u efs python3 {R}/lease_writer.py {R}/lease.json',json.dumps({'valid_until':now+90,'allow_write':allow and (continuous or now<end)}).encode())
  except Exception:pass
 snap={'time':now,'elapsed':now-start,'mac_free':free,'allow_write':allow,'hosts':hosts}
 write(L/'latest.json',snap)
 if continuous:
  record_ring(L,(now-start)/60,dict(snap,source=manifest['source']))
  time.sleep(15)
  continue
 # Finite run keeps its original checkpoint names.
 minute=int((now-start)//60)
 if minute%5==0 and not (L/f'minute-{minute:04d}.json').exists():write(L/f'minute-{minute:04d}.json',snap)
 for m in checkpoints:
  if now>=start+m*60 and m not in recorded:
   write(L/f'checkpoint-{m:04d}.json',snap);recorded.add(m)
 time.sleep(15)
write(L/'monitor-complete.json',{'time':time.time(),'reason':'24h workload window ended; inspect final receipts and clean owned fixture'})
