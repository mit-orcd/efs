#!/usr/bin/env python3
"""K190/D74 integration trial: six original writes retain six publication units.

The cap, original chunk payloads, held PREPARE and STALE fallback are unchanged.
A peer mounted read after those completed writes must wait for their cached
owner and then observe the whole file. Live modes therefore retain the held
publication and every final read, and explicitly reject premature peer answers.
The former live partial-EOF observation is not a legal D74 completed-write
history; the capped intermediate EOF and bytes remain checked in dead modes.

split-live: second two-unit set held; peer waits, release, full fsync and bytes.
split-dead: original writer and coordinator killed; stages retire without an
operator command, then actual owner death is attested and twenty mounted looks
require at most three chunks, all written bytes, before zero-filled growth.
stale-live: first fallback unit completed, second held; peer waits for release
and the writer's resend, then the whole original file must be visible.
stale-dead/stale-sets-dead: kill the original writer at the same held fallback,
release it, verify stage retirement before owner attestation, then retain all
partial-image, final-size and zero-gap assertions. Original limits unchanged.

Review-only oracle change, not an accepted replacement until every mode and
historical size-cut/fallback negative is independently qualified.
"""
import errno, os, shutil, signal, subprocess, sys, tempfile, threading, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from k33_daemons import (Cluster, EFSD, MGMT, SLOW, Mount, fuse_ok, kv_digest, payload,  # noqa: E402
                         attest_exited_mount, place_leaders)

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
owned_threads = []
join_deadline = None
fd = None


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


def start_ordered_read(r, whole, ino, deadline):
    """A completed-write observer cannot return a partial cached-owner image."""
    observation = {}
    def read():
        try:
            observation['size'] = look(r, whole, 'completed writes after recall')
        except BaseException as exc:
            observation['error'] = exc
    seen = len(r.text())
    reader = threading.Thread(target=read, daemon=True)
    owned_threads.append(reader)  # cleanup also owns a reader whose setup assertion fails
    reader.start()
    # Existing hold deadline; no new wait allowance. Trace proves this
    # precise inode's mounted LOOKUP reached exclusive-owner authority. A
    # prepared publication may itself prevent BEGIN until the fault releases.
    while time.time() < deadline:
        import re
        if re.search(rf'delegation metadata ino={ino} .*phase=(?:2 barrier=0|4 barrier=1) owner=0', r.text()[seen:]):
            break
        assert reader.is_alive(), ('observer completed before recall release', observation)
        time.sleep(0.02)
    else:
        raise AssertionError('observer did not reach the held inode authority')
    assert reader.is_alive() and not observation, observation
    return observation, reader


def join_owned_threads():
    global join_deadline
    if join_deadline is None:
        join_deadline = time.monotonic() + 60 * SLOW
    for thread in owned_threads:
        if thread.ident is not None:
            thread.join(timeout=max(0, join_deadline - time.monotonic()))
    assert not any(thread.is_alive() for thread in owned_threads), 'owned fsync/observer did not retire'


def finish_ordered_read(observation, reader, whole):
    assert not reader.is_alive(), 'recalled mounted observer did not return'
    if 'error' in observation:
        raise observation['error']
    assert observation.get('size') == len(whole), observation


