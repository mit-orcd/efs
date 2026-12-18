#!/usr/bin/env python3
"""K383C cell: a member whose store recovery is held (EFS_FAULT_RECOVERY_HOLD_FILE) must be visible, and stripes written
while it is fenced must be repaired within a stated time once recovery ends.

Four loopback members (tests/k33_daemons.py, the EFS_FAULTS build), one mount A through member 1. POSIX terms and steps:
  1. baseline: a 256 KiB file written and fsync()ed; every member reports recovery not held.
  2. member 3 is killed with SIGKILL (no clean store close) and restarted with its recovery held: the hold file exists
     before the restart, so verified recovery parks just before it clears the fence (src/server/recovery.c rv_held).
  3. the held state is visible: `efs-mgmt sync-status` shows member 3 running in phase fence with the reason
     "held by EFS_FAULT_RECOVERY_HOLD_FILE" within HOLD_SHOW_S seconds (the operator's view; K383 owed status line).
  4. while held, a 512 KiB file is written through A and fsync()ed; whatever fsync(2) returns, the bytes read back
     through A must be exact (write(2) returned the count, so the bytes are owed to the file).
  5. the hold is released: recovery verified within RECOVERY_S seconds, and `efs-mgmt status` reports no degraded segment
     within RECOVERY_S seconds after that; the file reads exact through A and through a second mount B on member 2.
Verdict: PASS when 3 and 5 hold within their stated times and the reads are exact; FAIL otherwise, naming the step.
Exit 0 pass, 1 fail, 77 NOTRUN (no FUSE). Stated times are multiples of k.SLOW (the host's slowness factor).
Test-only: no hook is added; this uses the existing EFS_FAULT_RECOVERY_HOLD_FILE point (K383 page, section 2)."""
import hashlib, os, re, sys, tempfile, time, signal
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import k33_daemons as k  # noqa: E402

HOLD_SHOW_S = 60 * k.SLOW
RECOVERY_BASE_S = 120           # unscaled: wait_log and the loops below multiply by k.SLOW once each
RECOVERY_S = RECOVERY_BASE_S * k.SLOW


def payload(tag, size):
    out, n = b'', 0
    while len(out) < size:
        out += hashlib.sha256(f'{tag}:{n}'.encode()).digest()
        n += 1
    return out[:size]


def sync_state(c, i):
    rc, out = k.mgmt(c.env, 'sync-status', c.ep(i))
    m = re.search(r'^  recovery (\S+)(?: phase=(\S+))?', out, re.M)
    r = re.search(r'^    reason: (.*)$', out, re.M)
    return (m.group(1), m.group(2), r.group(1) if r else '') if m else (None, None, '')


def wait_state(c, i, pred, timeout, what):
    end, got = time.time() + timeout, None
    while time.time() < end:
        try:
            got = sync_state(c, i)
            if pred(got):
                return got
        except Exception as e:  # noqa: BLE001 - daemon still starting
            got = repr(e)
        time.sleep(0.5)
    return got


def degraded(c, i):
    """(degraded chunks, degraded segments, cluster state) from `efs-mgmt status` on member i; None where a line is absent."""
    rc, out = k.mgmt(c.env, 'status', c.ep(i))
    ch = re.search(r'^Degraded chunks: (\d+)', out, re.M)
    sg = re.search(r'^Degraded segments: (\d+)', out, re.M)
    cs = re.search(r'^Cluster state: (\S+)', out, re.M)
    return (int(ch.group(1)) if ch else None, int(sg.group(1)) if sg else None, cs.group(1) if cs else None)


