#!/usr/bin/env python3
"""K384C cell: fsync(2) returning 0 must mean every chunk mapping of the file is committed, even while a whole-mount
background REPORT holds the file's marks (K384 invariant; design page docs/status/2026-12/k384c-design-20261218.md).

Three loopback members (tests/k33_daemons.py, the EFS_FAULTS build). Writer A (mount through member 1) runs with
EFS_FAULT_BG_REPORT_HOLD=1 (src/client/write.c: a background REPORT is not sent, its marks stay). Reader B mounts
through member 2. POSIX terms and steps:
  1. A creates F: one 128 KiB chunk of 'o', fsync()ed (the base is published).
  2. A overwrites the first 4 KiB of F with 'N' (write(2) returns 4096: the bytes are owed to F, chunk-marked only).
  3. A calls fsync(F) on its own thread and records the return code.
  4. once fsync(2) has returned, A's efs-fuse is killed with SIGKILL (no unmount, no further REPORT).
  5. B reads F. Verdict: if fsync(2) returned 0 and B reads the old 'o' bytes, fsync(2) returned 0 before the mapping was
     committed (a false 0: FAIL). If fsync(2) returned 0 and B reads the 'N' bytes, PASS. If fsync(2) failed, the bytes
     are not owed, and the cell records what B reads (PASS with that note).
Exit 0 pass, 1 fail, 77 NOTRUN (no FUSE, or an efs-fuse without the EFS_FAULT_BG_REPORT_HOLD hook: src/client/write.c
builds it only under EFS_FAULTS). Times are multiples of k.SLOW. The hook's presence is checked in the efs-fuse binary;
no witness line is printed by the hold itself (write.c has none), so the hold's effect is not separately witnessed."""
import os, signal, sys, tempfile, threading, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import k33_daemons as k  # noqa: E402

CS = 128 * 1024
OLD = b'o' * CS
NEW = b'N' * 4096 + b'o' * (CS - 4096)
FSYNC_S = 60 * k.SLOW


def hook_built():
    """EFS_FAULT_BG_REPORT_HOLD is compiled into efs-fuse only under EFS_FAULTS (write.c); its name is in the binary then."""
    return b'EFS_FAULT_BG_REPORT_HOLD' in k.FUSE.read_bytes()


def main():
    if not k.fuse_ok():
        print('K384C report race: NOTRUN (no FUSE): not a pass'); return 77
    if not hook_built():
        print('K384C report race: NOTRUN (efs-fuse has no EFS_FAULT_BG_REPORT_HOLD: build with EFS_FAULTS=1): not a pass')
        return 77
    work = Path(tempfile.mkdtemp(prefix='efs-k384c-', dir=os.environ.get('TMPDIR')))
    env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_') and not x.startswith('EFS_TEST_')}
    env.setdefault('EFS_TRANSPORT', 'tcp')
    c = k.Cluster(work, 'c', (1, 2, 3), env)
    mounts, bad, notes = [], [], []
    a = None
    fd = None
    try:
        c.start(1); c.start(2, join=1); c.start(3, join=1)
        for i in (1, 2, 3):
            c.wait_log(i, r'raft-host: formed: 3 members')
        b = k.Mount(c, 2, 'b'); mounts.append(b)
        a = k.Mount(c, 1, 'a', env=dict(c.env, EFS_FAULT_BG_REPORT_HOLD='1')); mounts.append(a)
        path = a.path / 'f.dat'

        # 1. base published
        fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o644)
        os.write(fd, OLD)
        os.fsync(fd)
        # 2. overwrite the first 4 KiB, chunk-marked only
        n = os.pwrite(fd, NEW[:4096], 0)
        if n != 4096:
            bad.append(f'pwrite returned {n}')
        # 3. fsync on its own thread, bounded
        res = {}

        def run():
            try:
                os.fsync(fd)
                res['rc'] = 'OK'
            except OSError as e:
                res['rc'] = str(e)
        t = threading.Thread(target=run, daemon=True)
        t.start()
        t.join(FSYNC_S)
        if t.is_alive():
            bad.append(f'fsync did not return within {FSYNC_S:.0f} s (with a held background REPORT)')
            res.setdefault('rc', 'blocked')
        print(f'3. fsync(F) returned {res["rc"]}', flush=True)
        # 4. kill A's efs-fuse once fsync has returned
        a.closing = True   # a deliberate kill, not a daemon crash (k33 watchdog)
        a.p.send_signal(signal.SIGKILL)
        a.p.wait(timeout=30 * k.SLOW)
        try:
            os.close(fd)   # ENOTCONN on the dead mount; the descriptor is released either way
        except OSError:
            pass
        fd = None
        # 5. B reads F
        state, got = None, None
        try:
            got = (b.path / 'f.dat').read_bytes()
        except OSError as e:
            notes.append(f'B read failed: {e}')
            if res.get('rc') == 'OK':
                bad.append(f'fsync(2) returned 0 and the peer read fails ({e.strerror}): the mapping is not committed')
        if got is not None:
            state = 'new' if got[:4096] == NEW[:4096] else 'old' if got[:4096] == OLD[:4096] else 'other'
            print(f'5. B reads F: first 4 KiB are the {state} bytes', flush=True)
            if res.get('rc') == 'OK' and state == 'old':
                bad.append('fsync(2) returned 0 and the peer reads the old bytes: a false 0 (mapping uncommitted)')
            if state == 'other':
                bad.append('the peer reads neither the old nor the acknowledged bytes')
        if res.get('rc') != 'OK':
            notes.append(f'fsync(2) returned {res.get("rc")}: the bytes are not owed; B reads {state or "no bytes"}')
    finally:
        if fd is not None:   # only when the kill never ran (an earlier failure)
            try:
                os.close(fd)
            except OSError:
                pass
        for m in mounts:
            try:
                m.close()
            except AssertionError as e:
                bad.append(str(e))
        c.stop_all()
    for note in notes:
        print('note: ' + note, flush=True)
    if bad:
        print('K384C report race: FAIL: ' + '; '.join(bad), flush=True)
        return 1
    print('K384C report race: PASS', flush=True)
    return 0


if __name__ == '__main__':
    sys.exit(main())
