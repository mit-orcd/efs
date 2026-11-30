#!/usr/bin/env python3
"""reclaim_flush_fire.py: make a running mount upload chunks from the writing thread (the cache-slot flush inside
efs_dcache_maybe_reclaim, taken while the dirty cache is over twice EFS_DCACHE_BYTES), the one path to the REPORT ask
made under the cache locks.

Three loopback members, a writing mount with EFS_DCACHE_BYTES=1048576 and EFS_DCACHE_TRACE=1, and a second mount that
reads. Every member answers a fragment PUT 1 s late, so the 16 flush threads are soon all waiting and whole chunks stay
dirty. 100 files get one 128 KiB write() each and stay open; after each, twenty 4 KiB pwrite()s into one more file make
the calls that probe cache slots. Then the delay is removed, every file is closed and read through the second mount.
An argument sets the number of files.
One JSON line: `flushes_from_writer` counts the mount's `snap-inner` trace lines, one per upload that path started.
How often the ask itself was made needs a build that records it (the page says which lines).
Needs `make tests/faults/efsd efs-fuse efs-mgmt` and FUSE.
"""
import json, mmap, os, shutil, sys, tempfile, time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'tests'))
from k33_daemons import Cluster, Mount, fuse_ok  # noqa: E402

if not fuse_ok():
    sys.exit('NOTRUN: needs FUSE')
FILES, PROBES, CHUNK = int(sys.argv[1]) if sys.argv[1:] else 100, 20, 128 << 10
work = Path(tempfile.mkdtemp(prefix='efs-k171f-', dir=os.environ.get('TMPDIR')))
env = {key: v for key, v in os.environ.items() if not key.startswith('EFS_FAULT_')}
env.update(EFS_TRANSPORT='tcp')
c = Cluster(work, 'k171f', [1, 2, 3], env)
try:
    faults = [work / f'fault{i}' for i in (1, 2, 3)]
    for i in (1, 2, 3):
        c.start(i, join=None if i == 1 else 1, extra_env={'EFS_FAULT_DEST_FILE': str(faults[i - 1])})
    for i in (1, 2, 3):
        c.wait_log(i, r'raft-host: formed: 3 members')
    A = Mount(c, 1, 'a', env={**env, 'EFS_DCACHE_TRACE': '1', 'EFS_DCACHE_BYTES': '1048576'})
    B = Mount(c, 2, 'b', env=env)
    block = mmap.mmap(-1, CHUNK)
    block.write(os.urandom(CHUNK))
    probe = os.open(A.path / 'probe', os.O_WRONLY | os.O_CREAT, 0o644)
    assert os.pwrite(probe, block, 0) == CHUNK
    for f in faults:
        f.write_text('slow:1000 put\n')
    began, held = time.monotonic(), []
    for n in range(FILES):
        fd = os.open(A.path / f'f{n}', os.O_WRONLY | os.O_CREAT, 0o644)
        assert os.pwrite(fd, block, 0) == CHUNK
        held.append(fd)
        for k in range(PROBES):
            assert os.pwrite(probe, block[:4096], (k % 32) * 4096) == 4096
    wrote = time.monotonic() - began
    for f in faults:
        f.unlink()
    for fd in held + [probe]:
        os.close(fd)
    wrong = sum((B.path / f'f{n}').read_bytes() != block[:] for n in range(FILES))
    print(json.dumps(dict(files=FILES, write_seconds=round(wrote, 1),
                          flushes_from_writer=A.text().count(' snap-inner'), files_wrong_after_close=wrong)))
    B.close()
    A.close()
except BaseException:
    print(f'kept {work}', file=sys.stderr)
    c.stop_all()
    raise
c.stop_all()
shutil.rmtree(work, ignore_errors=True)
raise SystemExit(1 if wrong else 0)
