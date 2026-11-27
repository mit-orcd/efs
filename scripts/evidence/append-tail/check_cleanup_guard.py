#!/usr/bin/env python3
"""Linux controls for cleanup-only coordination; run in bounded containment."""
import fcntl
import json
import os
from pathlib import Path
import select
import shutil
import signal
import subprocess
import sys
import tempfile
import unittest

HERE=Path(__file__).resolve().parent
TREE=HERE.parents[2]
SCANNER=HERE.parent/'k170-linux/disk_measure.py'

class Controls(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(prefix='cleanup-control-')
        self.addCleanup(self.tmp.cleanup);self.root=Path(self.tmp.name)
        self.lock=self.root/'lock';self.fd=os.open(self.lock,os.O_CREAT|os.O_EXCL|os.O_RDWR,0o600)
        self.addCleanup(os.close,self.fd);self.st=os.fstat(self.fd)
        observer=HERE/'cleanup'
        if os.environ.get('QUAL_GUARD_MUTANT')=='no-lock':
            observer=self.root/'mutant';observer.mkdir()
            source=(HERE/'cleanup/sitecustomize.py').read_text()
            assert source.count('_flock(fd, fcntl.LOCK_SH)')==1
            (observer/'sitecustomize.py').write_text(source.replace('_flock(fd, fcntl.LOCK_SH)','None # mutation: no exclusion'))
        self.env=dict(os.environ,PYTHONPATH=str(observer),QUAL_DISK_ROOT=str(self.root),
                      QUAL_DISK_LOCK=str(self.lock),QUAL_DISK_DEV=str(self.st.st_dev),QUAL_DISK_INO=str(self.st.st_ino))
        self.work=self.root/'work';self.work.mkdir()
        (self.work/'dir').mkdir();(self.work/'a').write_bytes(b'x')

    def start(self,args,**kw):
        p=subprocess.Popen(args,stdout=subprocess.PIPE,stderr=subprocess.PIPE,bufsize=0,start_new_session=True,**kw)
        def close():
            if p.poll() is None:os.killpg(p.pid,signal.SIGKILL)
            p.communicate(timeout=5)
        self.addCleanup(close);return p

    def python(self,code,*args,**kw):
        return self.start([sys.executable,'-c',code,*map(str,args)],env=self.env,**kw)

    def remover(self):
        p=self.python("import os,sys;os.write(1,b'READY\\n');os.rmdir(sys.argv[1]);print('DONE',flush=True)",self.work/'dir')
        self.assertTrue(select.select([p.stdout],[],[],5)[0]);self.assertEqual(p.stdout.readline(),b'READY\n')
        return p

    def locked_command(self,script=SCANNER):
        return [sys.executable,str(HERE/'locked_scan.py'),str(self.lock),str(self.st.st_dev),str(self.st.st_ino),str(script),str(self.work)]

    def test_directory_removal_waits(self):
        fcntl.flock(self.fd,fcntl.LOCK_EX);p=self.remover()
        self.assertFalse(select.select([p.stdout],[],[],0.1)[0]);self.assertTrue((self.work/'dir').exists())
        fcntl.flock(self.fd,fcntl.LOCK_UN);out,err=p.communicate(timeout=5)
        self.assertEqual(p.returncode,0,err);self.assertEqual(out,b'DONE\n')

    def test_pathlib_and_legacy_accessor_preserve_call_signature(self):
        # Python <=3.10 stores os.rmdir on an accessor class. A Python function
        # becomes a bound method there, unlike the original builtin.
        other=self.work/'other';other.mkdir()
        code="""import os,pathlib,sys
class Accessor:
 rmdir=os.rmdir
pathlib.Path(sys.argv[1]).rmdir()
Accessor().rmdir(sys.argv[2])
"""
        p=self.python(code,self.work/'dir',other)
        _,err=p.communicate(timeout=5)
        self.assertEqual(p.returncode,0,err)
        self.assertFalse((self.work/'dir').exists());self.assertFalse(other.exists())

    def test_file_operations_and_cleared_environment(self):
        fcntl.flock(self.fd,fcntl.LOCK_EX)
        p=self.python("import os,sys;os.environ.clear();os.rename(sys.argv[1],sys.argv[2]);os.unlink(sys.argv[2]);print('DONE',flush=True)",self.work/'a',self.work/'b')
        out,err=p.communicate(timeout=3);self.assertEqual(p.returncode,0,err);self.assertEqual(out,b'DONE\n')
        fcntl.flock(self.fd,fcntl.LOCK_UN)
        p=self.python("import os,sys;os.environ.clear();os.rmdir(sys.argv[1])",self.work/'dir')
        _,err=p.communicate(timeout=3);self.assertEqual(p.returncode,0,err)

    def test_mount_crossing_does_not_wait(self):
        (self.root/'proc').symlink_to('/proc',target_is_directory=True)
        fcntl.flock(self.fd,fcntl.LOCK_EX)
        p=self.python("import os,sys,errno\ntry:os.rmdir(sys.argv[1])\nexcept OSError as e:assert e.errno==errno.ENOENT\nelse:raise AssertionError('unexpected removal')",self.root/'proc/self/efs-qualification-does-not-exist')
        _,err=p.communicate(timeout=3);self.assertEqual(p.returncode,0,err)
        fcntl.flock(self.fd,fcntl.LOCK_UN)

    def test_lock_replacement_fails_closed(self):
        self.lock.rename(self.root/'old');self.lock.write_bytes(b'');self.lock.chmod(0o600)
        p=self.remover();p.communicate(timeout=3);self.assertEqual(p.returncode,125);self.assertTrue((self.work/'dir').exists())

    def test_symlink_lock_fails_closed(self):
        self.lock.rename(self.root/'old');self.lock.symlink_to(self.root/'old')
        p=self.remover();p.communicate(timeout=3);self.assertEqual(p.returncode,125)

    def test_incomplete_configuration_fails_closed(self):
        self.env.pop('QUAL_DISK_INO');p=self.python("raise AssertionError('must not start')")
        p.communicate(timeout=3);self.assertEqual(p.returncode,125)

    def test_scanner_admission_consumes_deadline(self):
        fcntl.flock(self.fd,fcntl.LOCK_SH);p=self.start(self.locked_command())
        with self.assertRaises(subprocess.TimeoutExpired):p.communicate(timeout=.2)
        p.kill();out,_=p.communicate(timeout=3);self.assertNotIn(b'allocated_bytes',out)
        fcntl.flock(self.fd,fcntl.LOCK_UN)

    def test_exec_keeps_lock_until_scanner_dies(self):
        hold=self.root/'hold.py';hold.write_text("import os;os.write(1,b'READY\\n');os.read(0,1)")
        p=self.start(self.locked_command(hold),stdin=subprocess.PIPE)
        self.assertEqual(p.stdout.readline(),b'READY\n');q=self.remover()
        self.assertFalse(select.select([q.stdout],[],[],.1)[0])
        p.kill();p.communicate(timeout=3);_,err=q.communicate(timeout=3);self.assertEqual(q.returncode,0,err)

    def test_fork_has_no_inherited_mutex_or_lock(self):
        code="""import os,sys,threading,time,signal
thread=threading.Thread(target=os.rmdir,args=(sys.argv[1],));thread.start();time.sleep(.1)
os.write(1,b'F');child=os.fork()
if not child:signal.pause();os._exit(0)
thread.join();os.write(1,b'K');os.read(0,1);os.kill(child,signal.SIGKILL);os.waitpid(child,0)
"""
        fcntl.flock(self.fd,fcntl.LOCK_EX);p=self.python(code,self.work/'dir',stdin=subprocess.PIPE)
        self.assertEqual(p.stdout.read(1),b'F');self.assertFalse(select.select([p.stdout],[],[],.1)[0])
        fcntl.flock(self.fd,fcntl.LOCK_UN);self.assertEqual(p.stdout.read(1),b'K')
        fcntl.flock(self.fd,fcntl.LOCK_EX|fcntl.LOCK_NB);fcntl.flock(self.fd,fcntl.LOCK_UN)
        p.stdin.write(b'X');p.stdin.flush();_,err=p.communicate(timeout=3);self.assertEqual(p.returncode,0,err)

    def test_c_cleanup_native_and_asan(self):
        source=self.root/'c.c'
        source.write_text('#define _GNU_SOURCE\n#define _XOPEN_SOURCE 700\n#include "'+str(TREE/'tests/test_tmpdir.h')+'"\nint main(int argc,char **argv){char p[1024],x;snprintf(p,sizeof p,"%s/c-XXXXXX",argv[1]);if(!efs_test_mkdtemp(p))return 2;unsetenv("QUAL_DISK_LOCK");puts(p);fflush(stdout);if(read(0,&x,1)!=1)return 3;return 0;}\n')
        for mode,flags in [('native',[]),('asan',['-fsanitize=address,undefined'])]:
            exe=self.root/mode
            subprocess.run(['cc',*flags,str(source),'-o',str(exe)],check=True,timeout=30)
            fcntl.flock(self.fd,fcntl.LOCK_EX)
            p=self.start([str(exe),str(self.work)],env=self.env,stdin=subprocess.PIPE)
            directory=Path(p.stdout.readline().decode().strip());self.assertTrue(directory.is_dir())
            p.stdin.write(b'X');p.stdin.flush()
            with self.assertRaises(subprocess.TimeoutExpired):p.communicate(timeout=.1)
            self.assertTrue(directory.exists());fcntl.flock(self.fd,fcntl.LOCK_UN)
            _,err=p.communicate(timeout=5);self.assertEqual(p.returncode,0,err);self.assertFalse(directory.exists())

    def test_real_openat2_scan_during_recursive_cleanup(self):
        for i in range(64):
            d=self.work/str(i);d.mkdir();(d/'payload').write_bytes(b'x'*8192)
        ready=self.root/'ready';go=self.root/'go';os.mkfifo(ready);os.mkfifo(go)
        paused=self.root/'paused.py'
        paused.write_text("""import importlib.util,os,sys
spec=importlib.util.spec_from_file_location('disk',sys.argv[2]);m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
old=m.open_child;seen=False
ready_path=sys.argv[3];go_path=sys.argv[4];root=sys.argv[1]
def hook(parent,name,flags):
 global seen
 if name=='0' and flags & os.O_DIRECTORY and not seen:
  seen=True
  with open(ready_path,'w') as f:f.write('ready')
  with open(go_path) as f:f.read()
 return old(parent,name,flags)
m.open_child=hook
sys.argv=[sys.argv[2],root]
raise SystemExit(m.main())
""")
        p=self.start(self.locked_command(paused)+[str(SCANNER),str(ready),str(go)])
        rd=os.open(ready,os.O_RDONLY|os.O_NONBLOCK);self.addCleanup(os.close,rd)
        self.assertTrue(select.select([rd],[],[],5)[0]);self.assertEqual(os.read(rd,20),b'ready')
        cleaner=self.python('import shutil,sys;shutil.rmtree(sys.argv[1])',self.work)
        with self.assertRaises(subprocess.TimeoutExpired):cleaner.communicate(timeout=.1)
        with go.open('w') as f:f.write('go')
        out,err=p.communicate(timeout=15);self.assertEqual(p.returncode,0,err);self.assertEqual(json.loads(out)['status'],'OK')
        _,err=cleaner.communicate(timeout=5);self.assertEqual(cleaner.returncode,0,err)

if __name__=='__main__':
    if sys.platform!='linux':raise SystemExit('NOTRUN: Linux required')
    unittest.main()
