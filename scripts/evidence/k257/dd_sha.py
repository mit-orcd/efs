#!/usr/bin/env python3
"""K257 gate: dd 2 GiB conv=fsync through one mount, SHA-256 on the writer, a second mount and a new mount.
usage: dd_sha.py TREE WORK. WORK on a disk. EFS_TRANSPORT (default tcp), EFS_RDMA_DEV, EFS_K257_IP (members; rxe0
needs the netdev's address)."""
import hashlib, os, random, subprocess, sys
from pathlib import Path

tree, work = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve()
sys.path.insert(0, str(tree / 'tests'))
import k33_daemons  # noqa: E402
from k33_daemons import Cluster, Mount, HOST  # noqa: E402

work.mkdir(parents=True)
src, h, rnd = work / 'src', hashlib.sha256(), random.Random(257)
with open(src, 'wb') as f:
    for _ in range(2048):
        block = rnd.randbytes(1 << 20)
        h.update(block)
        f.write(block)


def sha(path):
    with open(path, 'rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


env = {k: v for k, v in os.environ.items() if not k.startswith('EFS_FAULT_')}
env.setdefault('EFS_TRANSPORT', 'tcp')
ip = os.environ.get('EFS_K257_IP', HOST)
c = Cluster(work, 'c', [1, 2, 3], env, hosts={i: ip for i in (1, 2, 3)})
ok = False
try:
    c.start(1, quota='8G'); c.start(2, join=1, quota='8G'); c.start(3, join=1, quota='8G')
    for i in (1, 2, 3):
        c.wait_log(i, r'raft-host: formed: 3 members')
    a, b = Mount(c, 1, 'a'), Mount(c, 2, 'b')
    p = subprocess.run(['dd', f'if={src}', f'of={a.path}/f', 'bs=1M', 'conv=fsync'], capture_output=True, text=True)
    print('dd rc', p.returncode, p.stderr.strip().splitlines()[-1])
    got = {'writer': sha(a.path / 'f'), 'second': sha(b.path / 'f')}
    a.close()
    n = Mount(c, 3, 'new')
    got['new mount'] = sha(n.path / 'f')
    ok = p.returncode == 0 and set(got.values()) == {h.hexdigest()}
    print({k: v == h.hexdigest() for k, v in got.items()})
    print('transport', sorted({line.split(': ', 1)[-1] for log in [c.dir / f'n{i}.log' for i in (1, 2, 3)] + c.mount_logs
                               for line in log.read_text(errors='replace').splitlines() if ': transport ' in line})[:4])
finally:
    c.stop_all()
    src.unlink()
print('RESULT', 'PASS' if ok else 'FAIL')
sys.exit(not ok)
