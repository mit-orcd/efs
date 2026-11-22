#!/usr/bin/env python3
"""Run the canonical complete Linux command catalogue in one owned bounded fixture.
Usage: python3 combined-full.py NINE_HEX_SOURCE; requires the matching immutable
export, ownership marker and renewed lease. All raw output stays on fcstor013.
"""
import json,os,subprocess,threading,time,shutil,sys,re
from pathlib import Path
from store_inspection import inspect_store
revision=sys.argv[1]
assert len(revision)==9 and all(c in "0123456789abcdef" for c in revision)
R=Path('/tmp/efs-four-timeouts-20261122'); O=Path.home()/('efs-artifacts/four-timeouts-20261122/full-'+revision); O.mkdir()
S=R/('qualification-'+revision); T=R/('i-tmp-'+revision); T.mkdir()
unit='efs-four-timeouts-20261122-full-'+revision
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
   receipt=inspect_store(T)
   (O/'last-store-inspection.json').write_text(json.dumps(receipt))
   assert receipt['ok'],'store inspection failed: '+json.dumps(receipt)
   assert receipt['bytes']<6*1024**3,'store bound'
  except Exception as e:
   faults.append(repr(e));(O/'guard-failure.json').write_text(json.dumps(faults))
   subprocess.run(['systemctl','--user','stop',unit],timeout=50)
   return
env=['EFS_BUILD_JOBS=2','EFS_TEST_JOBS=8','EFS_TEST_TARGET=test-all','EFS_FUSE_PREFIX='+str(R/'fuse-prefix'),'TMPDIR='+str(T),'EFS_GIT_ID='+revision,'EFS_GIT_BRANCH=isolated-cgroup-budget','EFS_GIT_DESCRIBE='+revision+'-isolated']
cmd=['systemd-run','--user','--wait','--pipe','--unit='+unit,'-p','Type=exec','-p','RuntimeMaxSec=1200','-p','MemoryMax=2G','-p','CPUQuota=200%','-p','KillMode=control-group','-p','TimeoutStopSec=45','--working-directory='+str(S)]+['--setenv='+x for x in env]+['bash','scripts/make_test_summary.sh']
t=threading.Thread(target=guard,daemon=True);t.start();started=time.time()
with (O/'test-all.log').open('xb') as log:
 p=subprocess.run(cmd,stdout=log,stderr=subprocess.STDOUT,timeout=1260)
stop.set();t.join(10)
res={'source':revision,'command':cmd,'exit':p.returncode,'seconds':time.time()-started,'guard_failures':faults,'status':'PASS' if p.returncode==0 and not faults else 'FAIL_OR_INCOMPLETE'}
for name in ('summary.txt','progress.txt','timings.tsv','cmds.txt','build.log','enum.log'):
 if (S/name).exists(): shutil.copy2(S/name,O/name)
res['summary']=(O/'summary.txt').read_text() if (O/'summary.txt').exists() else None
res['mounts']=[x for x in Path('/proc/self/mountinfo').read_text().splitlines() if str(T) in x]
first=res['summary'].splitlines()[0] if res['summary'] else ''
res['catalogue_complete']=bool(re.match(r'^TOTAL [1-9][0-9]* FAIL 0 NOTRUN [0-9]+ STATUS (PASS|COMPLETE) ',first))
if res['mounts'] or not res['catalogue_complete']: res['status']='FAIL_OR_INCOMPLETE'
(O/'result.json').write_text(json.dumps(res,indent=2));print(json.dumps(res),flush=True)
