"""The evidence guard retries disappearance, never other inspection failures."""
import importlib.util
from pathlib import Path
from types import SimpleNamespace
import unittest
import sys

spec = importlib.util.spec_from_file_location('inspection', Path(__file__).resolve().parents[1] / 'scripts/evidence/cgroup-budget/store_inspection.py')
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)

class Inspection(unittest.TestCase):
    def check(self, responses):
        calls = []
        def run(*args, **kwargs):
            calls.append(kwargs)
            return SimpleNamespace(**responses.pop(0))
        result = module.inspect_store('/owned/run', run=run, clock=lambda: 0, mount_reader=lambda: '')
        self.assertTrue(all(x['timeout'] <= 4 for x in calls))
        return result, len(calls)

    def test_batch_requires_all_exact_counts_and_shared_deadline(self):
        for output,ok in [('{"/a":2,"/a/b":1}',True),('{"/a":2}',False),('{"/a":true,"/a/b":1}',False),('{"/a":2,"/other":1}',False),('invalid',False)]:
            calls=[]
            def run(args,**kwargs):
                calls.append((args,kwargs));return SimpleNamespace(returncode=0,stdout=output,stderr='')
            result=module.inspect_stores(['/a','/a/b'],run=run,clock=lambda:0,mount_reader=lambda:'')
            self.assertEqual(result['ok'],ok);self.assertEqual(len(calls),1);self.assertEqual(calls[0][1]['timeout'],4)
        ticks=iter([0,1,5])
        with self.assertRaises(TimeoutError):module.inspect_stores(['/a'],run=run,clock=lambda:next(ticks),mount_reader=lambda:'')
    @unittest.skipUnless(sys.platform == 'linux','collector requires Linux')
    def test_batch_matches_individual_pinned_walks(self):
        import os,tempfile
        with tempfile.TemporaryDirectory(prefix='efs-batch-') as tmp:
            root=Path(tmp);(root/'a').mkdir();(root/'b').mkdir();(root/'a'/'file').write_bytes(b'x'*8192)
            os.link(root/'a'/'file',root/'b'/'link');(root/'symlink').symlink_to(root/'a')
            paths=[str(root/'a'),str(root/'b'),str(root)]
            expected={p:module.allocated_bytes(p) for p in paths}
            self.assertEqual(module.walk_many(paths),expected)
            result=module.inspect_stores(paths);self.assertTrue(result['ok']);self.assertEqual(result['bytes'],expected)
    def test_disappearing_then_success(self):
        r,n = self.check([self.error(), dict(returncode=0, stdout='70385664\t/owned/run\n', stderr='')])
        self.assertTrue(r['ok']); self.assertEqual(n, 2); self.assertEqual(r['bytes'], 70385664)

    @staticmethod
    def error(message="inspection: cannot access '/owned/run/control.stop': No such file or directory\n"):
        return dict(returncode=1, stdout='1\t/owned/run\n', stderr=message)

    def test_persistent_disappearance_refused(self):
        r,n = self.check([self.error() for _ in range(3)])
        self.assertFalse(r['ok']); self.assertEqual(n, 3)

    def test_other_errors_refused(self):
        for msg in ["inspection: cannot access '/owned/run/a': Permission denied\n", "inspection: cannot access '/foreign/a': No such file or directory\n", "inspection: cannot access '/owned/run/../a': No such file or directory\n", '']:
            r,n = self.check([self.error(msg)]); self.assertFalse(r['ok']); self.assertEqual(n, 1)

    def test_large_size_not_hidden(self):
        r,n = self.check([dict(returncode=0, stdout='6442450944\t/owned/run\n', stderr='')])
        self.assertTrue(r['ok']); self.assertEqual(r['bytes'], 6*1024**3)

    def test_total_deadline(self):
        ticks = iter([0, 1, 5])
        with self.assertRaises(TimeoutError):
            module.inspect_store('/owned/run', run=lambda *a, **k: SimpleNamespace(**self.error()), clock=lambda: next(ticks), mount_reader=lambda: '')

    def test_bad_success_output_refused(self):
        r,n = self.check([dict(returncode=0, stdout='garbage', stderr='')]); self.assertFalse(r['ok'])

    def test_mount_roots_passed_to_worker(self):
        text = '42 1 0:9 / /owned/run/mnt rw - fuse.efs-fuse efs rw\n'
        calls = []
        def run(args, **kwargs):
            calls.append(args)
            return SimpleNamespace(returncode=0, stdout='42\t/owned/run\n', stderr='')
        r = module.inspect_store('/owned/run', run=run, clock=lambda: 0, mount_reader=lambda: text)
        self.assertTrue(r['ok']); self.assertEqual(r['bytes'], 42)
        self.assertEqual(calls[0][-1], '/owned/run/mnt')
        self.assertEqual(r['attempts'][0]['excluded_mounts'], ['/owned/run/mnt'])

    def test_mount_change_does_not_invalidate_kernel_bounded_walk(self):
        text = '42 1 0:9 / /owned/run/mnt rw - fuse.efs-fuse efs rw\n'
        rows = iter(['', text, text, text])
        r = module.inspect_store('/owned/run', run=lambda *a, **k: SimpleNamespace(returncode=0, stdout='42\t/owned/run\n', stderr=''), clock=lambda: 0, mount_reader=lambda: next(rows))
        self.assertTrue(r['ok']); self.assertEqual(len(r['attempts']), 1)

    def test_mount_parse_fail_closed(self):
        for text in ['garbage', '42 1 0:9 / /owned/run rw - fuse.efs-fuse efs rw']:
            with self.assertRaises(ValueError): module.mounted_children('/owned/run', text)
        self.assertEqual(module.mounted_children('/owned/run', '42 1 0:9 / /owned/run-other/mnt rw - fuse.efs-fuse efs rw'), [])

    @unittest.skipUnless(sys.platform == "linux", "collector requires Linux openat2")
    def test_real_walk_matches_blocks_and_refuses_mount_before_stat(self):
        import os, tempfile
        from unittest.mock import patch
        with tempfile.TemporaryDirectory(prefix='efs-inspection-') as root:
            base = Path(root); (base/'store').mkdir(); (base/'store'/'data').write_bytes(b'a'*8192)
            os.link(base/'store'/'data', base/'hard')
            (base/'link').symlink_to(base/'store')
            (base/'mnt').mkdir(); (base/'mnt'/'payload').write_bytes(b'x'*8192)
            expected = sum(p.lstat().st_blocks*512 for p in [base,base/'store',base/'store'/'data',base/'link'])
            real_open = module.open_local_entry
            def guarded_open(fd, name):
                if name == 'mnt': raise OSError(module.errno.EXDEV, 'mount crossing')
                return real_open(fd, name)
            with patch.object(module, 'open_local_entry', side_effect=guarded_open):
                self.assertEqual(module.allocated_bytes(root, [str(base/'mnt')]), expected)

    @unittest.skipUnless(sys.platform == "linux", "collector requires Linux openat2")
    def test_removed_entry_is_recorded_but_other_files_count(self):
        import os, tempfile
        from unittest.mock import patch
        with tempfile.TemporaryDirectory(prefix='efs-inspection-') as root:
            base=Path(root); (base/'stable').write_bytes(b'x'*8192); (base/'gone').write_bytes(b'y'*8192)
            real_open=module.open_local_entry
            def disappearing(fd,name):
                if name=='gone':
                    (base/'gone').unlink()
                    raise FileNotFoundError(2,'gone',name)
                return real_open(fd,name)
            removals={'count':0,'examples':[]}
            with patch.object(module,'open_local_entry',side_effect=disappearing):
                count=module.allocated_bytes(root,[],removals)
            self.assertEqual(count,sum(p.lstat().st_blocks*512 for p in [base,base/'stable']))
            self.assertEqual(removals,{'count':1,'examples':[str(base/'gone')]})

    @unittest.skipUnless(sys.platform == "linux", "collector requires Linux openat2")
    def test_inaccessible_entry_and_missing_root_refuse(self):
        import tempfile
        from unittest.mock import patch
        with tempfile.TemporaryDirectory(prefix='efs-inspection-') as root:
            (Path(root)/'denied').touch()
            with patch.object(module,'open_local_entry',side_effect=PermissionError(13,'denied')):
                with self.assertRaises(PermissionError): module.allocated_bytes(root,[])
        with self.assertRaises(FileNotFoundError): module.allocated_bytes(root,[])

    @unittest.skipUnless(sys.platform == "linux", "collector requires Linux openat2")
    def test_real_kernel_mount_crossing_refused(self):
        import os, errno
        fd=os.open('/', os.O_RDONLY | os.O_DIRECTORY)
        try:
            with self.assertRaises(OSError) as caught: module.open_local_entry(fd, 'proc')
            self.assertEqual(caught.exception.errno, errno.EXDEV)
        finally: os.close(fd)

    @unittest.skipUnless(sys.platform == "linux", "collector requires Linux openat2")
    def test_stale_exclusion_does_not_hide_unmounted_data(self):
        import tempfile
        with tempfile.TemporaryDirectory(prefix='efs-inspection-') as root:
            base=Path(root); (base/'mnt').mkdir(); (base/'mnt'/'payload').write_bytes(b'x'*8192)
            expected=sum(p.lstat().st_blocks*512 for p in [base,base/'mnt',base/'mnt'/'payload'])
            self.assertEqual(module.allocated_bytes(root,[str(base/'mnt')]),expected)

if __name__ == '__main__': unittest.main()
