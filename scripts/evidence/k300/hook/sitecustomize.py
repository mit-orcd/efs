"""K300: time every syscall of the two posix_suite workers that ran out of time, without editing the suite.

Put this directory on PYTHONPATH and set EFS_K300_OUT. Only `posix_suite.py --worker dir_many_files|names_crazy_dirs`
is touched. Each call writes `b <op> <t>` before and `e <op> <t> <ms> <rc>` after, so a killed worker's last line
names the call it was in.
"""
import builtins, os, re, time


def _install():
    try:
        argv = open('/proc/self/cmdline', 'rb').read().split(b'\0')
        i = argv.index(b'--worker')
    except (OSError, ValueError):
        return
    name, tdir = argv[i + 1].decode(), os.fsdecode(argv[i + 2])
    out = os.environ.get('EFS_K300_OUT')
    m = re.search(r'/(m\d)/', tdir.split('/.m/')[-1] if '/.m/' in tdir else '')
    if not out or not m or name not in ('dir_many_files', 'names_crazy_dirs'):
        return
    fd = os.open(f'{out}/{m.group(1)}.{name}.calls', os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o644)
    t0 = time.monotonic()
    os.write(fd, f'start {os.getpid()} {t0:.4f}\n'.encode())

    def timed(op, fn, *a, **kw):
        s = time.monotonic()
        os.write(fd, f'b {op} {s - t0:.4f}\n'.encode())
        rc = 'ok'
        try:
            return fn(*a, **kw)
        except OSError as e:
            rc = str(e.errno)
            raise
        finally:
            now = time.monotonic()
            os.write(fd, f'e {op} {now - t0:.4f} {(now - s) * 1000:.2f} {rc}\n'.encode())

    for op in ('unlink', 'mkdir', 'rmdir', 'listdir'):
        real = getattr(os, op)
        setattr(os, op, lambda *a, _op=op, _real=real, **kw: timed(_op, _real, *a, **kw))

    real_open = builtins.open

    class File:
        def __init__(self, f):
            self.f = f

        def __getattr__(self, k):
            return getattr(self.f, k)

        def __enter__(self):
            return self

        def read(self, *a):
            return timed('read', self.f.read, *a)

        def __exit__(self, *exc):
            if self.f.writable():
                timed('write', self.f.flush)   # the 1-byte write(2) happens here
            timed('close', self.f.close)

    def hooked_open(path, mode='r', *a, **kw):
        if isinstance(path, str) and path.startswith(tdir):
            return File(timed('open-w' if 'w' in mode else 'open-r', real_open, path, mode, *a, **kw))
        return real_open(path, mode, *a, **kw)

    builtins.open = hooked_open


_install()
