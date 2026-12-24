"""Concurrent file-size operations on a private sibling of IOR's files."""
import os, sys, time

path = os.path.join(sys.argv[1], 'resize765-'+sys.argv[2])
assert os.path.ismount(sys.argv[1])
def measure(fn, *args):
    start = time.time_ns()
    try:
        value = fn(*args)
    except OSError as exc:
        print('resize', start, fn.__name__, time.time_ns()-start, 'errno', exc.errno)
        raise
    print('resize', start, fn.__name__, time.time_ns()-start, 'ok', value or 0)
    return value

fd = measure(os.open,path,os.O_RDWR|os.O_CREAT|os.O_EXCL,0o600)
try:
    for _ in range(1024):
        if _ % 64 == 0:
            with open("/proc/meminfo") as info:
                print("memory",time.time_ns(),next(info).strip(),next(info).strip(),next(info).strip())
        assert measure(os.pwrite,fd,b'A'*65536,0) == 65536
        measure(os.truncate,path,32768)
        assert os.fstat(fd).st_size == 32768
        measure(os.ftruncate,fd,0)
        assert os.fstat(fd).st_size == 0
    measure(os.fsync,fd)
finally:
    measure(os.close,fd)
