import copy,os,tempfile,unittest
from pathlib import Path
from containment import *
class FS:
 def __init__(self):self.rows={'cgroup.procs':'','cgroup.controllers':'cpu memory pids'};self.owner='a'*32;self.kills=0
 def check_owner(self,n):check(n==self.owner,'owner replaced')
 def read(self,n):return self.rows[n]
 def write(self,n,v):self.rows[n]=v;self.kills+=n=='cgroup.kill'
 def mkdir(self,n):check(n not in self.rows,'exists');self.rows[n]=''
 def attach_stopped(self,r,p):self.rows[r+'/cgroup.procs']=str(p)
class Backend:
 def __init__(self,fail=None):self.fail=fail;self.calls=[]
 def act(self,n):
  self.calls.append(n)
  if self.fail==n:raise Refused(n)
 def preflight(self):self.act('preflight')
 def claim(self):self.act('claim')
 def start(self,p):self.act('start '+p)
 def check_lease(self):self.act('lease')
 def measure(self,p):self.act('measure '+p)
 def poll(self,p):self.act('poll '+p);return 0
 def stop_workloads(self):self.act('stop workloads')
 def normal_unmount(self):self.act('unmount');return True
 def stop_owned(self):self.act('stop owned')
 def closure(self):self.act('closure');return {'complete':True}
class Controls(unittest.TestCase):
 def test_hierarchy(self):
  fs=FS();h=Hierarchy(fs,'a'*32);h.create()
  self.assertEqual(set(h.roles),set(CHILDREN));self.assertEqual(fs.rows['memory.max'],str(3*1024**3))
  for role,limit in CHILDREN.items():self.assertEqual(fs.rows[role+'/memory.max'],str(limit) if limit else 'max')
  h.attach_stopped('client2',123)
  fs.rows['client2/memory.max']='999'
  with self.assertRaises(Refused):h.verify()
  fs.owner='b'*32
  with self.assertRaises(Refused):h.kill_owned()
  self.assertEqual(fs.kills,0)
 def test_lease_and_grant(self):
  g=dict(state='GRANTED_EXCLUSIVE_DIAGNOSTIC_SLOT',identity={'toolset':'hash'},limits=LIMITS,topology={'nodes':3,'mounts':2,'bind':'127.0.0.1','transport':'tcp'},not_before=10,start_not_after=30,nonce='a'*32)
  dg=grant_check(g,g['identity'],20)
  lease=dict(nonce=g['nonce'],grant_digest=dg,allow_write=True,valid_until=40)
  lease_check(lease,g['nonce'],dg,20)
  for key,val in [('allow_write',False),('valid_until',20),('valid_until',111),('grant_digest','x')]:
   bad=dict(lease);bad[key]=val
   with self.assertRaises(Refused):lease_check(bad,g['nonce'],dg,20)
  for key,val in [('state','HELD_PENDING_READINESS'),('start_not_after',19),('limits',dict(LIMITS,memory_bytes=2*1024**3))]:
   bad=dict(g);bad[key]=val
   with self.assertRaises(Refused):grant_check(bad,g['identity'],20)
 def test_pinned_inputs(self):
  with tempfile.TemporaryDirectory() as t:
   p=Path(t).resolve()/'root';p.mkdir();(p/'helper.py').write_text('a')
   with PinnedRoot(p) as root:
    root.claim('a'*32,'b'*64);first=root.inventory()
    with self.assertRaises(FileExistsError):root.claim('a'*32,'b'*64)
    (p/'helper.py').write_text('b');self.assertNotEqual(first['digest'],root.inventory()['digest'])
    (p/'alias').symlink_to(p/'helper.py')
    with self.assertRaises(OSError):root.inventory()
    (p/'alias').unlink();p.rename(Path(t)/'old');p.mkdir()
    with self.assertRaises(Refused):root.verify()
    self.assertTrue((Path(t)/'old'/'helper.py').exists())
 def test_lifecycle_failure_cleanup(self):
  for failure in [None,'preflight','start build','lease','measure build','poll build','start workload','measure workload','poll workload','stop workloads','unmount','stop owned','closure']:
   b=Backend(failure);r=supervise(b)
   self.assertEqual(r['verdict']=='PASS',failure is None,(failure,r))
   self.assertFalse(r['payload_pruned'])
   if failure!='preflight':self.assertIn('stop owned',b.calls)
   if failure in ('lease','measure build','poll build'):self.assertNotIn('start workload',b.calls)
 def test_expiry_includes_build(self):
  b=Backend();ticks=iter([0,1201]);r=supervise(b,clock=lambda:next(ticks))
  self.assertEqual(r['verdict'],'FAIL');self.assertNotIn('start workload',b.calls)
 def test_revoked_initial_lease_never_starts_build(self):
  b=Backend('lease');r=supervise(b)
  self.assertEqual(r['verdict'],'FAIL');self.assertNotIn('start build',b.calls)
  self.assertIn('stop owned',b.calls)
 def test_lease_expires_between_build_and_workload(self):
  b=Backend();calls=0
  def lease():
   nonlocal calls
   calls+=1;b.calls.append('lease')
   if calls==3:raise Refused('revoked after build')
  b.check_lease=lease;r=supervise(b)
  self.assertEqual(r['verdict'],'FAIL');self.assertIn('poll build',b.calls)
  self.assertNotIn('start workload',b.calls);self.assertTrue(r['closure'])
if __name__=='__main__':unittest.main()
