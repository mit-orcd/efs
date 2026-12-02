#!/usr/bin/env python3
"""K190 D: a file's records that publish as more than one set (the cap, a repeated chunk) or whose set falls back unit by
unit after a STALE answer never let another mount see a size over chunks that are not published.

Every record of a file carries the file's whole size claim. Fault build (tests/faults/efsd): EFS_FAULT_PUB_SET_MAX caps a
set at 2 units, EFS_FAULT_PUB_BARRIER parks or answers (docs/how-it-works/settings.md). A writer extends A by six
128 KiB records (one REPORT, the mount's background REPORTs held); at every look another mount reads [0, st_size) and it
must be the written bytes, never zeros. Modes:
  split-live   three sets; the barrier parks the second one after its PREPAREs, the first is resolved: the size is what
               the first set reaches, not the file's end; then the REPORT goes on, fsync() returns 0 and the file is whole.
  split-dead   the same, and the writer mount and the coordinator member are killed while the second set is parked: after
               the recovery scan aborts it the size stays what the first set reaches, the bytes are the written ones, and
               ftruncate() up reads zeros in the gap.
  stale-live   the set answers STALE once and, committed unit by unit, the second unit again: the first unit's claim is its
               own, the later units wait for the mount's resend; fsync() returns 0 and the file is whole.
  stale-sets-dead   the same with the set cap at 2: three sets, the lost unit in the first, the writer killed; the later sets
               are not published unit by unit over it: the file stays at the first unit (a live writer's resend repairs the zeros
               within one look, so the dead writer is the case that fails without the fix).
  stale-dead   the same, the writer mount killed once the second unit was answered STALE: the file stays at the first unit
               (size and bytes), nothing zero inside the size, ftruncate() up reads zeros in the gap.
Skipped (NOTRUN) without FUSE.
"""
import os, shutil, signal, subprocess, sys, tempfile, threading, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from k33_daemons import (Cluster, EFSD, MGMT, SLOW, Mount, fuse_ok, kv_digest, payload,  # noqa: E402
                         place_leaders)

import k33_daemons  # noqa: E402
k33_daemons.FUSE = k33_daemons.root / 'tests/faults/fullwait-client'  # write.c's hook EFS_FAULT_BG_REPORT_HOLD
for b in (EFSD, MGMT, k33_daemons.FUSE):
    if not b.exists():
        sys.exit(f'{b} missing: run make first')
if not fuse_ok():
    print('K190 split: NOTRUN (no /dev/fuse, fusermount3 or efs-fuse)')
    sys.exit(0)
mode = sys.argv[1] if len(sys.argv) > 1 else 'split-live'
assert mode in ('split-live', 'split-dead', 'stale-live', 'stale-dead', 'stale-sets-dead'), mode
CHUNK = 128 * 1024
work = Path(tempfile.mkdtemp(prefix='efs-split-', dir=os.environ.get('TMPDIR')))
barrier = work / 'barrier'
env = {k: v for k, v in os.environ.items() if not k.startswith('EFS_FAULT_')}
env['EFS_FAULT_PUB_BARRIER'] = str(barrier)
if mode.startswith('split') or 'sets' in mode:
    env['EFS_FAULT_PUB_SET_MAX'] = '2'
t0 = time.time()
c = Cluster(work, 'c', [1, 2, 3], env)
survivors = (2, 3) if mode == 'split-dead' else (1, 2, 3)


def stages_left():
    return {(i, g): {k: v[0] for k, v in kv_digest(c, i, g)['kinds'].items() if k in (8, 52) and v[0]}
            for i in survivors for g in (0, 2)}


def look(r, whole, what):
    """One look from another mount: the size, and every byte inside it is a written byte."""
    try:
        fd = os.open(r.path / 'A', os.O_RDONLY)
        try:
            size = os.fstat(fd).st_size
            got = os.pread(fd, size, 0)  # exactly the size seen: a later growth is not read
        finally:
            os.close(fd)
    except OSError:
        return None  # BUSY in the resolve window may surface as an error: no answer, no wrong answer
    assert got == whole[:len(got)], f'{what}: the bytes inside the size differ (size {size}, read {len(got)}): zeros under the size'
    assert len(got) == size, (len(got), size)
    return size


