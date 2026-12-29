#!/usr/bin/env python3
"""K121: a truncate whose caller was told it failed is applied later and shrinks newer acknowledged data.

Three loopback daemons (tests/k33_daemons.py, the EFS_FAULTS efsd), one efs-fuse mount on node 1, leaders on node 3.
  1. a file of 200000 bytes is written and closed;
  2. the truncate to 50000 bytes is held on node 3 by EFS_FAULT_HOLD_REQUEST_FILE (the first copy never runs);
  3. node 3 and node 2 are stopped (SIGSTOP): the client cuts node 3's wait (`node-waiter-cut`) and its repeats find no
     leader, so the truncate fails when its own 8 s deadline passes. The application gets an error;
  4. both members are resumed; node 3 leads again; the application writes 60000 more bytes (260000 in all) and closes;
  5. the held first copy is released and runs now (the daemon's `dispatched` line);
  6. size and bytes are read through the mount and through a fresh mount.
Result A (the defect): the file is 50000 bytes, or lost the new bytes. Result B: the late copy was refused. Exit 1 on A.
Modes (argument): `slow` (default): node 3 stays healthy and only the one request is held, so the client has no cut and no
second copy: the truncate fails at its own 8 s deadline; `stopped`: steps 2-3 as above, node 3 and node 2 are SIGSTOPped
(the client's repeat then waits in node 3's socket and runs when it resumes); `fenced`: as `slow`, then the first mount is
unmounted (its session is revoked) after the error and a second mount extends the file; `overwrite`: as `slow`, but the
application overwrites 100000 bytes inside the file (size unchanged) after the error; `unflushed`: as `slow`, but the
application writes 60000 bytes past the end after the error WITHOUT fsync, the held copy is released, and only then fsync.
There the data must be the caller's (a truncate that ran first and then the write) or the fsync must fail: never a silent mix.

`session`: as `fenced`, but nothing is written after the remount, so the state the caller observed is unchanged
and only the session check can refuse the held copy. It asserts the file content and that NOTHING WAS PROPOSED for the
held copy: the commit index of both groups on the leader (node 3) read before the release and twice after the held
copy is dispatched (mgmt reads, each a process start) does not move, or, when it moved, the handler's refusal line is
in the server log (an unrelated entry can commit in that window). Mutants (round 3, amd): handler-side `host_sess_gate`
removed fails it on the commit-index assert (the file stays intact, the apply-side check refuses the proposed entry);
the apply-side check removed does not fail it (RESULT B: the handler refuses first), and the apply-side check is covered by
the unit case `test_k121_session_at_apply` and the source assert in `tests/test_k121_recapture.py`; both removed cuts the file.
The read is a negative check ordered by the process-start latency of the mgmt read after the dispatch line, not by a signal
from the handler.

K121 fix: the truncate names the revision, epoch and size a getattr showed; the leader refuses it (STALE, no receipt,
`truncate refused` line) when they moved, and the client looks again and resends under a new identity."""
import os, re, signal, subprocess, sys, tempfile, threading, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import k33_daemons as k  # noqa: E402

root = Path(__file__).resolve().parents[1]
REFUSED_BY_STATE = re.compile(r'truncate refused: state moved')
REFUSED_BY_SESSION = 'truncate refused: session not established'
# K510's receipt probe answers a late copy before the state check: it logs `answered from receipt` when the session
# holds, and refuses a revoked session with rc=-27 (EFS_ERR_FENCED) and no refusal line of its own.
FENCED_AT_PROBE = re.compile(r'truncate not applied ino=\d+ rc=-27\b')


def judge(mode, got, want, lines, commits):
    """The outcome letter of one run, from the caller's bytes, the server log lines and the commit indexes of
    the leader read before the held copy was released and after it was dispatched. No cluster: the self-check
    below calls it on canned lines."""
    if mode == 'session':
        # An unrelated entry (session, lease, background work) can commit in the same window and move the
        # index (seen on nuc, wave 88: [71, 72, 72] with the handler's refusal line present), so a moved
        # index alone is not a proposal of the held copy: D needs the index moved AND no handler refusal.
        refused = re.search(r'truncate refused: (state moved|session not established)', lines) or FENCED_AT_PROBE.search(lines)
        proposed = len(set(commits)) != 1 and not refused
        return ('B' if not proposed else 'E') if got == want else 'D'
    # R the late copy was answered from the receipt of its committed identity (nothing cut); B the state check
    # refused it (in fenced, the session check: the first mount's session is revoked); A dropped as abandoned
    # before any check, nothing proposed: NOTRUN for the mode; D bytes cut: red; E intact and no refusal or
    # replay line: red, and the log does not say whether an entry was proposed.
    if got != want:
        return 'D'
    replay = 'truncate replayed from receipt' in lines or 'truncate answered from receipt' in lines
    if replay and not REFUSED_BY_STATE.search(lines):
        return 'R'
    if REFUSED_BY_STATE.search(lines):
        return 'B'
    if mode == 'fenced' and (REFUSED_BY_SESSION in lines or FENCED_AT_PROBE.search(lines)):
        return 'B'
    if 'truncate abandoned, its caller is gone' in lines:
        return 'A'
    return 'E'


