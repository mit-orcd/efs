#!/usr/bin/env python3
"""K190 D piece 2: the writer's REPORT dies between the steps of its transaction set; no other mount sees half of it.

A file's records past its size go in one transaction set (PREPARE, DECIDE, RESOLVE). The set's coordinator member is
killed (SIGKILL) together with the writing mount while the set is parked (EFS_FAULT_PUB_BARRIER, tests/faults/efsd):
  prepare-truncate / prepare-pwrite   parked after the PREPAREs, before the DECIDE. The recovery scan ABORTs the set.
        (a) another mount sees the old size, the old bytes, and 0 bytes past it, before and after the abort;
        (b) then ftruncate() up (truncate) or a pwrite() past the end (pwrite): the gap reads zeros, never the bytes the
        dead writer had sent. No stage is left on a member.
  commit    parked after the DECIDE (COMMIT is decided), before the RESOLVEs. Recovery resolves it as COMMIT: every stat()
        on another mount shows the old size or the whole new one, and the whole new size reads the whole new bytes.
Skipped (NOTRUN) without FUSE.
"""
import os, shutil, signal, sys, tempfile, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from k33_daemons import (Cluster, EFSD, MGMT, SLOW, Mount, assert_replicas_identical, fuse_ok,  # noqa: E402
                         kv_digest, payload, place_leaders)

import k33_daemons  # noqa: E402
k33_daemons.FUSE = k33_daemons.root / 'tests/faults/fullwait-client'  # write.c's hook EFS_FAULT_BG_REPORT_HOLD
for b in (EFSD, MGMT, k33_daemons.FUSE):
    if not b.exists():
        sys.exit(f'{b} missing: run make first')
if not fuse_ok():
    print('K190 dead set: NOTRUN (no /dev/fuse, fusermount3 or efs-fuse)')
    sys.exit(0)
mode = sys.argv[1] if len(sys.argv) > 1 else 'prepare-truncate'
assert mode in ('prepare-truncate', 'prepare-pwrite', 'commit'), mode
stage = mode.split('-')[0]
CHUNK = 128 * 1024
work = Path(tempfile.mkdtemp(prefix='efs-deadset-', dir=os.environ.get('TMPDIR')))
barrier = work / 'barrier'
env = {k: v for k, v in os.environ.items() if not k.startswith('EFS_FAULT_')}
env['EFS_FAULT_PUB_BARRIER'] = str(barrier)
t0 = time.time()
c = Cluster(work, 'c', [1, 2, 3], env)


def stages_left():
    """PUB_STAGE rows (kind 52) and intents (kind 8) on the surviving members."""
    return {(i, g): {k: v[0] for k, v in kv_digest(c, i, g)['kinds'].items() if k in (8, 52) and v[0]}
            for i in (2, 3) for g in (0, 2)}


