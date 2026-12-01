#!/usr/bin/env python3
"""K232: a running mount's first calls that touch group-2 shards while that group has no live leader.

first_touch.py kill|term    run from a built tree (its binaries and tests/k33_daemons.py)

Three members on one host, a fresh cluster. A mount on a member that does not lead group 2 comes up and does nothing.
Group 2's leader gets SIGKILL (a halt) or SIGTERM (an orderly stop), and at once the mount creates a file, writes
4 MiB, fsync()s and close()s it. Each call is timed from its start. A mount on the third member then compares the
content. Prints one "RESULT {json}" line; the probe counts are 0 in an unprobed tree. Exit 1 on an errno or a wrong
read-back.
"""
import json
import os
import re
import shutil
import signal
import sys
import tempfile
import time
from pathlib import Path

MB = 1 << 20


def main():
    sig = {'kill': signal.SIGKILL, 'term': signal.SIGTERM}[sys.argv[1]]
    sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'tests'))
    from k33_daemons import Cluster, Mount, fuse_ok
    assert fuse_ok(), 'NOTRUN: FUSE unavailable'
    work = Path(tempfile.mkdtemp(prefix='efs-k232-', dir=os.environ.get('TMPDIR'))).resolve()
    env = {k: v for k, v in os.environ.items() if not k.startswith(('EFS_FAULT_', 'EFS_TEST_'))}
    env.update(EFS_TRANSPORT='tcp')
    c = Cluster(work, 'k232', [1, 2, 3], env)
    mounts, stopped = [], None
    try:
        for i in (1, 2, 3):
            c.start(i, join=None if i == 1 else 1, quota='8G')
        for i in (1, 2, 3):
            c.wait_log(i, r'raft-host: formed: 3 members')
        led = c.leader_placement(1)[2]
        target = next(i for i in (1, 2, 3) if c.node_id(i) == led)
        near, far = [i for i in (1, 2, 3) if i != target]
        w = Mount(c, near, 'w', env=env)
        mounts.append(w)
        w.wait_log(r'session uuid=')
        before = len(w.text())
        data = os.urandom(4 * MB)
        ms, errors = {}, {}

        def timed(name, call):
            t = time.monotonic()
            try:
                return call()
            except OSError as e:
                errors[name] = e.errno
                raise
            finally:
                ms[name] = round(1000 * (time.monotonic() - t), 1)

        stopped = c.procs.pop(target)
        t0 = time.monotonic()
        stopped.send_signal(sig)
        try:
            fd = timed('open', lambda: os.open(w.path / 'f', os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644))
            assert timed('write', lambda: os.write(fd, data)) == len(data), 'short write'
            timed('fsync', lambda: os.fsync(fd))
            timed('close', lambda: os.close(fd))
        except OSError:
            pass
        total = round(1000 * (time.monotonic() - t0), 1)
        text = w.text()[before:]
        same = False
        if not errors:
            r = Mount(c, far, 'r', env=env)
            mounts.append(r)
            same = (r.path / 'f').read_bytes() == data
        out = dict(stop=sys.argv[1], stopped_member=target, mount_member=near, ms=ms, total_ms=total, errors=errors,
                   content_ok=same,
                   session_refusals=len(re.findall(r'probe-busy ', text)),
                   refusals_with_hint=len(re.findall(r'probe-busy .* hint=\d', text)),
                   session_pauses=len(re.findall(r'probe-rpc session_command_reply', text)))
        print('RESULT ' + json.dumps(out), flush=True)
        keep = os.environ.get('K232_KEEP')
        if keep:
            for i in (1, 2, 3):
                Path(keep, f'member{i}.log').write_text(c.log(i))
            Path(keep, 'mount.log').write_text(w.text())
        return 0 if same and not errors else 1
    finally:
        for m in mounts:
            m.close()
        if stopped:
            c._reap(stopped, time.monotonic() + 30)
        c.stop_all()
        shutil.rmtree(work, ignore_errors=True)


if __name__ == '__main__':
    sys.exit(main())
