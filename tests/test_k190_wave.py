#!/usr/bin/env python3
"""K190 C step 2: files of one REPORT share their PREPARE, DECIDE and RESOLVE round trips (a wave), and a failed shared
step leaves no file half decided.

48 files, each one write() of three chunks (one publication unit each), stay open on a mount that gets SIGTERM: the
unmount drain publishes the whole set in one REPORT. Fault build (tests/faults/efsd, EFS_FAULT_PUB_WAVE_FILE). Modes:
  none     no fault: the wave ran (a `K190 wave sets=` line with fast=1), no wave fell back.
  prepare  the wave's PREPAREs applied and their answer is BUSY: the wave falls back, each set is decided on its own.
  decide   the DECIDE entries applied (COMMIT stands) and their answer is BUSY: each set is decided again alone
           (decide-once) and resolved.
  resolve  the RESOLVEs applied and their answer is BUSY: the finisher re-drives; the REPORT is answered BUSY and the
           mount sends it again.
  proto    the RESOLVEs applied and their answer is PROTO: the REPORT is answered STALE as one set's would be, not PROTO.
  lost     an ABORT stands first for one set: only that set is lost (STALE), the other 47 commit in the same wave.
  skew     the wave falls back (prepare) with the REPORT's clock a minute off: each set keeps its txid (no BUSY on its own
           intents, nothing waits for the 5 s recovery scan).
  park     the wave waits between its PREPAREs and DECIDEs while the leaders of both groups move to another member.
The mount's background REPORTs are held (EFS_FAULT_BG_REPORT_HOLD, fullwait-client), so the drain's REPORT carries all 48 files
and every one of them goes in a wave. K190_WAVE_NOHOLD=1 leaves the background REPORTs alone and prints how many waves the drain formed (by hand, mode none).
Expected in every mode: every file read back whole from a mount on another member, no intent or stage left on any member,
replicas identical, the hook fired once (not in none). Skipped (NOTRUN) without FUSE.
"""
import os, re, shutil, signal, sys, tempfile, time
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
    print('K190 wave: NOTRUN (no /dev/fuse, fusermount3 or efs-fuse)')
    sys.exit(0)
mode = sys.argv[1] if len(sys.argv) > 1 else 'none'
assert mode in ('none', 'prepare', 'decide', 'resolve', 'park', 'proto', 'lost', 'skew'), mode
FILES, CHUNK = 48, 128 * 1024
work = Path(tempfile.mkdtemp(prefix='efs-wave-', dir=os.environ.get('TMPDIR')))
hook = work / 'wave-hook'
env = {k: v for k, v in os.environ.items() if not k.startswith('EFS_FAULT_')}
env['EFS_FAULT_PUB_WAVE_FILE'] = str(hook)
if mode == 'skew':
    env['EFS_FAULT_PUBID_SKEW_S'] = '60'
