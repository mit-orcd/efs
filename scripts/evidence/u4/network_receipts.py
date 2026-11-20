#!/usr/bin/env python3
"""Actual private TCP receipt/restart control, controlled caller-proof loss.
Usage: python3 scripts/evidence/u4/network_receipts.py NEW_RAW_DIRECTORY
The caller must reserve/inventory the host. EFS_U4_BUILD may name the exact
Linux build; EFS_U4_NETWORK_SOURCE may name this script's committed C driver.
EFS_U4_SOURCE_COMMIT names the commit when the build tree is a git archive.
EFS_U4_ABRUPT=1 replaces the clean stop of the three stores by SIGKILL (abrupt loss of every
replica at once, loopback); the verdict then needs exit -9 for each. No packet-loss, FUSE or
reply-cut qualification is inferred.
"""
from pathlib import Path
import hashlib,json,os,select,signal,subprocess,sys,time,tempfile,shutil
root=(Path(os.environ['EFS_U4_BUILD']) if 'EFS_U4_BUILD' in os.environ else Path(__file__).resolve().parents[3]).resolve()
sys.path.insert(0,str(root/'tests'))
import k33_daemons as k
if len(sys.argv)!=2:raise SystemExit(__doc__)
out=Path(sys.argv[1]).resolve()
if out.exists() or out==root or root in out.parents:raise SystemExit('new raw directory outside Git required')
out.mkdir(parents=True);source=Path(os.environ.get('EFS_U4_NETWORK_SOURCE',Path(__file__).with_suffix('.c')))
record={'source_commit':os.environ.get('EFS_U4_SOURCE_COMMIT') or subprocess.check_output(['git','rev-parse','HEAD'],cwd=root,text=True).strip(),'driver_sha256':hashlib.sha256(source.read_bytes()).hexdigest(),'harness_sha256':hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),'uid':os.getuid(),'transport':'tcp','faults':False,'topology':'three private loopback members, one retained library client','quota_per_member':'1G','proof_loss':'controlled callback after actual network receipt; unseen first submit modeled by callback','restart':'SIGKILL then start of all three replica stores' if os.environ.get('EFS_U4_ABRUPT') else 'clean stop/start of all three replica stores','start_epoch':time.time()}
cmd=['cc','-O2','-g','-std=gnu11','-D_GNU_SOURCE','-I'+str(root/'include'),'-I'+str(root/'src/client'),'-I'+str(root/'src/common'),str(source),str(root/'libefs.a'),'-lpthread','-lm','-ldl','-libverbs','-o',str(out/'driver')];record['compile']=cmd
with (out/'build.log').open('w') as log:record['build_exit']=subprocess.run(cmd,stdout=log,stderr=subprocess.STDOUT).returncode
if record['build_exit']:
 record['verdict']='FAIL';(out/'record.json').write_text(json.dumps(record,indent=2));raise SystemExit(1)
record['binary_sha256']=hashlib.sha256((out/'driver').read_bytes()).hexdigest();record['daemon_sha256']=hashlib.sha256((root/'efsd').read_bytes()).hexdigest()
env={x:v for x,v in os.environ.items() if not x.startswith('EFS_FAULT_')};env['EFS_TRANSPORT']='tcp';k.EFSD=root/'efsd';work=Path(tempfile.mkdtemp(prefix='u4-n-',dir=os.environ['TMPDIR']));record['runtime_scratch']=str(work);c=k.Cluster(work,'cluster',(1,2,3),env);child=None;abrupt=bool(os.environ.get('EFS_U4_ABRUPT'))
try:
 assert not any(p in {17432,17433,17434,17435,27432,27433} for p in c.ports.values());record['ports']=c.ports
 for i in (1,2,3):c.start(i,join=None if i==1 else 1)
 c.wait_voters((1,2,3),lambda i,v:v=={0:(1,7),2:(1,7)})
 with (out/'driver.stderr').open('w') as err:
  child=subprocess.Popen([str(out/'driver'),c.ep(1)],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=err,env=env,bufsize=0)
  boundary=time.monotonic()+30;prefix=bytearray()
  while True:
   remaining=boundary-time.monotonic();assert remaining>0 and select.select([child.stdout],[],[],remaining)[0],'driver did not reach durable-grant boundary'
   line=child.stdout.readline();assert line,'driver exited before durable-grant boundary';prefix.extend(line)
   if line==b'RESTART\n':break
  (out/'driver.stdout').write_bytes(prefix)
  record['restart_stop_exits']={}
  for i in (1,2,3):
   stopped=c.procs[i]
   if abrupt:c.expect_exit(i);c.stop(i,signal.SIGKILL)
   else:c.stop(i)
   record['restart_stop_exits'][i]=stopped.returncode;assert stopped.returncode==(-signal.SIGKILL if abrupt else 0),('replica stop',i,stopped.returncode)
  for i in (1,2,3):c.start(i,join=None if i==1 else 1)
  c.wait_voters((1,2,3),lambda i,v:v=={0:(1,7),2:(1,7)})
  if abrupt:
   for i in (1,2,3):c.wait_log(i,r'recovery: verified',timeout=60) # an unclean store must finish recovery before the final stop is clean
  stdout,_=child.communicate(input=b'CONTINUE\n',timeout=30)
  with (out/'driver.stdout').open('ab') as log:log.write(stdout)
  record['run_exit']=child.returncode;assert not child.returncode,(out/'driver.stderr').read_text()[-3000:]
 record['verdict']='PASS'
except BaseException as error:
 record.update(verdict='FAIL',error=repr(error));raise
finally:
 if child is not None and child.poll() is None:child.terminate();child.communicate(timeout=10)
 daemon_snapshot=dict(c.procs);c.stop_all();logs=out/'cluster-logs';logs.mkdir();[shutil.copy2(p,logs/p.name) for p in c.dir.glob('*.log')];record['end_epoch']=time.time()
 record['daemon_exits']={i:p.returncode for i,p in daemon_snapshot.items()};cleanup_bad=any(rc!=0 for rc in record['daemon_exits'].values())
 if cleanup_bad:record.update(verdict='FAIL',cleanup_error='replica did not stop cleanly')
 if record.get('verdict')=='PASS':shutil.rmtree(work);record['runtime_cleanup']='removed after PASS'
 (out/'record.json').write_text(json.dumps(record,indent=2)+'\n')
 assert not cleanup_bad,record.get('cleanup_error')
print('PASS: actual TCP receipt/restart control; caller proof loss modeled, packet loss excluded')
