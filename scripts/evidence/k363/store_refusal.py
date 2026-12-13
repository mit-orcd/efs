#!/usr/bin/env python3
# Usage: store_refusal.py <writer commit> <reader commit>, on a Linux host that has both trees built at
# /data1/efs/src/<commit> (make test builds tests/faults/efsd and efs-fuse) and /data1/efs/bin/<commit>/efsd.
# Needs EFS_STORE_ROOT=/data1/efs/runs/<run> and TMPDIR=$EFS_STORE_ROOT/tmp. Formats a 3-member loopback cluster
# with the writer, starts the reader's efsd on each store, reports the refusal and every changed path, then
# restarts the writer on the same stores and reads the file back.
import hashlib, os, subprocess, sys, tempfile
from pathlib import Path

writer, reader = sys.argv[1], sys.argv[2]
tree = Path('/data1/efs/src') / writer
sys.path.insert(0, str(tree / 'tests'))
from k33_daemons import Cluster, Mount


def snap(d):
    out = {}
    for p in [d, *sorted(d.rglob('*'))]:
        s = p.lstat()
        h = hashlib.sha256(p.read_bytes()).hexdigest() if p.is_file() else ''
        out[str(p.relative_to(d))] = (s.st_mode, s.st_size, s.st_mtime_ns, h)
    return out


work = Path(tempfile.mkdtemp())
c = Cluster(work, 'fmt', [1, 2, 3], dict(os.environ))
data = os.urandom(3 << 20)
try:
    c.start(1)
    c.start(2, join=1)
    c.start(3, join=1)
    for i in (1, 2, 3):
        c.wait_log(i, r'raft-host: formed: 3 members')
    m = Mount(c, 1, 'mnt')
    (m.path / 'f').write_bytes(data)
    m.close()
    for i in (1, 2, 3):
        c.stop(i)
    for i in (1, 2, 3):
        store = c.dir / f'n{i}'
        before = snap(store)
        p = subprocess.run([f'/data1/efs/bin/{reader}/efsd', c.ep(i), str(store), '--quota', '1G',
                            '--writers', '2', '--discovery-port', '0'],
                           capture_output=True, text=True, timeout=60)
        after = snap(store)
        print(f'--- {reader} on node {i} store written by {writer}: exit {p.returncode}')
        print((p.stdout + p.stderr).strip())
        changed = sorted(k for k in before.keys() | after.keys() if before.get(k) != after.get(k))
        for k in changed:
            b, a = before.get(k), after.get(k)
            what = ('new' if not b else 'gone' if not a else
                    'content' if (b[1], b[3]) != (a[1], a[3]) and not (store / k).is_dir() else 'mtime only')
            print(f'  {k}: {what}')
        print(f'files+dirs {len(before)}, bytes {sum(v[1] for v in before.values() if v[3])}, changed: {changed}')
    c.restart(1)
    c.restart(2)
    c.restart(3)
    for i in (1, 2, 3):
        c.wait_log(i, r'raft-host: up raft_id=\d+ n=3 formed', timeout=60)
    c.wait_members([1, 2, 3], 3)
    m = Mount(c, 1, 'mnt2')
    print(f'--- {writer} restarted on the same stores: file intact: {(m.path / "f").read_bytes() == data}')
    m.close()
finally:
    c.stop_all()
