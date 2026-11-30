#!/usr/bin/env python3
"""U5: writer ownership is released before the gate; final fsync follows it.

Exercise writer_main directly with deterministic syscall/gate doubles, no FUSE
or timing. The gate models a peer blocked by an open writer; injected syscall
errors must remain visible in the result rather than losing a worker result.
"""
import errno
import importlib.util
import sys
from pathlib import Path
from unittest.mock import patch

source = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).parent / 'live/append_failover.py'
spec = importlib.util.spec_from_file_location('append_failover_under_test', source)
af = importlib.util.module_from_spec(spec)
spec.loader.exec_module(af)


def run(settled=True, close_errno=0, reopen_errno=0, fsync_errno=0, close_at=1):
    events, live, results = [], set(), []
    opens = 0
    released = False
    passed = False

    def open_fd(path, flags):
        nonlocal opens
        opens += 1
        if opens == 2:
            if reopen_errno:
                raise OSError(reopen_errno, 'injected reopen failure')
            assert passed, 'reopen happened before settled recovery'
        fd = 100 + opens
        live.add(fd)
        events.append('open')
        return fd

    def write(fd, data):
        assert fd in live
        events.append('write')
        return len(data)

    def close(fd):
        assert fd in live
        live.remove(fd)
        events.append('close')
        if close_errno and len([x for x in events if x == 'close']) == close_at:
            raise OSError(close_errno, 'injected close failure')

    def fsync(fd):
        assert fd in live
        if settled:
            assert passed, 'final fsync happened before settled recovery'
        events.append('fsync')
        if fsync_errno:
            raise OSError(fsync_errno, 'injected fsync failure')

    class Ready:
        def release(self):
            nonlocal released
            assert not live, 'writer retained a descriptor at ready gate'
            released = True
            events.append('ready')

    class Go:
        def wait(self):
            nonlocal passed
            assert released and not live, 'peer cannot finish before writer ownership releases'
            passed = True
            events.append('settled')

    class Queue:
        def put(self, result):
            results.append(result)

    with patch.object(af.os, 'open', open_fd), patch.object(af.os, 'write', write), \
            patch.object(af.os, 'close', close), patch.object(af.os, 'fsync', fsync):
        af.writer_main(4, 'shared', 2, 0, Queue(), settle=(Ready(), Go()) if settled else None)
    assert not live and len(results) == 1, (live, results)
    r = results[0]
    assert r['acked'] == [0, 1] and r['failed'] == [], r
    expected = reopen_errno or fsync_errno
    assert r['final_fsync_errno'] == expected, r
    close_failed = bool(close_errno) and (close_at == 1 or not reopen_errno)
    assert r['error_count'] == close_failed + bool(expected), r
    # These results feed the actual live availability oracle: publication/close
    # errors cannot be excused by perfect content or a later successful fsync.
    acct = af.account({4: r['failed']}, [], [])
    assert acct['ok'], acct
    assert af.availability(acct, [r]) == (not close_failed and not expected), r
    if reopen_errno:
        assert f'reopen for final fsync errno={reopen_errno}' in r['errors'], r
    elif fsync_errno:
        assert f'final fsync errno={fsync_errno}' in r['errors'], r
    if close_failed:
        operation = 'close before the settle gate' if settled and close_at == 1 else 'close'
        assert f'{operation} errno={close_errno}' in r['errors'], r
    if settled:
        prefix = ['open', 'write', 'write', 'close', 'ready', 'settled']
        assert events[:6] == prefix, events
        if not reopen_errno:
            assert events[6:] == ['open', 'fsync', 'close'], events
    else:
        assert events == ['open', 'write', 'write', 'fsync', 'close'], events
    print('PASS', dict(settled=settled, close_errno=close_errno,
                       reopen_errno=reopen_errno, fsync_errno=fsync_errno, close_at=close_at), events)


run(reopen_errno=errno.ESTALE)
run()
run(close_errno=errno.EIO)
run(fsync_errno=errno.EIO)
run(close_errno=errno.EIO, close_at=2)
run(close_errno=errno.EIO, fsync_errno=errno.ENOSPC)
run(close_errno=errno.EIO, reopen_errno=errno.ESTALE)
run(settled=False)
run(settled=False, close_errno=errno.EIO)


def retry(rcs, retry_s):
    """writer_main with --fsync-retry: the injected final fsyncs fail with rcs in turn, 0 succeeding."""
    left, results, fds = list(rcs), [], []

    def fsync(fd):
        fds.append(fd)
        rc = left.pop(0)
        if rc:
            raise OSError(rc, 'injected fsync failure')

    class Queue:
        def put(self, result):
            results.append(result)

    with patch.object(af.os, 'open', lambda path, flags: 7), patch.object(af.os, 'write', lambda fd, d: len(d)), \
            patch.object(af.os, 'close', lambda fd: None), patch.object(af.os, 'fsync', fsync), \
            patch.object(af.time, 'sleep', lambda s: None):
        af.writer_main(0, 'shared', 1, 0, Queue(), retry_s=retry_s)
    r = results[0]
    assert not left and set(fds) == {7}, (left, fds)  # same descriptor, no call after the last injected one
    assert r['final_fsync_errno'] == rcs[-1] and r['error_count'] == bool(rcs[-1]), r
    if retry_s is None:
        assert 'final_fsync_calls' not in r, r
    else:
        assert [c[2] for c in r['final_fsync_calls']] == list(rcs), r
    print('PASS retry', rcs, retry_s)


retry([errno.EIO], None)
retry([errno.EIO, errno.EIO, 0], 30)
retry([errno.EIO, errno.ENOSPC], 30)
retry([errno.EIO], 0)
