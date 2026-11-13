#!/usr/bin/env python3
"""One owned private TCP cluster: publish before STOP, then fsync for proof.
Linux/FUSE; build efsd efs-fuse efs-mgmt tests/faults/efsd first.
Run under the host cooperative lock. OUT must be new, outside Git.
No product instrumentation. gdb snapshots pause only this fixture's FUSE.
"""
import hashlib
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import threading
import time


def ident(pid):
    p = Path('/proc') / str(pid)
    return dict(pid=pid, exe=str((p/'exe').resolve()),
                start=(p/'stat').read_text().rsplit(')', 1)[1].split()[19],
                cmd=(p/'cmdline').read_bytes().replace(b'\0', b' ').decode(),
                uid=p.stat().st_uid)


def checked(pid, expected):
    now = ident(pid)
    assert now == expected, (now, expected)
    assert now['uid'] == os.getuid()


if len(sys.argv) > 1 and sys.argv[1] == '--guard':
    expected = json.loads(sys.argv[2])
    time.sleep(43)
    try:
        checked(expected['pid'], expected)
        os.kill(expected['pid'], signal.SIGCONT)
        print('independent guard SIGCONT', time.time(), expected, flush=True)
    except (OSError, AssertionError) as e:
        print('guard refused changed/exited process:', repr(e), flush=True)
    sys.exit(0)

source = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(source/'tests'))
import k33_daemons as k  # noqa: E402
out = Path(sys.argv[1]).resolve()
out.mkdir()
if not k.fuse_ok():
    sys.exit('NOTRUN: FUSE prerequisites unavailable')
work = out/'fixture'
work.mkdir()
env = {x:v for x,v in os.environ.items() if not x.startswith('EFS_FAULT_')}
env.update(EFS_TRANSPORT='tcp', EFS_RPC_PROF='1')
c = k.Cluster(work, 'c', (1,2,3), env)
events = open(out/'events.jsonl', 'a', buffering=1)
mu = threading.Lock()
def event(kind, **kw):
    with mu:
        events.write(json.dumps(dict(event=kind, wall=time.time(), mono=time.monotonic(), **kw))+'\n')
        print(kind, kw, flush=True)
fd = -1
member = None
guard = None
th = None
box = {}
try:
    for i in (1,2,3): c.start(i, join=None if i==1 else 1)
    c.wait_voters((1,2,3), lambda i,v: v=={0:(1,7), 2:(1,7)})
    k.place_leaders(c, 3, groups=(0,2), timeout=15)
    m = k.Mount(c, 1, 'mnt')
    member = ident(c.procs[3].pid)
    assert member['exe'] == str(k.EFSD.resolve())
    assert str(c.dir/'n3') in member['cmd']
    fuse = ident(m.p.pid)
    assert fuse['exe'] == str(k.FUSE.resolve())
    event('owned-processes', member=member, fuse=fuse, ports=c.ports,
          daemon_sha256=hashlib.sha256(k.EFSD.read_bytes()).hexdigest(),
          fuse_sha256=hashlib.sha256(k.FUSE.read_bytes()).hexdigest())
    data = bytes(range(256))*1024
    path = m.path/'prepublished'
    fd = os.open(path, os.O_CREAT|os.O_EXCL|os.O_WRONLY, 0o600)
    assert os.write(fd, data)==len(data)
    os.close(fd); fd=-1
    event('write-close-complete', bytes=len(data), sha256=hashlib.sha256(data).hexdigest())
    fd = os.open(path, os.O_RDWR)
    guard_log = open(out/'guard.txt', 'w')
    guard = subprocess.Popen([sys.executable, __file__, '--guard', json.dumps(member)],
                             stdout=guard_log, stderr=subprocess.STDOUT)
    checked(member['pid'], member)
    os.kill(member['pid'], signal.SIGSTOP)
    stopped = time.monotonic()
    event('STOP', process=member)
    def fsync():
        event('fsync-start')
        start = time.monotonic()
        try:
            os.fsync(fd)
            box['errno']=0
        except OSError as e:
            box['errno']=e.errno
        box['elapsed']=time.monotonic()-start
        event('fsync-end', **box)
    th = threading.Thread(target=fsync, daemon=True)
    th.start()
    try:
        for at in (10,25):
            time.sleep(max(0, stopped+at-time.monotonic()))
            checked(fuse['pid'], fuse)
            event('stack-start', at=at, pid=fuse['pid'])
            with open(out/f'stack-{at}.txt', 'w') as log:
                try:
                    r=subprocess.run(['gdb','-q','-batch','-p',str(fuse['pid']),
                        '-ex','set pagination off','-ex','thread apply all bt full','-ex','detach'],
                        stdout=log, stderr=subprocess.STDOUT, timeout=12)
                    event('stack-end', at=at, rc=r.returncode)
                except subprocess.TimeoutExpired:
                    event('stack-timeout', at=at)
        time.sleep(max(0, stopped+40-time.monotonic()))
    finally:
        checked(member['pid'], member)
        os.kill(member['pid'], signal.SIGCONT)
        event('CONT', process=member)
    th.join(timeout=40)
    assert not th.is_alive(), 'fsync still pending after resume+40s'
    assert box['errno']==0, box
    os.close(fd); fd=-1
    assert path.read_bytes()==data
    event('integrity-PASS', elapsed=box['elapsed'])
    print('LIVE RESULT: fsync success; freeze=40s; elapsed', box['elapsed'], flush=True)
finally:
    if member:
        try:
            checked(member['pid'], member)
            os.kill(member['pid'], signal.SIGCONT)
        except (OSError, AssertionError): pass
    if guard and guard.poll() is None:
        guard.terminate(); guard.wait(timeout=5)
    if fd>=0 and (not th or not th.is_alive()): os.close(fd)
    c.stop_all()
    event('cleanup', notes=c.notes)
    events.close()
