#!/usr/bin/env python3
"""K121 guard: a truncate or unlink handler held at any point before its entry is proposed must not cut or unlink
bytes written after the caller was told it failed.

Three loopback daemons (tests/k33_daemons.py, the EFS_FAULTS efsd), one efs-fuse mount on node 1 and a checking mount on
node 2, leaders on node 3. Every node runs with the hold hooks of host_truncate_lazy and of the unlink handler. A hold is
a FIFO (the way EFS_FAULT_HOLD_REQUEST_FILE holds: a blocking open and read, no timer): while the fifo exists the request
blocks in it and logs `host-fault: <hook> held`; the test releases every blocked request by holding the fifo open for
writing, removing it, and closing the writer, and each logs `released`:
  before:   EFS_FAULT_{TRUNC,UNLINK}_HOLD_BEFORE_FILE   before the attempt reads anything (before the capture);
  captured: EFS_FAULT_{TRUNC,UNLINK}_HOLD_CAPTURED_FILE after the one capture, before the caller's tuple is checked;
  propose:  EFS_FAULT_{TRUNC,UNLINK}_HOLD_PROPOSE_FILE  after the check and the pins, just before the entry (or the
            guarded DECIDE of the transaction path) is proposed: only the apply's compare of the capture can refuse it.
Every truncate and unlink request logs `host-fault: <op> request begin` and `done`; after the release the test waits for
every request that began to be done (with a deadline), never for a time.
The unlink has two paths: `single` (one guarded entry) and `txn` (a transaction whose verdict is the guarded DECIDE;
forced by EFS_FAULT_UNLINK_TXN_FILE).
One scenario = one op at one point (and one path), on four files, each in a directory of its own (unlinks of one directory
serialize in the kernel, about 38 s each when held) and in its directory's group: variant `pin` (200000 bytes: lanes in both
groups, so the capture carries a pin and the decision row refuses a late entry) and variant `nopin` (100000 bytes, one
chunk: no pin, the compare of the own-group lane seqs and of the row is the only refusal). The truncate to 50000 (or the
unlink) of all four is held; the callers get their error (at the 8 s deadline for the truncate, after the client's retries
for the unlink); then the caller changes each file and fsyncs (kind `own`: 4096 bytes inside chunk 0, a lane of the inode's
group, size unchanged; kind `other`: 60000 bytes at 200000, chunk 1, a lane of the other group, size 260000); the hold is
released; the files are read through the other mount. One hold point is in flight at a time (a hold stalls every handler of
its op); the truncate and the single-entry unlink of one point run side by side.
RESULT A (the defect, reviewer's run): a file is cut to 50000 (or unlinked). RESULT B: size and bytes are as acknowledged,
for all four. Exit 1 on A. (A chmod after the capture is not tested here: it moves no part of the caller's tuple, so the
handler's retry of the refused entry applies the truncate or unlink by design; the compare of the inode row bytes is
killed by the unit mutants.)
Arguments: `<op> <point> [single|txn]` for one scenario; with none, the nine scenarios (truncate x3 points, unlink x3 points
x2 paths) in one cluster, about four minutes (a held unlink fails after the client's retries, about 38 s, and
one hold point is in flight at a time). On devel (no capture) with the same hooks at the equivalent points the truncate cut the file at
`captured` and `propose` (4 of 4) and the single unlink removed it at `captured` and `propose` (3 of 3)."""
import os, re, sys, tempfile, threading, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import k33_daemons as k  # noqa: E402

HOOKS = {('truncate', 'before'): 'EFS_FAULT_TRUNC_HOLD_BEFORE_FILE',
         ('truncate', 'captured'): 'EFS_FAULT_TRUNC_HOLD_CAPTURED_FILE',
         ('truncate', 'propose'): 'EFS_FAULT_TRUNC_HOLD_PROPOSE_FILE',
         ('unlink', 'before'): 'EFS_FAULT_UNLINK_HOLD_BEFORE_FILE',
         ('unlink', 'captured'): 'EFS_FAULT_UNLINK_HOLD_CAPTURED_FILE',
         ('unlink', 'propose'): 'EFS_FAULT_UNLINK_HOLD_PROPOSE_FILE'}
