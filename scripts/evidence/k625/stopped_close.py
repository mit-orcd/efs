#!/usr/bin/env python3
"""K625: last close() of an O_APPEND file on a full store while one member is stopped. Plain efs-fuse, so the same
file runs on a base tree and on the repair. Three members (member 3 at 4 MiB), one mount writes, one fills.

usage: stopped_close.py TREE   (a built tree: all efsd efs-mgmt tests/faults/efsd; EFS_STORE_ROOT, TMPDIR set)
File a is closed with all members up, then member 2 is stopped (SIGSTOP, 40 s) and file b is closed: its errno and
time, b as both mounts see it 45 s after member 2 runs again (twice), and again once member 3 has room.
Then the writing mount's lines that name b."""
import errno
import fcntl
import os
import re
import signal
import tempfile
import threading
import time
from pathlib import Path

from close_open_time import CHUNK, PART, k, timed


def main():
    work = Path(tempfile.mkdtemp(prefix='k625s-'))
    env = {key: val for key, val in os.environ.items() if not key.startswith('EFS_FAULT_')}
    env['EFS_FAULT_PACK_MIN_AGE_MS'] = '600000'
    cluster = k.Cluster(work, 'cluster', [1, 2, 3], env)
    try:
        for node in (1, 2, 3):
            cluster.start(node, join=None if node == 1 else 1, quota='4M' if node == 3 else '1G')
        cluster.wait_members([1, 2, 3], 3)
        owner = k.Mount(cluster, 1, 'owner', env=cluster.env)
        peer = k.Mount(cluster, 2, 'peer', env=cluster.env)
        stored = k.payload('k625-stored', CHUNK)
        fds = {}
        for name in 'ab':
            fds[name] = fd = os.open(owner.path / name, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            os.pwrite(fd, stored, 0)
            os.fsync(fd)
            for _ in range(3):
                os.pwrite(fd, stored[:PART], 0)
                os.fsync(fd)
        for size in (1 << 20, CHUNK, PART):
            for i in range(64):
                fd = os.open(peer.path / f'fill-{size}-{i}', os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
                _, err, _ = timed(os.write, fd, k.payload(f'fill-{size}-{i}', size))
                if err == 'ok':
                    _, err, _ = timed(os.fsync, fd)
                timed(os.close, fd)
                if err != 'ok':
                    break
        for name, fd in fds.items():
            fcntl.fcntl(fd, fcntl.F_SETFL, os.O_APPEND)
            _, err, _ = timed(os.write, fd, k.payload(name, PART))
            assert err == 'ok', f'NOTRUN: write() refused {err}'
        _, err, ms = timed(os.close, fds['a'])
        print(f'a, all members up: close()={err} {ms:.0f} ms', flush=True)
        ino = os.fstat(fds['b']).st_ino
        cluster.procs[2].send_signal(signal.SIGSTOP)
        cont = threading.Timer(40, cluster.procs[2].send_signal, (signal.SIGCONT,))
        cont.start()
        _, err, ms = timed(os.close, fds['b'])
        print(f'b, member 2 stopped: close()={err} {ms:.0f} ms', flush=True)
        cont.join()
        time.sleep(45)
        def report(when):
            for what, mount in (('other', peer), ('writing', owner)):
                st, serr, sms = timed(os.stat, mount.path / 'b')
                fd, err, ms = timed(os.open, mount.path / 'b', os.O_RDONLY)
                tail = None
                if fd is not None:
                    tail, err, _ = timed(os.pread, fd, PART, CHUNK)
                    timed(os.close, fd)
                print(f'b, {when} on the {what} mount: stat()={serr} {sms:.0f} ms st_size {st.st_size if st else "-"}; '
                      f'open/read={err} after {ms:.0f} ms; appended bytes '
                      f'{"there" if tail == k.payload("b", PART) else "not there"}', flush=True)

        report('45 s after the member runs again')
        report('right after')
        cluster.stop(3)
        cluster.start(3, quota='1G')
        cluster.wait_members([1, 2, 3], 3)
        time.sleep(45)
        report('45 s after member 3 has room')
        said = re.findall(rf'^.*\bino={ino}\b.*$', owner.logp.read_text(errors='replace'), re.M)
        print(*(line[:200] for line in said[:12]), sep='\n', flush=True)
    finally:
        cluster.stop_all()
        print(f'run directory {work} (kept)', flush=True)


if __name__ == '__main__':
    main()
