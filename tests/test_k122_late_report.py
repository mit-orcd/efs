#!/usr/bin/env python3
"""K122 live: a late first copy of a REPORT must not publish an older object over a newer one while the old PUT ticket
is not settled (the apply refuses it: chunk image_stamp > ticket admit_stamp).

Three loopback daemons (tests/k33_daemons.py, the EFS_FAULTS efsd), one efs-fuse mount on node 1, both Raft groups led by
node 3. Node 3 holds requests with EFS_FAULT_HOLD_REQUEST_FILE (a fifo the test opens when it wants the request to run; the
file is read again for every request, so the test arms two holds one after the other):
  1. The first REPORT (chunk 0, object X1, ticket T1; a whole-chunk write, so the record is EFS_CHUNK_BASE_UNCOND and the
     chunk CAS does not compare the base) is held on node 3, and so is every repeat the client sends (each is re-armed
     when the previous one is held), so close() returns EIO. (A SIGSTOP of node 3 instead lets a new leader take the
     repeat and publish X1: that does not give the order.) The first copy is the close's own, or that of the background
     REPORT the end of the write asked for, when the chunk's PUT landed before the close reached its REPORT: the close
     then waits for the file's publication slot, and the background REPORT leaves it once its reply is lost (it may be
     followed by one copy of the close's).
  2. The client rewrites the chunk with other bytes (object X2, ticket T2) and closes: REPORT(X2) is published. T1 is now
     'done' on the client; its SETTLE (RAFT_MKFS, command byte SETTLE) is held on node 3 by the second hold, so T1 stays
     ADMITTED on the server. This replaces the 250 ms race window by an event, no sleep.
  3. The held first REPORT copy is released and its dispatch awaited; then the held SETTLE is released.
  4. The file is read through a fresh mount. PASS: the new bytes stand. FAIL (the K122 defect): the old bytes.
Modes (argument): none = the above; control = the settle runs before the late copy; two = the newer object comes from a
second client (another mount on node 2) and T1 is never settled (client A is stuck); delta = the first object is a span
([0,4096) of an existing chunk) and the newer one a whole-chunk image; two-delta = both. (K122_KEEP=1 keeps the run dir.)
The delta modes also PASS with the apply guard removed: the host span-base check refuses a late span first (round 3
mutant run). They test the live span path; the apply guard for spans is the unit cases dfull and dtwo-full."""
import os, signal, subprocess, sys, tempfile, threading
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import k33_daemons as k  # noqa: E402

root = Path(__file__).resolve().parents[1]
HOLD_NODE, MOUNT_NODE = 3, 1
mode = sys.argv[1] if len(sys.argv) > 1 else 'same'
assert mode in ('same', 'control', 'two', 'delta', 'two-delta'), mode
control = mode == 'control'  # settle T1 before the late copy runs: the newer object must stand
two, delta = mode in ('two', 'two-delta'), mode in ('delta', 'two-delta')
SP = 4096  # the span of a delta write
CS = 128 * 1024  # EFS_DEFAULT_CHUNK_SIZE: a write of exactly one aligned chunk is a whole-chunk overwrite


def layout(work):
    src = work / 'layout.c'
    src.write_text('#include <stdio.h>\n#include "efs/protocol.h"\n#include "efs/meta_cmd.h"\n'
                   'int main(void){printf("%u %u %u",(unsigned)EFS_MSG_REPORT_CHUNKS,(unsigned)EFS_MSG_RAFT_MKFS,'
                   '(unsigned)EFS_MD_CMD_PUT_TICKET_SETTLE);return 0;}\n')
    subprocess.run(['cc', '-std=gnu11', '-I' + str(root / 'include'), str(src), '-o', str(work / 'layout')], check=True)
    v = subprocess.run([str(work / 'layout')], check=True, capture_output=True, text=True).stdout.split()
    return dict(zip(('report', 'mkfs', 'settle'), map(int, v)))


