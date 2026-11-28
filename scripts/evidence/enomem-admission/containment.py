"""Shared local containment primitives. No command-line activation or pruning.

The parent must supply a fresh delegated cgroup and a grant/lease. These primitives
are NOT a qualified launcher: production admission and real Linux tests are gates.
No service-name discovery, broad process killing, mount adoption, or lazy unmount.
"""
import hashlib,json,os,re,stat,time
from pathlib import Path
from readiness import LIMITS,CHILDREN,Refused,check


def digest(value):
 return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(',',':'),allow_nan=False).encode()).hexdigest()


def grant_check(grant,expected,now):
 check(type(now) in (int,float) and now>=0,'invalid clock')
 check(grant.get('state')=='GRANTED_EXCLUSIVE_DIAGNOSTIC_SLOT','not an execution grant')
 check(grant.get('identity')==expected,'grant identity mismatch')
 check(grant.get('limits')==LIMITS,'grant limits mismatch')
 check(grant.get('topology')=={'nodes':3,'mounts':2,'bind':'127.0.0.1','transport':'tcp'},'grant topology mismatch')
 start,end=grant.get('not_before'),grant.get('start_not_after')
 check(type(start) in (int,float) and type(end) in (int,float) and start<=now<=end and end-start<=90,'stale grant')
 check(bool(re.fullmatch('[0-9a-f]{32}',grant.get('nonce',''))),'invalid nonce')
 return digest(grant)


def lease_check(lease,nonce,grant_digest,now):
 check(set(lease)=={'nonce','grant_digest','allow_write','valid_until'},'lease schema')
 check(lease['nonce']==nonce and lease['grant_digest']==grant_digest,'lease owner')
 end=lease['valid_until']
 check(lease['allow_write'] is True and type(end) in (int,float) and now<end<=now+90,'expired/revoked lease')


class PinnedRoot:
 """Descriptor-relative inventory and one-use claim; never deletes anything.

 Ownership is pinned through the descriptor. Path replacement is a refusal, not
 authority to follow a replacement. Cleanup intentionally retains all evidence.
 """
 def __init__(self,path):
  self.path=Path(path)
  check(self.path.is_absolute(),'root must be absolute')
  # Open each component without following links, including ancestor components.
  fd=os.open('/',os.O_RDONLY|os.O_DIRECTORY)
  try:
   for name in self.path.parts[1:]:
    check(name not in ('.','..'),'root traversal')
    child=os.open(name,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW,dir_fd=fd)
    os.close(fd);fd=child
   self.fd=fd;self.identity=self._id(os.fstat(fd))
  except BaseException:os.close(fd);raise
 def _id(self,s):return (s.st_dev,s.st_ino)
 def verify(self):
  with PinnedRoot(self.path) as other:check(other.identity==self.identity,'root replaced')
 def claim(self,nonce,grant_digest):
  check(bool(re.fullmatch('[0-9a-f]{32}',nonce)),'invalid nonce')
  fd=os.open('owner.json',os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600,dir_fd=self.fd)
  with os.fdopen(fd,'w') as f:
   json.dump({'nonce':nonce,'grant_digest':grant_digest,'root':self.identity},f);f.flush();os.fsync(f.fileno())
  self.verify()
 def inventory(self):
  """Hash every regular input, including imported helpers; refuse links/mounts.
  Allocated bytes include directories and each hardlink once. A changing tree is
  refused. This is a snapshot, so a supervisor must also guard usage continuously.
  """
  seen=set();rows={};allocated=0;logical=0;deadline=time.monotonic()+5
  def visit(fd,prefix):
   nonlocal allocated,logical
   check(time.monotonic()<deadline,'inventory deadline')
   before=os.fstat(fd);key=self._id(before)
   check(before.st_dev==self.identity[0],'cross-device tree')
   if key not in seen:allocated+=before.st_blocks*512;seen.add(key)
   for name in sorted(os.listdir(fd)):
    child=os.open(name,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK,dir_fd=fd)
    try:
     first=os.fstat(child);key=self._id(first)
     check(time.monotonic()<deadline and len(rows)<100000,'inventory bound')
     check(first.st_dev==self.identity[0],'cross-device input')
     path=prefix+name
     if stat.S_ISDIR(first.st_mode):visit(child,path+'/')
     else:
      check(stat.S_ISREG(first.st_mode) and first.st_nlink==1,'nonregular/shared input')
      logical+=first.st_size
      check(logical<=LIMITS['allocated_bytes'],'logical input bound')
      h=hashlib.sha256()
      for chunk in iter(lambda:os.read(child,1024*1024),b''):
       check(time.monotonic()<deadline,'inventory deadline');h.update(chunk)
      last=os.fstat(child)
      check((first.st_size,first.st_mtime_ns,first.st_ctime_ns)==(last.st_size,last.st_mtime_ns,last.st_ctime_ns),'input changed')
      rows[path]={'sha256':h.hexdigest(),'bytes':first.st_size,'mode':stat.S_IMODE(first.st_mode)&0o777}
      if key not in seen:allocated+=first.st_blocks*512;seen.add(key)
    finally:os.close(child)
   after=os.fstat(fd)
   check((before.st_mtime_ns,before.st_ctime_ns)==(after.st_mtime_ns,after.st_ctime_ns),'tree changed')
  visit(self.fd,'');self.verify()
  check(allocated<=LIMITS['allocated_bytes'],'allocated byte limit')
  return {'files':rows,'digest':digest(rows),'allocated_bytes':allocated}
 def close(self):os.close(self.fd)
 def __enter__(self):return self
 def __exit__(self,*args):self.close()


