#!/usr/bin/env python3
"""K178: three loopback members over RDMA, then the same mount several ways.

  rdma_mounts.py TREE WORK OUT [CASE...]

CASE: fg | daemon | daemon-strace | daemon-forksafe | client-sh | client-sh-fg
Env as qualify.py's loopback fixture: EFS_TRANSPORT=rdma, EFS_RDMA_DEV=rxe0.
Ports 18680-18682. Stops only processes it started."""
import json, os, re, signal, subprocess, sys, time
from pathlib import Path

tree, work, out = (Path(a).resolve() for a in sys.argv[1:4])
cases = sys.argv[4:]
sys.path.insert(0, str(tree / 'tests'))
import k33_daemons as K

work.mkdir(); out.mkdir(parents=True)
(work / 'tmp').mkdir()
env = {k: v for k, v in os.environ.items() if not k.startswith(('EFS_', 'LD_PRELOAD'))}
env.update(EFS_TRANSPORT='rdma', EFS_RDMA_DEV='rxe0', TMPDIR=str(work / 'tmp'))
c = K.Cluster(work, 'cluster', [1, 2, 3], env)
for held in c.held:
    held.close()
c.ports = {1: 18680, 2: 18681, 3: 18682}
c.held = [K.hold_port('127.0.0.1', p) for p in c.ports.values()]
assert all(c.held), 'port in use'
results = []


def listed(path):
    return f' {path} fuse' in Path('/proc/mounts').read_text()


def use(path):
    f = path / 'k178-file'
    fd = os.open(f, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        os.write(fd, b'k178' * 1024)
        os.fsync(fd)
    finally:
        os.close(fd)
    assert f.read_bytes() == b'k178' * 1024
    f.unlink()
    return 'create, write, fsync, read, unlink ok'


def mine(pid, path):
    try:
        argv = Path(f'/proc/{pid}/cmdline').read_bytes().split(b'\0')
    except OSError:
        return False
    return str(path).encode() in argv


def one(n, case):
    mnt = work / f'mnt-{n}-{case}'
    mnt.mkdir()
    logp = out / f'{n}-{case}.log'
    e = dict(env)
    argv = [str(tree / 'efs-fuse'), c.ep(1), str(mnt)]
    if case == 'fg':
        argv.append('-f')
    elif case == 'daemon-strace':
        argv = ['strace', '-f', '-y', '-tt', '-e', 'trace=openat,clone,clone3,fork,ioctl,write',
                '-o', str(out / f'{n}-{case}.strace')] + argv
    elif case == 'daemon-forksafe':
        e.update(IBV_FORK_SAFE='1', RDMAV_FORK_SAFE='1')
    elif case.startswith('client-sh'):
        e['EFS_FUSE_LOG'] = str(logp)
        argv = ['scripts/client.sh', c.ep(1), str(mnt)] + (['-f'] if case.endswith('fg') else [])
    rec = dict(n=n, case=case, argv=argv, start=time.time())
    sink = logp if not case.startswith('client-sh') else out / f'{n}-{case}.client-sh.log'
    with open(sink, 'w') as log:
        p = subprocess.Popen(argv, cwd=tree, env=e, stdout=log, stderr=subprocess.STDOUT,
                             start_new_session=True)
        try:
            end = time.time() + 45
            while time.time() < end and not listed(mnt) and p.poll() is None:
                time.sleep(0.1)
            if case.startswith('daemon') or case == 'client-sh':
                try:
                    p.wait(timeout=45)
                except subprocess.TimeoutExpired:
                    rec['parent'] = 'still running after 45 s'
            rec['seconds'] = round(time.time() - rec['start'], 2)
            rec['mounted'] = listed(mnt)
            rec['rc'] = p.poll()
            if rec['mounted']:
                try:
                    rec['calls'] = use(mnt)
                except Exception as x:
                    rec['calls'] = repr(x)
        finally:
            if listed(mnt):
                subprocess.run(['fusermount3', '-u', str(mnt)], timeout=30)
            time.sleep(1)
            # Only processes this case started: the launcher's own group, and
            # daemons whose pid is in this case's log and which name this mount.
            text = logp.read_text(errors='replace') if logp.exists() else ''
            for pid in map(int, re.findall(r'efs-fuse daemon pid=(\d+)', text)):
                if mine(pid, mnt):
                    rec.setdefault('killed', []).append(pid)
                    os.kill(pid, signal.SIGKILL)
            try:
                p.wait(timeout=30)
            except subprocess.TimeoutExpired:
                rec.setdefault('killed', []).append(p.pid)
                p.kill(); p.wait()
            rec['final_rc'] = p.returncode
            rec['left_mounted'] = listed(mnt)
    text = logp.read_text(errors='replace') if logp.exists() else ''
    rec['send_failed'] = len(re.findall(r'RDMA send type=\d+ FAILED', text))
    rec['first_lines'] = [l for l in text.splitlines()
                          if re.search(r'CQ moderation|transport up|FAILED|conn sends|Could not|ERROR', l)][:5]
    results.append(rec)
    print(json.dumps({k: rec.get(k) for k in ('n', 'case', 'mounted', 'rc', 'final_rc', 'seconds',
                                              'send_failed', 'calls', 'killed', 'left_mounted')}), flush=True)


try:
    for i in (1, 2, 3):
        c.start(i, join=None if i == 1 else 1)
        time.sleep(1)
    for i in (2, 3, 1):
        c.wait_log(i, r'raft-host: formed: 3 members', timeout=120)
    for n, case in enumerate(cases, 1):
        one(n, case)
finally:
    (out / 'results.json').write_text(json.dumps(results, indent=1))
    c.stop_all()
    for p in c.dir.glob('n*.log'):
        (out / p.name).write_bytes(p.read_bytes())
