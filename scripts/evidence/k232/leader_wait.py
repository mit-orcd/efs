#!/usr/bin/env python3
"""K232 part 2: what a mount's fsync() waits for while a metadata group has no leader, on demand.

leader_wait.py    run from a tree built with `make EFS_FAULTS=1 efsd efs-fuse efs-mgmt`, after
                  `scripts/evidence/k232/hold.py TREE` (the group-2 election hold) and, for the refusal count,
                  `scripts/evidence/k232/probe.py TREE`

Three members, a fresh cluster, group 2 held leaderless (EFS_FAULT_GROUP_ELECT_HOLD_FILE). A mount on member 1 writes
files of 128 KiB and fsync()s each, timed. The first call that needs a group-2 shard waits. 1.0 s after the first
write the hold is lifted; the harness notes when a member logs "group=2 became leader". Prints one "RESULT {json}"
line: per file the fsync time, `lag_ms` = the slowest fsync's end minus the moment group 2's leader was elected (what
the application waits for after the election), the number of refused session commands the mount counted (probe.py)
and whether every file read back exact from a second mount. Exit 1 on an errno or a wrong read-back."""
import json
import os
import re
import shutil
import sys
import tempfile
import threading
import time
from pathlib import Path

KB = 1 << 10


def main():
    sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'tests'))
    from k33_daemons import Cluster, Mount, fuse_ok
    assert fuse_ok(), 'NOTRUN: FUSE unavailable'
    work = Path(tempfile.mkdtemp(prefix='efs-k232w-', dir=os.environ.get('TMPDIR'))).resolve()
    gate = work / 'hold'
    gate.write_text(os.environ.get('K232_HOLD', '2'))   # K232_HOLD=9: no group held, the natural election
    env = {k: v for k, v in os.environ.items() if not k.startswith(('EFS_FAULT_', 'EFS_TEST_'))}
    env.update(EFS_TRANSPORT='tcp', EFS_FAULT_GROUP_ELECT_HOLD_FILE=str(gate), EFS_FAULT_RAFT_ELECT_LOG='1')
    c = Cluster(work, 'k232w', [1, 2, 3], env)
    mounts = []
    elected = {}
    stop = threading.Event()

    def watch():
        while not stop.is_set():
            for i in (1, 2, 3):
                if 'at' not in elected and re.search(r'raft: group=2 became leader', c.log(i)):
                    elected['at'] = time.monotonic()
            time.sleep(0.005)

    try:
        for i in (1, 2, 3):
            c.start(i, join=None if i == 1 else 1, quota='8G')
        for i in (1, 2, 3):
            c.wait_log(i, r'raft-host: formed: 3 members')
        lift, mount = {}, {'failed': 0, 'group2_refusals': 0}

        def lifter():
            time.sleep(1.0)
            lift['at'] = time.monotonic()
            gate.unlink()
        mounting = os.environ.get('K232_MOUNT')   # K232_MOUNT=1: the hold is lifted 1 s after the mount starts, not after its first write
        if mounting:
            threading.Thread(target=lifter, daemon=True).start()
        t_mount = time.monotonic()
        w = None
        for k in range(8):   # a session whose shard is in the held group cannot start: mount again for a new one
            try:
                m = Mount(c, 1, f'w{k}', env=env)
            except AssertionError:
                mount['failed'] += 1
                continue
            mounts.append(m)
            w = m
            break
        mount['ms'] = round(1000 * (time.monotonic() - t_mount), 1)
        if w:
            mount['group2_refusals'] = len(re.findall(r'probe-busy .*group=2 ', w.text()))
        assert w, 'no mount with a session in group 0'
        before = len(w.text())
        threading.Thread(target=watch, daemon=True).start()
        if not mounting:
            threading.Thread(target=lifter, daemon=True).start()
        ms, ends, errors, blobs = {}, {}, {}, {}

        def one(n):   # a thread each: which files live in the held group is chance
            blob = os.urandom(128 * KB)
            try:
                fd = os.open(w.path / f'f{n}', os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
                os.write(fd, blob)
                t = time.monotonic()
                os.fsync(fd)
                ends[n] = time.monotonic()
                ms[n] = round(1000 * (ends[n] - t), 1)
                os.close(fd)
                blobs[n] = blob
            except OSError as e:
                errors[n] = e.errno
        ths = [threading.Thread(target=one, args=(n,)) for n in range(16)]
        for th in ths:
            th.start()
        for th in ths:
            th.join()
        ends = list(ends.values())
        ms = sorted(ms.values())
        text = w.text()[before:]
        same = not errors
        if same:
            r = Mount(c, 3, 'r', env=env)
            mounts.append(r)
            same = all((r.path / f'f{n}').read_bytes() == b for n, b in blobs.items())
        lag = round(1000 * (max(ends) - elected['at']), 1) if ends and 'at' in elected else None
        out = dict(fsync_ms=ms, max_ms=max(ms) if ms else None, lag_ms=lag,
                   election_after_lift_ms=round(1000 * (elected['at'] - lift['at']), 1) if 'at' in elected and 'at' in lift else None,
                   errors=errors, content_ok=same, mount=mount,
                   session_refusals=len(re.findall(r'probe-busy ', text)),
                   session_pauses=len(re.findall(r"probe-rpc session_command_reply", text)),
                   deleg_refusals=len(re.findall(r"probe-deleg ", text)))
        print('RESULT ' + json.dumps(out), flush=True)
        keep = os.environ.get('K232_KEEP')
        if keep:
            for i in (1, 2, 3):
                Path(keep, f'member{i}.log').write_text(c.log(i))
            Path(keep, 'mount.log').write_text(w.text())
        return 0 if same and not errors else 1
    finally:
        stop.set()
        for m in mounts:
            m.close()
        c.stop_all()
        shutil.rmtree(work, ignore_errors=True)


if __name__ == '__main__':
    sys.exit(main())
