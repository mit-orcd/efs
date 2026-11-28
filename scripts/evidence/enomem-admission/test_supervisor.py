import unittest
from unittest.mock import patch
from campaign_contract import build_plan,build_peer_plan
from supervisor import review
from readiness import Refused
class SupervisorTests(unittest.TestCase):
 def manifest(self):
  tools=dict(make='/usr/bin/make',cc='/usr/bin/gcc',python='/usr/bin/python3',fusermount='/usr/bin/fusermount3',supervisor='/frozen/supervisor.py',systemctl='/usr/bin/systemctl',systemd_run='/usr/bin/systemd-run')
  return {'plan':build_plan('/private/job',[20001,20002,20003],tools),'grant':{'nonce':'a'*32},'inputs':{}}
 def test_review_does_not_execute_anything(self):
  with patch('subprocess.run') as run,patch('subprocess.Popen') as popen:
   row=review(self.manifest());self.assertFalse(row['execution_enabled']);run.assert_not_called();popen.assert_not_called()
 def test_peer_fixture_requires_explicit_mode_and_fixed_plan(self):
  m=self.manifest();p=m['plan'];m['plan']=build_peer_plan(p['root'],p['ports'],p['tools'])
  with self.assertRaises(Refused):review(m)
  m['inputs']['qualification_trace']={'campaign_mode':'peer-fixture'}
  self.assertFalse(review(m)['execution_enabled'])
  m['plan']['workload'].append('--anything')
  with self.assertRaises(Refused):review(m)
 def test_nonfixed_command_or_extra_manifest_field_refused(self):
  m=self.manifest();m['plan']['normal_unmount'][0].insert(1,'-z')
  with self.assertRaises(Refused):review(m)
  m=self.manifest();m['extra']=True
  with self.assertRaises(Refused):review(m)
if __name__=='__main__':unittest.main()
