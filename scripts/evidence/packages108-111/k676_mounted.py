import ctypes as C, errno, os, subprocess
from pathlib import Path
import k33_daemons as k
lib=C.CDLL(None,use_errno=True)
lib.fallocate.argtypes=[C.c_int,C.c_int,C.c_int64,C.c_int64]
lib.posix_fallocate.argtypes=[C.c_int,C.c_int64,C.c_int64]
limit=((1<<32)-1)*131072
root=Path(os.environ["TMPDIR"])
c=k.Cluster(root,"k676",(1,2,3),dict(os.environ))
def observe(name, f):
    try: print(name,repr(f()),"errno",0)
    except OSError as e: print(name,-1,"errno",e.errno,errno.errorcode.get(e.errno))
try:
    for i in (1,2,3): c.start(i,join=None if i==1 else 1)
    c.wait_voters((1,2,3),lambda i,v:v=={0:(1,7),2:(1,7)})
    m=k.Mount(c,1,"mnt")
    print("MOUNTED",m.path)
    for name in ("fallocate","posix_fallocate"):
        path=m.path/name
        fd=os.open(path,os.O_CREAT|os.O_EXCL|os.O_RDWR,0o600)
        try:
            C.set_errno(0)
            if name=="fallocate":
                rc=lib.fallocate(fd,0,limit,1)
                e=C.get_errno() if rc<0 else 0
            else:
                rc=lib.posix_fallocate(fd,limit,1)
                e=rc
            size=os.fstat(fd).st_size
            print(name,limit,1,"rc",rc,"errno",e,"size",size)
            if os.environ.get("FIXED"):
                assert e==errno.EFBIG and size==0
                continue
            assert rc==0 and size==limit+1
            os.lseek(fd,limit,os.SEEK_SET)
            observe("read at limit",lambda:os.read(fd,1))
            os.lseek(fd,limit,os.SEEK_SET)
            observe("write at limit",lambda:os.write(fd,b"A"))
            os.lseek(fd,0,os.SEEK_SET)
            observe("read at zero",lambda:os.read(fd,1))
            os.lseek(fd,0,os.SEEK_SET)
            observe("write at zero",lambda:os.write(fd,b"B"))
            observe("fsync",lambda:os.fsync(fd))
        finally: observe("close",lambda:os.close(fd))
        observe("unlink",lambda:os.unlink(path))
        observe("stat after unlink",lambda:os.stat(path))
    if os.environ.get("FIXED"):
        subprocess.run(["python3","tests/posix/posix_suite.py",str(m.path),"--filter","opt_fallocate","--jobs","1","--results",str(root/"opt.tsv")],check=True)
        print((root/"opt.tsv").read_text())
finally: c.stop_all()