if sys.argv[1:2] == ['--judge-selftest']:
    # Canned lines of the kept run (node 3): the session check refused the held copy, the bytes stay at 50000.
    SESSION = 'truncate refused: session not established ino=5988 rc=-27\ntruncate not applied\n'
    cases = [
        ('fenced', SESSION, [5, 5], 'B'),
        ('fenced', 'truncate not applied\n', [5, 5], 'E'),
        ('slow', SESSION, [5, 5], 'E'),
        ('fenced', 'truncate refused: state moved\n', [5, 5], 'B'),
        ('session', SESSION, [71, 72, 72], 'B'),
        ('session', '', [71, 72, 72], 'E'),
        ('session', '', [5, 5], 'B'),
        ('slow', 'truncate answered from receipt ino=1\n', [5, 5], 'R'),
        ('fenced', 'truncate not applied ino=1 rc=-27\n', [5, 5], 'B'),
        ('slow', 'truncate not applied ino=1 rc=-27\n', [5, 5], 'E'),
        ('fenced', 'truncate not applied ino=1 rc=-14\n', [5, 5], 'E'),
    ]
    bad = [(m, l, c, want, judge(m, 'x', 'x', l, c)) for m, l, c, want in cases if judge(m, 'x', 'x', l, c) != want]
    assert not bad, bad
    assert judge('fenced', 'a', 'b', SESSION, [5, 5]) == 'D'
    print('K121 judge self-check: PASS (%d cases)' % len(cases))
    sys.exit(0)


HOLD_NODE, STOP_NODE, MOUNT_NODE = 3, 2, 1
MODE = sys.argv[1] if len(sys.argv) > 1 else 'slow'
assert MODE in ('slow', 'stopped', 'fenced', 'session', 'overwrite', 'unflushed',
                'overwrite-receipt', 'overwrite-receipt-miss'), MODE
FENCED = MODE in ('fenced', 'session')
RECEIPT_FORM = MODE in ('slow', 'overwrite') or MODE.startswith('overwrite-receipt')


def commit_sum(c, node):
    """Sum of the commit index of the groups the node leads (`efs-mgmt raft-status`)."""
    rc, out = k.mgmt(c.env, 'raft-status', c.ep(node))
    got = re.findall(r'group \d+ hosted=\d+ role=LEADER .*? commit=(\d+)', out)
    assert rc == 0 and got, out
    return sum(int(x) for x in got)


def layout(work):
    src = work / 'layout.c'
    src.write_text('#include <stddef.h>\n#include <stdio.h>\n#include "efs/protocol.h"\n'
                   'int main(void){printf("%u %zu %u",(unsigned)EFS_MSG_INODE_SETATTR,'
                   'offsetof(struct efs_msg_inode_setattr,mask),(unsigned)(EFS_SETATTR_SIZE|EFS_SETATTR_MTIME));return 0;}\n')
    subprocess.run(['cc', '-std=gnu11', '-I' + str(root / 'include'), str(src), '-o', str(work / 'layout')], check=True)
    return subprocess.run([str(work / 'layout')], check=True, capture_output=True, text=True).stdout.split()


