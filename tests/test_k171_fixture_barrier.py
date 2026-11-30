#!/usr/bin/env python3
"""K171 delivery selector, normal-build exclusion and failure-cleanup model."""
import ast
import errno
import os
from pathlib import Path
import re
import signal
import subprocess
import tempfile
import threading
import time
import types

from append_reserve_pause import AppendReservePause, AppendWriter, stop_members
from sanitize_env import cflags, wrap

root = Path(__file__).resolve().parents[1]
source = (root / 'src/server/raft_host.c').read_text()
a = source.index('static void host_fault_append_reserve(')
b = source.index('\n}', a) + 2
helper = source[a:b]
a = source.index('static void host_fault_hold_file(const char *env)\n{')
b = source.index('\n}', a) + 2
hold = source[a:b]
owner = source[source.index('static void host_append_owner('):source.index('\nvoid server_raft_host_append(')]
# Normal preprocessing must contain neither helper nor call/environment/marker.
unit = '#if EFS_FAULTS\n' + hold + '\n' + helper + '\n#endif\n' + owner
normal = subprocess.check_output(['cc', '-E', '-P', '-DEFS_FAULTS=0', '-x', 'c', '-'], input=unit, text=True)
assert 'host_fault_append_reserve' not in normal
assert 'EFS_FAULT_APPEND_RESERVE_HOLD_FILE' not in normal
assert 'host-fault: append-reserve selected' not in normal
assert owner.index('if(len&EFS_APPEND_ABANDON)') < owner.index('host_fault_append_reserve(ino, len, &q);') < owner.index('rc=host_append_gate(h,ino,len,&q,&hint);')

