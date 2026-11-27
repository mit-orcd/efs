"""Local syscall/error-path controls. No Linux kernel/cgroup qualification claim."""
import os,signal,tempfile,unittest,hashlib,types
from pathlib import Path
from unittest.mock import patch,Mock
from containment import PinnedRoot
from readiness import Refused
from linux_backend import LinuxCgroup,OwnedChild
class BackendTests(unittest.TestCase):
 def test_child_lookup_failure_closes_duplicate(self):
  with tempfile.TemporaryDirectory() as tmp:
   root=Path(tmp).resolve();(root/'client1').mkdir()
   with PinnedRoot(root) as pinned:
    child=os.open(root/'client1',os.O_RDONLY|os.O_DIRECTORY)
    backend=LinuxCgroup.__new__(LinuxCgroup);backend.root=pinned;backend.children={'client1':child}
    copies=[];original=os.dup
    def duplicate(fd):
     new=original(fd);copies.append(new);return new
    try:
     (root/'client1').rmdir()
     with patch('linux_backend.os.dup',side_effect=duplicate):
      with self.assertRaises(FileNotFoundError):backend._fd('client1/memory.max',os.O_RDONLY)
     for fd in copies:
      with self.assertRaises(OSError):os.fstat(fd)
     os.fstat(child) # The owned persistent handle remains open.
    finally:os.close(child)
 def test_replaced_child_refuses_open_and_closes_duplicate(self):
  with tempfile.TemporaryDirectory() as tmp:
   root=Path(tmp).resolve();(root/'client1').mkdir()
   with PinnedRoot(root) as pinned:
    child=os.open(root/'client1',os.O_RDONLY|os.O_DIRECTORY)
    backend=LinuxCgroup.__new__(LinuxCgroup);backend.root=pinned;backend.children={'client1':child}
    try:
     (root/'client1').rename(root/'old');(root/'client1').mkdir()
     with self.assertRaises(Refused):backend._fd('client1/memory.max',os.O_RDONLY)
    finally:os.close(child)
 def test_child_signal_exit_race(self):
  child=OwnedChild.__new__(OwnedChild);child.pidfd=77
  with patch.object(child,'poll',side_effect=[None,0]),patch('linux_backend.signal.pidfd_send_signal',create=True,side_effect=ProcessLookupError):
   child.signal(signal.SIGTERM)
  with patch.object(child,'poll',return_value=None),patch('linux_backend.signal.pidfd_send_signal',create=True,side_effect=ProcessLookupError):
   with self.assertRaises(Refused):child.signal(signal.SIGTERM)
 def test_no_signal_to_exited_child(self):
  child=OwnedChild.__new__(OwnedChild);child.pidfd=77
  with patch.object(child,'poll',return_value=0),patch('linux_backend.signal.pidfd_send_signal',create=True) as send:
   child.signal(signal.SIGKILL);send.assert_not_called()
 def test_stopped_child_attaches_and_binds_before_resume(self):
  self.spawn_control(False)
 def test_failed_attachment_never_resumes_child(self):
  self.spawn_control(True)
 def spawn_control(self,fail_attach):
  # Real local ELF-shaped input/pipe/descriptors; no fork, exec, kill or pidfd
  # syscall is performed. A held pipe reader stands in for the stopped child.
  with tempfile.TemporaryDirectory() as tmp:
   root=Path(tmp).resolve();binary=root/'fixture';binary.write_bytes(b'\x7fELFfixture')
   events=[];held=[];copies=[]
   api=types.SimpleNamespace(**{name:getattr(os,name) for name in dir(os)})
   def pipe():
    r,w=os.pipe();held.append(os.dup(r));return r,w
   def pidfd(pid):
    events.append('pidfd');fd=os.open(os.devnull,os.O_RDONLY);copies.append(fd);return fd
   def waitpid(pid,options):
    events.append('wait')
    return (pid,(signal.SIGSTOP<<8)|0x7f) if options&os.WUNTRACED else (pid,0)
   api.pipe=pipe;api.fork=lambda:4321;api.pidfd_open=pidfd;api.waitpid=waitpid
   api.kill=lambda pid,sig:events.append('kill')
   api.listdir=lambda path:['main'] if path=='/proc/self/task' else os.listdir(path)
   def attach(role,pid):
    events.append('attach')
    if fail_attach:raise Refused('attachment refused')
   hierarchy=Mock();hierarchy.attach_stopped.side_effect=attach
   def identity(*args):events.append('identity');return {'pid':4321,'start_ticks':7}
   log=os.open(root/'log',os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
   try:
    with PinnedRoot(root) as cwd,patch('linux_backend.sys.platform','linux'),patch('linux_backend.os',api),patch('linux_backend.process_identity',side_effect=identity),patch('linux_backend.signal.pidfd_send_signal',create=True,side_effect=lambda *args:events.append('resume')):
     args=(hierarchy,'client1',str(binary),hashlib.sha256(binary.read_bytes()).hexdigest(),[str(binary)],{},cwd,log)
     if fail_attach:
      with self.assertRaises(Refused):OwnedChild(*args)
      self.assertNotIn('identity',events);self.assertNotIn('resume',events);self.assertIn('kill',events)
     else:
      child=OwnedChild(*args)
      self.assertLess(events.index('wait'),events.index('attach'))
      self.assertLess(events.index('attach'),events.index('identity'))
      self.assertLess(events.index('identity'),events.index('resume'))
      self.assertEqual(len(os.read(held[0],65)),64)
      child.close();self.assertNotIn('kill',events)
    for fd in copies:
     with self.assertRaises(OSError):os.fstat(fd)
   finally:
    os.close(log)
    for fd in held:os.close(fd)
if __name__=='__main__':unittest.main()
