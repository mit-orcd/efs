#!/usr/bin/env python3
"""K683, the held-COMMIT cell (was node9900:/data1/efs/runs/lvl2/commit-hold2.py). Usage: commit_hold.py TREE RUNDIR

Members 2 and 3 hold DATA_COMMIT replies 5 s (fault hook EFS_FAULT_DEST_FILE 'slow:5000 commit'). Mount on member 1
(not held). fsync(2) starts; about 1 s after both holds show in their logs member 3 gets SIGTERM. PASS: fsync() returns
0 no earlier than 4.5 s, both mounts read the written bytes, both unmounts end. TCP, 3 members, needs FUSE and
tests/faults/efsd. NOTRUN: the hold did not engage, fsync() had returned before the SIGTERM, or it did not wait."""
import errno, hashlib, json, os, socket, sys, tempfile, threading, time
from pathlib import Path

import cell

NAME = 'commit_hold'
tree, run = cell.setup(NAME, sys.argv[1], sys.argv[2], 400)
import k33_daemons as k  # noqa: E402

HOLD = 'fault: EFS_FAULT_DEST_FILE slow:5000 commit'


def err(e):
    return 'errno %d %s' % (e.errno, errno.errorcode.get(e.errno, '?'))


def dial(ep):
    host, port = ep.rsplit(':', 1)
    try:
        socket.create_connection((host, int(port)), timeout=2).close()
        return 'accepted'
    except OSError as e:
        return err(e)


def main(rec):
    env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_') and not x.startswith('EFS_TEST_')}
    env.update(EFS_TRANSPORT='tcp', EFS_FAULT_PACK_MIN_AGE_MS='600000', EFS_OPID_TRACE='1', EFS_OPID_TRACE_VERBOSE='1',
               EFS_DCACHE_TRACE='1')
    work = Path(tempfile.mkdtemp(prefix='efs-hold-', dir=os.environ['TMPDIR']))
    dest = work / 'dest23'
    rec['work'] = str(work)
    c = k.Cluster(work, 'c', (1, 2, 3), env)
    try:
        c.start(1, quota='4G')
        c.start(2, join=1, quota='4G', extra_env={'EFS_FAULT_DEST_FILE': str(dest)})
        c.start(3, join=1, quota='4G', extra_env={'EFS_FAULT_DEST_FILE': str(dest)})
        for i in (1, 2, 3):
            c.wait_log(i, r'raft-host: formed: 3 members')
        w = k.Mount(c, 1, 'w')
        name = w.path / 'f.dat'
        data = os.urandom(1 << 20)
        rec['sha256_in'] = hashlib.sha256(data).hexdigest()
        fd = os.open(str(name), os.O_RDWR | os.O_CREAT, 0o644)
        rec['pwrite'] = 'rc=%d of %d' % (os.pwrite(fd, data, 0), len(data))
        dest.write_text('slow:5000 commit\n')
        res = {}

        def do_fsync():
            t0 = time.monotonic()
            try:
                os.fsync(fd)
                res['fsync'] = 'rc=0'
            except OSError as e:
                res['fsync'] = 'rc=-1 ' + err(e)
            res['fsync_s'] = round(time.monotonic() - t0, 3)
            res['returned_at'] = time.monotonic()

        th = threading.Thread(target=do_fsync, daemon=True)
        t_start = time.monotonic()
        th.start()
        try:
            c.wait_log(2, HOLD, timeout=60)
            c.wait_log(3, HOLD, timeout=60)
        except AssertionError:
            return 'NOTRUN', 'the COMMIT hold did not show in both logs'
        rec['holds_seen_both_after_s'] = round(time.monotonic() - t_start, 3)
        time.sleep(1.0)
        rec['fsync_running_at_stop'] = th.is_alive()
        c.expect_exit(3)
        t0 = time.monotonic()
        c.stop(3)
        rec['stop3_s'] = round(time.monotonic() - t0, 3)
        rec['dial_3_after_stop'] = dial(c.ep(3))
        th.join(120)
        if th.is_alive():
            return 'FAIL', 'fsync() did not return in 120 s'
        rec['fsync_result'] = res
        rec['fsync_returned_after_start_s'] = round(res['returned_at'] - t_start, 3)
        c.restart(3)
        c.wait_log(3, r'raft-host: up ')
        os.close(fd)
        r2 = k.Mount(c, 2, 'r')
        for label, path in (('readback_writer_mount', name), ('readback_node2_mount', r2.path / 'f.dat')):
            try:
                f = os.open(str(path), os.O_RDONLY)
                got = os.read(f, len(data) + 1)
                os.close(f)
                rec[label] = {'bytes': len(got), 'sha256': hashlib.sha256(got).hexdigest(), 'match': got == data}
            except OSError as e:
                rec[label] = {'error': err(e)}
        t0 = time.monotonic()
        r2.close()
        w.close()
        rec['umount_s'] = round(time.monotonic() - t0, 3)
    finally:
        c.stop_all()
    if res['fsync'] != 'rc=0':
        return 'FAIL', 'fsync() ' + res['fsync']
    if not (rec['readback_writer_mount'].get('match') and rec['readback_node2_mount'].get('match')):
        return 'FAIL', 'bytes differ or a read failed'
    if not rec['fsync_running_at_stop'] or rec['fsync_returned_after_start_s'] < 4.5:
        return 'NOTRUN', 'fsync() did not wait for the held COMMIT (%.1f s)' % rec['fsync_returned_after_start_s']
    return 'PASS', 'fsync() rc=0 after %.1f s, bytes equal on both mounts' % rec['fsync_returned_after_start_s']


if __name__ == '__main__':
    if not (tree / 'tests/faults/efsd').exists() or not k.fuse_ok():
        cell.end(NAME, 'NOTRUN', 'needs FUSE and make tests/faults/efsd')
    record = {'hook': 'EFS_FAULT_DEST_FILE slow:5000 commit on members 2 and 3'}
    try:
        verdict = main(record)
    except Exception as e:
        verdict = 'FAIL', repr(e)[:1500]
    print(json.dumps(record, indent=1), flush=True)
    cell.end(NAME, *verdict)
