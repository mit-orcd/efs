import os,tempfile,unittest
from pathlib import Path
from external_inputs import identity,freeze,verify,parse_traces,interpreter,accept
from readiness import Refused

class ExternalInputTests(unittest.TestCase):
 def test_mutation_restored_bytes_and_mtime_refused(self):
  with tempfile.TemporaryDirectory() as tmp:
   p=Path(tmp)/'input';p.write_text('before');rows=freeze([p]);st=p.stat()
   p.write_text('after!');p.write_text('before');os.utime(p,ns=(st.st_atime_ns,st.st_mtime_ns))
   with self.assertRaises(Refused):verify(rows)
 def test_replacement_and_symlink_change_refused(self):
  for replace in (True,False):
   with self.subTest(replace=replace),tempfile.TemporaryDirectory() as tmp:
    p=Path(tmp)/'input';p.write_text('same');link=Path(tmp)/'link';link.symlink_to(p);rows=freeze([link])
    if replace:p.unlink();p.write_text('same')
    else:link.unlink();link.symlink_to('./input')
    with self.assertRaises(Refused):verify(rows)
 def test_hash_checks_clock_between_chunks(self):
  from unittest.mock import patch
  with tempfile.TemporaryDirectory() as tmp:
   p=Path(tmp)/'input';p.write_bytes(b'x'*(2*1024*1024))
   reads=[];original=os.read
   def read(fd,size):
    result=original(fd,size);reads.append(len(result));return result
   def clock():
    if reads:raise Refused('test deadline')
   with patch('external_inputs.os.read',side_effect=read):
    with self.assertRaisesRegex(Refused,'test deadline'):identity(p,clock=clock)
   self.assertEqual(reads,[1024*1024])
 def test_unchanged(self):
  with tempfile.TemporaryDirectory() as tmp:
   p=Path(tmp)/'input';p.write_text('same');verify(freeze([p]))
 def parse(self,text,others=None,proved=True):
  with tempfile.TemporaryDirectory() as tmp:
   files={}
   for pid,body in {1:text,**(others or {})}.items():
    p=Path(tmp)/str(pid);p.write_text(body);files[pid]=p
   return parse_traces(files,[1],['/owned'],proved)
 def valid(self):return 'execve("/usr/bin/python3", ["python3"], 0x1 /* 2 vars */) = 0\n+++ exited with 0 +++\n'
 def test_startup_open_relative_dirfd_mapping_and_transfer(self):
  text=self.valid().replace('+++ exited', 'openat(3</usr/lib>, "libc.so", O_RDONLY) = 4</usr/lib/libc.so>\nrecvmsg(5<UNIX:[1]>, {msg_control=[{cmsg_type=SCM_RIGHTS, cmsg_data=[6</etc/input>]}]}, 0) = 1\nmmap(NULL, 4096, PROT_READ, MAP_PRIVATE, 4</usr/lib/libc.so>, 0) = 0x1000\n+++ exited')
  row=self.parse(text);self.assertEqual(row['paths'],['/etc/input','/usr/bin/python3','/usr/lib/libc.so'])
 def test_missing_root_exec_exit_and_provenance_refused(self):
  for text in [self.valid().split('\n',1)[1],self.valid().split('+++')[0],self.valid().rstrip()]:
   with self.assertRaises(Refused):self.parse(text)
  with self.assertRaises(Refused):self.parse(self.valid(),proved=False)
 def test_missing_child_or_extra_trace_refused(self):
  with self.assertRaises(Refused):self.parse(self.valid().replace('+++ exited','clone(child_stack=NULL, flags=SIGCHLD) = 2\n+++ exited'))
  with self.assertRaises(Refused):self.parse(self.valid(),{2:'+++ exited with 0 +++\n'})
 def test_unfinished_resumed_fork(self):
  text=self.valid().replace('+++ exited','clone(child_stack=NULL, flags=SIGCHLD <unfinished ...>\n<... clone resumed>) = 2\n+++ exited')
  self.parse(text,{2:'+++ exited with 0 +++\n'})
 def test_unresolved_truncated_namespace_uring_refused(self):
  for line in ['openat(3, "foo", O_RDONLY) = 4','mmap(NULL, 4, PROT_READ, MAP_PRIVATE, 4, 0) = 0x10','recvmsg(3, {...}, 0) = 1','setns(4, 0) = 0','io_uring_setup(4, {}) = -1 ENOSYS (not supported)']:
   with self.subTest(line=line),self.assertRaises(Refused):self.parse(self.valid().replace('+++ exited',line+'\n+++ exited'))
 def test_deleted_external_refused_owned_mapping_allowed(self):
  for path,allowed in [('/etc/input (deleted)',False),('/owned/file (deleted)',True)]:
   text=self.valid().replace('+++ exited',f'mmap(NULL, 4, PROT_READ, MAP_PRIVATE, 4<{path}>, 0) = 0x10\n+++ exited')
   if allowed:self.parse(text)
   else:
    with self.assertRaises(Refused):self.parse(text)
 def test_failed_probes_retained(self):
  row=self.parse(self.valid().replace('+++ exited','openat(AT_FDCWD, "/missing", O_RDONLY) = -1 ENOENT (No such file)\n+++ exited'))
  self.assertEqual(len(row['probes']),1)
 def test_review_counterexamples_refused_or_counted(self):
  for line in ['recvmsg(5<UNIX:[1]>, {msg_control=[{cmsg_type=SCM_RIGHTS, cmsg_data=[6]}]}, 0) = 1',
               'recvmsg(5<UNIX:[1]>, {msg_flags=MSG_CTRUNC}, 0) = 1',
               'clone(child_stack=NULL, flags=CLONE_NEWNS|SIGCHLD) = 2']:
   with self.subTest(line=line),self.assertRaises(Refused):self.parse(self.valid().replace('+++ exited',line+'\n+++ exited'),{2:'+++ exited with 0 +++\n'} if line.startswith('clone') else None)
  for path in ('/run/external-config','/dev/shm/external-input'):
   result=self.parse(self.valid().replace('+++ exited',f'openat(AT_FDCWD, "{path}", O_RDONLY) = 4<{path}>\n+++ exited'))
   self.assertIn(path,result['paths'])
 def test_new_observed_input_refused(self):
  with tempfile.TemporaryDirectory() as tmp:
   p=Path(tmp)/'input';p.write_text('same');rows=freeze([p])
   self.assertEqual(accept(rows,{'paths':[str(p)]})['verdict'],'PASS')
   with self.assertRaises(Refused):accept(rows,{'paths':[str(p),'/new/input']})
 def test_shebang(self):
  with tempfile.TemporaryDirectory() as tmp:
   p=Path(tmp)/'script';p.write_text('#!/usr/bin/python3\npass\n');self.assertEqual(interpreter(p),'/usr/bin/python3')

class CensusTests(unittest.TestCase):
 def test_directory_enumeration_error_refuses(self):
  from unittest.mock import patch
  from external_inputs import inode_catalog
  def failed_walk(root,followlinks,onerror):
   onerror(PermissionError('directory unreadable'))
   return iter(())
  with tempfile.TemporaryDirectory() as root, patch('external_inputs.sys.platform','linux'), patch('external_inputs.os.walk',failed_walk):
   with self.assertRaises(PermissionError):inode_catalog(root)
 def test_empty_census_reports_exact_scope(self):
  from unittest.mock import patch
  from external_inputs import inode_catalog
  with tempfile.TemporaryDirectory() as root, patch('external_inputs.sys.platform','linux'), patch('external_inputs.os.walk',return_value=iter(())):
   row=inode_catalog(root)
   self.assertTrue(row['complete']);self.assertEqual(row['root'],root)
   self.assertEqual(row['files'],{});self.assertEqual(row['excluded'],[])
if __name__=='__main__':unittest.main()