def repeated_looks(r, whole, what, count, sizes):
    complete = errors = 0
    for _ in range(count):
        size = look(r, whole, what)
        if size is None:
            errors += 1
        else:
            complete += 1
            sizes.add(size)
        time.sleep(0.05)
    print(f'{what}: complete mounted reads={complete}, caught read errors={errors}', flush=True)
    assert complete > 0, f'{what}: every mounted read failed'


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
    ino = os.fstat(fd).st_ino
    r = Mount(c, 2, 'r', env=dict(c.env, EFS_DCACHE_TRACE='1'))
    barrier.write_text({'split-live': 'prepare:2', 'split-dead': 'prepare:2'}.get(mode, 'stale-split') + '\n')
    for k in range(1, 7):  # six plain records past the size: one REPORT, one run of one file
        assert os.pwrite(fd, recs[k - 1], k * CHUNK) == CHUNK
    result = {}

    def sync():
        try:
            os.fsync(fd)
            result['sync'] = 0
        except OSError as e:
            result['sync'] = e.errno

    th = threading.Thread(target=sync, daemon=True)
    owned_threads.append(th)
    th.start()
    sizes = set()
    if mode.startswith('split'):
        ready = Path(str(barrier) + '.ready')
        end = time.time() + 30 * SLOW
        while not ready.exists() and time.time() < end:  # the first set resolved, the second parked
            time.sleep(0.02)
        assert ready.exists(), 'the second set never parked'
        if mode == 'split-live':
            assert th.is_alive() and 'sync' not in result, ('publication hold ended before observer', result)
            observation, reader = start_ordered_read(r, whole, ino, end)
            barrier.unlink()
            join_owned_threads()
            finish_ordered_read(observation, reader, whole)
            assert result.get('sync') == 0, f'fsync() returned {result}'
            repeated_looks(r, whole, 'after the held completed writes became visible', 20, sizes)
            assert sizes == {len(whole)}, sizes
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
                left = {k: v for k, v in stages_left().items() if v}
                if not left or time.time() > end:
                    break
                time.sleep(0.5)
            assert not left, f'the parked set was never aborted before owner recovery: {left}'
            print('transaction stages retired before owner attestation', flush=True)
            attest_exited_mount(c, w, member=2)
            repeated_looks(r, whole, 'after the writer died and its owner was recovered', 20, sizes)
            assert sizes and max(sizes) <= 3 * CHUNK, f'partial committed size {sorted(sizes)} exceeds {3 * CHUNK}'
    else:
        ready = Path(str(barrier) + '.ready')
        end = time.time() + 60 * SLOW
        while not ready.exists() and time.time() < end:  # the first unit committed alone, the second waits to be answered STALE
            time.sleep(0.02)
        assert ready.exists(), 'the STALE hooks never fired'
        assert 'answered STALE' in ''.join(c.log(i) for i in (1, 2, 3)), 'the set was never answered STALE'
        if mode.endswith('live'):
            assert th.is_alive() and 'sync' not in result, ('publication hold ended before observer', result)
            observation, reader = start_ordered_read(r, whole, ino, end)
        if mode.endswith('dead'):
            w.closing = True
            w.p.send_signal(signal.SIGKILL)
            w.p.wait(timeout=30 * SLOW)
            subprocess.run(['fusermount3', '-uz', str(w.path)], capture_output=True)
        barrier.unlink()
        if mode.endswith('live'):
            join_owned_threads()
            finish_ordered_read(observation, reader, whole)
            assert result.get('sync') == 0, f'fsync() returned {result}'
        else:
            end = time.time() + 30 * SLOW
            while 'second single unit answered STALE' not in ''.join(c.log(i) for i in (1, 2, 3)) and time.time() < end:
                time.sleep(0.1)
            assert 'second single unit answered STALE' in ''.join(c.log(i) for i in (1, 2, 3)), 'the parked unit was never answered'
            end = time.time() + 30 * SLOW
            while any(stages_left().values()) and time.time() < end:
                time.sleep(0.3)
            assert not any(stages_left().values()), 'fallback stages survived before owner recovery'
            print('fallback stages retired before owner attestation', flush=True)
            attest_exited_mount(c, w, member=2)
        repeated_looks(r, whole, 'after the fallback outcome and owner recovery', 10, sizes)
        assert sizes, 'no complete mounted read after fallback'
    for _ in range(5):
        s = look(r, whole, 'at the end')
        if s is not None:
            sizes.add(s)
        time.sleep(0.1)
    if mode.endswith('live'):
        os.close(fd)  # the writer's mount unmounts clean, not by the harness's lazy fallback
        fd = None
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
    primary = sys.exc_info()[1]
    cleanup_errors = []
    # Release the owned fault before joining either syscall. One absolute
    # join bound is shared by writer, observer and any failure cleanup.
    try:
        barrier.unlink(missing_ok=True)
    except BaseException as exc:
        cleanup_errors.append(exc)
    try:
        join_owned_threads()
    except BaseException as exc:
        cleanup_errors.append(exc)
    if fd is not None and not any(thread.is_alive() for thread in owned_threads):
        try:
            os.close(fd)
            fd = None
        except OSError as exc:
            if (exc.errno == errno.ENOTCONN and mode.endswith('dead') and
                    w.p.poll() == -signal.SIGKILL and not os.path.ismount(w.path)):
                print('expected cleanup ENOTCONN on confirmed SIGKILL/withdrawn writer descriptor', flush=True)
                fd = None
            else:
                cleanup_errors.append(exc)
        except BaseException as exc:
            cleanup_errors.append(exc)
    # Always retire the fixture even if a join or close failed; do not hide
    # the primary test assertion with a later cleanup error.
    try:
        c.stop_all()
    except BaseException as exc:
        cleanup_errors.append(exc)
    for exc in cleanup_errors:
        print(f'K190 cleanup error: {exc!r}', file=sys.stderr, flush=True)
    if primary is not None or cleanup_errors:
        print('kept', work)
    else:
        shutil.rmtree(work, ignore_errors=True)
    if primary is None and cleanup_errors:
        raise cleanup_errors[0]