try:
    c.start(1)
    c.start(2, join=1)
    c.start(3, join=1)
    for i in (1, 2, 3):
        c.wait_log(i, r'raft-host: formed: 3 members')
    c.wait_members([1, 2, 3], 3)
    place_leaders(c, 1)
    w = Mount(c, 1, 'w', env=dict(c.env, EFS_FAULT_BG_REPORT_HOLD='1'))
    base = payload('base', CHUNK)
    recs = [payload(f'rec{k}', CHUNK) for k in (1, 2, 3)]
    fd = os.open(w.path / 'A', os.O_RDWR | os.O_CREAT, 0o644)
    os.write(fd, base)
    os.fsync(fd)  # size CHUNK, published
    barrier.write_text(stage + '\n')
    for k in (1, 2, 3):  # three plain records past the size: one set in the next REPORT
        os.pwrite(fd, recs[k - 1], k * CHUNK)
    import threading
    def sync():
        try:
            os.fsync(fd)
        except OSError:
            pass  # the mount dies under it

    th = threading.Thread(target=sync, daemon=True)
    th.start()
    ready = Path(str(barrier) + '.ready')
    end = time.time() + 30 * SLOW
    while not ready.exists() and time.time() < end:
        time.sleep(0.05)
    assert ready.exists(), f'the set never parked at {stage}'
    # the writer and the set's coordinator die with the set in this state
    c.expect_exit(1)
    w.closing = True
    w.p.send_signal(signal.SIGKILL)
    c.stop(1, signal.SIGKILL)
    w.p.wait(timeout=30 * SLOW)
    __import__('subprocess').run(['fusermount3', '-uz', str(w.path)], capture_output=True)
    r = Mount(c, 2, 'r')
    if stage == 'prepare':
        end = time.time() + 90 * SLOW
        while True:  # (a) at every look: old size, old bytes, nothing past it; until the recovery scan has aborted the set
            try:
                st = os.stat(r.path / 'A')
                assert st.st_size == CHUNK, f'(a) size {st.st_size}, want {CHUNK}'
                rd = os.open(r.path / 'A', os.O_RDONLY)
                try:
                    assert os.pread(rd, 8 * CHUNK, 0) == base, '(a) bytes differ'
                    assert os.pread(rd, CHUNK, CHUNK) == b'' and os.pread(rd, 4096, 3 * CHUNK) == b'', '(a) bytes past the size'
                finally:
                    os.close(rd)
            except OSError:
                pass  # a BUSY of the resolve window may surface as an errno: that look gives no answer
            left = {k: v for k, v in stages_left().items() if v}
            if not left or time.time() > end:
                break
            time.sleep(0.5)
        assert not left, f'the dead set was never aborted: {left}'
        print('  (a) PASS: old size and bytes, nothing past it, set aborted, no stage left')
        if mode == 'prepare-truncate':
            os.truncate(r.path / 'A', 5 * CHUNK)
            got = (r.path / 'A').read_bytes()
            assert len(got) == 5 * CHUNK and got[:CHUNK] == base, len(got)
            bad = [k for k in range(1, 5) if got[k * CHUNK:(k + 1) * CHUNK] != bytes(CHUNK)]
            assert not bad, f'(b) ftruncate gap not zeros: chunks {bad}'
        else:
            rd = os.open(r.path / 'A', os.O_RDWR)
            os.pwrite(rd, b'x' * 4096, 6 * CHUNK)
            got = os.pread(rd, 8 * CHUNK, 0)
            os.close(rd)
            assert len(got) == 6 * CHUNK + 4096 and got[:CHUNK] == base, len(got)
            bad = [k for k in range(1, 6) if got[k * CHUNK:(k + 1) * CHUNK] != bytes(CHUNK)]
            assert not bad, f'(b) pwrite gap not zeros: chunks {bad}'
        print(f'  (b) PASS: {mode.split("-")[1]}: the gap reads zeros')
    else:
        whole = base + b''.join(recs)
        end = time.time() + 90 * SLOW
        seen_old = 0
        while True:  # every look: the old size with the old bytes, or the whole new size with the whole new bytes
            try:  # a BUSY of the resolve window may surface as an errno: that look gives no answer
                size = os.stat(r.path / 'A').st_size
                if size == CHUNK:
                    rd = os.open(r.path / 'A', os.O_RDONLY)
                    try:
                        got = os.pread(rd, 8 * CHUNK, 0)
                    finally:
                        os.close(rd)
                    assert got == base, 'old size, wrong bytes'
                    seen_old += 1
                else:
                    assert size == 4 * CHUNK, f'size {size} is neither the old nor the whole new one'
                    got = (r.path / 'A').read_bytes()
                    assert got == whole, 'the whole new size reads other bytes'
                    break
            except OSError:
                pass
            assert time.time() < end, 'the decided set was never resolved'
            time.sleep(0.3)
        end = time.time() + 30 * SLOW
        while any(stages_left().values()) and time.time() < end:
            time.sleep(0.5)
        left = {k: v for k, v in stages_left().items() if v}
        assert not left, f'stages left after the resolve: {left}'
        print(f'  PASS: old size {seen_old} looks, then the whole new size with the whole new bytes, no stage left')
    th.join(timeout=5)
    print(f'K190 dead set {mode}: PASS ({time.time() - t0:.1f} s)')
finally:
    c.stop_all()
    if sys.exc_info()[0] is not None:
        print('kept', work)
    else:
        shutil.rmtree(work, ignore_errors=True)
