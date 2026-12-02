#!/usr/bin/env python3
"""K190 piece 3: one sequential writer's rate.

stream_rate.py MIB SYNC_MIB [WRITE_KIB]    run from a built tree (its binaries and tests/k33_daemons.py)

Three members on one host, a fresh cluster per call. One mount writes a new file of MIB MiB with write() calls of
WRITE_KIB KiB (default 1024; 128 is one chunk of this build and what cp uses), with an fsync() after every SYNC_MIB MiB (0: none on the way), then fsync() and close(). The time is open() to close().
With K190_REWRITE=1 the file is written and synced once first (not timed) and then overwritten in place with other
bytes, the timed pass: no write extends the file. A second mount then compares size and content. pub_units and pub_sets are the members' own counts of publication units
and transaction sets (their last "raft-obs-w77:" lines, EFS_RAFT_OBS=1): they show which publication path the file
took. Prints one "RESULT {json}" line. Exit 1 on an errno, a wrong read-back or a member without observation lines.
"""
import hashlib
import json
import os
import re
import shutil
import struct
import sys
import tempfile
import time
from pathlib import Path

MB = 1 << 20


def main():
    mib, every = int(sys.argv[1]), int(sys.argv[2])
    step = int(sys.argv[3]) * 1024 if len(sys.argv) > 3 else MB
    sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'tests'))
    from k33_daemons import Cluster, Mount, fuse_ok
    assert fuse_ok(), 'NOTRUN: FUSE unavailable'
    work = Path(tempfile.mkdtemp(prefix='efs-k190s-', dir=os.environ.get('TMPDIR'))).resolve()
    env = {k: v for k, v in os.environ.items() if not k.startswith(('EFS_FAULT_', 'EFS_TEST_'))}
    env.update(EFS_TRANSPORT='tcp', EFS_RAFT_OBS='1')
    base = bytearray(os.urandom(step))

    salt = [0]

    def block(i):  # every 4 KiB differs from every other, so no two chunks are one object
        for off in range(0, step, 4096):
            base[off:off + 8] = struct.pack('<Q', i * step + off + salt[0] * (1 << 50))
        return bytes(base)

    blocks = mib * MB // step
    assert blocks * step == mib * MB and (not every or every * MB % step == 0), 'whole calls only'
    c = Cluster(work, 'k190s', [1, 2, 3], env)
    mounts = []
    try:
        for i in (1, 2, 3):
            c.start(i, join=None if i == 1 else 1, quota='8G')
        for i in (1, 2, 3):
            c.wait_log(i, r'raft-host: formed: 3 members')
        # K232: a mount made before group 2 has a leader pays a paced wait on its first fsync(); not what this measures
        c.leader_placement(1)
        w = Mount(c, 1, 'w', env=env)
        mounts.append(w)
        syncs = []

        def sync(fd):
            t = time.monotonic()
            os.fsync(fd)
            syncs.append(time.monotonic() - t)

        rewrite = os.environ.get('K190_REWRITE') == '1'
        if rewrite:  # the first pass makes the file; the timed pass changes every byte of it
            fd = os.open(w.path / 'stream', os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
            for i in range(blocks):
                assert os.write(fd, block(i)) == step, 'short write'
            os.fsync(fd)
            os.close(fd)
            salt[0] = 1
        t0 = time.monotonic()
        fd = os.open(w.path / 'stream', os.O_WRONLY if rewrite else os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
        for i in range(blocks):
            data = block(i)
            assert os.write(fd, data) == step, 'short write'
            if every and (i + 1) * step % (every * MB) == 0 and i + 1 < blocks:
                sync(fd)
        sync(fd)
        t = time.monotonic()
        os.close(fd)
        end = time.monotonic()
        time.sleep(6)  # the members print their counters every 5 s
        counts = {'pub_units': 0, 'pub_sets': 0}
        for i in (1, 2, 3):
            log = c.log(i)
            assert 'raft-obs' in log, f'member {i} printed no observation lines'
            lines = [x for x in log.splitlines() if 'raft-obs-w77: pub_units=' in x]
            for k in counts:  # the line is printed only once a count is not zero
                counts[k] += int(re.search(rf'\b{k}=(\d+)', lines[-1])[1]) if lines else 0
        r = Mount(c, 2, 'r', env=env)
        mounts.append(r)
        want, got = hashlib.sha256(), hashlib.sha256()
        for i in range(blocks):
            want.update(block(i))
        size = os.stat(r.path / 'stream').st_size
        with open(r.path / 'stream', 'rb', buffering=0) as f:
            while True:
                data = f.read(MB)
                if not data:
                    break
                got.update(data)
        text = w.text()
        out = dict(mib=mib, sync_mib=every, write_kib=step // 1024, seconds=round(end - t0, 3), mib_s=round(mib / (end - t0), 1),
                   fsyncs=len(syncs), fsync_p50_ms=round(1000 * sorted(syncs)[len(syncs) // 2], 1),
                   fsync_max_ms=round(1000 * max(syncs), 1), last_fsync_ms=round(1000 * syncs[-1], 1),
                   close_ms=round(1000 * (end - t), 1), **counts, report_stale=text.count('report-stale: chunks='),
                   sync_fail=text.count('report-sync-fail'), size_ok=size == mib * MB,
                   content_ok=want.digest() == got.digest())
        print('RESULT ' + json.dumps(out), flush=True)
        return 0 if out['size_ok'] and out['content_ok'] else 1
    finally:
        for m in mounts:
            m.close()
        c.stop_all()
        shutil.rmtree(work, ignore_errors=True)


if __name__ == '__main__':
    sys.exit(main())