try:
    c.start(1)
    c.start(2, join=1)
    c.start(3, join=1)
    for i in (1, 2, 3):
        c.wait_log(i, r'raft-host: formed: 3 members')
    c.wait_members([1, 2, 3], 3)
    place_leaders(c, 1)
    t_ready = time.time() - t0
    w = Mount(c, 1, 'w', env=dict(c.env, EFS_FAULT_BG_REPORT_HOLD='1'))
    base = payload('base', CHUNK)
    recs = [payload(f'rec{k}', CHUNK) for k in range(1, 7)]
    whole = base + b''.join(recs)
    fd = os.open(w.path / 'A', os.O_RDWR | os.O_CREAT, 0o644)
    os.write(fd, base)
    os.fsync(fd)  # size CHUNK, published
    r = Mount(c, 2, 'r')
    barrier.write_text({'split-live': 'prepare:2', 'split-dead': 'prepare:2'}.get(mode, 'stale-split') + '\n')
    for k in range(1, 7):  # six plain records past the size: one REPORT, one run of one file
        os.pwrite(fd, recs[k - 1], k * CHUNK)
    result = {}

    def sync():
        try:
            os.fsync(fd)
            result['sync'] = 0
        except OSError as e:
            result['sync'] = e.errno

    th = threading.Thread(target=sync, daemon=True)
    th.start()
    sizes = set()
    if mode.startswith('split'):
        ready = Path(str(barrier) + '.ready')
        end = time.time() + 30 * SLOW
        while not ready.exists() and time.time() < end:  # the first set resolved, the second parked
            time.sleep(0.02)
        assert ready.exists(), 'the second set never parked'
        for _ in range(20):
            s = look(r, whole, 'parked between the sets')
            if s is not None:
                sizes.add(s)
            time.sleep(0.05)
        assert sizes and max(sizes) <= 3 * CHUNK, f'size {sorted(sizes)} while the second of three sets is parked: want at most {3 * CHUNK}'
        if mode == 'split-live':
            barrier.unlink()
            th.join(timeout=60 * SLOW)
            assert result.get('sync') == 0, f'fsync() returned {result}'
        else:
            c.expect_exit(1)
            w.closing = True
            w.p.send_signal(signal.SIGKILL)
            c.stop(1, signal.SIGKILL)
            w.p.wait(timeout=30 * SLOW)
            subprocess.run(['fusermount3', '-uz', str(w.path)], capture_output=True)
            r.close()
            r = Mount(c, 2, 'r2')
            end = time.time() + 90 * SLOW
            while True:
                s = look(r, whole, 'after the writer died')
                left = {k: v for k, v in stages_left().items() if v}
                if s is not None:
                    sizes.add(s)
                if not left or time.time() > end:
                    break
                time.sleep(0.5)
            assert not left, f'the parked set was never aborted: {left}'
    else:
        ready = Path(str(barrier) + '.ready')
        end = time.time() + 60 * SLOW
        while not ready.exists() and time.time() < end:  # the first unit committed alone, the second waits to be answered STALE
            s = look(r, whole, 'during the fallback')
            if s is not None:
                sizes.add(s)
            time.sleep(0.02)
        assert ready.exists(), 'the STALE hooks never fired'
        assert 'answered STALE' in ''.join(c.log(i) for i in (1, 2, 3)), 'the set was never answered STALE'
        for _ in range(10):
            s = look(r, whole, 'with the second unit parked')
            if s is not None:
                sizes.add(s)
            time.sleep(0.05)
        assert sizes, 'no look of another mount answered before the second unit was parked'
        if mode.endswith('dead'):
            w.closing = True
            w.p.send_signal(signal.SIGKILL)
            w.p.wait(timeout=30 * SLOW)
            subprocess.run(['fusermount3', '-uz', str(w.path)], capture_output=True)
        barrier.unlink()
        if mode.endswith('live'):
            th.join(timeout=60 * SLOW)
            assert result.get('sync') == 0, f'fsync() returned {result}'
        else:
            end = time.time() + 30 * SLOW
            while 'second single unit answered STALE' not in ''.join(c.log(i) for i in (1, 2, 3)) and time.time() < end:
                time.sleep(0.1)
            assert 'second single unit answered STALE' in ''.join(c.log(i) for i in (1, 2, 3)), 'the parked unit was never answered'
            end = time.time() + 30 * SLOW
            while any(stages_left().values()) and time.time() < end:
                time.sleep(0.3)
    for _ in range(5):
        s = look(r, whole, 'at the end')
        if s is not None:
            sizes.add(s)
        time.sleep(0.1)
    if mode.endswith('live'):
        os.close(fd)  # the writer's mount unmounts clean, not by the harness's lazy fallback
    for _ in range(100):  # an errno of the resolve window is no answer: ask again
        try:
            final = os.stat(r.path / 'A').st_size
            break
        except OSError:
            time.sleep(0.2)
    else:
        raise AssertionError('no stat() of the file answered at the end')
    if mode.endswith('live'):
        assert final == 7 * CHUNK, f'final size {final}'
        assert (r.path / 'A').read_bytes() == whole, 'the file is not whole after fsync() returned 0'
    else:
        assert CHUNK <= final < 7 * CHUNK, f'final size {final}: the file must stay at a whole piece'
        os.truncate(r.path / 'A', 8 * CHUNK)
        got = (r.path / 'A').read_bytes()
        assert len(got) == 8 * CHUNK and got[:final] == whole[:final], 'bytes inside the old size changed'
        assert got[final:] == bytes(8 * CHUNK - final), 'the gap past the size reads the dead writer\'s bytes, not zeros'
    print(f'K190 split {mode}: sizes seen {sorted(s // CHUNK for s in sizes)} chunks, final {final // CHUNK} chunks, '
          f'no zeros inside the size PASS ({time.time() - t0:.1f} s: cluster {t_ready:.1f} s, test {time.time() - t0 - t_ready:.1f} s)')
finally:
    c.stop_all()
    if sys.exc_info()[0] is not None:
        print('kept', work)
    else:
        shutil.rmtree(work, ignore_errors=True)
