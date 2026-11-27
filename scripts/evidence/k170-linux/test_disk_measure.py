#!/usr/bin/env python3
"""Local scanner controls; fake mount table, never a mount or remote command."""
import ctypes, errno,importlib.util,os,pathlib,subprocess,sys,tempfile,unittest
from unittest.mock import patch
P=pathlib.Path(__file__).with_name('disk_measure.py')
spec=importlib.util.spec_from_file_location('disk_measure',P);m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
BASE='1 0 8:1 / / rw - ext4 /dev/fake rw\n'
def mounted(path):
    escaped=str(path).replace('\\','\\134').replace(' ','\\040').replace('\t','\\011').replace('\n','\\012')
    return BASE+f'2 1 0:44 / {escaped} rw - fuse.efs efs rw\n'
class FakeMountFile:
    def __init__(self):self.text=BASE;self.reads=0;self.seeks=[];self.on_read=None
    def fileno(self):return 42
    def seek(self,offset):self.seeks.append(offset)
    def read(self):
        text=self.text;self.reads+=1
        if self.on_read:self.on_read()
        return text
class FakePoll:
    def __init__(self):self.event=[];self.calls=0;self.registered=None
    def register(self,fd,mask):self.registered=(fd,mask)
    def poll(self,timeout):
        assert timeout==0
        self.calls+=1;events=self.event;self.event=[]
        return events
class PollTests(unittest.TestCase):
    def setUp(self):
        self.f=FakeMountFile();self.p=FakePoll();self.r=m.PollMountReader(self.f,self.p)
    def signal(self):self.p.event=[(42,m.select.POLLPRI|m.select.POLLERR)]
    def test_no_change_does_not_reread(self):
        for _ in range(1000):self.assertEqual(self.r(),BASE)
        self.assertEqual(self.f.reads,1);self.assertEqual(self.f.seeks,[0])
        self.assertEqual(self.p.calls,1001)
        self.assertEqual(self.p.registered,(42,m.select.POLLPRI|m.select.POLLERR))
    def test_immediate_mount_change_excluded(self):
        table=m.Mounts(self.r,['/owned'])
        self.assertTrue(table.check('/owned/view'))
        self.f.text=mounted('/owned/view');self.signal()
        self.assertFalse(table.check('/owned/view/child'))
        self.assertEqual(self.f.reads,3);self.assertEqual(table.changes,1)
    def test_changes_during_initial_and_reload_reads(self):
        for initial in (True,False):
            with self.subTest(initial=initial):
                self.setUp()
                if not initial:self.r();self.signal()
                def during_read():
                    self.f.text=mounted('/owned/view');self.signal();self.f.on_read=None
                self.f.on_read=during_read
                self.assertEqual(self.r(),mounted('/owned/view'))
                self.assertEqual(self.f.reads,2 if initial else 3)
    def test_continuous_churn_fails_closed(self):
        self.f.on_read=self.signal
        result,rc=m.measure(['/owned'],self.r)
        self.assertEqual(rc,1);self.assertEqual(result['kind'],'MOUNTINFO')
        self.assertNotIn('allocated_bytes',result);self.assertEqual(self.f.reads,8)
    def test_invalid_events_and_poll_errors_fail_closed(self):
        for events in ([(42,m.select.POLLHUP)],[(42,m.select.POLLNVAL)],
                       [(42,m.select.POLLIN)],[(42,0)],[(43,m.select.POLLPRI)],
                       [(42,m.select.POLLPRI|m.select.POLLHUP)]):
            with self.subTest(events=events):
                self.setUp();self.r();self.p.event=events
                result,rc=m.measure(['/owned'],self.r)
                self.assertEqual(rc,1);self.assertEqual(result['kind'],'MOUNTINFO')
                self.assertNotIn('allocated_bytes',result)
        with patch.object(self.p,'poll',side_effect=OSError(errno.EIO,'poll failed')):
            result,rc=m.measure(['/owned'],self.r)
        self.assertEqual(rc,1);self.assertEqual(result['operation'],'poll')
        self.assertNotIn('allocated_bytes',result)
    def test_err_and_pri_individually_trigger_reload(self):
        self.r()
        for mask in (m.select.POLLPRI,m.select.POLLERR):
            self.p.event=[(42,mask)];self.r()
        self.assertEqual(self.f.reads,3)

