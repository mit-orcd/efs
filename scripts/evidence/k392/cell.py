#!/usr/bin/env python3
"""EFS_EVIDENCE_PORTS=lo-hi EFS_STORE_ROOT=... TMPDIR=... [WARM=n] python3 cell.py <built tree> <harness dir>

K392, the own_chmod cell of scripts/evidence/k220/mount_check.py alone, non-root, on three TCP members on one host.
WARM=n: n write()s on the descriptor before the chmod. The harness dir holds tests/; efsd and efs-fuse are the
tree's. Exit 0: write() returned its count; 1: EIO; 125: create refused at the export root."""
import errno, os, stat, sys, tempfile
from pathlib import Path
tree, harness = Path(sys.argv[1]), Path(sys.argv[2])
sys.path.insert(0, str(harness / 'tests'))
import k33_daemons  # noqa: E402
from k33_daemons import Cluster, Mount, fuse_ok  # noqa: E402
k33_daemons.EFSD, k33_daemons.MGMT, k33_daemons.FUSE = tree / 'efsd', tree / 'efs-mgmt', tree / 'efs-fuse'
assert os.getuid() != 0 and fuse_ok()
work = Path(tempfile.mkdtemp(prefix='c-', dir=os.environ['TMPDIR']))
env = dict({k: v for k, v in os.environ.items() if not k.startswith('EFS_FAULT_')}, EFS_TRANSPORT='tcp')
c = Cluster(work, 'c', [1, 2, 3], env)
result, rc = 'setup failed', 2
try:
    for i in (1, 2, 3):
        c.start(i, join=None if i == 1 else 1, quota='2G')
    c.wait_members((1, 2, 3), 3, timeout=120)
    a, b = Mount(c, 1, 'a'), Mount(c, 2, 'b')
    p = a.path / 'own_chmod'
    try:
        os.close(os.open(p, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o755))
    except PermissionError:
        rc = 125
        raise SystemExit(125)
    fd = os.open(p, os.O_WRONLY)
    try:
        for _ in range(int(os.environ.get('WARM', '0'))):
            assert os.write(fd, b'a' * 4096) == 4096
        os.chmod(p, 0o6755)
        try:
            got = os.write(fd, b'b' * 4096)
            os.fsync(fd)
            result = f'write()={got} mode {oct(stat.S_IMODE(os.stat(b.path / "own_chmod").st_mode))}'
            rc = 0 if got == 4096 else 2
        except OSError as e:
            result = f'write/fsync errno={errno.errorcode[e.errno]}'
            rc = 1 if e.errno == errno.EIO else 2
    finally:
        try:
            os.close(fd)
        except OSError as e:
            result += f' close errno={errno.errorcode[e.errno]}'
    a.close()
    b.close()
finally:
    said = sum(f.read_text(errors='replace').count('apply setattr rc=-14') for f in c.dir.glob('n[123].log'))
    c.stop_all()
    print(f'RESULT {result}; member "apply setattr rc=-14" lines: {said}', flush=True)
sys.exit(rc)
