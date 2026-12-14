#!/usr/bin/env python3
"""K262: a pread() beside a pwrite() of the same mount returns one version, never a mix.

Phase 9 of scripts/evidence/k14/k14_atomic_cluster.sh: three daemons, one writer rewriting eight 1 MiB regions of a
file and a reader per region, all on one mount; every 512 KiB read lies inside one pwrite()'s region.
Skipped (NOTRUN, exit 0) without /dev/fuse, fusermount3 or efs-fuse.
"""
import os, shutil, socket, subprocess, sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from k33_daemons import fuse_ok  # noqa: E402

root = Path(__file__).resolve().parents[1]
if not fuse_ok():
    print('NOTRUN: no /dev/fuse, fusermount3 or efs-fuse')
    sys.exit(0)


# K262's own ports, below the kernel's ephemeral range and clear of 17000-17999 and 1981; EFS_EVIDENCE_PORTS overrides.
LOW, HIGH = map(int, os.environ.get('EFS_EVIDENCE_PORTS', '31000-31999').split('-'))


def take_base():
    """(lock, port base) whose next three ports are free. The lock, an abstract socket the kernel drops with this
    process, keeps another copy of this test off the block until efsd listens there."""
    for base in range(LOW - 1, HIGH - 2, 4):
        lock, socks = socket.socket(socket.AF_UNIX), [socket.socket() for _ in range(3)]
        try:
            lock.bind(f'\0efs-k262-ports-{base}')
            for i, s in enumerate(socks, 1):
                s.bind(('127.0.0.1', base + i))
            return lock, base
        except OSError:
            lock.close()
        finally:
            for s in socks:
                s.close()
    sys.exit(f'no three free ports in {LOW}-{HIGH}')


work = Path(tempfile.mkdtemp(prefix='efs-k262-', dir=os.environ.get('TMPDIR')))
script = str(root / 'scripts/evidence/k14/k14_atomic_cluster.sh')
lock, base = take_base()
args = [str(root), str(work / 'run'), str(base)]
env = {k: v for k, v in os.environ.items() if not k.startswith('EFS_FAULT_')}
env.update(K14_PHASES='9', K14_TRANSPORT=env.get('EFS_TRANSPORT') or 'tcp')
try:
    r = subprocess.run(['bash', script, 'run', *args], env=env, capture_output=True, text=True, timeout=300)
finally:
    subprocess.run(['bash', script, 'stop', *args], env=env, capture_output=True, timeout=120)
if r.returncode:
    print(r.stdout[-4000:], r.stderr[-2000:], 'kept', work)
    sys.exit(1)
print('\n'.join(l for l in r.stdout.splitlines() if 'p9' in l))
shutil.rmtree(work, ignore_errors=True)
print('test_k262_same_mount: ok')
