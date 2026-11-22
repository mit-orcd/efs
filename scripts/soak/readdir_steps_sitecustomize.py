"""Private phase observer for concurrent_write_and_readdir (not acceptance).

Stage as sitecustomize.py in a private PYTHONPATH directory and set
EFS_POSIX_PHASE_SOCKET to a nonblocking Unix datagram receiver. Install before
suite worker threads start. Emits cumulative summaries every ten completions,
not paths/payloads. Missing datagrams are not evidence of missing operations.
Keep the suite's original deadline and process-group cleanup. Requires a fresh
suite process; never inject into a running client. Normal runs leave this off.
"""
import os
import socket
import sys
import threading
import time

_address = os.environ.get('EFS_POSIX_PHASE_SOCKET')
_local = threading.local()


# co_qualname exists from Python 3.11; before it only co_name narrows the match.
WRITER = 'concurrent_write_and_readdir.<locals>.writer'
READER = 'concurrent_write_and_readdir.<locals>.reader'


def _operation(frame, arg):
    if os.path.basename(frame.f_code.co_filename) != 'posix_suite.py':
        return None
    name = frame.f_code.co_name
    parent = frame.f_back
    op = getattr(arg, '__name__', '')
    if (name == 'wr' and parent is not None and
            parent.f_code.co_name == 'writer' and
            getattr(parent.f_code, 'co_qualname', WRITER) == WRITER and
            op in ('open', 'write', '__exit__')):
        return 'writer.' + op
    if (name == 'reader' and
            getattr(frame.f_code, 'co_qualname', READER) == READER and
            op == 'listdir'):
        return 'reader.listdir'
    return None


def _profile(frame, event, arg):
    if event not in ('c_call', 'c_return', 'c_exception'):
        return
    op = _operation(frame, arg)
    if op is None:
        return
    if not hasattr(_local, 'started'):
        _local.started = {}
        _local.stats = {}
    if event == 'c_call':
        _local.started[op] = time.monotonic_ns()
        return
    started = _local.started.pop(op, None)
    if started is None:
        return
    elapsed = time.monotonic_ns() - started
    row = _local.stats.setdefault(op, [0, 0, 0, 0])
    row[0] += 1
    row[1] += event == 'c_exception'
    row[2] += elapsed
    row[3] = max(row[3], elapsed)
    if row[0] % 10 == 0:
        data = ('readdirop op=%s count=%d errors=%d total_ns=%d max_ns=%d\n' %
                (op, *row)).encode()
        try:
            with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as sender:
                sender.setblocking(False)
                sender.sendto(data, _address)
        except OSError:
            pass


# threading.setprofile affects only subsequently started threads. Preserve any
# existing profiler, including a default profiler registered for future threads.
_thread_profile = getattr(threading, 'getprofile', None)  # Python 3.12+
if (_address and sys.getprofile() is None and
        (_thread_profile() if _thread_profile else threading._profile_hook) is None):
    threading.setprofile(_profile)
