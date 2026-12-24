#!/usr/bin/env python3
"""K255: a segment write refused because a member is at its quota does not pause the packer.

Three private daemons, each at an 8 MiB quota (128 unpacked files of one 4 KiB
write: one 64 KiB fragment on each member), one mount, the packer's product
pause (30 s). EFS_FAULT_DEST_FILE `full segput` makes a member answer a
segment write as a full one does.
1. All three refuse (fewer than two fragments stored: the packer logs nothing).
   The cluster is filled, the packer is seen to be refused once more, then the
   refusal is lifted: close() of a new file returns 0 within LIMIT_S.
2. Member 3 alone refuses, throughout (the segment is written with two
   fragments): files created after one such segment are packed within LIMIT_S.
   Lifted, the segments are rebuilt (`Protection: full`) and the files read back.
By hand (not in the gate): make all tests/faults/efsd; EFS_STORE_ROOT=... python3 tests/test_k255_packer_full.py
Before the fix the group paused 30 s after either refusal and nothing freed
room, so close() waited for the pause to end. Skipped (NOTRUN) without FUSE.
"""
import os, re, tempfile, threading, time
from pathlib import Path
from k33_daemons import Cluster, Mount, fuse_ok, mgmt

if not fuse_ok():
    print('K255 packer at a full quota: NOTRUN (FUSE unavailable)')
    raise SystemExit(0)
QUOTA = 8 << 20
FRAG = 64 << 10                 # what one unpacked small file holds on each member
LIMIT_S = 10                    # a third of the packer's pause
THREADS = 8
DATA = b'k' * 4096


def counters(c):
    """[put_errors, degraded, admit_errors] summed over the members."""
    rc, text = mgmt(c.env, 'pack-compact', c.ep(1))
    got = [sum(int(v) for v in re.findall(rf'\b{n}=(\d+)', text)) for n in ('put_errors', 'degraded', 'admit_errors')]
    assert rc == 0 and 'put_errors=' in text, text
    return got


def used(c):
    rc, text = mgmt(c.env, 'status', c.ep(1))
    got = [int(x) for x in re.findall(r'^\s+bytes: used=(\d+) ', text, re.M)]
    assert len(got) == 3, text  # exit 1 while a group elects (K475), the bytes are still listed
    return got


def create(path):
    """open, write, close one new file: (longest of the three calls in seconds, errno text or 'OK', each call's s)."""
    took, fd = [], None
    try:
        for step in ('open', 'write', 'close'):
            t = time.monotonic()
            try:
                if step == 'open':
                    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
                elif step == 'write':
                    assert os.write(fd, DATA) == len(DATA)
                else:
                    fd, closing = None, fd
                    os.close(closing)
            finally:
                took.append(round(time.monotonic() - t, 1))
    except OSError as e:
        if fd is not None:
            os.close(fd)
        return max(took), f'{step}: {os.strerror(e.errno)}', took
    return max(took), 'OK', took


def load(directory, count):
    """COUNT new files from THREADS threads; create()'s answer for every one."""
    out = []

    def run(k):
        for i in range(k, count, THREADS):
            out.append(create(directory / f'f{i}'))
    ts = [threading.Thread(target=run, args=(k,), daemon=True) for k in range(THREADS)]
    for t in ts:
        t.start()
    for t in ts:
        t.join(240)                 # only ends a hung run
    assert not any(t.is_alive() for t in ts), 'a call never returned'
    return out


def cluster(name, refusing):
    work = Path(tempfile.mkdtemp(prefix=f'efs-k255-{name}-', dir=os.environ.get('TMPDIR')))
    env = {k: v for k, v in os.environ.items() if not k.startswith('EFS_FAULT_')}
    env['EFS_FAULT_PACK_MIN_AGE_MS'] = '500'
    c = Cluster(work, name, [1, 2, 3], env)
    faults = {i: work / f'full-{i}' for i in (1, 2, 3)}
    for i in refusing:
        faults[i].write_text('full segput\n')
    for i in (1, 2, 3):
        c.start(i, join=None if i == 1 else 1, quota=f'{QUOTA >> 20}M',
                extra_env={'EFS_FAULT_DEST_FILE': str(faults[i])})
    for i in (1, 2, 3):
        c.wait_log(i, r'raft-host: formed: 3 members')
    return c, Mount(c, 1, 'mnt'), faults


