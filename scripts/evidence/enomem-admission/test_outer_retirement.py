import os,tempfile,unittest,hashlib,types
from unittest.mock import patch
from pathlib import Path
from outer_retirement import parse_unit,cgroup_members,observer_descriptors,collect
from containment import PinnedRoot
from readiness import Refused
class OuterTests(unittest.TestCase):
 def test_unit_properties_not_adopted(self):
  before={'unit':'owned.service','invocation':'a'*32,'control_group':'/owned'}
  text='Id=owned.service\nInvocationID='+'a'*32+'\nControlGroup=\nMainPID=0\nActiveState=inactive\n'
  self.assertEqual(parse_unit(text,before)['main_pid'],0)
  for changed in (text.replace('MainPID=0','MainPID=1'),text.replace('inactive','active'),text.replace('a'*32,'b'*32),text+'MainPID=0\n'):
   with self.assertRaises(Refused):parse_unit(changed,before)
 def test_recursive_descendant_processes_not_hidden(self):
  with tempfile.TemporaryDirectory() as tmp:
   root=Path(tmp);(root/'cgroup.procs').write_text('');(root/'child').mkdir();(root/'child/cgroup.procs').write_text('123\n')
   self.assertEqual(cgroup_members(root),{'':[],'/child':[123]})
   (root/'link').symlink_to(root/'child')
   with self.assertRaises(Refused):cgroup_members(root)
 def test_absent_cgroup_recorded_empty(self):
  with tempfile.TemporaryDirectory() as tmp:self.assertEqual(cgroup_members(Path(tmp)/'absent'),{'':[]})
 def test_only_pinned_directory_observer_handles_exempted(self):
  with tempfile.TemporaryDirectory() as tmp:
   root=Path(tmp).resolve();(root/'file').write_text('data')
   with PinnedRoot(root) as pinned:
    fd=os.open(root/'file',os.O_RDONLY)
    try:
     self.assertEqual(observer_descriptors(pinned,[pinned.fd]),{pinned.fd})
     with self.assertRaises(Refused):observer_descriptors(pinned,[fd])
    finally:os.close(fd)
 def test_nonleader_same_fd_number_never_exempted(self):
  from test_retirement import RetirementTests
  before,_,_,nonce=RetirementTests().fixture()
  with tempfile.TemporaryDirectory() as tmp:
   root=Path(tmp).resolve();(root/'owner.json').write_text('{}');st=root.stat()
   plan={'root':str(root),'tools':{'systemctl':'unused'}}
   text='Id='+before['unit']+'\nInvocationID='+before['invocation']+'\nControlGroup='+before['control_group']+'\nMainPID=0\nActiveState=inactive\n'
   run=lambda *a,**k:types.SimpleNamespace(stdout=text)
   for tid in [None,os.getpid()+1]:
    ref=dict(pid=os.getpid(),kind='fd',descriptor=9)
    if tid is not None:ref['tid']=tid
    scan=lambda *a,**k:dict(complete=True,closure_proved=True,mounts=[],references=[ref])
    with patch('outer_retirement.observer_descriptors',return_value={9}):
     args=(plan,before,nonce,hashlib.sha256(b'{}').hexdigest(),[st.st_dev,st.st_ino],{},lambda:0,lambda:True)
     kwargs=dict(run=run,scan=scan,cgroup_root=root/'missing')
     if tid is None:self.assertTrue(collect(*args,**kwargs)['complete'])
     else:
      with self.assertRaises(Refused):collect(*args,**kwargs)
if __name__=='__main__':unittest.main()
