import unittest
from kernel_input_trace import parse,program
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
 def test_program_nonce_injection_refused(self):
  with self.assertRaises(Refused):program('bad')
  text=program('a'*32);self.assertIn('security_file_permission',text);self.assertIn('efs-qual-parent-'+('a'*32)+'.service',text)
if __name__=='__main__':unittest.main()
