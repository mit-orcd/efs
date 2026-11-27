"""Unprivileged local simulation of sealing; no real chown or Linux cleanup."""
import os,stat,tempfile,types,unittest,json,hashlib,time
from pathlib import Path
from unittest.mock import patch
from pinned_cleanup import cleanup_stores
from readiness import Refused
class CleanupTests(unittest.TestCase):
 def fixture(self,base):
  nonce='a'*32;root=base/('efs-enomem-'+nonce);root.mkdir();(root/'stores').mkdir();(root/'stores/node1').mkdir()
  (root/'stores/node1/payload').write_text('synthetic');(root/'evidence').mkdir();(root/'evidence/receipt').write_text('keep')
  st=root.stat();root.chmod(0o700);self.root=root
  (root/'owner.json').write_text(json.dumps({'nonce':nonce,'root':[st.st_dev,st.st_ino],'grant_digest':'b'*64}))
  return root,nonce,(st.st_dev,st.st_ino)
 def run_cleanup(self,root,nonce,identity,proof):
  # The simulator changes reported ownership only. All filesystem operations
  # still act on this test's ordinary private temporary directories.
  sealed=set();real_stat=os.fstat
  api=types.SimpleNamespace(**{n:getattr(os,n) for n in dir(os)})
  def fake_info(s):
   row=types.SimpleNamespace(**{n:getattr(s,n) for n in dir(s) if n.startswith('st_')})
   row.st_uid=0 if (s.st_dev,s.st_ino) in sealed else 1234;return row
  def fake_stat(fd):return fake_info(real_stat(fd))
  def fake_lstat(name,**kwargs):return fake_info(os.lstat(name,**kwargs))
  def seal(fd,*args):s=real_stat(fd);sealed.add((s.st_dev,s.st_ino))
  def parent_stat(path,**kwargs):
   s=os.stat(path,**kwargs);row=types.SimpleNamespace(**{n:getattr(s,n) for n in dir(s) if n.startswith('st_')})
   row.st_uid=0;row.st_mode=stat.S_IFDIR|stat.S_ISVTX|0o777;return row
  api.geteuid=lambda:0;api.fstat=fake_stat;api.fchown=seal;api.stat=parent_stat;api.lstat=fake_lstat
  def open_entry(fd,name):return os.open(name,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK,dir_fd=fd)
  with patch('pinned_cleanup.os',api):return cleanup_stores(root,nonce,1234,identity,lambda stage,fds:proof(stage),time.monotonic()+30,open_entry=open_entry)
 def proof(self,n):
  s=self.root.stat()
  return {'complete':True,'state':'RETIRED_RETAINED','nonce':n,'payload_pruned':False,'root_identity':[s.st_dev,s.st_ino],'owner_digest':hashlib.sha256((self.root/'owner.json').read_bytes()).hexdigest()}
 def test_only_synthetic_stores_deleted_after_second_proof(self):
  with tempfile.TemporaryDirectory() as tmp:
   root,n,i=self.fixture(Path(tmp).resolve());stages=[]
   def proof(stage):stages.append(stage);return self.proof(n)
   r=self.run_cleanup(root,n,i,proof)
   self.assertTrue(r['payload_pruned']);self.assertEqual(stages,['before-seal','after-seal'])
   self.assertEqual(list((root/'stores').iterdir()),[]);self.assertEqual((root/'evidence/receipt').read_text(),'keep')
 def test_failed_second_proof_retains_payload(self):
  with tempfile.TemporaryDirectory() as tmp:
   root,n,i=self.fixture(Path(tmp).resolve())
   with self.assertRaises(Refused):self.run_cleanup(root,n,i,lambda stage:self.proof(n) if stage=='before-seal' else {})
   self.assertTrue((root/'stores/node1/payload').exists())
 def test_hardlink_refused(self):
  for kind in ('hardlink',):
   with tempfile.TemporaryDirectory() as tmp:
    root,n,i=self.fixture(Path(tmp).resolve());payload=root/'stores/node1/payload'
    if kind=='symlink':(root/'stores/link').symlink_to(payload)
    else:os.link(payload,root/'stores/link')
    with self.assertRaises((OSError,Refused)):self.run_cleanup(root,n,i,lambda stage:self.proof(n))
    self.assertTrue(payload.exists())
 def test_symlink_entries_removed_without_touching_targets(self):
  with tempfile.TemporaryDirectory() as tmp:
   base=Path(tmp).resolve();root,n,i=self.fixture(base)
   outside=base/'outside';outside.mkdir();target=outside/'keep';target.write_text('untouched');before=target.stat()
   for name,dest in [('absolute',str(target)),('relative','../../outside/keep'),('directory',str(outside)),('dangling','missing'),('cycle','cycle'),('current','node1')]:
    (root/'stores'/name).symlink_to(dest)
   r=self.run_cleanup(root,n,i,lambda stage:self.proof(n))
   self.assertTrue(r['payload_pruned']);self.assertEqual(list((root/'stores').iterdir()),[])
   self.assertEqual(target.read_text(),'untouched');after=target.stat()
   self.assertEqual((before.st_ino,before.st_uid,before.st_mode),(after.st_ino,after.st_uid,after.st_mode))
 def test_failed_proof_keeps_symlinks_and_targets(self):
  with tempfile.TemporaryDirectory() as tmp:
   root,n,i=self.fixture(Path(tmp).resolve());link=root/'stores/current';link.symlink_to('node1')
   with self.assertRaises(Refused):self.run_cleanup(root,n,i,lambda stage:self.proof(n) if stage=='before-seal' else {})
   self.assertTrue(link.is_symlink());self.assertTrue((root/'stores/node1/payload').exists())
 def test_replaced_symlink_refused(self):
  with tempfile.TemporaryDirectory() as tmp:
   root,n,i=self.fixture(Path(tmp).resolve());link=root/'stores/current';link.symlink_to('node1')
   def proof(stage):
    if stage=='after-seal':
     link.rename(root/'evidence/original-link');link.symlink_to('../evidence')
    return self.proof(n)
   with self.assertRaises(Refused):self.run_cleanup(root,n,i,proof)
   self.assertTrue(link.is_symlink());self.assertEqual((root/'evidence/receipt').read_text(),'keep')
 def test_hardlinked_symlink_refused(self):
  with tempfile.TemporaryDirectory() as tmp:
   root,n,i=self.fixture(Path(tmp).resolve());link=root/'stores/link';link.symlink_to('node1')
   os.link(link,root/'stores/alias',follow_symlinks=False)
   with self.assertRaises(Refused):self.run_cleanup(root,n,i,lambda stage:self.proof(n))
   self.assertTrue(link.is_symlink());self.assertTrue((root/'stores/node1/payload').exists())
 def test_special_inode_refused(self):
  with tempfile.TemporaryDirectory() as tmp:
   root,n,i=self.fixture(Path(tmp).resolve());os.mkfifo(root/'stores/fifo')
   with self.assertRaises(Refused):self.run_cleanup(root,n,i,lambda stage:self.proof(n))
   self.assertTrue((root/'stores/node1/payload').exists())
 def test_changed_entries_after_seal_not_adopted(self):
  with tempfile.TemporaryDirectory() as tmp:
   root,n,i=self.fixture(Path(tmp).resolve())
   def proof(stage):
    if stage=='after-seal':(root/'stores/unexpected').write_text('keep unexpected')
    return self.proof(n)
   with self.assertRaises(Refused):self.run_cleanup(root,n,i,proof)
   self.assertTrue((root/'stores/unexpected').exists())
 def test_without_privilege_separation_refused(self):
  with tempfile.TemporaryDirectory() as tmp:
   root,n,i=self.fixture(Path(tmp).resolve())
   with patch('pinned_cleanup.os.geteuid',return_value=1000):
    with self.assertRaises(Refused):cleanup_stores(root,n,1000,i,lambda s:self.proof(n),time.monotonic()+30)
if __name__=='__main__':unittest.main()
