#!/usr/bin/env python3
"""K121 guard: a truncate or unlink handler held at any point before its entry is proposed must not cut or unlink
bytes written after the caller was told it failed.

Three loopback daemons (tests/k33_daemons.py, the EFS_FAULTS efsd), one efs-fuse mount on node 1 and a checking mount on
node 2, leaders on node 3. Every node runs with the hold hooks of host_truncate_lazy and of the unlink handler (a hold
lasts while its file exists):
  before:   EFS_FAULT_{TRUNC,UNLINK}_HOLD_BEFORE_FILE   before the attempt reads anything (before the capture);
  captured: EFS_FAULT_{TRUNC,UNLINK}_HOLD_CAPTURED_FILE after the one capture, before the caller's tuple is checked;
  propose:  EFS_FAULT_{TRUNC,UNLINK}_HOLD_PROPOSE_FILE  after the check and the pins, just before the entry (or the
            guarded DECIDE of the transaction path) is proposed: only the apply's compare of the capture can refuse it.
The unlink has two paths: `single` (one guarded entry) and `txn` (a transaction whose verdict is the guarded DECIDE;
forced by EFS_FAULT_UNLINK_TXN_FILE).
One scenario = one op at one point (and one path): two 200000-byte files, each in a directory of its own (unlinks of one
directory serialize in the kernel, about 38 s each when held) and in its directory's group; the truncate to 50000 (or the
unlink) of both is held; the callers get their error (at the 8 s deadline for the truncate, after the client's retries for
the unlink); then the caller changes each file and fsyncs (file `own`: 4096 bytes inside chunk 0, a lane of the inode's group,
size unchanged; file `other`: 60000 bytes at 200000, chunk 1, a lane of the other group, size 260000); the hold is released;
the files are read through the other mount. One hold point is in flight at a time (a hold file stalls every handler of its op); the truncate and the single-entry
unlink of one point run side by side.
RESULT A (the defect, reviewer's run): a file is cut to 50000 (or unlinked). RESULT B: size and bytes are as acknowledged,
for both. Exit 1 on A. The two kinds reach two different refusals: `other` the pin on the other group's lane, `own` the
compare of the own-group lane seqs. (A chmod after the capture is not tested here: it moves no part of the caller's tuple,
so the handler's retry of the refused entry applies the truncate or unlink by design; the compare of the inode row bytes is
killed by the unit mutants.)
Arguments: `<op> <point> [single|txn]` for one scenario; with none, the nine scenarios (truncate x3 points, unlink x3 points
x2 paths) in one cluster, about four minutes (a held unlink fails after the client's retries, about 38 s, and
one hold point is in flight at a time). On devel (no capture) with the same hooks at the equivalent points the truncate cut the file at
`captured` and `propose` (4 of 4) and the single unlink removed it at `captured` and `propose` (3 of 3)."""
import os, sys, tempfile, threading, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import k33_daemons as k  # noqa: E402

HOOKS = {('truncate', 'before'): 'EFS_FAULT_TRUNC_HOLD_BEFORE_FILE',
         ('truncate', 'captured'): 'EFS_FAULT_TRUNC_HOLD_CAPTURED_FILE',
         ('truncate', 'propose'): 'EFS_FAULT_TRUNC_HOLD_PROPOSE_FILE',
         ('unlink', 'before'): 'EFS_FAULT_UNLINK_HOLD_BEFORE_FILE',
         ('unlink', 'captured'): 'EFS_FAULT_UNLINK_HOLD_CAPTURED_FILE',
         ('unlink', 'propose'): 'EFS_FAULT_UNLINK_HOLD_PROPOSE_FILE'}
SIZE = 200000
OWN_AT, OWN_LEN, OTHER_AT, OTHER_LEN = 60000, 4096, 200000, 60000


def setup(m, op, point, mode):
    """The files of one scenario, made before any hold exists (a create with O_TRUNC is itself a held truncate)."""
    tag = f'{op}-{point}-{mode}'
    names = {'own': f'{tag}-own', 'other': f'{tag}-other'}
    for kind, n in names.items():   # one directory per file: unlinks of one directory serialize in the kernel (about 38 s each when held)
        d = m.path / n
        d.mkdir()
        for i in range(64):   # a file whose inode is in its directory's group (parity), so the unlink takes the single-entry path
            f = d / f'f{i}'
            f.write_bytes(b'A' * SIZE)
            if f.stat().st_ino & 1 == d.stat().st_ino & 1:
                names[kind] = f'{n}/f{i}'
                break
        else:
            raise AssertionError('no file in the directory\'s group')
    return names


def scenario(m, chk, work, op, point, mode, names):
    gate = work / ('hold-%s-%s' % (op, point))
    t0 = time.monotonic()
    lap = lambda what: print(f'  [{op}/{point}/{mode} {what} at {time.monotonic() - t0:.1f} s]', flush=True)
    gate.write_text('x')
    errs = {}

    def body(kind):
        f = m.path / names[kind]
        try:
            if op == 'truncate':
                os.truncate(f, 50000)
            else:
                os.unlink(f)
            errs[kind] = None
        except OSError as e:
            errs[kind] = repr(e)
    ts = [threading.Thread(target=body, args=(kind,)) for kind in names]
    for t in ts:
        t.start()
    for t in ts:
        t.join(timeout=120)
    lap('callers answered')
    assert all(not t.is_alive() for t in ts) and all(errs.get(kind) for kind in names), errs
    for kind, at, ln in (('own', OWN_AT, OWN_LEN), ('other', OTHER_AT, OTHER_LEN)):
        with open(m.path / names[kind], 'r+b') as h:
            h.seek(at)
            h.write(b'B' * ln)
            h.flush()
            os.fsync(h.fileno())
    lap('files changed')
    gate.unlink()
    time.sleep(3)
    lap('hold released, settled')
    good = True
    for kind, at, ln in (('own', OWN_AT, OWN_LEN), ('other', OTHER_AT, OTHER_LEN)):
        want = OTHER_AT + OTHER_LEN if kind == 'other' else SIZE
        try:
            sizes = ((m.path / names[kind]).stat().st_size, (chk.path / names[kind]).stat().st_size)
            data = (chk.path / names[kind]).read_bytes()
        except FileNotFoundError:
            sizes, data = ('unlinked', 'unlinked'), b''
        ok = sizes == (want, want) and data[at:at + ln] == b'B' * ln
        good = good and ok
        print(f'{op}/{point}/{mode}/{kind}: caller {errs[kind]}; sizes after release {sizes}, want {want}: '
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
        # One hold point at a time (a hold file stalls every handler of its op, so two points of one op in flight stall each
        # other); the truncate and the single-entry unlink of one point run side by side (their holds are separate files). The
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
            ths = [threading.Thread(target=lambda r=r: res.__setitem__(r, scenario(m, chk, work, *r, nm[r]))) for r in grp]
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