def main():
    if not k.fuse_ok():
        print('NOTRUN: needs FUSE (fusermount3 and /dev/fuse)')
        return 0
    work = Path(tempfile.mkdtemp(prefix='efs-k121-', dir=os.environ.get('TMPDIR')))
    typ, off, mask = layout(work)
    hold, fifo = work / 'hold', work / 'release'
    os.mkfifo(fifo)
    env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
    env['EFS_TRANSPORT'] = 'tcp'
    env['EFS_RAFT_DBG'] = '1'   # the apply lines `applied truncate-lazy`
    # The receipt form is the default for slow and overwrite: the held copy goes on past its gone caller to the receipt
    # of its committed identity (a build with the repair). Base builds ignore the hook: their copy reaches the state check.
    if RECEIPT_FORM:
        env['EFS_FAULT_TRUNC_KEEP_CALLER'] = '1'
    if MODE == 'overwrite-receipt-miss':
        env['EFS_FAULT_TRUNC_RECEIPT_MISS'] = '1'  # deliberate break: the probe finds no receipt
    c = k.Cluster(work, 'c', (1, 2, 3), env)
    res = None
    try:
        for i in (1, 2, 3):
            c.start(i, join=None if i == 1 else 1,
                    extra_env={'EFS_FAULT_HOLD_REQUEST_FILE': str(hold)} if i == HOLD_NODE else None)
        c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
        k.place_leaders(c, HOLD_NODE, groups=(0, 2), timeout=15)
        m = k.Mount(c, MOUNT_NODE, 'mnt')
        d = m.path / 'd'
        d.mkdir()
        f = d / 'f'
        f.write_bytes(b'A' * 200000)
        assert f.stat().st_size == 200000

        hold.write_text(f'{typ} {off} {mask} {fifo}\n')
        r = {}

        def body():
            t0 = time.monotonic()
            try:
                os.truncate(f, 50000)
                r['value'] = 'ok'
            except OSError as e:
                r['error'] = repr(e)
            r['seconds'] = time.monotonic() - t0
        t = threading.Thread(target=body)
        t.start()
        c.wait_log(HOLD_NODE, r'EFS_FAULT_HOLD_REQUEST_FILE holds type=')
        if MODE == 'stopped':
            c.procs[HOLD_NODE].send_signal(signal.SIGSTOP)
            c.procs[STOP_NODE].send_signal(signal.SIGSTOP)
        try:
            t.join(timeout=120 * k.SLOW)
            assert not t.is_alive(), 'truncate did not return'
        finally:
            if MODE == 'stopped':
                c.procs[STOP_NODE].send_signal(signal.SIGCONT)
                c.procs[HOLD_NODE].send_signal(signal.SIGCONT)
        print(f"step 3: truncate returned {r} ; cut line seen: {'node-waiter-cut' in m.text() or 'node-dial-silent' in m.text()}", flush=True)
        # K510: the repaired client's second copy (to another member) applies the cut at about 8 s; the copy
        # held on node 3 is still in flight. Order a: the cut succeeded (50000 bytes), the caller writes after
        # the call ended and fsyncs, the late first copy then arrives: nothing it cut may be acknowledged data.
        # Order error: the call failed (the first copy's own 8 s bound, or the base's EBUSY): the old order.
        if r.get('value') == 'ok' and MODE != 'stopped':
            assert r['seconds'] < 20, r
            order, size0 = 'a', 50000
        else:
            assert 'error' in r, f'the truncate neither failed nor succeeded at 8 s ({r}): order not produced'
            order, size0 = 'error', 200000
        k.place_leaders(c, HOLD_NODE, groups=(0, 2), timeout=60)
        st = f.stat().st_size
        chk = k.Mount(c, MOUNT_NODE, 'chk')   # a fresh mount: no cached attributes
        st2 = (chk.path / 'd' / 'f').stat().st_size
        print(f'step 3: order {order}; size after the call: first mount {st}, fresh mount {st2}', flush=True)
        if MODE == 'stopped' and st == st2 == 50000:
            # the client's repeat (same identity) was applied when the members resumed: the caller got an error for a
            # truncate that took effect. The held first copy then only meets its receipt. Not the order under test.
            print('RESULT NOTRUN-ORDER: the repeat applied on resume (size 50000) before the application wrote; the '
                  'caller saw an error for an applied truncate; no acknowledged data is cut after that', flush=True)
            res = 'B'
            return 2
        assert st == st2 == size0, (st, st2)
        if FENCED:
            m.close()
            m = k.Mount(c, MOUNT_NODE, 'mnt1b')   # the first mount's session is gone; a new one reads the file
            f = m.path / 'd' / 'f'
        ufd = None
        if MODE.startswith('overwrite'):
            o0, n0 = (10000, 20000) if order == 'a' else (60000, 100000)
            with open(f, 'r+b') as h:
                h.seek(o0)
                h.write(b'Y' * n0)
                h.flush()
                os.fsync(h.fileno())
            want = b'A' * o0 + b'Y' * n0 + b'A' * (size0 - o0 - n0)
            assert f.read_bytes() == want
            print(f'step 4: {n0} bytes inside the file overwritten at {o0}, size unchanged, reads back whole', flush=True)
        elif MODE == 'session':
            want = b'A' * size0
            assert f.read_bytes() == want
            print('step 4: remounted, nothing written; state unchanged since the caller looked', flush=True)
        elif MODE == 'unflushed':
            ufd = os.open(f, os.O_RDWR)
            os.pwrite(ufd, b'Z' * 60000, size0)   # no fsync, no close: the data is the caller's, still on this client
            want = b'A' * size0 + b'Z' * 60000
            print('step 4: 60000 bytes written past the end, not flushed', flush=True)
        else:
            with open(f, 'r+b') as h:
                h.seek(size0)
                h.write(b'Z' * 60000)
                h.flush()
                os.fsync(h.fileno())
            assert f.stat().st_size == size0 + 60000
            want = b'A' * size0 + b'Z' * 60000
            assert f.read_bytes() == want
            print(f'step 4: file extended to {size0 + 60000} bytes, fsynced, reads back whole', flush=True)
        commits = []
        if MODE == 'session':
            commits.append(commit_sum(c, HOLD_NODE))
        fd = os.open(fifo, os.O_WRONLY)
        os.close(fd)
        c.wait_log(HOLD_NODE, r'EFS_FAULT_HOLD_REQUEST_FILE dispatched type=')
        if MODE == 'session':
            commits += [commit_sum(c, HOLD_NODE), commit_sum(c, HOLD_NODE)]
            print(f'commit index sum on node {HOLD_NODE} (before release, after dispatch, again): {commits}', flush=True)
        fsync_err = None
        if ufd is not None:
            try:
                os.fsync(ufd)
            except OSError as e:
                fsync_err = repr(e)
            try:
                os.close(ufd)
            except OSError as e:
                fsync_err = fsync_err or repr(e)
            print(f'step 5: fsync after the late copy: {fsync_err or "ok"}', flush=True)
        m2 = k.Mount(c, MOUNT_NODE, 'fresh')
        q = m2.path / 'd' / 'f'
        sz, got = q.stat().st_size, q.read_bytes()
        refused = re.search(r'truncate refused: (state moved|session not established)', c.last_run(HOLD_NODE))
        if MODE != 'unflushed':
            print(f'server log: {refused.group(0) if refused else "no truncate refusal line"}', flush=True)
        lines = c.last_run(HOLD_NODE) if MODE == 'session' else ''.join(c.last_run(i) for i in (1, 2, 3))
        res = judge(MODE, got, want, lines, commits)
        if MODE != 'session':
            print(f'receipt replay line seen: {"truncate replayed from receipt" in lines}; state-moved refusal seen: '
                  f'{bool(REFUSED_BY_STATE.search(lines))}; session refusal seen: {REFUSED_BY_SESSION in lines}; '
                  f'abandoned seen: {"truncate abandoned, its caller is gone" in lines}', flush=True)
        print(f'step 6: after the late copy: size {sz} (was {len(want)}), bytes equal: {got == want}', flush=True)
        print(f'K121 late truncate: RESULT {res} ' + {'R': '(answered from the receipt of the committed identity: nothing cut, the caller bytes stand)', 'B': '(late copy refused by the state check, or in fenced by the session check: refused by the session check)', 'A': '(safe: the late copy was dropped as abandoned, the state check was not reached: NOTRUN for this mode)', 'D': '(bytes CUT: acknowledged data lost)', 'E': '(data intact; no replay and no refusal line: the log does not show what the held copy did)', 'C': '(late copy APPLIED after its error: it cut bytes 50000-200000; the unflushed write survived)'}.get(res, '(unclassified)'), flush=True)
    finally:
        for p in c.procs.values():
            if p.poll() is None:
                p.send_signal(signal.SIGCONT)
        try:
            fd = os.open(fifo, os.O_WRONLY | os.O_NONBLOCK)
            os.close(fd)
        except OSError:
            pass
        c.stop_all()
        if res == 'B' and not os.environ.get('K121_KEEP'):
            import shutil   # the test's own mkdtemp directory: a standing test must not fill the drive
            shutil.rmtree(work)
        else:
            print(f'kept {work}', flush=True)
    return {'B': 0, 'R': 0, 'A': 77}.get(res, 1)   # A is NOTRUN (exit 77), never a pass


if __name__ == '__main__':
    sys.exit(main())
