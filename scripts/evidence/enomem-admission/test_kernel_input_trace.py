import unittest
from kernel_input_trace import parse,program,assess
from readiness import Refused
class KernelTraceTests(unittest.TestCase):
 def sample(self):return 'READY\nEVENT\t99\t100\t10\tEXEC\t1\t1\t/usr/bin/python3\t253\t3\t8\t1\nEVENT\t99\t100\t11\tFILE\t1\t1\tACCESS\t253\t3\t42\t7\t100\t123\t1\t253\t3\t8\t1\t4\t/etc/input\t74\nEVENT\t99\t100\t12\tEXIT\t1\t1\nDONE\n@events: 3\n@events: 0\n'
 def test_records_bind_generation_and_namespace(self):
  r=parse(self.sample());self.assertEqual(r[1]['key'],(253,3,42,7));self.assertEqual(r[1]['mntns'],100)
 def test_loss_boundaries_and_truncation_refused(self):
  for s in [self.sample().replace('@events: 3','@events: 4'),self.sample().replace('READY\n',''),self.sample().replace('DONE\n',''),self.sample().rstrip(),self.sample().replace('/etc/input','x'*512),self.sample().replace('/etc/input','relative')]:
   with self.assertRaises((Refused,ValueError)):parse(s)
 def test_observer_warnings_refuse(self):
  with self.assertRaises(Refused):parse(self.sample(),'Lost 1 events')
 def test_no_initial_exec_refused(self):
  with self.assertRaises(Refused):parse('\n'.join(line for line in self.sample().split('\n') if '\tEXEC\t' not in line).replace('@events: 3','@events: 2'))
 def test_unresolved_generation_namespace_and_coverage_refused(self):
  events=[]
  for anchor,pid in [(99,1),(98,2)]:
   events.extend([dict(kind='EXEC',anchor=anchor,cgroup=anchor,pid=pid,other=pid,path='/exe'),dict(kind='EXIT',anchor=anchor,cgroup=anchor,pid=pid,other=pid)])
  events.append(dict(kind='FILE',anchor=99,cgroup=99,pid=1,tid=1,op='MMAP',key=(253,3,42,7),mntns=100))
  bindings=[dict(inode=99,MainPID=1),dict(inode=98,MainPID=2)]
  # Real bindings require non-init PIDs.
  for event in events:
   event['pid']+=10;event['other']=event.get('other',0)+10
   if 'tid' in event:event['tid']+=10
  bindings[0]['MainPID']=11;bindings[1]['MainPID']=12
  with self.assertRaises(Refused):assess(events,bindings,{},100,[],accepted=True)
  self.assertEqual(assess(events,bindings,{},100,[])['verdict'],'DISCOVERY_ONLY')
  with self.assertRaises(Refused):assess(events,bindings,{},101,[])
  with self.assertRaises(Refused):assess(events,bindings[:1],{},100,[])
 def test_escape_and_unsupported_io_refused(self):
  for record in ('ESCAPE\t11\t11','UNSUPPORTED_IO_URING'):
   with self.assertRaises(Refused):parse(self.sample().replace('DONE',record+'\nDONE'))
 def test_old_inode_in_owner_tree_remains_external(self):
  events=[]
  for anchor,pid in [(99,11),(98,12)]:
   events.extend([dict(kind='EXEC',anchor=anchor,cgroup=anchor,pid=pid,other=pid,path='/exe'),dict(kind='EXIT',anchor=anchor,cgroup=anchor,pid=pid,other=pid)])
  events.append(dict(kind='FILE',anchor=99,cgroup=99,pid=11,tid=11,op='ACCESS',key=(253,3,42,7),mntns=100,mask=4,path='/owner/alias'))
  bindings=[dict(inode=99,MainPID=11),dict(inode=98,MainPID=12)]
  result=assess(events,bindings,{},100,['/owner'],preexisting_external=['253:3:42:7'])
  self.assertEqual(result['unresolved'],[[253,3,42,7]])
  with self.assertRaises(Refused):assess(events,bindings,{},100,['/owner'],accepted=True)
  events[-1]['pid']=55
  with self.assertRaises(Refused):assess(events,bindings,{},100,['/owner'])
 def test_fork_graph_must_reach_same_anchor_root(self):
  roots=[]
  for anchor,pid in [(99,11),(98,12)]:
   roots.extend([dict(kind='EXEC',anchor=anchor,cgroup=anchor,pid=pid,other=pid,path='/exe'),dict(kind='EXIT',anchor=anchor,cgroup=anchor,pid=pid,other=pid)])
  bindings=[dict(inode=99,MainPID=11),dict(inode=98,MainPID=12)]
  def fork(parent,child,anchor=99):return dict(kind='FORK',anchor=anchor,cgroup=anchor,pid=parent,other=child)
  def end(pid,anchor=99):return dict(kind='EXIT',anchor=anchor,cgroup=anchor,pid=pid,other=pid)
  for extra in ([fork(50,51),fork(51,50),end(50),end(51)],
                [fork(50,51),end(51)],
                [fork(11,50,98),end(50,98)],
                [fork(11,50),end(50,98)]):
   for accepted in (False,True):
    with self.assertRaises(Refused):assess(roots+extra,bindings,{},100,[],accepted=accepted,preexisting_external=[])
  # Child records can precede parent records in cross-CPU output delivery.
  valid=[end(51),fork(50,51),end(50),fork(11,50)]+roots
  self.assertEqual(assess(valid,bindings,{},100,[])['verdict'],'DISCOVERY_ONLY')
 def test_systemd_runtime_exception_is_startup_scoped(self):
  import copy
  events=[];bindings=[];executor=(253,3,8,1)
  manifest={'/executor':dict(device=[253,3],metadata=[0,8],generation=1)}
  for anchor,pid in [(99,11),(98,12)]:
   bindings.append(dict(inode=anchor,MainPID=pid))
   for ts,key in [(10,executor),(20,(253,3,9,1))]:
    events.append(dict(kind='EXEC',anchor=anchor,cgroup=anchor,pid=pid,other=pid,path='/exe',exe_key=key,timestamp=ts))
   events.append(dict(kind='EXIT',anchor=anchor,cgroup=anchor,pid=pid,other=pid,timestamp=30))
  control=dict(kind='FILE',anchor=99,cgroup=99,pid=11,tid=11,op='ACCESS',key=(0,1,42,0),mntns=100,mask=4,path='/memfd:sd-executor-state (deleted)',exe_key=executor,magic=0x01021994,nlink=0,timestamp=15)
  policy=dict(name='systemd-live-launch-control-v1',executor='/executor')
  def result(extra):return assess(events+extra,bindings,manifest,100,[],runtime_policy=policy)
  row=result([control]);self.assertEqual(len(row['trusted_runtime']),1);self.assertFalse(row['unresolved'])
  # Record order is irrelevant; kernel time bounds the startup interval.
  self.assertEqual(assess([control]+list(reversed(events)),bindings,manifest,100,[],runtime_policy=policy)['trusted_runtime'],row['trusted_runtime'])
  for change in (dict(exe_key=(253,3,9,1)),dict(mntns=101),dict(anchor=98),dict(cgroup=101),dict(timestamp=25),dict(magic=123),dict(nlink=1),dict(path='/memfd:other (deleted)')):
   bad=copy.deepcopy(control);bad.update(change)
   with self.assertRaises(Refused):result([bad])
  write=copy.deepcopy(control);write['mask']=2
  with self.assertRaises(Refused):result([control,write])
  child=copy.deepcopy(control);child.update(pid=50,tid=50)
  fork=dict(kind='FORK',anchor=99,cgroup=99,pid=11,other=50,timestamp=12)
  end=dict(kind='EXIT',anchor=99,cgroup=99,pid=50,other=50,timestamp=18)
  with self.assertRaises(Refused):result([fork,child,end])
  late=copy.deepcopy(control);late.update(timestamp=26,op='MMAP');late.pop('path');late.pop('mask')
  reexec=dict(kind='EXEC',anchor=99,cgroup=99,pid=11,other=11,path='/executor',exe_key=executor,timestamp=25)
  with self.assertRaises(Refused):result([control,reexec,late])
  with self.assertRaises(Refused):assess(events+[control],bindings,manifest,100,[])
 def test_generated_open_requires_creation_and_qualified_mount_path(self):
  import copy
  events=[]
  for anchor,pid in [(99,11),(98,12)]:
   events.extend([dict(kind='EXEC',anchor=anchor,cgroup=anchor,pid=pid,other=pid,path='/exe'),dict(kind='EXIT',anchor=anchor,cgroup=anchor,pid=pid,other=pid)])
  bindings=[dict(inode=99,MainPID=11),dict(inode=98,MainPID=12)]
  opened=dict(kind='FILE',anchor=99,cgroup=99,pid=11,tid=11,op='OPEN',key=(253,3,42,7),mntns=100,magic=0x58465342,nlink=1,mount_root_inode=128,mount_id=74,mode=1<<20,fs_path='/owner/new')
  fs=dict(device=[253,3],inode=128,mount_id=74)
  def assess_open(row,old=()):return assess(events+[row],bindings,{},100,['/owner'],preexisting_external=old,root_filesystem=fs)
  self.assertFalse(assess_open(opened)['unresolved'])
  for change in (dict(mode=0),dict(fs_path='/external/new')):
   bad=copy.deepcopy(opened);bad.update(change);self.assertTrue(assess_open(bad)['unresolved'])
  self.assertTrue(assess_open(opened,['253:3:42:7'])['unresolved'])
  for change in (dict(mount_id=75),dict(mount_root_inode=999),dict(fs_path='-'),dict(nlink=0),dict(mntns=101)):
   bad=copy.deepcopy(opened);bad.update(change)
   with self.assertRaises(Refused):assess_open(bad)
 def test_pidfs_is_reported_only_for_kernel_handle_open(self):
  events=[]
  for anchor,pid in [(99,11),(98,12)]:
   events.extend([dict(kind='EXEC',anchor=anchor,cgroup=anchor,pid=pid,other=pid,path='/exe'),dict(kind='EXIT',anchor=anchor,cgroup=anchor,pid=pid,other=pid)])
  bindings=[dict(inode=99,MainPID=11),dict(inode=98,MainPID=12)]
  opened=dict(kind='FILE',anchor=99,cgroup=99,pid=11,tid=11,op='OPEN',key=(0,5,42,0),mntns=100,magic=0x50494446)
  row=assess(events+[opened],bindings,{},100,[])
  self.assertEqual(row['trusted_runtime'][0]['category'],'kernel-process-handle');self.assertFalse(row['unresolved'])
  opened['op']='MMAP'
  with self.assertRaises(Refused):assess(events+[opened],bindings,{},100,[])
 def test_component_records_refuse_loss_truncation_and_orphans(self):
  base=self.sample();old=next(line for line in base.splitlines() if '\tFILE\t' in line)
  opened='EVENT\t99\t100\t11\tFILE\t1\t1\tOPEN\t253\t3\t42\t7\t100\t123\t1\t253\t3\t8\t1\t128\t74\t1048576\t1\t1'
  part='EVENT\t99\t100\t11\tDENTRY\t1\t1\t0\t3\tnew'
  raw=base.replace(old,part+'\n'+opened).replace('@events: 3','@events: 4')
  rows=parse(raw);self.assertEqual(next(r['fs_path'] for r in rows if r.get('op')=='OPEN'),'/new')
  for bad in (raw.replace(part+'\n','').replace('@events: 4','@events: 3'),raw.replace('\t3\tnew','\t128\tnew'),raw.replace(opened+'\n','').replace('@events: 4','@events: 3')):
   with self.assertRaises(Refused):parse(bad)
  exhausted=raw.replace('\t1048576\t1\t1','\t1048576\t0\t1')
  self.assertEqual(next(r['fs_path'] for r in parse(exhausted) if r.get('op')=='OPEN'),'-')
 def test_program_nonce_injection_refused(self):
  with self.assertRaises(Refused):program('bad')
  text=program('a'*32);self.assertIn('security_file_permission',text);self.assertIn('efs-qual-parent-'+('a'*32)+'.service',text)
if __name__=='__main__':unittest.main()
