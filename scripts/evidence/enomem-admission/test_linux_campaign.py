import unittest
from unittest.mock import Mock,patch
from campaign_contract import build_plan
from linux_campaign import LinuxCampaignDriver
from readiness import Refused
class LinuxCampaignTests(unittest.TestCase):
 def fixture(self):
  p=build_plan('/private/job',[20001,20002,20003],dict(make='/usr/bin/make',cc='/usr/bin/gcc',python='/usr/bin/python3',fusermount='/usr/bin/fusermount3',supervisor='/frozen/supervisor.py',systemctl='/usr/bin/systemctl',systemd_run='/usr/bin/systemd-run'))
  d=LinuxCampaignDriver(p,'a'*32,dict(source_digest='c'*64,build_digest='d'*64,required_source_files=[],external_files={}),clock=lambda:1)
  d.owner_check=Mock();d.command=Mock(return_value='');d.children={'client1':Mock()};return p,d
 def test_normal_unmount_only_known_mount_no_lazy_fallback(self):
  p,d=self.fixture();d.children['client1'].poll.return_value=0
  d.local_mounts=Mock(side_effect=[{p['mounts'][0]:{'mount_id':9,'path':p['mounts'][0]}},{}])
  self.assertTrue(d.normal_unmount('client1',p['mounts'][0],{'mount_id':9},p['normal_unmount'][0],45))
  d.command.assert_called_once_with(['/usr/bin/fusermount3','-u',p['mounts'][0]],10)
 def test_replaced_or_unknown_partial_mount_never_unmounted(self):
  for observed in (None,{'mount_id':8}):
   p,d=self.fixture();d.local_mounts=Mock(return_value={p['mounts'][0]:{'mount_id':9}})
   with self.assertRaises(Refused):d.normal_unmount('client1',p['mounts'][0],observed,p['normal_unmount'][0],45)
   d.command.assert_not_called()
 def test_failed_unmount_does_not_fallback(self):
  p,d=self.fixture();d.local_mounts=Mock(return_value={p['mounts'][0]:{'mount_id':9}});d.command.side_effect=ValueError('busy')
  with self.assertRaises(ValueError):d.normal_unmount('client1',p['mounts'][0],{'mount_id':9},p['normal_unmount'][0],45)
  self.assertEqual(d.command.call_count,1)
 def test_no_signal_or_kill_outside_manifest_roles(self):
  p,d=self.fixture();d.stop_roles=Mock();d.fs=Mock();d.fs.children={'supervisor':1,'client1':2,'build':3};d.fs.read.return_value='populated 0\n'
  d.stop_all(45)
  d.stop_roles.assert_called_once_with(['client1'],45)
  self.assertEqual([call.args for call in d.fs.write.call_args_list],[('client1/cgroup.kill','1'),('build/cgroup.kill','1')])
 def test_failed_direct_child_stop_still_kills_owned_descendants(self):
  p,d=self.fixture();d.stop_roles=Mock(side_effect=Refused('forced child shutdown required'));d.fs=Mock()
  d.fs.children={'supervisor':1,'client1':2,'build':3};d.fs.read.return_value='populated 0\n'
  with self.assertRaisesRegex(Refused,'forced child shutdown'):d.stop_all(45)
  self.assertEqual([call.args for call in d.fs.write.call_args_list],[('client1/cgroup.kill','1'),('build/cgroup.kill','1')])
 def test_unknown_global_visibility_refuses_active_inventory(self):
  p,d=self.fixture()
  with patch('linux_campaign.inventory',return_value={'complete':True,'closure_proved':False}):self.assertFalse(d.inventory_safe())
 def test_close_preflight_releases_pinned_root(self):
  p,d=self.fixture();root=Mock();d.pinned=root;d.close_preflight();root.close.assert_called_once();self.assertIsNone(d.pinned)
 def test_broker_kernel_tasks_do_not_admit_foreign_userspace(self):
  p,d=self.fixture();d.inputs.update(inventory_socket='/run/fixed.sock',host_identity={})
  d.pinned=Mock(identity=(1,2));d.runtime_initial={'control_group':'/owned/efs-diag-'+d.nonce+'.service'}
  d.local_mounts=Mock(return_value={});identity={'pid':123,'start_ticks':1}
  row={'complete':True,'closure_proved':True,'processes':[identity],'kernel_tasks':[identity],'mounts':[]}
  with patch('privileged_inventory.request',return_value=(row,{'123':'0::/'},{})),patch('linux_campaign.os.readlink',return_value='mnt:[1]'):
   self.assertTrue(d.inventory_safe())
   row['kernel_tasks']=[]
   self.assertFalse(d.inventory_safe())
   self.assertEqual(d.inventory_failure['foreign_process'],identity)
 def test_propagated_mount_requires_same_device_and_admitted_path(self):
  p,d=self.fixture();d.inputs.update(inventory_socket='/run/fixed.sock',host_identity={})
  d.pinned=Mock(identity=(1,2));d.runtime_initial={'control_group':'/owned/unit'}
  d.local_mounts=Mock(return_value={p['mounts'][0]:dict(mount_id=9,path=p['mounts'][0],device='0:99')})
  mount=dict(namespace='mnt:[2]',mount_id='10',path=p['mounts'][0],device='0:99')
  row=dict(complete=True,closure_proved=True,processes=[],mounts=[mount])
  with patch('privileged_inventory.request',return_value=(row,{},{})),patch('linux_campaign.os.readlink',return_value='mnt:[1]'):
   self.assertTrue(d.inventory_safe())
   mount['device']='0:100';self.assertFalse(d.inventory_safe())
   mount['device']='0:99';mount['path']='/elsewhere';self.assertFalse(d.inventory_safe())
 def test_stop_workload_kills_remaining_descendants_before_unmount(self):
  p,d=self.fixture();child=Mock();child.poll.return_value=0;d.children={'workload':child}
  d.fs=Mock();d.fs.children={'workload':8};d.fs.read.side_effect=['populated 1\n','populated 0\n']
  with self.assertRaisesRegex(Refused,'forced child shutdown'):
   d.stop_roles(['workload'],45)
  d.fs.write.assert_called_once_with('workload/cgroup.kill','1')
 def test_accounting_and_inventory_consume_one_snapshot(self):
  p,d=self.fixture();d.inputs.update(inventory_socket='/run/fixed.sock',host_identity={})
  d.pinned=Mock(identity=(1,2));d.runtime_initial={'control_group':'/owned/unit'};d.local_mounts=Mock(return_value={})
  row=dict(complete=True,closure_proved=True,processes=[],mounts=[]);usage={'source':123}
  with patch('privileged_inventory.request',return_value=(row,{},usage)) as request,patch('linux_campaign.os.readlink',return_value='mnt:[1]'):
   self.assertEqual(d.accounting(),usage);self.assertTrue(d.inventory_safe());request.assert_called_once()
   self.assertIsNone(d.pending_snapshot)
if __name__=='__main__':unittest.main()