class Hierarchy:
 """Backend-independent cgroup-v2 setup. Adapter must hold a delegated directory.
 No unbounded child process ever starts before limit verification succeeds.
 """
 def __init__(self,fs,nonce,supervisor_precreated=False):
  check(bool(re.fullmatch('[0-9a-f]{32}',nonce)),'invalid owner')
  self.fs=fs;self.nonce=nonce;self.roles=set();self.supervisor_precreated=supervisor_precreated
 def create(self):
  self.fs.check_owner(self.nonce)
  check(self.fs.read('cgroup.procs').strip()=='','parent populated')
  available=set(self.fs.read('cgroup.controllers').split())
  check({'cpu','memory','pids'}<=available,'controllers unavailable')
  for name,value in [('memory.max',str(LIMITS['memory_bytes'])),('memory.swap.max','0'),('memory.oom.group','1'),('cpu.max','200000 100000'),('pids.max','512')]:self.fs.write(name,value)
  self.fs.write('cgroup.subtree_control','+cpu +memory +pids')
  for role,limit in CHILDREN.items():
   if role!='supervisor' or not self.supervisor_precreated:self.fs.mkdir(role)
   self.roles.add(role)
   self.fs.write(role+'/memory.max',str(limit) if limit else 'max')
   self.fs.write(role+'/memory.swap.max','0')
   self.fs.write(role+'/memory.oom.group','1')
  self.verify()
 def verify(self):
  self.fs.check_owner(self.nonce)
  for name,value in [('memory.max',str(LIMITS['memory_bytes'])),('memory.swap.max','0'),('cpu.max','200000 100000'),('pids.max','512'),('memory.oom.group','1')]:
   check(self.fs.read(name).strip()==value,'aggregate control changed: '+name)
  check(self.fs.read('cgroup.procs').strip()=='','parent contains unaccounted process')
  for role,limit in CHILDREN.items():
   check(self.fs.read(role+'/memory.max').strip()==(str(limit) if limit else 'max'),'child limit changed')
   check(self.fs.read(role+'/memory.swap.max').strip()=='0','child swap changed')
   check(self.fs.read(role+'/memory.oom.group').strip()=='1','child OOM group changed')
 def attach_stopped(self,role,pid):
  check(role in self.roles and type(pid) is int and pid>0,'unowned child')
  self.verify();self.fs.attach_stopped(role,pid)
 def kill_owned(self):
  self.fs.check_owner(self.nonce);self.fs.write('cgroup.kill','1')


def supervise(backend,clock=time.monotonic,sleep=time.sleep):
 """Lease and measurements guard build AND workload. Always attempt owned stop.
 Backend normal_unmount must be bounded and return success for BOTH mounts.
 Signals and cleanup stay in its pinned owner; uncertain closure retains all data.
 No failed workload or failed cleanup is converted to a successful campaign.
 """
 result={'verdict':'NOTRUN','closure':False,'payload_pruned':False};claimed=False
 start=clock()
 try:
  backend.preflight();backend.claim();claimed=True
  for phase in ('build','workload'):
   # Admission is checked before spawning either phase, not only afterward.
   backend.check_lease()
   check(clock()-start<LIMITS['runtime_seconds'],'campaign expiry before '+phase)
   backend.start(phase)
   while True:
    backend.check_lease();backend.measure(phase)
    check(clock()-start<LIMITS['runtime_seconds'],'campaign expiry')
    rc=backend.poll(phase)
    if rc is not None:
     check(type(rc) is int and rc==0,phase+' failed');break
    sleep(.25)
  result['verdict']='PASS'
 except BaseException as error:result.update(verdict='FAIL' if claimed else 'NOTRUN',error=str(error))
 finally:
  if claimed:
   try:
    backend.stop_workloads()
    check(backend.normal_unmount() is True,'normal unmount incomplete')
   except BaseException as error:result.update(verdict='FAIL',unmount_error=str(error))
   try:
    backend.stop_owned();proof=backend.closure()
    result['closure_receipt']=proof
    check(proof.get('complete') is True,'closure incomplete')
    result['closure']=True
   except BaseException as error:result.update(verdict='CLEANUP_BLOCKED',cleanup_error=str(error))
 return result
