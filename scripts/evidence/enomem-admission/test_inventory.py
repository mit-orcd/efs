import os,tempfile,unittest,shutil
from pathlib import Path
from linux_backend import inventory
class InventoryTests(unittest.TestCase):
 def fixture(self,base):
  boot=base/'sys/kernel/random';boot.mkdir(parents=True)
  (boot/'boot_id').write_text('12345678-1234-1234-1234-123456789abc')
  p=base/'100';p.mkdir();(p/'ns').mkdir();(p/'fd').mkdir()
  (p/'ns'/'pid').symlink_to('pid:[1]');(p/'ns'/'mnt').symlink_to('mnt:[2]')
  # state, parent and 20 following stat fields; field22 is starttime.
  fields=['S','1']+['0']*17+['123']+['0']*5
  (p/'stat').write_text('100 (fixture) '+' '.join(fields))
  (p/'mountinfo').write_text('1 0 0:1 / / rw - tmpfs tmpfs rw\n')
  for name in ('cwd','exe','root'):(p/name).symlink_to('/outside')
  (p/'maps').write_text('');(p/'map_files').mkdir();(p/'task').mkdir();(p/'task/100').mkdir()
  for name in ['stat','ns','fd','maps','mountinfo']:(p/'task/100'/name).symlink_to('../../'+name)
  for name in ['cwd','exe','root']:(p/'task/100'/name).symlink_to('/outside')
  return p
 def test_all_refs_and_mount_namespaces(self):
  with tempfile.TemporaryDirectory() as t:
   base=Path(t);p=self.fixture(base)
   (p/'fd'/'9').symlink_to('/owned/payload')
   (p/'mountinfo').write_text('1 0 0:1 / /owned/mount rw - fuse.efs efs rw\n')
   r=inventory('/owned',base)
   self.assertTrue(r['complete']);self.assertFalse(r['closure_proved'])
   self.assertEqual(len(r['references']),1);self.assertEqual(len(r['mounts']),1)
   self.assertEqual(r['namespace_count'],1)
   self.assertEqual(r['processes'][0]['start_ticks'],123)
   self.assertEqual(r['processes'][0]['pid_namespace'],'pid:[1]')
 def test_missing_namespace_and_bad_mountinfo_refused(self):
  with tempfile.TemporaryDirectory() as t:
   base=Path(t);p=self.fixture(base);(p/'ns'/'mnt').unlink()
   self.assertFalse(inventory('/owned',base)['complete'])
   (p/'ns'/'mnt').symlink_to('mnt:[2]');(p/'mountinfo').write_text('bad')
   self.assertFalse(inventory('/owned',base)['complete'])
 def test_hidden_proc_refused(self):
  with tempfile.TemporaryDirectory() as t:
   base=Path(t);p=self.fixture(base)
   (p/'mountinfo').write_text('1 0 0:1 / /proc rw - proc proc rw,hidepid=2\n')
   self.assertFalse(inventory('/owned',base)['complete'])
 def test_missing_user_executable_is_incomplete(self):
  with tempfile.TemporaryDirectory() as t:
   base=Path(t);p=self.fixture(base);(p/'exe').unlink();(p/'task/100/exe').unlink()
   self.assertFalse(inventory('/owned',base)['complete'])
 def test_missing_kernel_executable_is_allowed(self):
  with tempfile.TemporaryDirectory() as t:
   base=Path(t);p=self.fixture(base);(p/'exe').unlink();(p/'task/100/exe').unlink()
   text=(p/'stat').read_text();prefix,tail=text.rsplit(')',1);fields=tail.split();fields[6]=str(0x00200000)
   (p/'stat').write_text(prefix+') '+' '.join(fields))
   result=inventory('/owned',base)
   self.assertTrue(result['complete']);self.assertEqual(result['kernel_tasks'],result['processes'])
 def test_large_mountinfo_refused(self):
  with tempfile.TemporaryDirectory() as t:
   base=Path(t);p=self.fixture(base);(p/'mountinfo').write_text('x'*(1024*1024+1))
   self.assertFalse(inventory('/owned',base)['complete'])
 def test_inventory_deadline_refused(self):
  with tempfile.TemporaryDirectory() as t:
   base=Path(t);self.fixture(base);ticks=iter([0,6])
   self.assertFalse(inventory('/owned',base,clock=lambda:next(ticks))['complete'])
 def host_fixture(self,base):
  p=self.fixture(base);shutil.copytree(p,base/'1',symlinks=True)
  (base/'1/stat').write_text((base/'1/stat').read_text().replace('100 (fixture)','1 (fixture)'))
  (base/'1/task/100').rename(base/'1/task/1')
  (base/'self').symlink_to('100')
  return p,{'boot_id':'12345678-1234-1234-1234-123456789abc','pid_namespace':'pid:[1]'}
 def test_independently_expected_host_enables_snapshot_proof(self):
  with tempfile.TemporaryDirectory() as t:
   base=Path(t);p,host=self.host_fixture(base)
   result=inventory('/owned',base,expected_host=host,reference_reader=lambda p:dict(mount_id=1,device='0:1',target=os.readlink(p)))
   self.assertTrue(result['complete'],result);self.assertTrue(result['closure_proved'])
   host['pid_namespace']='pid:[999]'
   self.assertFalse(inventory('/owned',base,expected_host=host,reference_reader=lambda p:dict(mount_id=1,device='0:1',target=os.readlink(p)))['complete'])
 def test_unobserved_held_namespace_refuses_global_proof(self):
  with tempfile.TemporaryDirectory() as t:
   base=Path(t);p,host=self.host_fixture(base);(p/'fd/9').symlink_to('mnt:[999]')
   result=inventory('/owned',base,expected_host=host,reference_reader=lambda p:dict(mount_id=1,device='0:1',target=os.readlink(p)))
   self.assertFalse(result['complete']);self.assertFalse(result['closure_proved'])
 def test_detached_reference_mount_refuses_global_proof(self):
  with tempfile.TemporaryDirectory() as t:
   base=Path(t);p,host=self.host_fixture(base)
   result=inventory('/owned',base,expected_host=host,reference_reader=lambda p:dict(mount_id=999,device='0:1',target=os.readlink(p)))
   self.assertFalse(result['complete']);self.assertFalse(result['closure_proved'])
 def test_private_hidden_proc_does_not_hide_observer(self):
  with tempfile.TemporaryDirectory() as t:
   base=Path(t);p,host=self.host_fixture(base)
   (p/'ns/mnt').unlink();(p/'ns/mnt').symlink_to('mnt:[3]')
   (p/'mountinfo').write_text('2 0 0:1 / / rw - tmpfs tmpfs rw\n3 2 0:2 / /proc rw - proc proc rw,hidepid=2\n')
   (base/'self').unlink();(base/'self').symlink_to('1')
   reader=lambda p:dict(mount_id=1,device='0:1',target=os.readlink(p))
   result=inventory('/owned',base,expected_host=host,reference_reader=reader)
   self.assertTrue(result['closure_proved'],result)
   (base/'self').unlink();(base/'self').symlink_to('100')
   self.assertFalse(inventory('/owned',base,expected_host=host,reference_reader=reader)['complete'])
 def test_unknown_other_device_reference_is_not_owner_data(self):
  with tempfile.TemporaryDirectory() as t:
   base=Path(t);p,host=self.host_fixture(base)
   result=inventory('/owned',base,expected_host=host,
                    reference_reader=lambda p:dict(mount_id=999,device='0:9',target='/memfd:log (deleted)'))
   self.assertTrue(result['closure_proved'],result)
 def test_inherited_mount_alias_is_still_a_reference(self):
  with tempfile.TemporaryDirectory() as t:
   base=Path(t);p,host=self.host_fixture(base)
   (p/'ns/mnt').unlink();(p/'ns/mnt').symlink_to('mnt:[3]')
   (p/'mountinfo').write_text('2 0 0:1 / /alias rw - tmpfs tmpfs rw\n')
   (base/'self').unlink();(base/'self').symlink_to('1')
   (base/'1/fd/9').symlink_to('/alias/owned/file')
   result=inventory('/owned',base,expected_host=host,
                    reference_reader=lambda p:dict(mount_id=2,device='0:1',target=os.readlink(p)))
   self.assertTrue(result['closure_proved'],result)
   self.assertIn(dict(pid=1,kind='fd',descriptor=9),result['references'])
 def test_single_thread_zombie_has_no_live_namespace(self):
  with tempfile.TemporaryDirectory() as t:
   base=Path(t);p=self.fixture(base)
   (p/'stat').write_text((p/'stat').read_text().replace(') S ',') Z '))
   (p/'ns/mnt').unlink();(p/'task/100').is_dir()
   self.assertTrue(inventory('/owned',base)['complete'])
   (p/'task/101').mkdir()
   self.assertFalse(inventory('/owned',base)['complete'])
 def test_zombie_with_descriptors_is_refused(self):
  with tempfile.TemporaryDirectory() as t:
   base=Path(t);p=self.fixture(base)
   (p/'stat').write_text((p/'stat').read_text().replace(') S ',') Z '))
   (p/'task/100').is_dir();(p/'fd/9').symlink_to('/owned/file')
   self.assertFalse(inventory('/owned',base)['complete'])
 def add_task(self,p,tid=101):
  task=p/'task'/str(tid)
  shutil.copytree(p,task,symlinks=True,ignore=shutil.ignore_patterns('task','map_files'))
  (task/'stat').write_text((task/'stat').read_text().replace('100 (fixture)',str(tid)+' (fixture)'))
  return task
 def scan(self,base,host,reader=None):
  return inventory('/owned',base,expected_host=host,reference_reader=reader or
                   (lambda p:dict(mount_id=1,device='0:1',target=os.readlink(p))))
 def test_nonleader_descriptor_cwd_and_private_mount(self):
  with tempfile.TemporaryDirectory() as t:
   base=Path(t);p,host=self.host_fixture(base);task=self.add_task(p)
   (task/'fd/9').symlink_to('/owned/stores/live')
   (task/'cwd').unlink();(task/'cwd').symlink_to('/owned/stores')
   (task/'ns/mnt').unlink();(task/'ns/mnt').symlink_to('mnt:[77]')
   (task/'mountinfo').write_text('1 0 0:1 / / rw - tmpfs tmpfs rw\n2 1 0:2 / /owned/mount rw - fuse.efs efs rw\n')
   r=self.scan(base,host);self.assertTrue(r['complete'],r)
   self.assertIn(dict(pid=100,tid=101,kind='fd',descriptor=9),r['references'])
   self.assertIn(dict(pid=100,tid=101,kind='cwd',descriptor=None),r['references'])
   self.assertTrue(any(m['namespace']=='mnt:[77]' for m in r['mounts']))
 def test_file_mapping_without_descriptor_and_alias(self):
  for target in ['/owned/stores/live','/alias/owned/stores/live (deleted)']:
   with self.subTest(target=target),tempfile.TemporaryDirectory() as t:
    base=Path(t);p,host=self.host_fixture(base);task=self.add_task(p)
    (task/'maps').write_text('1000-2000 rw-p 00000000 00:01 42 '+target+'\n')
    (p/'maps').write_text((task/'maps').read_text())
    (p/'map_files/1000-2000').symlink_to(target)
    self.assertFalse((task/'map_files').exists())
    self.assertFalse((p/'task/100/map_files').exists())
    (task/'ns/mnt').unlink();(task/'ns/mnt').symlink_to('mnt:[77]')
    (task/'mountinfo').write_text('1 0 0:1 / /alias rw - tmpfs tmpfs rw\n')
    r=self.scan(base,host);self.assertTrue(r['complete'],r)
    self.assertIn(dict(pid=100,tid=101,kind='map_files',descriptor=None),r['references'])
 def test_zero_padded_maps_addresses_match_map_files(self):
  with tempfile.TemporaryDirectory() as t:
   base=Path(t);p=self.fixture(base)
   (p/'maps').write_text('00400000-0052c000 r-xp 00000000 00:01 42 /owned/live\n')
   (p/'map_files/400000-52c000').symlink_to('/owned/live')
   result=inventory('/owned',base)
   self.assertTrue(result['complete'],result['errors'])
   self.assertTrue(any(r['kind']=='map_files' for r in result['references']))
 def test_anonymous_heap_growth_does_not_hold_owner_file(self):
  with tempfile.TemporaryDirectory() as t:
   base=Path(t);p,host=self.host_fixture(base)
   (p/'maps').write_text('1000-2000 rw-p 00000000 00:00 0 [heap]\n')
   changed=False
   def reader(path):
    nonlocal changed
    if not changed and '100' in path.parts:
     changed=True;(base/'1/maps').write_text('3000-5000 rw-p 00000000 00:00 0 [heap]\n')
    return dict(mount_id=1,device='0:1',target=os.readlink(path))
   result=inventory('/owned',base,expected_host=host,reference_reader=reader)
   self.assertTrue(result['closure_proved'],result['errors'])
 def test_maps_missing_coverage_or_unreadable_refused(self):
  for mode in ['missing','unreadable','changed']:
   with self.subTest(mode=mode),tempfile.TemporaryDirectory() as t:
    base=Path(t);p,host=self.host_fixture(base)
    (p/'maps').write_text('1000-2000 rw-p 00000000 00:01 42 /owned/live\n')
    if mode=='unreadable':(p/'map_files').rmdir();(p/'map_files').write_text('not a directory')
    if mode=='changed':(p/'map_files/1000-2000').symlink_to('/owned/live')
    def reader(path):
     result=dict(mount_id=1,device='0:1',target=os.readlink(path))
     if mode=='changed' and path.parent.name=='map_files':(p/'maps').write_text('')
     return result
    r=self.scan(base,host,reader);self.assertFalse(r['closure_proved'],r)
 def test_task_set_and_identity_churn_refused(self):
  for mode in ['added','removed','reused','namespace']:
   with self.subTest(mode=mode),tempfile.TemporaryDirectory() as t:
    base=Path(t);p,host=self.host_fixture(base);task=self.add_task(p);changed=False
    def reader(path):
     nonlocal changed
     result=dict(mount_id=1,device='0:1',target=os.readlink(path))
     if not changed and path.parent==task:
      changed=True
      if mode=='added':self.add_task(p,102)
      elif mode=='removed':shutil.rmtree(task)
      elif mode=='reused':(task/'stat').write_text((task/'stat').read_text().replace('123','124'))
      else:(task/'ns/mnt').unlink();(task/'ns/mnt').symlink_to('mnt:[99]')
     return result
    self.assertFalse(self.scan(base,host,reader)['closure_proved'])
 def test_task_group_mapping_mismatch_refused(self):
  with tempfile.TemporaryDirectory() as t:
   base=Path(t);p,host=self.host_fixture(base);task=self.add_task(p)
   (task/'maps').write_text('1000-2000 rw-p 00000000 00:01 42 /owned/live\n')
   self.assertFalse(self.scan(base,host)['closure_proved'])
 def test_mapping_changed_after_task_scan_refused(self):
  with tempfile.TemporaryDirectory() as t:
   base=Path(t);p,host=self.host_fixture(base);changed=False
   def reader(path):
    nonlocal changed
    result=dict(mount_id=1,device='0:1',target=os.readlink(path))
    if not changed and str(path).startswith(str(p)+'/task/'):
     changed=True;(base/'1/maps').write_text('1000-2000 rw-p 00000000 00:01 42 /owned/live\n')
     (base/'1/map_files/1000-2000').symlink_to('/owned/live')
    return result
   self.assertFalse(self.scan(base,host,reader)['closure_proved'])
if __name__=='__main__':unittest.main()