def main():
    if not k.fuse_ok():
        print('NOTRUN: needs FUSE (fusermount3 and /dev/fuse)')
        return 0
    work = Path(tempfile.mkdtemp(prefix='efs-k122-', dir=os.environ.get('TMPDIR')))
    L = layout(work)
    hold, fifo_r, fifo_s = work / 'hold', work / 'release-report', work / 'release-settle'
    os.mkfifo(fifo_r)
    os.mkfifo(fifo_s)
    env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
    env['EFS_TRANSPORT'] = 'tcp'
    c = k.Cluster(work, 'c', (1, 2, 3), env)
    result = None
    try:
        for i in (1, 2, 3):
            c.start(i, join=None if i == 1 else 1,
                    extra_env={'EFS_FAULT_HOLD_REQUEST_FILE': str(hold)} if i == HOLD_NODE else None)
        c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
        k.place_leaders(c, 3, groups=(0, 2), timeout=15)
        m = k.Mount(c, MOUNT_NODE, 'mnt')
        f = m.path / 'f'
        fb = (k.Mount(c, 2, 'mntb').path / 'f') if two else f  # client B
        old, new = b'A' * CS, b'B' * CS
        def writer(data, res, path=None):
            try:
                fd = os.open(path or f, os.O_WRONLY | os.O_CREAT, 0o644)
                try:
                    os.pwrite(fd, data, 0)
                finally:
                    os.close(fd)  # the flush and the REPORT run here
                res['rc'] = 'ok'
            except OSError as e:
                res['rc'] = f'errno {e.errno}'

        if delta:  # client A first writes the base chunk; its next write is a span
            base = {}
            t = threading.Thread(target=lambda: writer(old, base))
            t.start()
            t.join(timeout=60 * k.SLOW)
            assert not t.is_alive() and base['rc'] == 'ok', f'base write: {base}'
            old = b'X' * SP

        # 1. hold the first REPORT and every repeat of it, so that the client's close fails
        rpat = r'EFS_FAULT_HOLD_REQUEST_FILE holds type=%d' % L['report']
        held = 0
        r1 = {}
        t = threading.Thread(target=writer, args=(old, r1))
        hold.write_text(f"{L['report']} -1 0 {fifo_r}\n")
        t.start()
        while True:
            try:
                c.wait_log(HOLD_NODE, rpat, timeout=40, count=held + 1)
            except AssertionError:
                if not t.is_alive():
                    break  # no further repeat came: the close has given up and nothing else sends
                raise
            held += 1
            # a client that goes on sending after the close failed would keep this loop, and the file, for its attempts
            assert held <= 3, f'{held} REPORT copies held; the close is {"running" if t.is_alive() else "over"}'
            hold.write_text(f"{L['report']} -1 0 {fifo_r}\n")  # the next repeat is held too
        t.join(timeout=90 * k.SLOW)
        assert not t.is_alive(), 'the first close did not return'
        print(f"first write+close returned: {r1['rc']}; {held} REPORT copies held", flush=True)
        reader = os.open(fifo_r, os.O_WRONLY)  # held until the late copies are to run
        # 2. rewrite the chunk (client B in the two modes); same client: hold the settle of T1, two clients: T1 is never
        # settled because client A does not know a newer object exists
        if two:
            hold.unlink()
        else:
            hold.write_text(f"{L['mkfs']} 1 {L['settle']} {fifo_s}\n")
        r2 = {}
        t = threading.Thread(target=writer, args=(new, r2, fb))
        t.start()
        if not two:
            c.wait_log(HOLD_NODE, r'EFS_FAULT_HOLD_REQUEST_FILE holds type=%d' % L['mkfs'])
        t.join(timeout=60 * k.SLOW)
        assert not t.is_alive() and r2['rc'] == 'ok', f'rewrite: {r2}'
        mid = k.Mount(c, MOUNT_NODE, 'mid')
        before = (mid.path / 'f').read_bytes()
        print(f"second write+close ok; fresh mount before the late copy reads {before[:1]!r}*{len(before)}", flush=True)
        assert before == new, 'the newer object is not visible before the late copy'


        # 3. the late first copy runs while T1 is still ADMITTED; then the settle. 'control': the settle first
        def release_settle():
            if two:
                return
            fd = os.open(fifo_s, os.O_WRONLY)
            os.close(fd)
            c.wait_log(HOLD_NODE, r'EFS_FAULT_HOLD_REQUEST_FILE dispatched type=%d' % L['mkfs'])

        def release_reports():
            os.close(reader)  # the held copies read EOF and run
            c.wait_log(HOLD_NODE, r'EFS_FAULT_HOLD_REQUEST_FILE dispatched type=%d' % L['report'], count=held)
        if control:
            release_settle()
            release_reports()
        else:
            release_reports()
            release_settle()

        # 4. read back through fresh mounts
        m2 = k.Mount(c, HOLD_NODE, 'fresh')
        after = (m2.path / 'f').read_bytes()
        kind = 'NEW' if after == new else 'OLD' if after == old or after == old + new[SP:] else 'MIX'
        print(f"fresh mount after the late copy reads {after[:1]!r}*{len(after)} -> {kind}", flush=True)
        result = kind
        assert after == new, f'K122: the file reads {kind} bytes after the late first REPORT'
        m2.close()
        k.assert_replicas_identical(c)   # K136
        print('K122 live: the newer object stands PASS', flush=True)
    finally:
        for p in c.procs.values():
            if p.poll() is None:
                p.send_signal(signal.SIGCONT)
        for fifo in (fifo_r, fifo_s):
            try:
                fd = os.open(fifo, os.O_WRONLY | os.O_NONBLOCK)
                os.close(fd)
            except OSError:
                pass
        c.stop_all()
        if result == 'NEW' and not os.environ.get('K122_KEEP'):
            subprocess.run(['rm', '-rf', str(work)])
        else:
            print(f'kept {work}', flush=True)
    return 0


if __name__ == '__main__':
    sys.exit(main())
