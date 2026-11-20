#!/usr/bin/env python3
"""Three-node live lost-REMOVE-reply regression; requires EFS_FAULTS client.

Runs only when explicitly invoked on Linux with FUSE. Keeps a compact JSON
verdict; removes test-owned stores only after all processes/mounts are gone.
"""
import errno
import json
import os
from pathlib import Path
import shutil
import tempfile
import k33_daemons as k


def main():
    k.EFSD = k.root / 'efsd'
    if not k.fuse_ok():
        raise SystemExit('NOTRUN: Linux FUSE required')
    work = Path(tempfile.mkdtemp(prefix='efs-xattr-replay-', dir=os.environ.get('TMPDIR')))
    env = {n: v for n, v in os.environ.items() if not n.startswith('EFS_FAULT_')}
    env['EFS_TRANSPORT'] = 'tcp'
    marker = work / 'drop-reply'
    env['EFS_FAULT_XATTR_REMOVE_REPLY_FILE'] = str(marker)
    c = k.Cluster(work, 'c', (1, 2, 3), env)
    m = None
    receipt = {'test': 'xattr-remove-lost-reply', 'passed': False}
    try:
        for i in (1, 2, 3):
            c.start(i, join=None if i == 1 else 1, quota='1G')
        c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
        m = k.Mount(c, 1, 'mnt')
        p = m.path / 'file'
        p.touch()
        os.setxattr(p, 'user.soak-replay', b'value')
        marker.touch()
        try:
            os.removexattr(p, 'user.soak-replay')
            receipt['lost_reply_remove_errno'] = 0
        except OSError as e:
            receipt['lost_reply_remove_errno'] = e.errno
        expected = errno.ENODATA if os.environ.get('EFS_XATTR_BASELINE_CONTROL') == '1' else 0
        assert receipt['lost_reply_remove_errno'] == expected, receipt
        assert not marker.exists(), 'fault hook did not consume marker'
        assert m.text().count('test-xattr-reply-lost seq=') == 1
        try:
            os.removexattr(p, 'user.soak-replay')
        except OSError as e:
            assert e.errno == errno.ENODATA, e
        else:
            raise AssertionError('fresh REMOVE incorrectly succeeded')
        p.unlink()
        receipt['passed'] = True
    finally:
        processes = list(c.procs.values())
        if m:
            m.close()
            receipt['client_exit'] = m.p.returncode
            receipt['unmounted'] = not m.mounted()
            receipt['cleanup_notes'] = list(c.notes)
        c.stop_all()
        closed = all(p.poll() is not None for p in processes) and (m is None or not m.mounted())
        receipt['closed'] = closed
        print(json.dumps(receipt, sort_keys=True), flush=True)
        if closed:
            shutil.rmtree(work)
        assert closed, f'owned fixture still live: {work}'
        if m:
            assert m.p.returncode == 0 and not receipt['cleanup_notes'], receipt


if __name__ == '__main__':
    main()
