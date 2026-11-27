#!/usr/bin/env python3
"""Bounded real Linux controls for qualification-only namespace exclusion.

Run from an owned native tree, under the qualification resource containment.
No mounts are created. The unchanged scanner's separate Linux/FUSE controls
remain required. Every subprocess has a deadline and cleanup on failure.
"""
import ctypes
import errno
import fcntl
import json
import os
from pathlib import Path
import select
import signal
import subprocess
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
SCANNER = HERE.parent/'k170-linux/disk_measure.py'
WORKER = r'''
import ctypes,os,sys
from pathlib import Path
c=ctypes.CDLL(None,use_errno=True);r=Path(sys.argv[1]);op=sys.argv[2]
os.write(1,b'READY\n')
fd=os.open(r,os.O_RDONLY|os.O_DIRECTORY)
d= -100 if os.getenv("ABSOLUTE_AT") else fd
a=os.fsencode(r/"a") if d==-100 else b"a"
b=os.fsencode(r/"b") if d==-100 else b"b"
if op=='unlink':rc=c.unlink(os.fsencode(r/'a'))
elif op=='rmdir':rc=c.rmdir(os.fsencode(r/'dir'))
elif op=='remove':rc=c.remove(os.fsencode(r/'a'))
elif op=='unlinkat':rc=c.unlinkat(d,a,0)
elif op=='rename':rc=c.rename(os.fsencode(r/'a'),os.fsencode(r/'b'))
elif op=='renameat':rc=c.renameat(d,a,d,b)
elif op=='renameat2':rc=c.renameat2(d,a,d,b,0)
else:raise AssertionError(op)
print(rc,ctypes.get_errno(),flush=True)
os.close(fd)
'''

