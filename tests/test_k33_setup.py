#!/usr/bin/env python3
"""Execute the private-cluster setup helper: catch-up BUSY is bounded,
unknown management errors fail, and no fault/application work is retried.
"""
import sys
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parent))
import k33_daemons as k


class Cluster:
    ports = {1: 0, 2: 0, 3: 0}
    env = {}

    def __init__(self):
        self.leaders = {0: 2, 2: 2}

    def node_id(self, i):
        return i

    def ep(self, i):
        return f'node{i}'

    def leader_placement(self, i):
        return dict(self.leaders)


for mode, target, bound in (('catchup', 1, 30), ('catchup', 2, 20),
                            ('unknown', 1, 30), ('stuck', 1, 30), ('stuck', 2, 20)):
    c, calls, now = Cluster(), [], [0.0]
    c.leaders = {0: 3 - target, 2: 3 - target}

    def mgmt(env, *args):
        calls.append(args)
        if mode == 'unknown':
            return 1, 'rc=-1 storage error'
        if mode == 'stuck' or len(calls) == 1:
            return 1, 'rc=-13 (target not caught up or group frozen; retry)'
        c.leaders[int(args[2])] = int(args[3])
        return 0, 'rc=0'

    def sleep(seconds):
        now[0] += seconds

    with patch.object(k, 'mgmt', mgmt), patch.object(k, 'SLOW', 1), \
         patch.object(k.time, 'monotonic', lambda: now[0]), patch.object(k.time, 'sleep', sleep):
        if mode == 'catchup':
            assert k.place_leaders(c, target, timeout=bound) == {0: target, 2: target}
            assert len(calls) == 3 and 0 < now[0] < 1
        else:
            try:
                k.place_leaders(c, target, timeout=bound)
            except AssertionError as e:
                if mode == 'unknown':
                    assert len(calls) == 1 and 'storage error' in str(e) and now[0] == 0
                else:
                    assert bound <= now[0] <= bound + .2 and 'stayed BUSY' in str(e)
            else:
                raise AssertionError(f'{mode}: setup falsely succeeded')
print('K33 pressure setup: retry documented catch-up BUSY only, 30 s bound, hard errors fail PASS')

# Join completion may assign member 3 to the process named node2. The
# requested target and the management endpoint must use assigned identities.
c = Cluster()
c.node_id = lambda i: {1: 1, 2: 3, 3: 2}[i]
c.leaders = {0: 1, 2: 1}
calls = []
def assigned_mgmt(env, *args):
    calls.append(args)
    c.leaders[int(args[2])] = int(args[3])
    return 0, 'rc=0'
with patch.object(k, 'mgmt', assigned_mgmt):
    assert k.place_leaders(c, 2, timeout=20) == {0: 3, 2: 3}
assert all(a[1] == 'node1' and a[3] == '3' for a in calls), calls
print('K33 pressure setup: assigned target identity, independent of process start order PASS')

# A member that has not printed its readiness line refuses connections. wait_voters
# asks it for status only after that line, however long the line takes.
looks, asked = [], []
def last_run(i):
    looks.append(i)
    return 'efsd, build=x: node 1 listening on 127.0.0.1:1, storage=x\n' if len(looks) > 5 else 'starting\n'
def early_mgmt(env, *args):
    asked.append(len(looks))
    if len(looks) <= 5:
        return 1, 'Cannot connect'
    return 0, 'group 0 hosted=1 role=leader voters=0x7 joint=0 retired=0'
w = object.__new__(k.Cluster)
w.env, w.procs, w.ep, w.check_alive, w.last_run = {}, {}, str, lambda: None, last_run
with patch.object(k, 'mgmt', early_mgmt), patch.object(k.time, 'sleep', lambda s: None):
    assert w.wait_voters([1], lambda i, v: v == {0: (1, 7)}) == {1: {0: (1, 7)}}
assert asked == [6], asked
print('K33 voter wait: no status question before the member says it listens PASS')