class AbiTests(unittest.TestCase):
    def test_openat2_abi_and_errno(self):
        calls=[]
        def syscall(number,parent,name,how,size):
            values=ctypes.cast(how,ctypes.POINTER(m.OpenHow)).contents
            calls.append((number.value,parent.value,name.value,values.flags,values.mode,values.resolve,size.value))
            return 123
        flags=m.O_PATH|os.O_NOFOLLOW|getattr(os,'O_CLOEXEC',0)
        with patch.object(m.sys,'platform','linux'),patch.object(m.platform,'machine',return_value='x86_64'),patch.object(m,'_syscall',syscall):
            self.assertEqual(m.open_child(7,'entry',flags),123)
            self.assertEqual(calls,[(437,7,b'entry',flags,0,5,24)])
            for name in ('../x','..','/absolute','a/b','bad\x00name'):
                with self.assertRaises(OSError):m.open_child(7,name,flags)
            def failed(*args):ctypes.set_errno(errno.EXDEV);return -1
            with patch.object(m,'_syscall',failed):
                with self.assertRaises(OSError) as raised:m.open_child(7,'view',flags)
                self.assertEqual(raised.exception.errno,errno.EXDEV)

class Tests(unittest.TestCase):
    def setUp(self):
        # Local descriptor adapter only; real NO_XDEV is probed by parent on Linux.
        self.local_open=lambda parent,name,flags:os.open(name,flags & ~os.O_NOFOLLOW if sys.platform=='darwin' and flags&m.O_PATH else flags,dir_fd=parent)
        self.open_patch=patch.object(m,'open_child',self.local_open);self.open_patch.start();self.addCleanup(self.open_patch.stop)
        self.tmp=tempfile.TemporaryDirectory();self.base=pathlib.Path(os.path.realpath(self.tmp.name));self.root=self.base/'root';self.root.mkdir()
    def tearDown(self):self.tmp.cleanup()
    def test_kernel_exclusion_with_completely_stale_mount_table(self):
        view=self.root/'hidden-mount';view.mkdir();(view/'payload').write_text('forbidden')
        def boundary(parent,name,flags):
            if name=='hidden-mount':raise OSError(errno.EXDEV,'kernel boundary')
            return self.local_open(parent,name,flags)
        with patch.object(m,'open_child',boundary),patch.object(m.os,'stat',side_effect=AssertionError('path stat forbidden')):
            result,rc=m.measure([self.root],lambda:BASE)
        self.assertEqual(rc,0,result)
        self.assertEqual(result['kernel_excluded_mounts'],[str(view)])
        self.assertEqual(result['allocated_bytes'],self.root.stat().st_blocks*512)
    def test_mount_installed_between_metadata_and_directory_open(self):
        view=self.root/'new-mount';view.mkdir();calls=[]
        def boundary(parent,name,flags):
            if name=='new-mount':
                calls.append(flags)
                if not flags&m.O_PATH:raise OSError(errno.EXDEV,'new mount')
            return self.local_open(parent,name,flags)
        with patch.object(m,'open_child',boundary):result,rc=m.measure([self.root],lambda:BASE)
        self.assertEqual(rc,0,result);self.assertEqual(len(calls),2)
        self.assertEqual(result['kernel_excluded_mounts'],[str(view)])
    def test_openat2_unsupported_and_denied_fail_closed_even_empty(self):
        for number in (errno.ENOSYS,errno.EPERM,errno.EINVAL):
            with patch.object(m,'open_child',side_effect=OSError(number,'unsupported/denied')):
                result,rc=m.measure([self.root],lambda:BASE)
            self.assertEqual(rc,1,result);self.assertNotIn('allocated_bytes',result)
    def test_stale_exclusion_forces_full_refresh(self):
        native=self.root/'native';native.write_text('count me')
        f=FakeMountFile();f.text=mounted(native);p=FakePoll();reader=m.PollMountReader(f,p)
        table=m.Mounts(reader,[str(self.root)]);table.refresh()
        f.text=BASE # Deliberately no notification.
        self.assertTrue(table.check(str(native)))
        self.assertEqual(f.reads,2)

    def test_scoped_cache_rebuilt_only_on_change_but_reader_always_refreshed(self):
        text=BASE+''.join(f'{i+10} 1 8:2 / /unrelated/{i} rw - ext4 /dev/fake rw\n' for i in range(100))
        reads=[]
        def reader():reads.append(1);return text
        table=m.Mounts(reader,[str(self.root)])
        with patch.object(m,'parse_mountinfo',wraps=m.parse_mountinfo) as parse:
            self.assertTrue(table.check(str(self.root/'file')))
            self.assertTrue(table.check(str(self.root/'file')))
            self.assertEqual(len(reads),2);self.assertEqual(parse.call_count,1)
            self.assertEqual(table.excluded,());self.assertEqual(table.blocked_roots,())
            text=mounted(self.root/'view')
            self.assertFalse(table.check(str(self.root/'view'/'child')))
            self.assertEqual(len(reads),3);self.assertEqual(parse.call_count,2)
            self.assertEqual(len(table.excluded),1);self.assertEqual(table.changes,1)
    def test_native_matches_du_hardlinks_symlinks_sparse(self):
        (self.root/'dir').mkdir();data=self.root/'dir/data';data.write_bytes(b'x'*131072)
        os.link(data,self.root/'hardlink')
        outside=self.base/'outside';outside.write_bytes(b'y'*262144)
        (self.root/'symlink').symlink_to(outside);(self.root/'dirlink').symlink_to(self.root/'dir',target_is_directory=True)
        with (self.root/'sparse').open('wb') as f:f.seek(16*1024*1024);f.write(b'z')
        result,rc=m.measure([self.root],lambda:BASE);self.assertEqual(rc,0,result)
        if sys.platform=='darwin':
            expected=int(subprocess.check_output(['du','-skx',str(self.root)],text=True).split()[0])*1024
        else:expected=int(subprocess.check_output(['du','-sx','-B1',str(self.root)],text=True).split()[0])
        self.assertEqual(result['allocated_bytes'],expected)
        self.assertGreaterEqual(result['duplicate_inodes'],1)
        self.assertLess(result['allocated_bytes'],1024*1024)
        print('native allocated bytes equals du:',expected,flush=True)
    def test_exact_mount_never_statted_opened_or_scanned(self):
        view=self.root/'view space';view.mkdir();(view/'payload').write_bytes(b'forbidden')
        (self.root/'native').write_bytes(b'count me')
        original_stat,original_open,original_scandir=os.stat,os.open,os.scandir
        view_ino=os.stat(view).st_ino
        def guarded_stat(path,*args,**kwargs):
            if os.fspath(path)=='view space':raise AssertionError('mounted view was statted')
            return original_stat(path,*args,**kwargs)
        def guarded_open(path,*args,**kwargs):
            if os.fspath(path)=='view space':raise AssertionError('mounted view was opened')
            return original_open(path,*args,**kwargs)
        def guarded_scandir(fd):
            self.assertNotEqual(os.fstat(fd).st_ino,view_ino,'mounted view traversed')
            return original_scandir(fd)
        with patch.object(m.os,'stat',guarded_stat),patch.object(m.os,'open',guarded_open),patch.object(m.os,'scandir',guarded_scandir):
            result,rc=m.measure([self.root],lambda:mounted(view))
        self.assertEqual(rc,0,result);self.assertEqual(result['excluded_mounts'],[{'path':str(view),'fstypes':['fuse.efs']}])
        self.assertEqual(result['allocated_bytes'],self.root.stat().st_blocks*512+(self.root/'native').stat().st_blocks*512)
    def test_mount_set_refreshed_during_traversal(self):
        view=self.root/'view';view.mkdir();(view/'payload').write_bytes(b'forbidden')
        active=False;root_ino=self.root.stat().st_ino
        original_scan,original_stat=os.scandir,os.stat
        def reader():return mounted(view) if active else BASE
        def scandir(fd):
            nonlocal active
            if os.fstat(fd).st_ino==root_ino:active=True
            return original_scan(fd)
        def guarded_stat(path,*args,**kwargs):
            if os.fspath(path)=='view':raise AssertionError('new mount statted despite refresh')
            return original_stat(path,*args,**kwargs)
        with patch.object(m.os,'scandir',scandir),patch.object(m.os,'stat',guarded_stat):result,rc=m.measure([self.root],reader)
        self.assertEqual(rc,0,result);self.assertEqual(result['mountinfo_changes'],1);self.assertEqual(len(result['excluded_mounts']),1)
    def test_missing_retry_distinct_and_persistent_errors_fail(self):
        (self.root/'entry').write_text('x');original=self.local_open
        for number,expected_rc,status in [(errno.EACCES,1,'ERROR'),(errno.EIO,1,'ERROR')]:
            def injected(parent,name,flags):
                if name=='entry':raise OSError(number,os.strerror(number),str(self.root/'entry'))
                return original(parent,name,flags)
            with patch.object(m,'open_child',injected):
                for _ in range(3):
                    result,rc=m.measure([self.root],lambda:BASE)
                    self.assertEqual((rc,result['status']),(expected_rc,status),result)
                    self.assertNotIn('allocated_bytes',result);self.assertEqual(result['path'],str(self.root/'entry'))

    def test_deleted_listed_entry_confirmed_absent(self):
        entry=self.root/'entry';entry.write_bytes(b'x'*8192);calls=[]
        def deleting(parent,name,flags):
            if name=='entry':
                calls.append(flags)
                if len(calls)==1:entry.unlink()
            return self.local_open(parent,name,flags)
        with patch.object(m,'open_child',deleting):result,rc=m.measure([self.root],lambda:BASE)
        self.assertEqual(rc,0,result);self.assertEqual(len(calls),2)
        self.assertTrue(all(f&m.O_PATH and f&os.O_NOFOLLOW for f in calls))
        self.assertEqual(result['vanished_entries'],1)
        self.assertEqual(result['entry_absence_rechecks'],1)
        self.assertEqual(result['vanished_entry_samples'],[str(entry)])
        self.assertEqual(result['allocated_bytes'],self.root.stat().st_blocks*512)

    def test_entry_reappears_and_is_measured(self):
        entry=self.root/'entry';entry.write_bytes(b'x'*8192);calls=[]
        def replaced(parent,name,flags):
            if name=='entry':
                calls.append(flags)
                if len(calls)==1:
                    entry.unlink()
                    raise FileNotFoundError(errno.ENOENT,'deleted')
                entry.write_bytes(b'y'*16384)
            return self.local_open(parent,name,flags)
        with patch.object(m,'open_child',replaced):result,rc=m.measure([self.root],lambda:BASE)
        self.assertEqual(rc,0,result);self.assertEqual(len(calls),2)
        self.assertEqual(result['vanished_entries'],0);self.assertEqual(result['entry_absence_rechecks'],1)
        self.assertEqual(result['allocated_bytes'],sum(p.stat().st_blocks*512 for p in (self.root,entry)))

    def test_recheck_other_errors_are_not_absence(self):
        (self.root/'entry').write_text('x')
        for number in (errno.EACCES,errno.EIO,errno.ELOOP,errno.ENOTDIR,errno.ENOSYS):
            calls=[]
            def failed(parent,name,flags):
                if name=='entry':
                    calls.append(flags)
                    raise OSError(errno.ENOENT if len(calls)==1 else number,'injected')
                return self.local_open(parent,name,flags)
            with patch.object(m,'open_child',failed):result,rc=m.measure([self.root],lambda:BASE)
            self.assertEqual(rc,1,result);self.assertEqual(result['errno'],number)
            self.assertEqual(len(calls),2);self.assertNotIn('allocated_bytes',result)

    def test_recheck_kernel_mount_boundary_still_excluded(self):
        (self.root/'entry').write_text('x');calls=[]
        def boundary(parent,name,flags):
            if name=='entry':
                calls.append(flags)
                raise OSError(errno.ENOENT if len(calls)==1 else errno.EXDEV,'injected')
            return self.local_open(parent,name,flags)
        with patch.object(m,'open_child',boundary):result,rc=m.measure([self.root],lambda:BASE)
        self.assertEqual(rc,0,result);self.assertEqual(len(calls),2)
        self.assertEqual(result['kernel_excluded_mounts'],[str(self.root/'entry')])
        self.assertEqual(result['vanished_entries'],0)

    def test_recheck_refresh_failure_invalidates_total(self):
        (self.root/'entry').write_text('x');gone=False
        def fail(parent,name,flags):
            nonlocal gone
            if name=='entry':gone=True;raise FileNotFoundError(errno.ENOENT,'injected')
            return self.local_open(parent,name,flags)
        def reader():
            if gone:raise OSError(errno.EIO,'mountinfo unavailable')
            return BASE
        with patch.object(m,'open_child',fail):result,rc=m.measure([self.root],reader)
        self.assertEqual(rc,1,result);self.assertEqual(result['kind'],'MOUNTINFO')
        self.assertNotIn('allocated_bytes',result)

    def test_detached_parent_is_not_a_vanished_leaf(self):
        directory=self.root/'directory';directory.mkdir();entry=directory/'entry';entry.write_text('x')
        def deleting(parent,name,flags):
            if name=='entry':entry.unlink();directory.rmdir()
            return self.local_open(parent,name,flags)
        # macOS keeps a different link count on a detached directory. Model
        # Linux's zero link count locally; parent must repeat on actual Linux.
        real_fstat=os.fstat;parent_ino=directory.stat().st_ino
        def linux_fstat(fd):
            st=real_fstat(fd)
            if sys.platform!='linux' and st.st_ino==parent_ino and not directory.exists():
                from types import SimpleNamespace
                return SimpleNamespace(st_nlink=0)
            return st
        with patch.object(m,'open_child',deleting),patch.object(m.os,'fstat',linux_fstat):
            result,rc=m.measure([self.root],lambda:BASE)
        self.assertEqual(rc,75,result);self.assertEqual(result['operation'],'entry-parent')
        self.assertNotIn('allocated_bytes',result)

    def test_directory_reopen_missing_still_invalidates_total(self):
        directory=self.root/'directory';directory.mkdir()
        def deleting(parent,name,flags):
            if name=='directory' and not flags&m.O_PATH:directory.rmdir()
            return self.local_open(parent,name,flags)
        with patch.object(m,'open_child',deleting):result,rc=m.measure([self.root],lambda:BASE)
        self.assertEqual(rc,75,result);self.assertEqual(result['operation'],'openat2')
        self.assertNotIn('allocated_bytes',result)

    def test_parent_disappears_during_second_absence_check(self):
        directory=self.root/'directory';directory.mkdir();entry=directory/'entry';entry.write_text('x')
        calls=[];removed=False;real_fstat=os.fstat;parent_ino=directory.stat().st_ino
        def deleting(parent,name,flags):
            nonlocal removed
            if name=='entry':
                calls.append(flags)
                if len(calls)==1:entry.unlink()
                else:directory.rmdir();removed=True
            return self.local_open(parent,name,flags)
        def linux_fstat(fd):
            st=real_fstat(fd)
            if sys.platform!='linux' and st.st_ino==parent_ino and removed:
                from types import SimpleNamespace
                return SimpleNamespace(st_nlink=0)
            return st
        with patch.object(m,'open_child',deleting),patch.object(m.os,'fstat',linux_fstat):
            result,rc=m.measure([self.root],lambda:BASE)
        self.assertEqual(rc,75,result);self.assertEqual(len(calls),2)
        self.assertEqual(result['operation'],'entry-parent');self.assertNotIn('allocated_bytes',result)

    def test_parent_metadata_error_is_not_absence(self):
        entry=self.root/'entry';entry.write_text('x');missing=False;real_fstat=os.fstat
        def deleting(parent,name,flags):
            nonlocal missing
            if name=='entry':entry.unlink();missing=True
            return self.local_open(parent,name,flags)
        def failed_fstat(fd):
            if missing:raise OSError(errno.EIO,'parent fstat failed')
            return real_fstat(fd)
        with patch.object(m,'open_child',deleting),patch.object(m.os,'fstat',failed_fstat):
            result,rc=m.measure([self.root],lambda:BASE)
        self.assertEqual(rc,1,result);self.assertEqual(result['operation'],'fstat-entry-parent')
        self.assertNotIn('allocated_bytes',result)

    def test_mount_published_before_recheck_is_excluded_before_lookup(self):
        entry=self.root/'entry';entry.write_text('x');calls=[]
        def disappearing(parent,name,flags):
            if name=='entry':calls.append(flags);raise FileNotFoundError(errno.ENOENT,'injected')
            return self.local_open(parent,name,flags)
        with patch.object(m,'open_child',disappearing):
            result,rc=m.measure([self.root],lambda:mounted(entry) if calls else BASE)
        self.assertEqual(rc,0,result);self.assertEqual(len(calls),1)
        self.assertEqual(result['excluded_mounts'],[{'path':str(entry),'fstypes':['fuse.efs']}])
        self.assertEqual(result['vanished_entries'],0)

    def test_missing_roots_and_ancestors_still_invalid(self):
        for root in (self.root/'missing',self.base/'missing'/'child'):
            result,rc=m.measure([root],lambda:BASE)
            self.assertEqual(rc,75,result);self.assertEqual(result['operation'],'open-root')
            self.assertNotIn('allocated_bytes',result)

    def test_many_distinct_deletions_need_no_traversal_restart(self):
        for i in range(64):(self.root/f'entry-{i}').write_bytes(b'x'*4096)
        # The directory is charged before its entries are removed. Its blocks
        # may shrink during deletion; compare with the observation we charge.
        root_blocks_before=self.root.stat().st_blocks*512
        calls={}
        def deleting(parent,name,flags):
            if name.startswith('entry-'):
                calls[name]=calls.get(name,0)+1
                if calls[name]==1:(self.root/name).unlink()
            return self.local_open(parent,name,flags)
        with patch.object(m,'open_child',deleting):result,rc=m.measure([self.root],lambda:BASE)
        self.assertEqual(rc,0,result);self.assertEqual(result['vanished_entries'],64)
        self.assertEqual(result['entry_absence_rechecks'],64)
        self.assertEqual(len(result['vanished_entry_samples']),16)
        self.assertEqual(set(calls.values()),{2})
        self.assertEqual(result['allocated_bytes'],root_blocks_before)

    def test_directory_permission_and_mountinfo_failure_closed(self):
        original=os.scandir
        def denied(fd):raise PermissionError(errno.EACCES,'denied')
        with patch.object(m.os,'scandir',denied):result,rc=m.measure([self.root],lambda:BASE)
        self.assertEqual(rc,1);self.assertEqual(result['operation'],'scandir');self.assertNotIn('allocated_bytes',result)
        def missing_info():raise FileNotFoundError(errno.ENOENT,'missing mountinfo')
        result,rc=m.measure([self.root],missing_info);self.assertEqual(rc,1);self.assertEqual(result['kind'],'MOUNTINFO')
        result,rc=m.measure([self.root],lambda:'bad data');self.assertEqual(rc,1);self.assertNotIn('allocated_bytes',result)
    def test_symlink_root_refused_and_cross_root_hardlink_dedup(self):
        alias=self.base/'alias';alias.symlink_to(self.root,target_is_directory=True)
        result,rc=m.measure([alias],lambda:BASE);self.assertEqual(rc,1);self.assertNotIn('allocated_bytes',result)
        second=self.base/'second';second.mkdir();f=self.root/'file';f.write_bytes(b'x'*4096);os.link(f,second/'link')
        result,rc=m.measure([self.root,second],lambda:BASE);self.assertEqual(rc,0,result)
        expected=sum(x.stat().st_blocks*512 for x in (self.root,second,f))
        self.assertEqual(result['allocated_bytes'],expected)
    def test_fuse_root_refused_before_open(self):
        original=os.open
        def guarded(path,*args,**kwargs):raise AssertionError('FUSE-root scan attempted an open')
        with patch.object(m.os,'open',guarded):result,rc=m.measure([self.root],lambda:mounted(self.root))
        self.assertEqual(rc,1);self.assertEqual(result['kind'],'ROOT_ON_FUSE')

if __name__=='__main__':unittest.main()
