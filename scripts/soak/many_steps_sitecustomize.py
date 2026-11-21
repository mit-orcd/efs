"""Private, attribution-only native Python C-call profiler for dir_many_files.

Stage as many-observer/sitecustomize.py and set EFS_POSIX_PHASE_SOCKET plus
PYTHONPATH to that directory. Does not wrap file objects or filesystem calls.
Only three cumulative summaries per 25 files are emitted; no path or payload.
"""
import os
import socket
import sys
import time

_address = os.environ.get('EFS_POSIX_PHASE_SOCKET')
_stats = {op: dict(count=0, errors=0, total_ns=0, max_ns=0)
          for op in ('open', 'write', '__exit__')}
_started = {}


def _emit(op, row):
    data = ('manyop op=%s count=%d errors=%d total_ns=%d max_ns=%d\n' %
            (op, row['count'], row['errors'], row['total_ns'], row['max_ns'])).encode()
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as sender:
            sender.setblocking(False)
            sender.sendto(data, _address)
    except OSError:
        pass


def _profile(frame, event, arg):
    # wr() retains its original native context-manager operations. The direct
    # caller check excludes setup, cleanup and every other case in the suite.
    if event not in ('c_call', 'c_return', 'c_exception'):
        return
    if (frame.f_code.co_name != 'wr' or
            os.path.basename(frame.f_code.co_filename) != 'posix_suite.py' or
            frame.f_back is None or frame.f_back.f_code.co_name != 'dir_many_files'):
        return
    op = getattr(arg, '__name__', '')
    if op not in _stats:
        return
    if event == 'c_call':
        _started[op] = time.monotonic_ns()
        return
    started = _started.pop(op, None)
    if started is None:
        return
    elapsed = time.monotonic_ns() - started
    row = _stats[op]
    row['count'] += 1
    row['errors'] += event == 'c_exception'
    row['total_ns'] += elapsed
    row['max_ns'] = max(row['max_ns'], elapsed)
    if row['count'] % 25 == 0:
        _emit(op, row)


# A pre-existing profiler is not ours to replace. No observer is installed in
# a normal suite process or a process that already has a profiler.
if _address and sys.getprofile() is None:
    sys.setprofile(_profile)