SIZES = {'pin': 200000, 'nopin': 100000}
OWN_AT, OWN_LEN, OTHER_AT, OTHER_LEN = 60000, 4096, 200000, 60000
DEADLINE = 90


def logs(c):
    return ''.join(c.last_run(i) for i in (1, 2, 3))


def counts(c, *patterns):
    # One complete snapshot per observation, including matches across node boundaries.
    # Keep findall's regex semantics; no tail bound or append-only assumption.
    text = logs(c)
    return tuple(len(re.findall(pat, text)) for pat in patterns)


def count(c, pat):
    return counts(c, pat)[0]


def released(c, hook):
    done, held = counts(c, hook + ' released', hook + ' held')
    return done >= held


def completed(c, op, began0, done0):
    began, done = counts(c, op + ' request begin', op + ' request done')
    return began - began0 == done - done0 > 0


def wait_until(what, fn):
    end = time.monotonic() + DEADLINE
    while not fn():
        if time.monotonic() > end:
            raise AssertionError('timed out waiting for ' + what)
        time.sleep(0.05)


def setup(m, op, point, mode):
    """The files of one scenario, made before any hold exists (a create with O_TRUNC is itself a held truncate)."""
    tag = f'{op}-{point}-{mode}'
    names = {}
    for var in SIZES:
        for kind in ('own', 'other'):
            n = f'{tag}-{var}-{kind}'
            d = m.path / n
            d.mkdir()   # one directory per file: unlinks of one directory serialize in the kernel (about 38 s each when held)
            for i in range(64):   # a file whose inode is in its directory's group (parity), so the unlink takes the single-entry path
                f = d / f'f{i}'
                f.write_bytes(b'A' * SIZES[var])
                if f.stat().st_ino & 1 == d.stat().st_ino & 1:
                    names[(var, kind)] = f'{n}/f{i}'
                    break
            else:
                raise AssertionError('no file in the directory\'s group')
    return names


def release(c, gate):
    """Let every request blocked in the fifo through: hold it open for writing, remove it (a request arriving later is not
    held), close the writer (each blocked request reads EOF)."""
    end = time.monotonic() + DEADLINE
    while True:
        try:
            w = os.open(gate, os.O_WRONLY | os.O_NONBLOCK)   # ENXIO until a request is blocked in a read
            break
        except OSError:
            if time.monotonic() > end:
                raise
            time.sleep(0.05)
    os.unlink(gate)
    os.close(w)


def final_state(m, chk, name):
    """((size on the caller's mount, size on the checking mount), bytes read through the checking mount), or None when the
    reads do not return within 30 s."""
    out = {}

    def run():
        try:
            out['v'] = (((m.path / name).stat().st_size, (chk.path / name).stat().st_size), (chk.path / name).read_bytes())
        except FileNotFoundError:
            out['v'] = (('unlinked', 'unlinked'), b'')
    t = threading.Thread(target=run, daemon=True)
    t.start()
    t.join(30)
    return out.get('v')


