#!/usr/bin/env python3
"""Private TCP/FUSE lifecycle smoke; no lost-reply or release qualification claim.
Run from an exact Linux build: python3 scripts/evidence/u4/live_lifecycle.py NEW_RAW_DIR
Uses production efsd (faults off), three loopback members, free held ports,
fresh 1G-quota stores and two mounts. Requires /dev/fuse and fusermount3.
The caller must reserve the host, inventory foreign work and provide a private
TMPDIR. Logs/receipt remain outside Git. Only this cluster is stopped.
"""
from pathlib import Path
import fcntl,hashlib,json,os,re,select,subprocess,sys,tempfile,time,shutil
root=(Path(os.environ['EFS_U4_BUILD']) if 'EFS_U4_BUILD' in os.environ else Path(__file__).resolve().parents[3]).resolve()
sys.path.insert(0,str(root/'tests'))
import k33_daemons as k
if len(sys.argv)!=2:raise SystemExit(__doc__)
out=Path(sys.argv[1]).resolve()
if out.exists() or out==root or root in out.parents:raise SystemExit('new raw directory outside Git required')
out.mkdir(parents=True)
record={'harness_sha256':hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),'source_commit':os.environ.get('EFS_U4_SOURCE_COMMIT') or subprocess.check_output(['git','rev-parse','HEAD'],cwd=root,text=True).strip(),'uid':os.getuid(),'transport':'tcp','faults':False,'topology':'3 loopback members, two independent FUSE clients','quota_per_member':'1G','buffered_io':True,'binary_sha256':{n:hashlib.sha256((root/n).read_bytes()).hexdigest() for n in ['efsd','efs-fuse','efs-mgmt']}}
k.EFSD=root/'efsd'
if not k.fuse_ok():
 record.update(verdict='NOTRUN',reason='FUSE device or fusermount3 unavailable');(out/'record.json').write_text(json.dumps(record,indent=2));print('NOTRUN: FUSE device or fusermount3 unavailable');raise SystemExit(3)
env={x:v for x,v in os.environ.items() if not x.startswith('EFS_FAULT_')};env['EFS_TRANSPORT']='tcp'
work=Path(tempfile.mkdtemp(prefix='u4-l-',dir=os.environ['TMPDIR']));record['runtime_scratch']=str(work);c=k.Cluster(work,'cluster',(1,2,3),env);children=[]
try:
 assert not any(p in {17432,17433,17434,17435,27432,27433} for p in c.ports.values())
 record['ports']=c.ports
 for i in (1,2,3):c.start(i,join=None if i==1 else 1)
 c.wait_voters((1,2,3),lambda i,v:v=={0:(1,7),2:(1,7)})
 m=k.Mount(c,1,'mount');other=k.Mount(c,2,'other');d=m.path/'directory';d.mkdir();p=d/'file';p.write_bytes(b'U4 lifecycle\n')
 assert sorted(x.name for x in d.iterdir())==['file']
 os.chmod(p,0o640);assert p.stat().st_mode&0o777==0o640
 os.chown(p,os.getuid(),os.getgid());assert p.stat().st_uid==os.getuid()
 os.utime(p,ns=(1700000000000000000,1700000001000000000));assert p.stat().st_mtime_ns==1700000001000000000
 os.setxattr(p,'user.u4',b'first');assert os.getxattr(p,'user.u4')==b'first'
 os.setxattr(p,'user.u4',b'later');assert os.getxattr(p,'user.u4')==b'later';os.removexattr(p,'user.u4');assert 'user.u4' not in os.listxattr(p)
 # One tail over the three server logs; the parked lines are counted as they arrive, no polling.
 tailer=subprocess.Popen(['tail','-n','+1','-F',*[str(c.dir/('n%d.log'%i)) for i in (1,2,3)]],stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,bufsize=0);children.append(tailer)
 seen=[0,b'']
 def wait_parked(n,timeout=30):
  end=time.monotonic()+timeout*k.SLOW
  while seen[0]<n:
   left=end-time.monotonic()
   if left<=0 or not select.select([tailer.stdout],[],[],min(left,1.0))[0]:
    if left<=0:raise AssertionError('no server logged "lock wait parked" (%d wanted)'%n)
    c.check_alive();continue
   data=seen[1]+os.read(tailer.stdout.fileno(),65536);lines=data.split(b'\n');seen[1]=lines.pop()
   seen[0]+=sum(b'raft-host: lock wait parked ' in l for l in lines)
  return seen[0]
 parked_before=0
 for mode in ['flock','fcntl']:
  with p.open('r+b') as held:
   (fcntl.flock if mode=='flock' else fcntl.lockf)(held,fcntl.LOCK_EX)
   code="import fcntl,sys;f=open(sys.argv[1],'r+b');print('READY',flush=True);"+('fcntl.flock' if mode=='flock' else 'fcntl.lockf')+"(f,fcntl.LOCK_EX);print('ACQUIRED',flush=True);f.close()"
   child=subprocess.Popen([sys.executable,'-c',code,str(other.path/'directory/file')],stdout=subprocess.PIPE,stderr=subprocess.PIPE,bufsize=0,env=env);children.append(child)
   assert select.select([child.stdout],[],[],10)[0] and child.stdout.readline().strip()==b'READY'
   parked_now=wait_parked(parked_before+1) # the server's own proof that the blocking lock is queued behind the holder
   parked_before=parked_now;assert child.poll() is None and not select.select([child.stdout],[],[],0)[0],mode+' waiter acquired before release'
   (fcntl.flock if mode=='flock' else fcntl.lockf)(held,fcntl.LOCK_UN)
   stdout,stderr=child.communicate(timeout=10);assert child.returncode==0 and stdout.strip()==b'ACQUIRED',(mode,stdout,stderr)
 # HOLD keeps unlinked data available until explicit last close.
 with p.open('rb') as held:
  p.unlink();assert held.read()==b'U4 lifecycle\n';assert not p.exists()
 assert not list(d.iterdir());d.rmdir();record['verdict']='PASS'
except BaseException as error:
 record.update(verdict='FAIL',error=repr(error));raise
finally:
 for child in children:
  if child.poll() is None:child.terminate();child.communicate(timeout=10)
 mount_snapshot=list(c.mounts);daemon_snapshot=dict(c.procs);c.stop_all()
 logs=out/'cluster-logs';logs.mkdir();[shutil.copy2(p,logs/p.name) for p in c.dir.glob('*.log')]
 record['mount_exits']={str(m.path):m.p.returncode for m in mount_snapshot};record['daemon_exits']={i:p.returncode for i,p in daemon_snapshot.items()}
 record['remaining_mounts']=[str(m.path) for m in mount_snapshot if m.mounted()]
 cleanup_bad=bool(record['remaining_mounts']) or any(rc!=0 for rc in [*record['mount_exits'].values(),*record['daemon_exits'].values()])
 if cleanup_bad:record.update(verdict='FAIL',cleanup_error='mount or daemon did not stop cleanly')
 if record.get('verdict')=='PASS':shutil.rmtree(work);record['runtime_cleanup']='removed after PASS'
 (out/'record.json').write_text(json.dumps(record,indent=2)+'\n')
 assert not cleanup_bad,record.get('cleanup_error')
print('PASS: READDIR, chmod/chown, UTIMENS, XATTR, FLOCK/F_SETLKW and unlink/HOLD lifecycle')