# A failed mount constructor cannot put itself in the caller's cleanup list.
# Preserve diagnostics but stop its process on immediate exit and timeout.
import tempfile
from types import SimpleNamespace
from unittest.mock import Mock
for failed_exit in (False, True):
    with tempfile.TemporaryDirectory(prefix='efs-mount-setup-') as directory:
        c = SimpleNamespace(dir=Path(directory), mnt=Path(directory) / '.m', env={}, mounts=[], mount_logs=[], notes=[], ep=lambda i: '127.0.0.1:19999')
        process = Mock()
        process.poll.return_value = 1 if failed_exit else None
        process.wait.return_value = 0
        with patch.object(k.subprocess, 'Popen', return_value=process), \
             patch.object(k.subprocess, 'run'), patch.object(k.os.path, 'ismount', return_value=False), \
             patch.object(k, 'guard'), \
             patch.object(k.time, 'time', side_effect=[0, 0 if failed_exit else 31]):
            try:
                k.Mount(c, 1, 'mount')
            except AssertionError:
                pass
            else:
                raise AssertionError('failed mount falsely succeeded')
        process.wait.assert_called_once()
        assert not c.mounts, 'a failed mount constructor left itself registered'
        assert (c.dir / 'mount.log').exists()
print('K33 failed mount constructor: child joined, fixture/log retained on exit and timeout PASS')

# A new store that asks its seed before the seed listens loses a join retry: its
# daemon starts only after a live seed has logged that it is up. Every other start
# (the seed, a restart, a seed that is down on purpose or is itself joining, an
# address or discovery) does not wait.
with tempfile.TemporaryDirectory(prefix='efs-start-order-') as directory:
    def start(join, seed_alive=True, seed_expected=False, seed_args=(), stored=False):
        events = []
        w = object.__new__(k.Cluster)
        w.dir = Path(tempfile.mkdtemp(dir=directory))
        w.env, w.hosts, w.ports, w.disc_port, w._wd = {}, {}, {1: 1, 2: 2}, 3, True
        w.expected = {1} if seed_expected else set()
        w.procs = {1: SimpleNamespace(args=['efsd', *seed_args], poll=lambda: None if seed_alive else 1)}
        w.wait_log = lambda i, pattern: events.append((i, pattern))
        if stored:
            (w.dir / 'n2').mkdir()
            (w.dir / 'n2' / 'member').touch()
        with patch.object(k.subprocess, 'Popen', side_effect=lambda *a, **kw: events.append('spawn') or SimpleNamespace(pid=0)), \
             patch.object(k, 'store_root'), patch.object(k, 'guard'), patch.object(k.Cluster, 'init_cluster'):  # the spawn is a stand-in: no daemon starts
            w.start(2, join=join)
        return events

    assert start(1) == [(1, r'raft-host: up '), 'spawn']
    for case in (dict(join=None), dict(join='discover'), dict(join='127.0.0.1:1'), dict(join=1, stored=True),
                 dict(join=1, seed_alive=False), dict(join=1, seed_expected=True),
                 dict(join=1, seed_args=('--join',))):
        assert start(**case) == ['spawn'], case
print('K33 start order: a new store waits for its live seed to be up, nothing else waits PASS')

# A test killed with SIGKILL runs no teardown: the janitor stops what it had registered.
import os, select, signal, subprocess
if hasattr(os, 'pidfd_open'):
    owner = subprocess.Popen([sys.executable, '-c', '''
import subprocess, sys, time
sys.path.insert(0, sys.argv[1])
import k33_daemons as k
p = subprocess.Popen(['sleep', '60'], start_new_session=True, stdout=subprocess.DEVNULL)
k.guard('pid', p.pid)
print(p.pid, flush=True)
time.sleep(60)
''', str(Path(__file__).resolve().parent)], stdout=subprocess.PIPE, text=True, start_new_session=True)
    child = os.pidfd_open(int(owner.stdout.readline()))
    try:
        os.killpg(owner.pid, signal.SIGKILL)
        owner.wait()
        assert select.select([child], [], [], 10)[0], 'the registered process outlived its killed test'
    finally:
        try:
            signal.pidfd_send_signal(child, signal.SIGKILL)
        except ProcessLookupError:
            pass
        os.close(child)
    print('K33 killed test: the janitor stops the registered process PASS')
