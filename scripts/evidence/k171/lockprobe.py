#!/usr/bin/env python3
"""K171: are fcntl record locks released when their owner closes, exits or is killed? Asked afterwards.

    python3 lockprobe.py <built tree>
"""
import errno, fcntl, os, signal, subprocess, sys, tempfile, shutil, time
from pathlib import Path


def holder(path, how):
    fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o644)
    other = os.open(path, os.O_RDONLY) if how == 'close-other' else None
    fcntl.lockf(fd, fcntl.LOCK_EX)
    if how == 'close':
        os.close(fd)
    elif how == 'close-other':
        os.close(other)
    elif how == 'exit':
        print('locked', flush=True)
        return
    print('locked', flush=True)
    time.sleep(60)


def asker(path):
    fd = os.open(path, os.O_RDWR)
    try:
        fcntl.lockf(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        print('granted', flush=True)
    except OSError as e:
        print(errno.errorcode[e.errno], flush=True)
    os._exit(0)


def main():
    if sys.argv[1] == 'holder':
        return holder(*sys.argv[2:])
    if sys.argv[1] == 'asker':
        return asker(sys.argv[2])
    tree = Path(sys.argv[1]).resolve()
    sys.path.insert(0, str(tree / 'tests'))
    import k33_daemons as k
    work = Path(tempfile.mkdtemp(prefix='efs-k171-lock-', dir=os.environ.get('TMPDIR')))
    env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
    env['EFS_TRANSPORT'] = 'tcp'
    c = k.Cluster(work, 'c', (1, 2, 3), env)
    try:
        for i in (1, 2, 3):
            c.start(i, join=None if i == 1 else 1)
        c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
        mounts = [k.Mount(c, 1, n, env=c.env) for n in ('m1', 'm2')]
        for how in ('close', 'close-other', 'exit', 'kill'):
            path = mounts[0].path / f'f-{how}'
            p = subprocess.Popen([sys.executable, __file__, 'holder', str(path), how],
                                 stdout=subprocess.PIPE, text=True)
            assert p.stdout.readline().strip() == 'locked'
            if how == 'exit':
                p.wait(timeout=40)
            elif how == 'kill':
                p.send_signal(signal.SIGKILL)
                p.wait(timeout=40)
            time.sleep(3)
            out = []
            for name, m in zip(('same mount', 'other mount'), mounts):
                r = subprocess.run([sys.executable, __file__, 'asker', str(m.path / f'f-{how}')],
                                   capture_output=True, text=True, timeout=40)
                out.append(f'{name}: {r.stdout.strip() or r.stderr.strip()[-200:]}')
            print(f'{how}: holder {"alive" if p.poll() is None else "gone"}; ' + '; '.join(out), flush=True)
            if p.poll() is None:
                p.send_signal(signal.SIGKILL)
                p.wait(timeout=40)
        for m in mounts:
            m.stop() if hasattr(m, 'stop') else None
    finally:
        c.stop_all()
        shutil.rmtree(work, ignore_errors=True)


main()
