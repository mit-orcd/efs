#!/usr/bin/env python3
"""K625 F2b: another mount's pwrite() publishes into the range of an O_APPEND that was refused, before the writer's
drop. Three members (member 3 at 4 MiB, then restarted with room).

usage: lane_close.py TREE MODE   (a built tree: all efsd efs-mgmt tests/faults/efsd tests/faults/fullwait-client;
EFS_STORE_ROOT, TMPDIR set)
A: write(), fsync(), O_APPEND write() of 4096 on the full store, close(). Member 3 gets room. B: pwrite() of 2048 at the
old end, fsync(), close(). Then both mounts report size and bytes. On the repair a hold keeps A's release between its
last store attempt and the drop until B is done; the base tree has no such hook and no drop.
MODE running: A keeps running. stopped: A is stopped (SIGSTOP) from before the restart until B is done. opened: as
stopped, and B's descriptor is open before A appends."""
import errno
import fcntl
import os
import re
import signal
import sys
import tempfile
import time
from pathlib import Path

from close_open_time import CHUNK, PART, k, timed


def main():
    mode = sys.argv[2]
    assert mode in ('running', 'stopped', 'opened'), mode
    work = Path(tempfile.mkdtemp(prefix='k625l-'))
    env = {key: val for key, val in os.environ.items() if not key.startswith('EFS_FAULT_')}
    env['EFS_FAULT_PACK_MIN_AGE_MS'] = '600000'
    cluster = k.Cluster(work, 'cluster', [1, 2, 3], env)
    try:
        for node in (1, 2, 3):
            cluster.start(node, join=None if node == 1 else 1, quota='4M' if node == 3 else '1G')
        cluster.wait_members([1, 2, 3], 3)
        k.FUSE = Path(sys.argv[1]) / 'tests/faults/fullwait-client'
        hold = work / 'give-back-hold'
        mount_env = dict(cluster.env, EFS_FAULT_FULL_WAIT_MS='1000', EFS_FAULT_GIVE_BACK_HOLD_FILE=str(hold))
        a = k.Mount(cluster, 1, 'a', env=mount_env)
        b = k.Mount(cluster, 2, 'b', env=mount_env)
        stored = k.payload('k625-stored', CHUNK)
        fd = os.open(a.path / 'f', os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        os.pwrite(fd, stored, 0)
        os.fsync(fd)
        for _ in range(3):
            os.pwrite(fd, stored[:PART], 0)
            os.fsync(fd)
        # B's descriptor for the later pwrite(), opened before A appends: an open() for writing while A is stopped waits
        # for A and answers EIO.
        g = os.open(b.path / 'f', os.O_WRONLY) if mode == 'opened' else None
        for size in (1 << 20, CHUNK, PART):
            for i in range(64):
                h = os.open(b.path / f'fill-{size}-{i}', os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
                _, err, _ = timed(os.write, h, k.payload(f'fill-{size}-{i}', size))
                if err == 'ok':
                    _, err, _ = timed(os.fsync, h)
                timed(os.close, h)
                if err != 'ok':
                    break
        hold.touch()
        fcntl.fcntl(fd, fcntl.F_SETFL, os.O_APPEND)
        mine, theirs = k.payload('k625-a', PART), k.payload('k625-b', PART // 2)
        _, werr, _ = timed(os.write, fd, mine)
        _, cerr, _ = timed(os.close, fd)
        print(f'A: O_APPEND write()={werr} close()={cerr}', flush=True)
        time.sleep(3)
        # A runs nothing while member 3 gets room and B writes: none of its own flushes can store its bytes first.
        if mode != 'running':
            a.p.send_signal(signal.SIGSTOP)
        stopped = time.monotonic()
        cluster.stop(3)
        cluster.start(3, quota='1G')
        cluster.wait_members([1, 2, 3], 3)
        said = []
        if g is None:
            g, oerr, _ = timed(os.open, b.path / 'f', os.O_WRONLY)
            said = [oerr]
        if g is not None:
            said += [timed(os.pwrite, g, theirs, CHUNK)[1], timed(os.fsync, g)[1], timed(os.close, g)[1]]
        held = 'test-give-back-hold' in a.logp.read_text(errors='replace')
        seen = timed(os.stat, b.path / 'f')[0]
        print(f'B: [open/]pwrite/fsync/close={said}; st_size then {seen.st_size if seen else "-"}; A release held={held}', flush=True)
        hold.unlink(missing_ok=True)
        if mode != 'running':
            print(f'A was stopped {time.monotonic() - stopped:.1f} s', flush=True)
            a.p.send_signal(signal.SIGCONT)
        time.sleep(45)
        for what, mount in (('A', a), ('B', b)):
            st, serr, _ = timed(os.stat, mount.path / 'f')
            h, err, _ = timed(os.open, mount.path / 'f', os.O_RDONLY)
            tail = b''
            if h is not None:
                tail, err, _ = timed(os.pread, h, 2 * PART, CHUNK)
                timed(os.close, h)
            tail = tail or b''
            print(f'{what} sees: stat()={serr} st_size={st.st_size if st else "-"}; read={err}; bytes 0..2047 past the old '
                  f'end: {"B" if tail[:PART // 2] == theirs else "A" if tail[:PART // 2] == mine[:PART // 2] else "zeros" if tail[:PART // 2] == bytes(PART // 2) else "other"}; '
                  f'2048..4095: {"A" if tail[PART // 2:PART] == mine[PART // 2:] else "zeros" if tail[PART // 2:PART] == bytes(PART // 2) else "none" if len(tail) <= PART // 2 else "other"}',
                  flush=True)
        print(*(line[24:200] for line in re.findall(r'^.*give-back.*$', a.logp.read_text(errors='replace'), re.M)[:8]),
              sep='\n', flush=True)
    finally:
        cluster.stop_all()
        print(f'run directory {work} (kept)', flush=True)


if __name__ == '__main__':
    main()
