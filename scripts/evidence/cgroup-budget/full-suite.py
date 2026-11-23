import json,os,subprocess,threading,time,shutil
from pathlib import Path
R=Path('/tmp/efs-four-timeouts-20261122'); O=Path.home()/'efs-artifacts/four-timeouts-20261122/full-a4a43451b'; O.mkdir()
S=R/'qualification-a4a43451b'; T=R/'qualification-tmp-a4a43451b'; T.mkdir()
unit='efs-four-timeouts-20261122-full-a4a43451b'
assert (Path(str(R)+'.lock')/'owner').read_text().strip()=='four-timeouts-20261122-5a0'
assert subprocess.run(['systemctl','--user','show',unit,'-p','LoadState','--value'],capture_output=True,text=True).stdout.strip()=='not-found'
stop=threading.Event(); faults=[]
def guard():
 while not stop.wait(2):
  try:
   lease=json.loads((R/'lease.json').read_text())
   assert lease['allow_write'] and lease['valid_until']>time.time(),'lease'
   assert shutil.disk_usage(R).free>5*1024**3 and shutil.disk_usage('/').free>1024**3,'disk floor'
   m=dict(x.split(':',1) for x in Path('/proc/meminfo').read_text().splitlines())
   assert int(m['MemAvailable'].split()[0])>204800,'memory floor'
   p=subprocess.run(['du','-sx','-B1',str(T)],capture_output=True,text=True,timeout=4)
   (O/'last-store-inspection.json').write_text(json.dumps({'rc':p.returncode,'stdout':p.stdout,'stderr':p.stderr}))
   assert not p.returncode,'inspection rc='+str(p.returncode)
   assert int(p.stdout.split()[0])<6*1024**3,'store bound'
  except Exception as e:
   faults.append(repr(e));(O/'guard-failure.json').write_text(json.dumps(faults))
   subprocess.run(['systemctl','--user','stop',unit],timeout=50)
   return
env=['EFS_FUSE_PREFIX='+str(R/'fuse-prefix'),'TMPDIR='+str(T),'EFS_GIT_ID=a4a43451b','EFS_GIT_BRANCH=isolated-cgroup-budget','EFS_GIT_DESCRIBE=a4a43451b-isolated']
cmd=['systemd-run','--user','--wait','--pipe','--unit='+unit,'-p','Type=exec','-p','RuntimeMaxSec=1200','-p','MemoryMax=2G','-p','CPUQuota=200%','-p','KillMode=control-group','-p','TimeoutStopSec=45','--working-directory='+str(S)]+['--setenv='+x for x in env]+['make','test-all']
t=threading.Thread(target=guard,daemon=True);t.start();started=time.time()
with (O/'test-all.log').open('xb') as log:
 p=subprocess.run(cmd,stdout=log,stderr=subprocess.STDOUT,timeout=1260)
stop.set();t.join(10)
res={'source':'a4a43451b','command':cmd,'exit':p.returncode,'seconds':time.time()-started,'guard_failures':faults,'status':'PASS' if p.returncode==0 and not faults else 'FAIL_OR_INCOMPLETE'}
res['mounts']=[x for x in Path('/proc/self/mountinfo').read_text().splitlines() if str(T) in x]
(O/'result.json').write_text(json.dumps(res,indent=2));print(json.dumps(res),flush=True)