def scenario(m, chk, c, work, op, point, mode, names):
    hook = HOOKS[(op, point)]
    gate = work / ('hold-%s-%s' % (op, point))
    t0 = time.monotonic()
    lap = lambda what: print(f'  [{op}/{point}/{mode} {what} at {time.monotonic() - t0:.1f} s]', flush=True)
    held0 = count(c, hook + ' held')
    began0, done0 = count(c, op + ' request begin'), count(c, op + ' request done')
    os.mkfifo(gate)
    errs = {}

    def body(key):
        f = m.path / names[key]
        try:
            if op == 'truncate':
                os.truncate(f, 50000)
            else:
                os.unlink(f)
            errs[key] = None
        except OSError as e:
            errs[key] = repr(e)
    ts = [threading.Thread(target=body, args=(key,)) for key in names]
    for t in ts:
        t.start()
    for t in ts:
        t.join(timeout=120)
    lap('callers answered')
    assert all(not t.is_alive() for t in ts) and all(errs.get(key) for key in names), errs
    assert count(c, hook + ' held') - held0 >= len(names), 'every caller was held at the hook'
    for key, at, ln in ((key, OWN_AT, OWN_LEN) if key[1] == 'own' else (key, OTHER_AT, OTHER_LEN) for key in names):
        with open(m.path / names[key], 'r+b') as h:
            h.seek(at)
            h.write(b'B' * ln)
            h.flush()
            os.fsync(h.fileno())
    lap('files changed')
    release(c, gate)
    wait_until('every held request released', lambda: released(c, hook))
    wait_until('every request that began to be done',
               lambda: completed(c, op, began0, done0))
    lap('every request done')
    good = True
    for key in names:
        var, kind = key
        at, ln = (OWN_AT, OWN_LEN) if kind == 'own' else (OTHER_AT, OTHER_LEN)
        want = OTHER_AT + OTHER_LEN if kind == 'other' else SIZES[var]
        got = final_state(m, chk, names[key])
        sizes, data = got if got else (('the read hung', 'the read hung'), b'')   # a unlinked-under-the-caller file can wedge the reads: that is RESULT A too
        ok = sizes == (want, want) and data[at:at + ln] == b'B' * ln
        good = good and ok
        print(f'{op}/{point}/{mode}/{var}/{kind}: caller {errs[key]}; sizes after release {sizes}, want {want}: '
              f'{"RESULT B" if ok else "RESULT A: acknowledged bytes cut"}', flush=True)
    return good


def main():
    if not k.fuse_ok():
        print('NOTRUN: needs FUSE (fusermount3 and /dev/fuse)')
        return 0
    if len(sys.argv) > 1:
        runs = [(sys.argv[1], sys.argv[2], sys.argv[3] if len(sys.argv) > 3 else 'single')]
    else:
        runs = [('truncate', p, 'single') for p in ('before', 'captured', 'propose')]
        runs += [('unlink', p, md) for p in ('before', 'captured', 'propose') for md in ('single', 'txn')]
    work = Path(tempfile.mkdtemp(prefix='efs-k121-late-', dir=os.environ.get('TMPDIR')))
    env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
    env['EFS_TRANSPORT'] = 'tcp'
    env['EFS_RAFT_DBG'] = '1'
    extra = {v: str(work / ('hold-%s-%s' % key)) for key, v in HOOKS.items()}
    extra['EFS_FAULT_UNLINK_TXN_FILE'] = str(work / 'force_txn')
    c = k.Cluster(work, 'c', (1, 2, 3), env)
    try:
        for i in (1, 2, 3):
            c.start(i, join=None if i == 1 else 1, extra_env=extra)
        c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
        k.place_leaders(c, 3, groups=(0, 2), timeout=15)
        m = k.Mount(c, 1, 'mnt')
        chk = k.Mount(c, 2, 'chk')
        bad = []
        # One hold point at a time (a hold stalls every handler of its op, so two points of one op in flight stall each
        # other); the truncate and the single-entry unlink of one point run side by side (their holds are separate fifos). The
        # transaction-path unlink is forced by a flag file, so it runs alone.
        groups = [[r for r in runs if r[1] == pt and r[2] == 'single'] for pt in ('before', 'captured', 'propose')]
        groups += [[r] for r in runs if r[2] == 'txn']
        for grp in groups:
            if not grp:
                continue
            if grp[0][2] == 'txn':
                (work / 'force_txn').write_text('1')   # the fault hook sends the unlink down the transaction path
            res = {}
            nm = {r: setup(m, *r) for r in grp}
            ths = [threading.Thread(target=lambda r=r: res.__setitem__(r, scenario(m, chk, c, work, *r, nm[r]))) for r in grp]
            for t in ths:
                t.start()
            for t in ths:
                t.join()
            (work / 'force_txn').unlink(missing_ok=True)
            bad += [r for r in grp if not res.get(r)]
        k.assert_replicas_identical(c)   # K136: an apply reads only its own group's rows, so the guarded applies must leave the members equal
        print('RESULT A' if bad else 'RESULT B: every late entry was refused', bad)
        return 1 if bad else 0
    finally:
        c.stop_all()


if __name__ == '__main__':
    sys.exit(main())
