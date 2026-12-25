#!/usr/bin/env python3
"""U1 real mount: old detached flush vs whole-range writeback fallback.

Requires an EFS_FAULTS=1 client and daemon, FUSE, assigned-host approval and
preflight/gate ownership. This does not allocate a host or bypass those rules.
Exit 77 = NOTRUN. Keep owned fixture for checked edelete cleanup after saving
logs; no wildcard or recursive deletion here. --zero covers zero full images.
"""
import argparse
import ctypes
import hashlib
import json
import os
from pathlib import Path
import re
import selectors
import subprocess
import sys
import tempfile
import time

import k33_daemons as k

ROOT = Path(__file__).resolve().parents[1]
CS = 128 * 1024


class Events:
    """Linux file events, bounded by absolute deadline; no sleep polling."""
    def __init__(self, directory):
        libc = ctypes.CDLL(None, use_errno=True)
        self.fd = libc.inotify_init1(os.O_NONBLOCK | os.O_CLOEXEC)
        if self.fd < 0:
            raise OSError(ctypes.get_errno(), 'inotify_init1')
        if libc.inotify_add_watch(self.fd, os.fsencode(directory), 0x00000100 | 0x00000002 | 0x00000008) < 0:
            os.close(self.fd)
            raise OSError(ctypes.get_errno(), 'inotify_add_watch')
        self.selector = selectors.DefaultSelector()
        self.selector.register(self.fd, selectors.EVENT_READ)

    def until(self, condition, seconds=8):
        end = time.monotonic() + seconds
        while not condition():
            left = end - time.monotonic()
            assert left > 0, 'event deadline expired'
            assert self.selector.select(left), 'event deadline expired'
            try:
                os.read(self.fd, 65536)
            except BlockingIOError:
                pass

    def close(self):
        self.selector.close()
        os.close(self.fd)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--work', type=Path, required=True, help='fresh owned efs-U1-* tree directly under TMPDIR (default /tmp)')
    ap.add_argument('--out', type=Path, required=True, help='fresh external evidence directory')
    ap.add_argument('--build-root', type=Path, default=ROOT, help='exact built product tree (also selects baseline binaries)')
    ap.add_argument('--source-id', help='commit of a git-archive build tree that has no .git (recorded, not checked)')
    ap.add_argument('--zero', action='store_true')
    ap.add_argument('--restart', action='store_true')
    a = ap.parse_args()
    build = a.build_root.resolve()
    k.EFSD, k.FUSE, k.MGMT = build / 'tests/faults/efsd', build / 'efs-fuse', build / 'efs-mgmt'
    if not sys.platform.startswith('linux') or not k.fuse_ok():
        print('NOTRUN: Linux FUSE and a fault-enabled client are required')
        return 77
    work, out = a.work.resolve(), a.out.resolve()
    if work.parent != Path(tempfile.gettempdir()).resolve() or not work.name.startswith('efs-U1-'):
        ap.error('--work must be a fresh efs-U1-* tree directly under TMPDIR')
    if out == ROOT or ROOT in out.parents or out == work or work in out.parents:
        ap.error('--out must be external to Git and the fixture')
    work.mkdir(exist_ok=False)
    out.mkdir(parents=True, exist_ok=False)
    if a.source_id:
        source, status = a.source_id, 'git-archive tree, no .git'
    else:
        source = subprocess.check_output(['git', '-C', str(build), 'rev-parse', 'HEAD'], text=True).strip()
        status = subprocess.check_output(['git', '-C', str(build), 'status', '--porcelain'], text=True)
    identity = {'source': source, 'build_root': str(build), 'fixture_root': str(ROOT), 'status': status,
                'argv': sys.argv, 'work': str(work), 'zero': a.zero, 'restart': a.restart,
                'binaries': {str(p): hashlib.sha256(p.read_bytes()).hexdigest() for p in (k.EFSD, k.FUSE, k.MGMT)},
                'write_sha256': hashlib.sha256((build / 'src/client/write.c').read_bytes()).hexdigest(),
                'driver_sha256': hashlib.sha256(Path(__file__).read_bytes()).hexdigest()}
    (out / 'identity.json').write_text(json.dumps(identity, indent=2) + '\n')
    env = {n: v for n, v in os.environ.items() if not n.startswith('EFS_FAULT_')}
    env['EFS_TRANSPORT'] = 'tcp'
    c = k.Cluster(work, 'cluster', (1, 2, 3), env)
    hold, fifo, refuse = work / 'hold', work / 'release', work / 'refuse'
    os.mkfifo(fifo)
    mountenv = dict(env, EFS_FAULT_U1_HOLD=str(hold), EFS_FAULT_U1_PATCH_REFUSE=str(refuse), EFS_DCACHE_TRACE='1')
    result = {'verdict': 'FAIL', 'live_proof': False}
    fd = None
    releasefd = os.open(fifo, os.O_RDWR | os.O_NONBLOCK)
    events = Events(work)
    logs = None
    try:
        for i in (1, 2, 3):
            c.start(i, join=None if i == 1 else 1)
        c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
        k.place_leaders(c, 3, groups=(0, 2), timeout=15)
        m = k.Mount(c, 1, 'writer', env=mountenv)
        before_mount = k.Mount(c, 2, 'before')
        after_mount = k.Mount(c, 3, 'after')
        logs = Events(c.dir)
        f = m.path / 'f'
        fd = os.open(f, os.O_CREAT | os.O_RDWR, 0o600)
        ino = os.fstat(fd).st_ino
        hold.write_text(f'detached 0 {fifo}\n')
        assert os.pwrite(fd, b'A' * CS, 0) == CS
        # Full-image acceptance kicks the existing background reclaim pool.
        # A foreground fsync holds the inode publication slot and would block
        # the competing write until the fault deadline, defeating the race.
        events.until(lambda: Path(str(fifo) + '.ready').exists())
        assert 'u1-mounted callback=write' in m.text(), 'fault callback selector missing'
        assert 'u1-held phase=detached' in m.text(), 'fault client did not hold real detached flush'
        # Chunk 0 accepts B before chunk 1 refuses once. FUSE must send the
        # original two-chunk range through writeback while old A is detached.
        refuse.write_text('1\n')
        new = (bytes(CS) if a.zero else b'B' * CS) + b'C' * CS
        assert os.pwrite(fd, new, 0) == len(new)
        logs.until(lambda: re.search(r'u1-patch-refused ino=%d ci=1' % ino, m.text()))
        logs.until(lambda: re.search(r'report ino=%d ci=0 .*rc=0\n' % ino, m.text()))
        # Real REPORT acknowledgment plus exact bytes from a separate mount;
        # fsync may not finish yet because old A still owns a PUT window.
        # Release first: the other mount's read waits for the writer's held flush, so reading under the hold only
        # outlasts the hold's own 8 s (rc=-13). The newer bytes are already acknowledged, so the order still counts.
        os.write(releasefd, b'R')
        before = (before_mount.path / 'f').read_bytes()
        assert before == new, 'newer acknowledged publication not exact before release'
        result['before_sha256'] = hashlib.sha256(before).hexdigest()
        logs.until(lambda: re.search(r'u1-released phase=detached .*rc=0\n', m.text()))
        os.fsync(fd)
        os.close(fd)
        fd = None
        after = (after_mount.path / 'f').read_bytes()
        result['after_sha256'] = hashlib.sha256(after).hexdigest()
        assert after == new, 'late old flush replaced newer exact bytes'
        k.assert_replicas_identical(c)
        if a.restart:
            for mounted in list(c.mounts):
                if not mounted.closing:
                    mounted.close()
            for i in (1, 2, 3):
                c.stop(i)
            for i in (1, 2, 3):
                c.restart(i)
            c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
            replay = k.Mount(c, 1, 'replay')
            actual = (replay.path / 'f').read_bytes()
            assert actual == new, 'restart/replay changed exact bytes'
            result['replay_sha256'] = hashlib.sha256(actual).hexdigest()
        result.update(verdict='PASS', live_proof=True, old_snapshot_owner='background-reclaim')
        print('U1 mounted exact bytes and flush progress PASS')
        return 0
    finally:
        # Release only this fixture's FIFO; stop_all owns exact child PIDs and
        # mounts. Keep fixture bulk for investigation; external cleanup must
        # verify no mounts/processes then use edelete on this exact tree.
        os.write(releasefd, b'R')
        if fd is not None:
            os.close(fd)
            fd = None
        c.stop_all()
        if fd is not None:
            try:
                os.close(fd)
            except OSError:
                pass
        os.close(releasefd)
        events.close()
        if logs is not None:
            logs.close()
        result['cleanup_notes'] = c.notes
        result['retained_fixture'] = str(work)
        (out / 'result.json').write_text(json.dumps(result, indent=2) + '\n')
        for p in c.dir.glob('*.log'):
            (out / p.name).write_bytes(p.read_bytes())
        (out / 'SHA256SUMS').write_text(''.join(hashlib.sha256(p.read_bytes()).hexdigest() + '  ' + p.name + '\n'
                                               for p in sorted(out.iterdir()) if p.is_file() and p.name != 'SHA256SUMS'))
        print(f'Owned fixture retained: {work}; evidence: {out}', flush=True)


if __name__ == '__main__':
    sys.exit(main())