def main():
    if not k.fuse_ok():
        print('K383C recovery hold: NOTRUN (no FUSE): not a pass'); return 77
    work = Path(tempfile.mkdtemp(prefix='efs-k383c-', dir=os.environ.get('TMPDIR')))
    hold = work / 'recovery.hold'
    env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_') and not x.startswith('EFS_TEST_')}
    env.setdefault('EFS_TRANSPORT', 'tcp')
    # small files are packed into segments (K36 settings): a packed segment is what the owed K383 case degrades
    env.update(EFS_FAULT_PACK_MIN_AGE_MS='500', EFS_FAULT_PACK_INTERVAL_MS='200',
               EFS_FAULT_PACK_COMPACT_IDLE_S='1000000',
               EFS_FAULT_PACK_COMPACT_DAILY_START_MIN=str((time.gmtime().tm_hour * 60 + time.gmtime().tm_min
                                                     + 720) % 1440))
    c = k.Cluster(work, 'c', (1, 2, 3, 4), env)
    mounts, bad, notes = [], [], []
    try:
        c.start(1); c.start(2, join=1); c.start(3, join=1); c.start(4, join=1)
        for i in (1, 2, 3, 4):
            c.wait_log(i, r'raft-host: formed: 4 members')
        a = k.Mount(c, 1, 'a'); mounts.append(a)
        b = k.Mount(c, 2, 'b'); mounts.append(b)

        # 1. baseline
        base = payload('base', 256 * 1024)
        (a.path / 'base.dat').write_bytes(base)
        os.sync()
        st = sync_state(c, 3)
        # a member with no unclean stop prints no recovery line (state none)
        if st[0] is not None or 'held' in st[2]:
            bad.append(f'baseline: node 3 recovery is not idle before the kill: {st}')
        print(f'1. baseline: node 3 recovery not held (sync-status {st})', flush=True)

        # 2. SIGKILL member 3, restart it with its recovery held
        hold.write_text('hold\n')
        c.stop(3, sig=signal.SIGKILL)
        c.restart(3, extra_env={'EFS_FAULT_RECOVERY_HOLD_FILE': str(hold)})

        # 3. the held state is visible
        seen = wait_state(c, 3, lambda s: s[0] == 'running' and s[1] == 'fence'
                          and s[2] == 'held by EFS_FAULT_RECOVERY_HOLD_FILE', HOLD_SHOW_S, 'held')
        if not (isinstance(seen, tuple) and seen[0] == 'running' and seen[1] == 'fence'
                and 'held by' in seen[2]):
            bad.append(f'held state not visible within {HOLD_SHOW_S:.0f} s: sync-status {seen}')
        else:
            print(f'3. node 3 held and visible: {seen}', flush=True)

        # 4. writes while fenced: bytes read back exact; small files packed into segments that member 3 should hold
        during = payload('during', 512 * 1024)
        fe = 'OK'
        try:
            (a.path / 'during.dat').write_bytes(during)
            fd = os.open(a.path / 'during.dat', os.O_RDWR)
            try:
                os.fsync(fd)
            except OSError as e:
                fe = str(e)
            finally:
                os.close(fd)
        except OSError as e:
            fe = f'write: {e}'
        print(f'4. while held: fsync={fe}', flush=True)
        if (a.path / 'during.dat').read_bytes() != during:
            bad.append('file written while node 3 was held does not read back exact through A')
        smalls = {}
        for j in range(24):
            name = f'small-{j}.dat'
            smalls[name] = payload(name, (1, 300, 512, 4096, 5000, 9000, 12000, 16384)[j % 8])
            (a.path / name).write_bytes(smalls[name])
        time.sleep(4 * k.SLOW)     # the packer's minimum age and interval
        held = degraded(c, 1)
        notes.append(f'status on node 1 while node 3 is held: chunks={held[0]} segments={held[1]} state={held[2]}')
        if any((a.path / n).read_bytes() != v for n, v in smalls.items()):
            bad.append('packed files written while node 3 was held do not read back exact through A')
        if (held[0] or 0) + (held[1] or 0) == 0:
            bad.append(f'no degraded chunk or segment seen while node 3 was held (status {held})')
        st = sync_state(c, 3)
        if st[0] != 'running':
            bad.append(f'while held, node 3 recovery is {st}, not running')
        if held[2] != 'DEGRADED':
            bad.append(f'while held, the status cluster state is {held[2]}, not DEGRADED')

        # 5. release the hold; recovery verified and the stripes repaired within the stated time
        hold.unlink()
        t_rel = time.time()
        try:
            c.wait_log(3, r'recovery: verified in \d+ ms', timeout=RECOVERY_BASE_S)
        except AssertionError as e:
            bad.append(f'recovery did not verify within {RECOVERY_S:.0f} s after release')
        end, n = time.time() + RECOVERY_S, None
        while time.time() < end:
            n = degraded(c, 1)
            if n[0] == 0 and n[1] == 0 and n[2] in ('OK', 'FULL'):
                break
            time.sleep(1)
        if not (n[0] == 0 and n[1] == 0):
            bad.append(f'degraded chunks/segments still {n[:2]} {RECOVERY_S:.0f} s after release')
        else:
            print(f'5. recovery verified and no degraded segment {time.time() - t_rel:.1f} s after release', flush=True)
        if (a.path / 'during.dat').read_bytes() != during:
            bad.append('after release: during.dat not exact through A')
        if (b.path / 'during.dat').read_bytes() != during:
            bad.append('after release: during.dat not exact through B')
        if any((b.path / n).read_bytes() != v for n, v in smalls.items()):
            bad.append('after release: packed files not exact through B')
        if (b.path / 'base.dat').read_bytes() != base:
            bad.append('after release: base.dat not exact through B')
    finally:
        for m in mounts:
            m.close()
        c.stop_all()
    for n in notes:
        print('note: ' + n, flush=True)
    if bad:
        print('K383C recovery hold: FAIL: ' + '; '.join(bad), flush=True)
        return 1
    print('K383C recovery hold: PASS', flush=True)
    return 0


if __name__ == '__main__':
    sys.exit(main())
