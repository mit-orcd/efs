"""Qualification-only coordination of Python directory cleanup.

No library preloading or product instrumentation. Ordinary file operations
retain their behavior; the unchanged scanner already confirms leaf absence.
Uncoordinated mutations still face that scanner's fail-closed checks.
"""
import os

if os.environ.get('QUAL_DISK_LOCK'):
    import ctypes
    import errno
    import fcntl
    import stat
    import threading

    _open, _close, _fstat, _lstat = os.open, os.close, os.fstat, os.lstat
    _cwd, _readlink, _rmdir = os.getcwd, os.readlink, os.rmdir
    _flock, _write, _exit = fcntl.flock, os.write, os._exit
    _uid = os.geteuid()
    _isreg, _mode = stat.S_ISREG, stat.S_IMODE
    _mu = threading.RLock()

    def _fatal(error):
        _write(2, ('qualification cleanup lock: '+str(error)+'\n').encode())
        _exit(125)  # shutil.ignore_errors must not hide failed coordination

    try:
        _path = os.environ['QUAL_DISK_LOCK']
        _root = os.environ['QUAL_DISK_ROOT'].rstrip('/')
        _dev = int(os.environ['QUAL_DISK_DEV'])
        _ino = int(os.environ['QUAL_DISK_INO'])
        _libc = ctypes.CDLL(None, use_errno=True)
        _syscall = _libc.syscall
        _syscall.restype = ctypes.c_long
    except BaseException as _error:
        _fatal(_error)

    class _How(ctypes.Structure):
        _fields_ = [('flags', ctypes.c_uint64), ('mode', ctypes.c_uint64),
                    ('resolve', ctypes.c_uint64)]

    def _excluded(path, dir_fd):
        """Only a proven kernel mount crossing avoids coordination."""
        base = probe = -1
        try:
            path = os.fsdecode(path)
            if not path.startswith('/'):
                directory = _cwd() if dir_fd is None else _readlink('/proc/self/fd/'+str(dir_fd))
                path = directory+'/'+path
            if not path.startswith(_root+'/'):
                return False
            relative = path[len(_root)+1:]
            if '..' in relative.split('/'):
                return False
            base = _open(_root, os.O_PATH|os.O_DIRECTORY|os.O_NOFOLLOW|os.O_CLOEXEC)
            if _fstat(base).st_dev != _dev:
                return False
            how = _How(os.O_PATH|os.O_NOFOLLOW|os.O_CLOEXEC, 0, 1)  # RESOLVE_NO_XDEV
            probe = _syscall(ctypes.c_long(437), ctypes.c_int(base),
                             ctypes.c_char_p(os.fsencode(relative)), ctypes.byref(how), ctypes.c_size_t(ctypes.sizeof(how)))
            return probe < 0 and ctypes.get_errno() == errno.EXDEV
        except OSError:
            return False
        finally:
            if probe >= 0: _close(probe)
            if base >= 0: _close(base)

    def _guarded_rmdir(path, *, dir_fd=None):
        if _excluded(path, dir_fd):
            return _rmdir(path, dir_fd=dir_fd)
        with _mu:
            fd = -1
            try:
                try:
                    fd = _open(_path, os.O_RDONLY|os.O_NOFOLLOW|os.O_CLOEXEC)
                    st = _fstat(fd)
                    if not (_isreg(st.st_mode) and _mode(st.st_mode) == 0o600 and
                            st.st_uid == _uid and st.st_nlink == 1 and
                            (st.st_dev, st.st_ino) == (_dev, _ino)):
                        raise RuntimeError('lock identity or permissions changed')
                    _flock(fd, fcntl.LOCK_SH)
                    now = _lstat(_path)
                    if (now.st_dev, now.st_ino) != (_dev, _ino):
                        raise RuntimeError('lock pathname replaced')
                except BaseException as error:
                    _fatal(error)
                return _rmdir(path, dir_fd=dir_fd)
            finally:
                if fd >= 0:
                    _flock(fd, fcntl.LOCK_UN)
                    _close(fd)

    # Python <=3.10 pathlib copies os.rmdir onto _NormalAccessor. A plain
    # Python function binds an extra accessor argument there; a callable
    # instance preserves the builtin's non-descriptor behavior.
    class _Rmdir:
        def __call__(self, path, *, dir_fd=None):
            return _guarded_rmdir(path, dir_fd=dir_fd)

    _replacement = _Rmdir()

    os.register_at_fork(before=_mu.acquire, after_in_parent=_mu.release, after_in_child=_mu.release)
    # Preserve shutil's fd-relative implementation and capability discovery.
    for _capability in (os.supports_dir_fd, os.supports_fd, os.supports_follow_symlinks):
        if _rmdir in _capability:
            _capability.remove(_rmdir)
            _capability.add(_replacement)
    os.rmdir = _replacement
