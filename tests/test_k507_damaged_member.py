#!/usr/bin/env python3
"""K507: one member of three whose KV store cannot read a block (loopback, real efsd).

Files are created until node 3 has written segments. The data blocks of its segments are overwritten (index and
footer stay, so the store still opens): with node 3 stopped and then started again, so it meets the damage while
starting, or with the argument "live" under the running node 3, so it meets it while applying. Removing the old files makes
every member read their rows. Node 3 must halt the group, say so in raft-status, and nothing else may
change: the other two serve every call and hold the same keys.
"""
import os, re, struct, sys, tempfile, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from k33_daemons import (Cluster, EFSD, MGMT, Mount, mgmt, run_transport, fuse_ok,  # noqa: E402
                         assert_replicas_identical, place_leaders)

for b in (EFSD, MGMT):
    if not b.exists():
        sys.exit(f'{b} missing: run make first')
FILES = int(os.environ.get('K507_FILES', '30000'))
LIVE = sys.argv[1:] == ['live']

work = Path(tempfile.mkdtemp(prefix='efs-k507-', dir=os.environ.get('TMPDIR')))
env = dict(os.environ)
env['EFS_TRANSPORT'] = run_transport(env)
# the harness efsd is the fault build: a 1 MiB memtable writes segments after far fewer files (setup only)
env['EFS_FAULT_MEMTABLE_BYTES'] = str(1 << 20)
c = m = None
try:
    assert fuse_ok(), 'NOTRUN: no FUSE (/dev/fuse, fusermount3 or efs-fuse missing)'
    c = Cluster(work, 'k507', [1, 2, 3], env)
    for i in (1, 2, 3):
        c.start(i, join=1 if i > 1 else None)
    for i in (1, 2, 3):
        c.wait_log(i, r'raft-host: formed: 3 members', timeout=120)
    c.wait_voters([1, 2, 3], lambda i, v: v == {0: (1, 7), 2: (1, 7)})
    # node 3 must not lead: a damaged LEADER that fails a compaction first answers EIO until K545's step-down
    place_leaders(c, 1)
    m = Mount(c, 1, 'mnt')
    d = Path(m.path) / 'd'
    d.mkdir()
    n = 0
    segments = []
    while n < FILES:
        for _ in range(250):
            os.close(os.open(d / f'f{n:06d}', os.O_WRONLY | os.O_CREAT, 0o644))
            n += 1
        segments = sorted((c.dir / 'n3').rglob('*.sst'))
        if len(segments) >= 2:
            break
    assert segments, f'node 3 wrote no segment after {n} files'
    print(f'[k507] {n} files; node 3 has {len(segments)} segments')

    if not LIVE:
        c.stop(3)
    damaged = 0
    for s in sorted((c.dir / 'n3').rglob('*.sst')):
        with open(s, 'r+b') as f:
            size = f.seek(0, 2)
            f.seek(size - 32)
            index_at = struct.unpack('<Q', f.read(8))[0]
            assert 0 < index_at < size - 32, (s, index_at, size)
            # every block but each segment's first: that one can hold the membership record, and a member that
            # cannot read that at start refuses to start (fail closed), which is not the case under test
            klen = struct.unpack('<I', (f.seek(index_at), f.read(4))[1])[0]
            first_len = struct.unpack('<I', (f.seek(index_at + 4 + klen + 8), f.read(4))[1])[0]
            f.seek(first_len)
            f.write(b'\xff' * (index_at - first_len))
            damaged += index_at - first_len
    print(f'[k507] {damaged} data bytes overwritten on node 3')
    if not LIVE:
        c.restart(3)

    for i in range(n):
        os.unlink(d / f'f{i:06d}')      # every call must succeed: two members decide it
        if i % 500 == 499 and 'INCOMPATIBLE' in c.last_run(3):
            n_unlinked = i + 1
            break
    else:
        n_unlinked = n
    c.wait_log(3, r'kv-store: segment .*does not validate', timeout=60)
    c.wait_log(3, r'INCOMPATIBLE entry index=\d+ .*unreadable block', timeout=60)
    print(f'[k507] node 3 halted after at most {n_unlinked} unlinks')
    for i in range(n_unlinked, min(n, n_unlinked + 200)):
        os.unlink(d / f'f{i:06d}')      # and calls still succeed with it halted
    rc, out = mgmt(env, 'raft-status', c.ep(3))
    assert rc == 0 and re.search(r'halted: unreadable KV block', out), out
    print('\n'.join(x for x in c.last_run(3).splitlines() if 'kv-store' in x or 'INCOMPATIBLE' in x)[:1500])
    rc, out = mgmt(env, 'status', c.ep(1))
    print('\n'.join(x for x in out.splitlines() if 'node 3' in x))
    assert 'BAD' in out, out
    # no endless re-ask: a member that cannot read its store stops asking for images
    imports = c.last_run(3).count('raft-snap: import start')
    print(f'[k507] node 3 started {imports} image import(s)')
    assert imports <= 4, imports
    assert_replicas_identical(c, nodes=[1, 2])
    c.check_alive()
    print('[k507] PASS')
finally:
    if m:
        m.close()
    if c:
        c.stop_all()
