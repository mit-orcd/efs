import os,sys,time,subprocess as sp,json,stat,fcntl
from pathlib import Path
import re
host,number=sys.argv[1:3]
assert number in ('09','07','06') and not os.geteuid()==0
slot=Path('/data1')/number
base=slot/'astra2-f3-20261231'
assert slot.is_mount() and slot.resolve()==slot and base.resolve()==base
assert os.statvfs(slot).f_bavail * os.statvfs(slot).f_frsize > 128*1024**3
mount=sp.check_output(['findmnt','-rn','-o','TARGET,SOURCE,FSTYPE','-T',str(slot)],text=True).strip()
print('findmnt',mount,flush=True)
target,source,fs=mount.split()
assert target==str(slot) and fs=='xfs' and re.fullmatch(r'/dev/nvme[0-9]+n[0-9]+',source)
device=Path(source).name
dev=slot.stat().st_dev
disk=Path('/sys/dev/block/%d:%d'%(os.major(dev),os.minor(dev))).resolve(strict=True)
assert disk.name==device and os.stat(source).st_rdev==dev
base.mkdir(mode=0o700,exist_ok=True)
assert base.resolve()==base and base.is_dir() and base.stat().st_uid==os.getuid() and base.stat().st_dev==dev
assert not base.is_mount()
print('model',(disk/'device/model').read_text().strip(),flush=True)
def counters():
    return list(map(int,(disk/'stat').read_text().split()))
fd=os.open(str(base),os.O_TMPFILE|os.O_RDWR|os.O_DIRECT,0o600)
try:
    dest=os.fstat(fd)
    assert stat.S_ISREG(dest.st_mode) and dest.st_dev==dev and dest.st_nlink==0
    assert fcntl.fcntl(fd,fcntl.F_GETFL)&os.O_DIRECT
    cmd=['dd','if=/dev/zero','bs=1M','count=10240','oflag=direct']
    print(' '.join(cmd), 'stdout =',os.readlink('/proc/self/fd/%d'%fd),flush=True)
    before=counters()
    start=time.monotonic()
    res=sp.run(cmd, stdout=fd, stderr=sp.PIPE,timeout=300)
    elapsed=time.monotonic()-start
    print(res.stderr.decode(),flush=True)
    res.check_returncode()
    length=os.fstat(fd).st_size
    assert length==10*1024**3 and fcntl.fcntl(fd,fcntl.F_GETFL)&os.O_DIRECT
    t=time.monotonic()
    os.fdatasync(fd)
    sync=time.monotonic()-t
    after=counters()
    print(json.dumps(dict(host=host,slot=number,device=device,bytes=length,seconds=round(elapsed,6),MiBs=round(10240/elapsed,3),MBs=round(length/1e6/elapsed,3),fdatasync_ms=round(sync*1000,3),device_MiB=(after[6]-before[6])/2048,device_busy_ms=after[9]-before[9])),flush=True)
finally:
    os.close(fd)
print('closed',flush=True)
