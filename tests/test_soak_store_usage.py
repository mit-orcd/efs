"""Allocated scanner regressions. Darwin uses an explicit O_PATH model only."""
import errno
import importlib.util
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('store_usage', ROOT/'scripts/soak/store_usage.py')
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)
LINUX = sys.platform == 'linux' and hasattr(os, 'O_PATH')


class StoreUsageTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='efs-store-usage-')
        self.addCleanup(self.temp.cleanup)
        self.base = Path(os.path.realpath(self.temp.name))
        self.root = self.base/'store'; self.root.mkdir()
        self.walker = {}; exec(m._WALKER, self.walker)
        self.original_open = self.walker['open_metadata']
        self.fake = {}; self.next_fake = -100
        self.fstat, self.close = os.fstat, os.close
        def native_model(parent, name):
            row = os.stat(name, dir_fd=parent, follow_symlinks=False)
            if stat.S_ISLNK(row.st_mode):
                self.next_fake -= 1; self.fake[self.next_fake] = row; return self.next_fake
            return os.open(name, os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK, dir_fd=parent)
        self.open_entry = self.original_open if LINUX else native_model
        self.walker['open_metadata'] = self.open_entry

    def scan(self, opening=None):
        self.walker['open_metadata'] = opening or self.open_entry
        # On Darwin only, symlink metadata descriptors are modeled by negative
        # handles. Directory/file descriptors and actual filesystem mutations
        # are native. This is NOT Linux O_PATH/symlink kernel proof.
        with patch.object(os, 'fstat', lambda fd: self.fake[fd] if fd in self.fake else self.fstat(fd)), \
             patch.object(os, 'close', lambda fd: self.fake.pop(fd) if fd in self.fake else self.close(fd)):
            return self.walker['allocated_bytes'](str(self.root))

    def complete(self, count=8192, root=None):
        return subprocess.CompletedProcess([], 0, json.dumps({'root':str(root or self.root),'bytes':count}), '')

    def test_all_enumerated_churn_entries_disappear_remaining_live_data_counted(self):
        kept = self.root/'kept'; kept.write_bytes(b'x'*8192)
        victims = [self.root/('retired-'+str(i)) for i in range(8)]
        for p in victims: p.write_bytes(b'y'*4096)
        removed = []
        def deleting(parent, name):
            p = self.root/name
            if p in victims and p.exists(): p.unlink(); removed.append(name)
            return self.open_entry(parent, name)
        # read before the walk: with nine entries XFS may give the directory a block that it frees once eight are gone
        held = self.root.stat().st_blocks*512
        measured = self.scan(deleting)
        self.assertEqual(len(removed), 8)
        self.assertEqual(measured, held + kept.stat().st_blocks*512)
        self.assertGreater(measured, 0)

    def test_pinned_directory_rename_does_not_hide_retained_payload(self):
        directory=self.root/'view'; directory.mkdir(); payload=directory/'kept'; payload.write_bytes(b'x'*8192)
        old_blocks=directory.stat().st_blocks*512+payload.stat().st_blocks*512
        def moving(parent, name):
            fd=self.open_entry(parent,name)
            if name=='view': directory.rename(self.base/'retired-view')
            return fd
        measured=self.scan(moving)
        self.assertEqual(measured,self.root.stat().st_blocks*512+old_blocks)

    def test_hardlinks_sparse_files_and_symlinks_match_allocated_inode_sum(self):
        kept=self.root/'kept'; kept.write_bytes(b'x'*8192)
        os.link(kept,self.root/'hardlink')
        sparse=self.root/'sparse'
        with sparse.open('wb') as f: f.truncate(7*1024**3)
        outside=self.base/'outside'; outside.mkdir(); (outside/'large').write_bytes(b'y'*65536)
        link=self.root/'link'; link.symlink_to(outside,target_is_directory=True)
        expected=sum(p.lstat().st_blocks*512 for p in (self.root,kept,sparse,link))
        self.assertEqual(self.scan(),expected)
        self.assertLess(expected,6*1024**3)
        # Compare native du allocated blocks; paths have no tabs/newlines here.
        actual=int(subprocess.check_output(['du','-sk',str(self.root)],text=True).split()[0])*1024
        self.assertEqual((expected+1023)//1024*1024,actual)

    def test_initial_absence_requires_two_lookups(self):
        victim=self.root/'gone'; victim.touch(); calls=[]
        def deleting(parent,name):
            if name=='.':return self.open_entry(parent,name)
            calls.append(name)
            if victim.exists():victim.unlink()
            return self.open_entry(parent,name)
        self.assertEqual(self.scan(deleting),self.root.stat().st_blocks*512)
        self.assertEqual([n for n in calls if n!='.'],['gone','gone'])

    def test_transient_absence_second_lookup_still_counts_live_file(self):
        p=self.root/'live';p.write_bytes(b'x'*8192);calls=[]
        def transient(parent,name):
            if name=='.':return self.open_entry(parent,name)
            calls.append(name)
            if len(calls)==1:raise FileNotFoundError(errno.ENOENT,'injected',name)
            return self.open_entry(parent,name)
        self.assertEqual(self.scan(transient),sum(x.stat().st_blocks*512 for x in (self.root,p)))
        self.assertEqual(len(calls),2)

    def test_permission_io_and_other_errors_never_publish(self):
        (self.root/'live').touch()
        for number in [errno.EACCES,errno.EIO,errno.ENOSYS,errno.ESTALE,errno.ELOOP]:
            def failed(parent,name):raise OSError(number,'injected',name)
            with self.subTest(errno=number), self.assertRaises(OSError):self.scan(failed)

    def test_root_replacement_and_missing_root_refuse(self):
        (self.root/'live').touch()
        def replacing(parent,name):
            if name=='.':return self.open_entry(parent,name)
            fd=self.open_entry(parent,name);self.root.rename(self.base/'old');self.root.mkdir();return fd
        with self.assertRaisesRegex(RuntimeError,'root changed'):self.scan(replacing)
        self.root.rmdir()
        with self.assertRaises(OSError):self.scan()

    def test_symlink_and_nondirectory_roots_refuse(self):
        self.root.rmdir();self.root.symlink_to(self.base,target_is_directory=True)
        with self.assertRaises(OSError):self.scan()
        self.root.unlink();self.root.touch()
        with self.assertRaises(OSError):self.scan()

    def test_allocated_overlimit_entry_is_not_hidden_by_churn(self):
        p=self.root/'large';p.touch();victim=self.root/'gone';victim.touch()
        big=7*1024**3
        real=self.fstat
        class Blocks:
            def __init__(self,row):self.row=row
            def __getattr__(self,name):return getattr(self.row,name)
            @property
            def st_blocks(self):return big//512
        inode=p.stat().st_ino
        def fstat(fd):
            row=real(fd)
            return Blocks(row) if row.st_ino==inode else row
        self.fstat=fstat
        def deleting(parent,name):
            if name=='gone' and victim.exists():victim.unlink()
            return self.open_entry(parent,name)
        measured=self.scan(deleting)
        self.assertGreaterEqual(measured,big)
        self.assertFalse(measured<6*1024**3)  # unchanged caller cap still rejects

    def test_directory_listing_and_reopen_errors_invalidate_entire_walk(self):
        directory=self.root/'view';directory.mkdir()
        with patch.object(os,'scandir',side_effect=OSError(errno.EIO,'injected listing error')):
            with self.assertRaises(OSError):self.scan()
        original=os.open
        def failed(path,flags,*args,**kwargs):
            if path=='.':raise OSError(errno.EACCES,'injected directory reopen error')
            return original(path,flags,*args,**kwargs)
        with patch.object(os,'open',failed):
            with self.assertRaises(OSError):self.scan()

    def test_reused_regular_and_hardlinked_inode_never_hides_allocation(self):
        first=self.root/'first';first.write_bytes(b'x'*4096)
        second=self.root/'second';second.write_bytes(b'y'*8192)
        # Model inode recycling after earlier metadata pins close. Real files
        # supply native descriptors; only identity/allocation metadata is forced.
        keys={first.stat().st_ino,second.stat().st_ino}
        actual=self.fstat
        class Reused:
            def __init__(self,row,blocks,nlink):self.row,self.blocks,self.links=row,blocks,nlink
            def __getattr__(self,name):return getattr(self.row,name)
            @property
            def st_ino(self):return 99999999
            @property
            def st_blocks(self):return self.blocks
            @property
            def st_nlink(self):return self.links
        for nlink in [1,2]:
            for first_blocks,second_blocks in [(8,32),(32,8),(32,32)]:
                counts={first.stat().st_ino:first_blocks,second.stat().st_ino:second_blocks}
                def fstat(fd):
                    row=actual(fd)
                    return Reused(row,counts[row.st_ino],nlink) if row.st_ino in keys else row
                self.fstat=fstat
                with self.subTest(nlink=nlink,blocks=(first_blocks,second_blocks)):
                    self.assertEqual(self.scan(),self.root.stat().st_blocks*512+max(counts.values())*512)
        self.fstat=actual

    def test_reused_directory_key_still_traverses_new_subtree(self):
        dirs=[self.root/'old-view',self.root/'new-view']
        for index,directory in enumerate(dirs):
            directory.mkdir();(directory/'payload').write_bytes(b'x'*(4096*(index+1)))
        keys={d.stat().st_ino for d in dirs};actual=self.fstat
        class ReusedDirectory:
            def __init__(self,row):self.row=row
            def __getattr__(self,name):return getattr(self.row,name)
            @property
            def st_ino(self):return 99999998
        def fstat(fd):
            row=actual(fd)
            return ReusedDirectory(row) if row.st_ino in keys else row
        self.fstat=fstat
        expected=self.root.stat().st_blocks*512+max(d.stat().st_blocks*512 for d in dirs)
        expected+=sum((d/'payload').stat().st_blocks*512 for d in dirs)
        self.assertEqual(self.scan(),expected)
        self.fstat=actual

    def test_worker_validates_complete_schema_and_rounds_like_du(self):
        for size in [0,1,1024,1025,7*1024**3]:
            runner=Mock(return_value=self.complete(size))
            self.assertEqual(m.store_bytes(self.root,runner),(size+1023)//1024*1024)
            self.assertEqual(runner.call_count,1)
            self.assertLessEqual(runner.call_args.kwargs['timeout'],10)
            self.assertEqual(runner.call_args.kwargs['env']['LC_ALL'],'C')
        for value in [{}, {'root':str(self.root),'bytes':True}, {'root':str(self.root),'bytes':-1},
                      {'root':'/wrong','bytes':1}, {'root':str(self.root),'bytes':1,'extra':True}]:
            with self.assertRaises(RuntimeError):
                m.store_bytes(self.root,Mock(return_value=subprocess.CompletedProcess([],0,json.dumps(value),'')))

    def test_failed_partial_and_stderr_never_accepted_or_retried(self):
        for rc,stderr in [(1,'No such file or directory'),(2,'I/O error'),(-9,''),(0,'warning')]:
            runner=Mock(return_value=subprocess.CompletedProcess([],rc,self.complete(0).stdout,stderr))
            with self.assertRaises(RuntimeError):m.store_bytes(self.root,runner)
            self.assertEqual(runner.call_count,1)
        with self.assertRaises(RuntimeError):m.store_bytes(self.root,Mock(return_value=subprocess.CompletedProcess([],0,'broken','')))

    def test_missing_symlink_and_file_roots_refuse_before_worker(self):
        paths=[self.base/'missing',self.base/'link',self.base/'file']
        paths[1].symlink_to(self.root,target_is_directory=True);paths[2].touch()
        for p in paths:
            runner=Mock()
            with self.assertRaises((OSError,RuntimeError)):m.store_bytes(p,runner)
            runner.assert_not_called()

    def test_parent_replacement_during_worker_refuses(self):
        def replace(*a,**kw):self.root.rename(self.base/'old');self.root.mkdir();return self.complete(0)
        with self.assertRaisesRegex(RuntimeError,'root changed'):m.store_bytes(self.root,replace)

    def test_ten_second_worker_and_twenty_second_total_bounds(self):
        with self.assertRaises(subprocess.TimeoutExpired):
            m.store_bytes(self.root,Mock(side_effect=subprocess.TimeoutExpired('scanner',10)))
        clock=Mock(side_effect=[0,0,20])
        with self.assertRaisesRegex(RuntimeError,'exceeded 20 seconds'):
            m.store_bytes(self.root,Mock(return_value=self.complete()),clock=clock)

    def test_native_linux_subprocess_or_explicit_unsupported_refusal(self):
        if LINUX:
            kept=self.root/'kept';kept.write_bytes(b'x'*8192)
            measured=m.store_bytes(self.root)
            expected=int(subprocess.check_output(['du','-sk',str(self.root)],text=True).split()[0])*1024
            self.assertEqual(measured,expected)
        else:
            with self.assertRaisesRegex(RuntimeError,'requires Linux O_PATH'):m.store_bytes(self.root)


if __name__=='__main__':
    print('Mode:', 'native Linux O_PATH' if LINUX else 'Darwin native filesystem + explicit O_PATH/symlink model; Linux gate NOTRUN')
    unittest.main(verbosity=2)