t0 = time.time()
c = Cluster(work, 'c', [1, 2, 3], env)
fds = []
try:
    c.start(1)
    c.start(2, join=1)
    c.start(3, join=1)
    for i in (1, 2, 3):
        c.wait_log(i, r'raft-host: formed: 3 members')
    c.wait_members([1, 2, 3], 3)
    place_leaders(c, 1)
    budget = {k: str(1 << 30) for k in ('EFS_DCACHE_BYTES', 'EFS_DCACHE_HARD_BYTES', 'EFS_DCACHE_DRAIN_BYTES')}
    # The mount stops with 48 files open, as the test needs: their handles are the kernel's to release once the mount is
    # gone, so LeakSanitizer (asan-check) is off for this one process, not for the daemons.
    leaks = (c.env.get('ASAN_OPTIONS', '') + ':detect_leaks=0').lstrip(':')
    w = Mount(c, 1, 'w', env=dict(c.env, ASAN_OPTIONS=leaks, **({} if os.environ.get('K190_WAVE_NOHOLD') else {'EFS_FAULT_BG_REPORT_HOLD': '1'}), **budget))
    # the files stay cached, and no background REPORT (an idle file asks for its own when its PUTs have landed) takes any of
    # them: the drain's REPORT carries all 48
    r = Mount(c, 2, 'r')
    names = [f'f{k:03d}' for k in range(FILES)]
    for n in names:
        fds.append(os.open(w.path / n, os.O_RDWR | os.O_CREAT, 0o644))
    for n, fd in zip(names, fds):
        os.write(fd, payload(n, 3 * CHUNK))
    if mode != 'none':
        hook.write_text({'proto': 'resolve-proto', 'lost': 'lose-first', 'skew': 'prepare'}.get(mode, mode) + '\n')
    # The unmount drain is the whole-set REPORT: SIGTERM with every file open.
    w.p.send_signal(signal.SIGTERM)
    if mode == 'park':
        ready = Path(str(hook) + '.ready')
        end = time.time() + 30 * SLOW
        while not ready.exists() and time.time() < end:
            time.sleep(0.05)
        assert ready.exists(), 'the wave never parked'
        place_leaders(c, 3)
        hook.unlink()
    t_stop = time.time()
    w.p.wait(timeout=90 * SLOW)
    t_stopped = time.time() - t_stop
    for fd in fds:
        try:
            os.close(fd)
        except OSError:
            pass
    fds.clear()
    w.close()
    logs = ''.join(c.log(i) for i in (1, 2, 3))
    waves = re.findall(r'K190 wave sets=(\d+) cmds=(\d+) fast=(\d) rc=(-?\d+)', logs)
    for got, sets in re.findall(r'K190 wave decide=(\d+) sets=(\d+)', logs):  # one DECIDE per set, none left out
        assert got == sets, ('a wave decided %s of %s sets' % (got, sets))
    fired = len(re.findall(r'K190 wave fault: ', logs))
    # With the background REPORTs held the drain's REPORT carries every file, in rounds: a round takes the units that are
    # whole, so one drain makes one to five waves and a round of one set is no wave. At least half of the files went in
    # one (46 to 48 of 48 measured; 13 to 47 with nothing held).
    through = sum(int(n) for n, _, _, _ in waves)
    if os.environ.get('K190_WAVE_NOHOLD'):  # measurement by hand (mode none): how often a drain with nothing held forms a wave
        print(f'K190 wave-rate waves={len(waves)} sets={through} of {FILES} drain_s={t_stopped:.2f}')
        sys.exit(0)
    assert through >= FILES // 2, f'only {through} of {FILES} files went in a wave: {waves}'
    if mode == 'none':
        assert waves and all(f == '1' for _, _, f, _ in waves) and not fired, (waves, fired)
    else:
        assert waves and fired == 1, (waves, fired)
    if mode == 'proto':  # the RESOLVE answered PROTO: the REPORT is answered as the one-set path does (STALE, -14)
        assert any(rc == '-14' for _, _, _, rc in waves) and not any(rc == '-7' for _, _, _, rc in waves), waves
    assert 'park gave up' not in logs, 'the park hook gave up: the leaders never moved'
    if mode in ('prepare', 'skew'):
        assert any(f == '0' for _, _, f, _ in waves), waves
    if mode == 'skew':  # an own-intent BUSY would wait for the 5 s recovery scan
        assert t_stopped < 4 * SLOW, f'the drain took {t_stopped:.1f} s'
        assert 'report-sync-fail' not in w.logp.read_text(), 'the mount gave up a REPORT'
    if mode == 'lost':  # one lost set, the rest of the wave committed (fast=1), not sent to the finisher
        assert len(re.findall(r'K190 wave lost set=', logs)) == 1, logs[-2000:]
        assert waves[0][2] == '1' and waves[0][3] == '0', waves
    bad = []
    for n in names:
        got = (r.path / n).read_bytes()
        if got != payload(n, 3 * CHUNK):
            bad.append((n, len(got)))
    assert not bad, f'files not whole: {bad[:5]}'
    end = time.time() + 20 * SLOW
    while True:
        left = {(i, g): {k: v[0] for k, v in kv_digest(c, i, g)['kinds'].items() if k in (8, 52) and v[0]}
                for i in (1, 2, 3) for g in (0, 2)}
        left = {k: v for k, v in left.items() if v}
        if not left or time.time() > end:
            break
        time.sleep(0.5)
    assert not left, f'intents or stages left: {left}'
    assert_replicas_identical(c)
    print(f'K190 wave {mode}: {len(waves)} waves {waves[:3]}, hook fired {fired}, {FILES} files whole, nothing left PASS '
          f'({time.time() - t0:.1f} s)')
finally:
    for fd in fds:
        try:
            os.close(fd)
        except OSError:
            pass
    c.stop_all()
    if sys.exc_info()[0] is not None:
        print('kept', work)
    else:
        shutil.rmtree(work, ignore_errors=True)