class Controls(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix='guard-control-')
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.lock = self.root/'lock'
        self.fd = os.open(self.lock, os.O_CREAT|os.O_EXCL|os.O_RDWR, 0o600)
        self.addCleanup(os.close, self.fd)
        self.st = os.fstat(self.fd)
        self.env = dict(os.environ, LD_PRELOAD=str(SHIM),
                        QUAL_DISK_ROOT=str(self.root), QUAL_DISK_LOCK=str(self.lock), QUAL_DISK_DEV=str(self.st.st_dev),
                        QUAL_DISK_INO=str(self.st.st_ino))
        self.work = self.root/'work'; self.work.mkdir()
        (self.work/'a').write_bytes(b'a'*8192); (self.work/'dir').mkdir()

    def start(self, args, **kw):
        p = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE, bufsize=0, start_new_session=True, **kw)
        def close():
            if p.poll() is None:os.killpg(p.pid,signal.SIGKILL)
            p.communicate(timeout=5)
        self.addCleanup(close)
        return p

    def worker(self, op):
        p = self.start([sys.executable,'-c',WORKER,str(self.work),op], env=self.env)
        self.assertTrue(select.select([p.stdout],[],[],5)[0]); self.assertEqual(p.stdout.readline(),b'READY\n')
        return p

    def locked_command(self, script=SCANNER):
        return [sys.executable,str(HERE/'locked_scan.py'),str(self.lock),str(self.st.st_dev),
                str(self.st.st_ino),str(script),str(self.work)]

    def test_all_operations_wait_for_scan(self):
        for op in ('unlink','rmdir','remove','unlinkat','rename','renameat','renameat2'):
            with self.subTest(op=op):
                (self.work/'a').write_bytes(b'x'); (self.work/'dir').mkdir(exist_ok=True)
                fcntl.flock(self.fd,fcntl.LOCK_EX)
                p=self.worker(op)
                self.assertFalse(select.select([p.stdout],[],[],0.05)[0])
                self.assertIsNone(p.poll())
                fcntl.flock(self.fd,fcntl.LOCK_UN)
                out,err=p.communicate(timeout=5)
                self.assertEqual(p.returncode,0,err);self.assertEqual(out.split()[0],b'0',out)

    def test_kernel_excluded_mount_does_not_wait_for_scan(self):
        # Real mount crossing without creating mounts or changing /proc.
        (self.root/'proc').symlink_to('/proc',target_is_directory=True)
        view=self.root/'proc/self'
        self.assertFalse((view/'a').exists());self.assertFalse((view/'b').exists())
        fcntl.flock(self.fd,fcntl.LOCK_EX)
        for op in ('unlink','rmdir','remove','unlinkat','rename','renameat','renameat2'):
            with self.subTest(op=op):
                p=self.start([sys.executable,'-c',WORKER,str(view),op],env=dict(self.env,ABSOLUTE_AT='1'))
                out,err=p.communicate(timeout=2)
                self.assertEqual(p.returncode,0,err)
                self.assertEqual(out.splitlines()[-1],b'-1 '+str(errno.ENOENT).encode())
        fcntl.flock(self.fd,fcntl.LOCK_UN)

    def test_scanner_wait_consumes_outer_deadline(self):
        fcntl.flock(self.fd,fcntl.LOCK_SH)
        p=self.start(self.locked_command())
        with self.assertRaises(subprocess.TimeoutExpired):p.communicate(timeout=0.2)
        p.kill();out,_=p.communicate(timeout=5)
        self.assertNotIn(b'allocated_bytes',out)
        fcntl.flock(self.fd,fcntl.LOCK_UN)
        q=subprocess.run(self.locked_command(),capture_output=True,timeout=15)
        self.assertEqual(q.returncode,0,q.stderr)
        self.assertEqual(json.loads(q.stdout)['status'],'OK')

    def test_exec_keeps_lock_and_kill_releases_it(self):
        hold=self.root/'hold.py'
        hold.write_text('import os\nos.write(1,b"READY\\n")\nos.read(0,1)\n')
        p=self.start(self.locked_command(hold),stdin=subprocess.PIPE)
        self.assertTrue(select.select([p.stdout],[],[],5)[0]);self.assertEqual(p.stdout.readline(),b'READY\n')
        q=self.worker('unlink')
        self.assertFalse(select.select([q.stdout],[],[],0.05)[0])
        p.kill();p.communicate(timeout=5)
        out,err=q.communicate(timeout=5);self.assertEqual(q.returncode,0,err)
        self.assertEqual(out.split()[0],b'0')

    def test_lock_replacement_fails_closed(self):
        self.lock.rename(self.root/'old-lock');self.lock.write_bytes(b'');self.lock.chmod(0o600)
        p=self.worker('unlink');out,_=p.communicate(timeout=5)
        self.assertEqual(out.strip(),b'-1 5');self.assertTrue((self.work/'a').exists())
        q=subprocess.run(self.locked_command(),capture_output=True,timeout=5)
        self.assertNotEqual(q.returncode,0);self.assertNotIn(b'allocated_bytes',q.stdout)

    def test_symlink_and_missing_configuration_refused(self):
        self.lock.rename(self.root/'old-lock');self.lock.symlink_to(self.root/'old-lock')
        p=self.worker('rmdir');out,_=p.communicate(timeout=5)
        self.assertEqual(out.strip(),b'-1 5')
        self.env.pop('QUAL_DISK_INO')
        p=self.worker('unlink');out,_=p.communicate(timeout=5)
        self.assertEqual(out.strip(),b'-1 5')

    def test_errno_preserved(self):
        (self.work/'a').unlink()
        p=self.worker('unlink');out,_=p.communicate(timeout=5)
        self.assertEqual(out.strip(),b'-1 '+str(errno.ENOENT).encode())

    def test_fork_does_not_inherit_mutator_lock(self):
        stub=self.root/'stub.c';worker=self.root/'fork.c'
        stub.write_text(r'''
#define _GNU_SOURCE
#include <unistd.h>
#include <stdlib.h>
#include <sys/syscall.h>
#include <fcntl.h>
int unlink(const char *p) {
 char x;int fd=atoi(getenv("NOTIFY_FD"));
 write(1,"U",1);write(fd,"U",1);if(read(0,&x,1)!=1)_exit(10);
 return syscall(SYS_unlinkat,AT_FDCWD,p,0);
}
''')
        worker.write_text(r'''
#include <pthread.h>
#include <unistd.h>
#include <stdlib.h>
#include <stdio.h>
#include <signal.h>
#include <sys/wait.h>
static char *target;
static void *mutate(void *unused) { return (void *)(long)unlink(target); }
int main(int argc,char **argv) {
 int f[2];char b[40],x;pipe(f);snprintf(b,sizeof(b),"%d",f[1]);setenv("NOTIFY_FD",b,1);
 target=argv[1];pthread_t t;pthread_create(&t,0,mutate,0);
 if(read(f[0],&x,1)!=1)return 2;
 write(1,"F",1);pid_t child=fork();
 if(child<0)return 3;
 if(!child){pause();_exit(0);}
 pthread_join(t,0);write(1,"K",1);
 if(read(0,&x,1)!=1)return 4;
 kill(child,SIGKILL);waitpid(child,0,0);return 0;
}
''')
        so=self.root/'stub.so';exe=self.root/'fork'
        subprocess.run(['cc','-shared','-fPIC',str(stub),'-o',str(so)],check=True,timeout=30)
        subprocess.run(['cc','-pthread',str(worker),'-o',str(exe)],check=True,timeout=30)
        env=dict(self.env,LD_PRELOAD=str(SHIM)+':'+str(so))
        p=self.start([str(exe),str(self.work/'a')],env=env,stdin=subprocess.PIPE)
        self.assertTrue(select.select([p.stdout],[],[],5)[0])
        self.assertEqual(p.stdout.read(1),b'U');self.assertEqual(p.stdout.read(1),b'F')
        self.assertFalse(select.select([p.stdout],[],[],0.05)[0])
        p.stdin.write(b'G');p.stdin.flush()
        self.assertTrue(select.select([p.stdout],[],[],5)[0]);self.assertEqual(p.stdout.read(1),b'K')
        # Child is alive without exec; exclusion must already be released.
        fcntl.flock(self.fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
        fcntl.flock(self.fd,fcntl.LOCK_UN)
        p.stdin.write(b'X');p.stdin.flush();p.communicate(timeout=5)
        self.assertEqual(p.returncode,0)

    def test_real_cleanup_and_scans(self):
        # One scan is forced to retain a listed directory while cleanup tries
        # to remove it. The real scanner uses real openat2, not an adapter.
        for i in range(128):
            d=self.work/str(i);d.mkdir();(d/'payload').write_bytes(b'x'*8192)
        ready=self.root/'ready';go=self.root/'go';os.mkfifo(ready);os.mkfifo(go)
        paused=self.root/'paused.py'
        paused.write_text('''import importlib.util,os,sys
s=importlib.util.spec_from_file_location('disk',sys.argv[2]);m=importlib.util.module_from_spec(s);s.loader.exec_module(m)
old=m.open_child;seen=False;ready_path=sys.argv[3];go_path=sys.argv[4]
def hook(parent,name,flags):
 global seen
 if name=='0' and flags & os.O_DIRECTORY and not seen:
  seen=True
  with open(ready_path,'w') as f:f.write('ready')
  with open(go_path) as f:f.read()
 return old(parent,name,flags)
m.open_child=hook
sys.argv=[sys.argv[2],sys.argv[1]]
raise SystemExit(m.main())
'''.replace("sys.argv=[sys.argv[2],sys.argv[1]]", "root=sys.argv[1];sys.argv=[sys.argv[2],root]"))
        # Pass hook parameters as scanner arguments; locked_scan forwards them.
        cmd=self.locked_command(paused)+[str(SCANNER),str(ready),str(go)]
        p=self.start(cmd)
        rd=os.open(ready,os.O_RDONLY|os.O_NONBLOCK)
        self.addCleanup(os.close,rd)
        self.assertTrue(select.select([rd],[],[],5)[0]);self.assertEqual(os.read(rd,64),b'ready')
        cleaner=self.start([sys.executable,'-c','import shutil,sys;print("READY",flush=True);shutil.rmtree(sys.argv[1]);print("DONE",flush=True)',str(self.work/'0')],env=self.env)
        self.assertEqual(cleaner.stdout.readline(),b'READY\n')
        self.assertFalse(select.select([cleaner.stdout],[],[],0.05)[0])
        with open(go,'w'):pass
        out,err=p.communicate(timeout=15);self.assertEqual(p.returncode,0,err)
        self.assertEqual(json.loads(out)['status'],'OK')
        cleaner.communicate(timeout=5);self.assertEqual(cleaner.returncode,0)

if __name__=='__main__':
    if sys.platform!='linux':raise SystemExit('Linux required; no local model PASS')
    with tempfile.TemporaryDirectory(prefix='namespace-guard-build-') as build:
        SHIM=Path(build)/'guard.so'
        source=HERE/'namespace_guard.c'
        if os.environ.get('QUAL_GUARD_MUTANT')=='no-lock':
            source=Path(build)/'mutant.c'
            text=(HERE/'namespace_guard.c').read_text()
            assert text.count('if (flock(fd,LOCK_SH)) goto fail;')==1
            source.write_text(text.replace('if (flock(fd,LOCK_SH)) goto fail;','/* mutation: exclusion omitted */'))
        subprocess.run(['cc','-shared','-fPIC','-pthread',str(source),'-ldl','-o',str(SHIM)],check=True,timeout=30)
        unittest.main()