pre = r'''
#include "efs/opid.h"
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <limits.h>
#include <unistd.h>
#include <fcntl.h>
#include <errno.h>
typedef uint64_t efs_ino_t;
'''
main = r'''
int main(int argc, char **argv) {
    struct efs_opid_req q = {0};
    memset(q.id.client_uuid, 0x12, EFS_OPID_UUID_LEN);
    q.id.session_epoch = 7; q.id.seq = 11;
    unsigned long long ino = 42, len = 65536;
    if (argc > 1) switch (atoi(argv[1])) {
        case 1: ino++; break;
        case 2: len++; break;
        case 3: q.id.client_uuid[0]++; break;
        case 4: q.id.session_epoch++; break;
    }
    host_fault_append_reserve(ino, len, &q);
    return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-k171-barrier-') as d:
    d = Path(d)
    c = d / 'probe.c'; c.write_text(pre + hold + '\n' + helper + main)
    exe = d / 'probe'
    subprocess.run(['cc'] + cflags() + ['-std=gnu11', '-Wall', '-Wextra', '-Werror', '-I' + str(root / 'include'), str(c), '-o', str(exe)], check=True)
    env = dict(os.environ, EFS_FAULT_APPEND_RESERVE_HOLD_FILE=str(d / 'gate'))
    # No reader has opened yet: disarming/releasing the owned keeper must not block.
    pause = AppendReservePause(d / 'gate')
    pause.arm(42, 65536, '12' * 16, 7)
    pause.release(); pause.release()
    assert not pause.path.exists() and not pause.selector.exists() and pause.fd is None
    # Wrong ino/length/UUID/epoch never enters the held FIFO.
    pause.arm(42, 65536, '12' * 16, 7)
    for mismatch in range(1, 5):
        r = subprocess.run(wrap() + [str(exe), str(mismatch)], env=env, capture_output=True, text=True, timeout=5)
        assert r.returncode == 0 and not r.stderr, r.stderr
    p = subprocess.Popen(wrap() + [str(exe)], env=env, stderr=subprocess.PIPE, text=True)
    try:
        assert 'ino=42 len=65536 uuid=' + '12' * 16 + ' epoch=7 seq=11' in p.stderr.readline()
        assert 'EFS_FAULT_APPEND_RESERVE_HOLD_FILE held' in p.stderr.readline()
        assert p.poll() is None
        pause.release()
        rest = p.communicate(timeout=5)[1]
        assert p.returncode == 0 and 'released' in rest
        # Retry after disarm cannot re-hold (the exact same identity).
        r = subprocess.run(wrap() + [str(exe)], env=env, capture_output=True, text=True, timeout=5)
        assert r.returncode == 0 and not r.stderr
    finally:
        pause.release()
        if p.poll() is None:
            p.kill(); p.wait()

    # Exercise the real fixture orchestration without a mount/cluster: missing
    # marker, early preflight error and a held request all leave no waiter or FIFO.
    fixture = ast.parse((root / 'tests/test_k171_halted_leader_abandon.py').read_text())
    functions = [n for n in fixture.body if isinstance(n, ast.FunctionDef) and n.name in ('name_of', 'failed_append')]
    for scenario in ('missing-marker', 'early-error', 'held'):
        unblock = threading.Event()
        class Proc:
            def poll(self): return None
            def send_signal(self, sig):
                assert sig == signal.SIGCONT
                unblock.set()
        cluster = types.SimpleNamespace(procs={1: Proc(), 2: Proc(), 3: Proc()}, last_run=lambda i: '')
        mount = types.SimpleNamespace(text=lambda: 'session uuid=' + '12' * 16 + ' epoch=7\n')
        def write(fd, body):
            if scenario == 'early-error':
                raise OSError(errno.EBUSY, 'metadata preflight')
            if scenario == 'held':
                reader = os.open(d / 'reserve.fifo', os.O_RDONLY)
                try:
                    assert os.read(reader, 1) == b'R'
                finally:
                    os.close(reader)
            else:
                assert unblock.wait(2), 'cleanup never resumed members'
            raise OSError(errno.EBUSY, 'released cleanup')
        scope = dict(AppendReservePause=AppendReservePause, AppendWriter=AppendWriter, Path=Path,
                     work=d, BODY=65536, SLOW=0.005, stop_members=stop_members, time=time, re=re, errno=errno,
                     os=types.SimpleNamespace(write=write), signal=signal, sys=__import__('sys'), subprocess=subprocess)
        exec(compile(ast.Module(body=functions, type_ignores=[]), '<real-fixture>', 'exec'), scope)
        try:
            scope['failed_append'](cluster, mount, 123, 42)
            raise AssertionError('missing marker/early error was accepted')
        except AssertionError as e:
            assert 'SETUP:' in str(e), str(e)
        assert not cluster.k171_writer.thread.is_alive()
        assert not (d / 'reserve.fifo').exists() and not (d / 'reserve.fifo.select').exists()

    # The last-resort abort can unblock a stuck writer but may never be PASS.
    blocked = threading.Event(); actions = []
    writer = AppendWriter(lambda: blocked.wait(2), time.monotonic)
    writer.start()
    pause = AppendReservePause(d / 'gate'); pause.arm(42, 65536, '12' * 16, 7)
    assert not writer.cleanup(pause, lambda: actions.append('resume'), lambda elapsed: (actions.append('FAIL-abort'), blocked.set()), 0)
    assert actions == ['resume', 'FAIL-abort'] and not writer.thread.is_alive()
# SIGSTOP delivery is asynchronous. No normal release before both exact child
# stop notifications, and a missing notification or exit must fail setup.
for scenario in ('delayed', 'missing', 'exited', 'wrong-child'):
    events, now, calls = [], [0.0], {}
    class Member:
        def __init__(self, pid): self.pid, self.returncode = pid, None
        def poll(self): return self.returncode
        def send_signal(self, sig):
            assert sig == signal.SIGSTOP
            events.append(('signal', self.pid))
    members = {2: Member(202), 3: Member(303)}
    def waitpid(pid, flags):
        assert flags == os.WUNTRACED | os.WNOHANG
        calls[pid] = calls.get(pid, 0) + 1
        if scenario == 'exited': return pid, 3 << 8
        if scenario == 'wrong-child': return pid + 1, (signal.SIGSTOP << 8) | 0x7f
        if scenario == 'missing' or calls[pid] < (2 if pid == 202 else 4): return 0, 0
        events.append(('stopped', pid))
        return pid, (signal.SIGSTOP << 8) | 0x7f
    def sleep(seconds): now[0] += seconds
    try:
        stop_members(members, (2, 3), 0.01, lambda: now[0], sleep, waitpid)
        events.append(('normal-release',))
        assert scenario == 'delayed'
        assert events[-3:] == [('stopped', 202), ('stopped', 303), ('normal-release',)]
    except AssertionError as error:
        assert scenario != 'delayed', str(error)
        assert 'SETUP:' in str(error), str(error)
        assert ('normal-release',) not in events
print('K171 barrier: selected identity, normal exclusion, FIFO release/retry and failure ownership PASS')
