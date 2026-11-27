import unittest
from kernel_input_trace import parse,program,assess
from readiness import Refused
class KernelTraceTests(unittest.TestCase):
 def sample(self):return 'READY\nEVENT\t99\t100\tEXEC\t1\t1\t/usr/bin/python3\nEVENT\t99\t100\tFILE\t1\t1\tACCESS\t253\t3\t42\t7\t100\t4\t/etc/input\nEVENT\t99\t100\tEXIT\t1\t1\nDONE\n@events: 3\n@events: 0\n'
 def test_records_bind_generation_and_namespace(self):
  r=parse(self.sample());self.assertEqual(r[1]['key'],(253,3,42,7));self.assertEqual(r[1]['mntns'],100)
 def test_loss_boundaries_and_truncation_refused(self):
  for s in [self.sample().replace('@events: 3','@events: 4'),self.sample().replace('READY\n',''),self.sample().replace('DONE\n',''),self.sample().rstrip(),self.sample().replace('/etc/input','x'*512),self.sample().replace('/etc/input','relative')]:
   with self.assertRaises((Refused,ValueError)):parse(s)
 def test_observer_warnings_refuse(self):
  with self.assertRaises(Refused):parse(self.sample(),'Lost 1 events')
 def test_no_initial_exec_refused(self):
  with self.assertRaises(Refused):parse(self.sample().replace('EVENT\t99\t100\tEXEC\t1\t1\t/usr/bin/python3\n','').replace('@events: 3','@events: 2'))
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
 def test_program_nonce_injection_refused(self):
  with self.assertRaises(Refused):program('bad')
  text=program('a'*32);self.assertIn('security_file_permission',text);self.assertIn('efs-qual-parent-'+('a'*32)+'.service',text)
if __name__=='__main__':unittest.main()