bad = []

# 1. Every member refuses, then none does.
c, m, faults = cluster('all', (1, 2, 3))
try:
    (m.path / 'd').mkdir()
    fits = QUOTA // FRAG - THREADS          # every close() of these has room
    first = load(m.path / 'd', fits)
    assert all(g[1] == 'OK' for g in first), first
    print(f'all refuse: {fits} files, used {used(c)}, [put_errors, degraded, admit_errors] {counters(c)}', flush=True)
    for i in range(THREADS):                # the rest of the quota
        assert create(m.path / 'd' / f'last{i}')[1] == 'OK'
    seen = counters(c)[0]
    end = time.monotonic() + 45             # one pause (30 s) and a half
    while counters(c)[0] == seen and time.monotonic() < end:
        time.sleep(0.2)
    now = counters(c)
    assert now[0] > seen, ('the packer was not refused', now)
    full = used(c)
    for f in faults.values():
        f.unlink(missing_ok=True)
    took, result, calls = create(m.path / 'd' / 'after')
    print(f'refusal lifted at used {full}, counters {now}: open, write, close = {result} in {calls} s; '
          f'used {used(c)}, counters {counters(c)}', flush=True)
    if result != 'OK' or took > LIMIT_S:
        bad.append(('all members refused once: close()', result, round(took, 1)))
    elif (m.path / 'd' / 'after').read_bytes() != DATA:
        bad.append(('all members refused once: bytes',))
finally:
    c.stop_all()

# 2. One member refuses throughout: each segment is written with two fragments.
c, m, faults = cluster('one', (3,))
try:
    (m.path / 'd').mkdir()

    def degraded_after(batch, since):
        """BATCH new files; seconds until the packer has written another degraded segment."""
        assert all(g[1] == 'OK' for g in load(m.path / 'd' / batch, 2 * THREADS))
        t = time.monotonic()
        while counters(c)[1] <= since and time.monotonic() < t + 45:
            time.sleep(0.2)
        return time.monotonic() - t

    (m.path / 'd' / 'a').mkdir()
    (m.path / 'd' / 'b').mkdir()
    degraded_after('a', 0)
    last, same = -1, 0                      # until both pack groups are done with batch a
    while same < 15:
        now = counters(c)[1]
        same, last = (same + 1 if now == last else 0), now
        time.sleep(0.2)
    assert last > 0, ('no degraded segment', counters(c))
    took = degraded_after('b', last)
    print(f'member 3 refuses: after {last} degraded segments, new files packed again after {took:.1f} s; '
          f'[put_errors, degraded, admit_errors] {counters(c)}', flush=True)
    if took > LIMIT_S:
        bad.append(('member 3 refuses: next degraded segment', round(took, 1)))
    # What was written with two fragments is rebuilt once member 3 has room.
    faults[3].unlink()
    t = time.monotonic()
    while 'Protection: full' not in mgmt(c.env, 'status', c.ep(1))[1] and time.monotonic() < t + 120:  # hung run
        time.sleep(0.5)
    st = mgmt(c.env, 'status', c.ep(1))[1]
    files = list((m.path / 'd').glob('*/f*'))
    wrong = [f.name for f in files if f.read_bytes() != DATA]
    print(f'refusal lifted: {re.findall(r"Protection: .*", st)} after {time.monotonic() - t:.1f} s; '
          f'{len(files)} files read back, {len(wrong)} wrong', flush=True)
    if 'Protection: full' not in st or len(files) != 4 * THREADS or wrong:
        bad.append(('member 3 refuses: rebuild', len(files), wrong))
finally:
    c.stop_all()

assert not bad, bad
print('K255 packer at a full quota: close() returns once room can be made: PASS')
