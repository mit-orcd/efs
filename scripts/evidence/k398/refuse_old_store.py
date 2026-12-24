#!/usr/bin/env python3
"""1.0.2: what an operator with a 1.0 or 1.0.1 store sees, and what the refused start leaves behind. No mount.

EFS_OLD_DIR names a built old tree (v1.0.0-alpha, or a 1.0.1 candidate). Three members: the old daemons form and stop,
each member's store is listed (every file's mode, size, SHA-256 and mtime), this tree's daemon is started on it, the
store is listed again, and the old daemons are started on it. EFS_OLD_INIT=0 for a build without --init-cluster (1.0).
Run from the repository root: EFS_OLD_DIR=... python3 scripts/evidence/k398/refuse_old_store.py
"""
import hashlib, os, subprocess, sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'tests'))
import k33_daemons as k

old = Path(os.environ['EFS_OLD_DIR']).resolve()
new = k.EFSD
env = {key: val for key, val in os.environ.items() if not key.startswith(('EFS_FAULT_', 'EFS_OLD_'))}
work = Path(tempfile.mkdtemp(prefix='efs-old-store-', dir=os.environ.get('TMPDIR'))).resolve()
c = k.Cluster(work, 'old', [1, 2, 3], env)


def listing(store):
    out = {}
    for p in sorted(store.rglob('*')):
        s = p.lstat()
        body = hashlib.sha256(p.read_bytes()).hexdigest() if p.is_file() else ''
        out[str(p.relative_to(store))] = (oct(s.st_mode), s.st_size if p.is_file() else 0, body, s.st_mtime_ns)
    return out


def up():
    c.start(2, join=1, init=False)
    c.start(3, join=1, init=False)
    c.wait_members([1, 2, 3], 3)


try:
    k.EFSD, k.MGMT = old / 'efsd', old / 'efs-mgmt'
    c.start(1, init=os.environ.get('EFS_OLD_INIT', '1') == '1')
    up()
    rc, out = k.mgmt(env, 'raft-mkfs', c.ep(1))
    for _ in range(60):
        if rc == 0:
            break
        rc, out = k.mgmt(env, 'raft-mkfs', c.ep(1))
    assert rc == 0, out
    c.stop_all()
    for i in (1, 2, 3):
        store = c.dir / f'n{i}'
        before = listing(store)
        start = [str(new), c.ep(i), str(store)] if i == 1 else \
            [str(new), '--join', c.ep(1), '--listen', c.ep(i), str(store)]
        p = subprocess.run(start + ['--quota', '1G', '--writers', '2', '--discovery-port', '0'], env=env,
                           capture_output=True, text=True, timeout=60)
        after = listing(store)
        print(f'member {i}: exit {p.returncode}, {len(before)} entries before, {len(after)} after')
        for line in (p.stdout + p.stderr).splitlines():
            print('  | ' + line)
        for n in sorted(set(before) | set(after)):
            a, b = before.get(n), after.get(n)
            if a != b:
                what = 'added' if a is None else 'removed' if b is None else \
                    'mtime only' if a[:3] == b[:3] else 'CHANGED'
                print(f'  {what}: {n}')
        assert p.returncode == 1 and 'identity.bin is of another version' in p.stdout + p.stderr
    c._first = {1}
    c.start(1, init=False)
    up()
    rc, out = k.mgmt(env, 'raft-status', c.ep(1))
    assert rc == 0, out
    print('the old build starts again: three members, raft-status rc=0\nPASS')
finally:
    c.stop_all()
