#!/usr/bin/env python3
"""python3 red.py <built tree> bound | created | abandoned

K372: open(O_CREAT|O_EXCL) on a mount returns EIO at its deadline while its create is still held before apply, and the
name appears later. Three loopback members (the EFS_FAULTS efsd), a writer mount through member 1, a peer mount through
member 3; groups 0 and 2 led by member 2. Every member holds a non-probe create delivery before it is proposed
(EFS_FAULT_CREATE_HOLD_RETAINED_FILE, raft_host.c server_raft_host_create_retained): the hold stands in for a group
without quorum, so the create cannot apply until the gate is released.

  created    released 3 s after the hold: open() returns OK, the name exists (control, green on devel).
  abandoned  the hold is never released before the check: open() returns an errno at its deadline, stat() from the
             peer is ENOENT and stays ENOENT for 20 s (control, green on devel).
  bound      open() returns an errno at its deadline; stat() from the peer is ENOENT (authoritative absence); then the
             gate is released and stat() is polled for 20 s. The name appearing is RED: discarded-as-EIO create applied.
  drain      K372 (b) with the owner's seal held (EFS_FAULT_ABANDON_HOLD_FILE): the first abandon gets no verdict, so
             open() returns EIO at the 60 s bound and the identity is queued. The mount is kept up for 40 s (the drain
             runs): the CREATE hold count must not grow (no CREATE_RETAINED after the return) and the abandon hold count
             must grow (the drain re-sends the abandon). Then the seal is released (the name stays absent), then the held
             CREATE is released, which the seal refuses: name absent for 20 s. GREEN on this shape; devel is RED (the name
             appears after release, with no abandon to seal it).
  sealed     as bound (K372 (b)): the abandon seals the identity at the owner, so the errno is EIO and the name never
             appears after the held create is released; a retry of the same open then succeeds with a fresh identity.
             GREEN = open EIO, peer ENOENT at return, name absent for 20 s after release, retry OK.

  known      the cell for a held-proposed create that is released after EIO and before the abandon is answered: the
             abandon is held (no verdict), open() returns EIO at the bound, the create hold is released, then the
             abandon is released and answered known. Reports whether the name appears while open() already returned
             EIO (CELL, not a pass or fail: the name appears, the errno was EIO, the drain completes quietly).
  unmount    the cell for a queued identity at unmount: the abandon is held (identity queued), open() returns EIO, the
             writer mount is unmounted (efs-fuse destroy drops the queue, then the session revoke fences the members),
             then the create hold is released. GREEN = the name stays absent (FENCED at apply, session.c floor) for 20 s.
Quorum is not removed: the hold is at delivery, before the proposal, so the create cannot apply just as with no quorum.
Prints one line `K372 red {...}` with the kernel (uname -r) and exits 1 when the arm is red.
Build first: make tests/faults/efsd efs-fuse efs-mgmt."""
import errno, json, os, platform, sys, tempfile, threading, time
from pathlib import Path

tree = Path(sys.argv[1]).resolve()
arm = sys.argv[2]
assert arm in ('bound', 'created', 'abandoned', 'sealed', 'drain', 'known', 'unmount', 'seal'), arm
sys.path.insert(0, str(tree / 'tests'))
import k33_daemons as k  # noqa: E402

assert k.fuse_ok(), 'FUSE unavailable'
IDS = (1, 2, 3)
HOLD = 'EFS_FAULT_CREATE_HOLD_RETAINED_FILE'
HELD = f'host-fault: {HOLD} held'
work = Path(tempfile.mkdtemp(prefix='efs-k372r-', dir=os.environ.get('TMPDIR')))
gate = work / 'gate-create'
env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
env.setdefault('EFS_TRANSPORT', 'tcp')
env[HOLD] = str(gate)
ABANDON = 'EFS_FAULT_ABANDON_HOLD_FILE'
gate2 = work / 'gate-abandon'
if arm in ('drain', 'known', 'unmount'):
    env[ABANDON] = str(gate2)
out = {'arm': arm, 'work': str(work), 'kernel': platform.release()}


def step(what):
    now = time.time()
    print(f'step {time.strftime("%H:%M:%S", time.gmtime(now))}.{int(now % 1 * 1000):03d} {what}', file=sys.stderr, flush=True)


def held(c):
    return sum(c.log(i).count(HELD) for i in IDS)


def release(c):
    """One reader per held delivery: a non-blocking writer open fails with ENXIO until a reader waits in open()."""
    n = held(c)
    step(f'release {n} held creates')
    for _ in range(n):
        end = time.time() + 30
        while True:
            try:
                fd = os.open(gate, os.O_WRONLY | os.O_NONBLOCK)
                break
            except OSError as e:
                if e.errno != errno.ENXIO or time.time() > end:
                    raise
                time.sleep(0.05)
        os.write(fd, b'1')
        os.close(fd)
    gate.unlink(missing_ok=True)  # later deliveries pass the hook


def ahold(c):
    return sum(c.log(i).count(f'host-fault: {ABANDON} held') for i in IDS)


def release_text(c, path, text):
    """Release every delivery held at path: one FIFO writer open wakes all blocked readers at once, so the
    writer opens once (after the readers are blocked) and writes one byte per held delivery, then the gate goes."""
    n = sum(c.log(i).count(text) for i in IDS)
    step(f'release {n} held at {path.name}')
    if n:
        end = time.time() + 30
        while True:
            try:
                fd = os.open(path, os.O_WRONLY | os.O_NONBLOCK)
                break
            except OSError as e:
                if e.errno != errno.ENXIO or time.time() > end:
                    raise
                time.sleep(0.05)
        os.write(fd, b'1' * n)
        os.close(fd)
    path.unlink(missing_ok=True)


def verdict_check(c, a, res):
    """Verdict against name, in log order: present goes with a known verdict that came after the apply; absent
    goes with a sealed verdict; a name seen present after a sealed verdict fails; absent with no verdict fails."""
    lines = a.text().splitlines()
    sealed = [l[:24] for l in lines if 'k372: create abandoned, not created' in l]
    # the known verdict counts only with the create's real result (rc=0), the line the probe completes with
    known = [l[:24] for l in lines if 'k372: create verdict known' in l and l.rstrip().endswith('rc=0')]
    applied = sorted(l[:24] for i in IDS for l in c.log(i).splitlines() if 'opid-receipt: replay' in l and 'rc=0' in l)
    verdict = 'sealed' if sealed else 'known' if known else 'pending'
    res['verdict'] = verdict
    res['verdict_line'] = (known or sealed or [None])[0]
    res['apply_line'] = applied[0] if applied else None
    ok = verdict != 'pending'
    if res.get('stat_after_answer') == 'present':
        ok = ok and verdict == 'known' and bool(applied) and known[0] > applied[0]
    else:
        ok = ok and verdict == 'sealed' and res.get('stat_after_answer') == 'ENOENT'
    res['verdict_vs_name_ok'] = ok


def peer_stat(b, name):
    try:
        os.stat(b.path / name)
        return 'present'
    except FileNotFoundError:
        return 'ENOENT'
    except OSError as e:
        return errno.errorcode.get(e.errno, str(e.errno))


c = k.Cluster(work, 'c', IDS, env)
res = {}
try:
    for i in IDS:
        c.start(i, join=None if i == 1 else 1)
    c.wait_voters(IDS, lambda i, v: v == {0: (1, 7), 2: (1, 7)}, timeout=120)
    k.place_leaders(c, 2)
    a, b = k.Mount(c, 1, 'writer'), k.Mount(c, 3, 'peer')
    name = 'n'

    def attempt():
        t = time.monotonic()
        try:
            fd = os.open(a.path / name, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
            os.close(fd)
            res['open'] = 'OK'
        except OSError as e:
            res['open'] = errno.errorcode.get(e.errno, str(e.errno))
        res['open_seconds'] = round(time.monotonic() - t, 3)

    os.mkfifo(gate)
    if arm in ('drain', 'known', 'unmount', 'seal'):
        os.mkfifo(gate2)
    step('start the create')
    th = threading.Thread(target=attempt, daemon=True)
    th.start()
    end = time.time() + 60
    while held(c) == 0 and time.time() < end:
        time.sleep(0.1)
    assert held(c) > 0, 'the create was never held'
    res['held_members'] = sorted({i for i in IDS if HELD in c.log(i)})
    if arm == 'seal':
        # seal wins: the create stays held at the member until the abandon's seal is applied, then it is released
        th.join(240)
        assert not th.is_alive(), 'the create did not return at the bound'
        res['stat_after_return'] = peer_stat(b, name)
        step('release the abandon: the member applies the seal')
        release_text(c, gate2, f'host-fault: {ABANDON} held')
        end = time.time() + 60
        while time.time() < end and not any('k372: seal applied' in c.log(i) for i in IDS):
            time.sleep(0.2)
        res['seal_line'] = any('k372: seal applied' in c.log(i) for i in IDS)
        time.sleep(3)
        step('release the held create after the seal')
        release_text(c, gate, HELD)
        time.sleep(10)
        res['stat_after_answer'] = peer_stat(b, name)
        res['writer_log_sealed'] = 'k372: create abandoned, not created' in a.text()
        verdict_check(c, a, res)
    elif arm == 'known':
        th.join(240)
        assert not th.is_alive(), 'the create did not return at the bound'
        res['stat_after_return'] = peer_stat(b, name)
        step('release the held create (the abandon is still unanswered)')
        release_text(c, gate, HELD)
        time.sleep(5)
        res['stat_after_create_release'] = peer_stat(b, name)
        res['abandon_holds_before_answer'] = ahold(c)
        step('answer the abandon: release its hold')
        release_text(c, gate2, f'host-fault: {ABANDON} held')
        time.sleep(10)
        res['stat_after_answer'] = peer_stat(b, name)
        res['writer_log_known'] = 'k372: create outcome unknown at the bound' in a.text()
        verdict_check(c, a, res)
    elif arm == 'unmount':
        th.join(240)
        assert not th.is_alive(), 'the create did not return at the bound'
        res['stat_after_return'] = peer_stat(b, name)
        step('unmount the writer mount (queue dropped, session revoked)')
        a.close()
        res['writer_log_dropped'] = 'k372: queued identity dropped at unmount' in a.text()
        step('release the held create after the session ended')
        release_text(c, gate, HELD)
        t0 = time.monotonic()
        res['late_appear_seconds'] = None
        while time.monotonic() - t0 < 20:
            if peer_stat(b, name) == 'present':
                res['late_appear_seconds'] = round(time.monotonic() - t0, 3)
                break
            time.sleep(0.2)
        res['stat_after_release'] = peer_stat(b, name)
        release_text(c, gate2, f'host-fault: {ABANDON} held')
    elif arm == 'drain':
        th.join(240)
        assert not th.is_alive(), 'the create did not return at the bound'
        res['stat_after_return'] = peer_stat(b, name)
        creates0, abandons0 = held(c), ahold(c)
        step('drain window: 40 s with the seal held')
        time.sleep(40)
        res['creates_held_at_return'] = creates0
        res['creates_held_after_window'] = held(c)
        res['abandon_holds_at_return'] = abandons0
        res['abandon_holds_after_window'] = ahold(c)
        res['stat_after_window'] = peer_stat(b, name)
        release_text(c, gate2, f'host-fault: {ABANDON} held')
        time.sleep(10)
        res['stat_after_seal'] = peer_stat(b, name)
        release_text(c, gate, HELD)
        t0 = time.monotonic()
        res['late_appear_seconds'] = None
        while time.monotonic() - t0 < 20:
            if peer_stat(b, name) == 'present':
                res['late_appear_seconds'] = round(time.monotonic() - t0, 3)
                break
            time.sleep(0.2)
        res['stat_after_release'] = peer_stat(b, name)
    elif arm == 'created':
        time.sleep(3)
        release(c)
        th.join(90)
        res['name_at_peer'] = peer_stat(b, name)
    else:
        th.join(120)
        assert not th.is_alive(), 'the create did not return at its deadline'
        res['stat_after_return'] = peer_stat(b, name)
        if arm in ('bound', 'sealed'):
            release(c)
            t0 = time.monotonic()
            res['late_appear_seconds'] = None
            while time.monotonic() - t0 < 20:
                if peer_stat(b, name) == 'present':
                    res['late_appear_seconds'] = round(time.monotonic() - t0, 3)
                    break
                time.sleep(0.2)
            res['stat_after_release'] = peer_stat(b, name)
            if arm == 'sealed':
                res['retry'] = None
                try:
                    fd = os.open(a.path / name, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
                    os.close(fd)
                    res['retry'] = 'OK'
                except OSError as e:
                    res['retry'] = errno.errorcode.get(e.errno, str(e.errno))
        else:
            time.sleep(20)
            res['stat_after_20s'] = peer_stat(b, name)
            release(c)
            time.sleep(2)
finally:
    gate.unlink(missing_ok=True)
    c.stop_all()

if arm == 'created':
    red = res.get('open') != 'OK' or res.get('name_at_peer') != 'present'
elif arm == 'abandoned':
    red = res.get('stat_after_20s') != 'ENOENT'
elif arm == 'known':
    red = False  # a cell: the name appears after the EIO when the create is released before the abandon is answered
    res['cell'] = {'name_appears_after_eio': res.get('stat_after_create_release') == 'present',
                   'errno': res.get('open')}
elif arm == 'seal':
    red = not res.get('verdict_vs_name_ok', False)
elif arm == 'unmount':
    red = res.get('late_appear_seconds') is not None
elif arm == 'drain':
    red = not (res.get('open') == 'EIO' and res.get('stat_after_return') == 'ENOENT' and
               res.get('creates_held_after_window') == res.get('creates_held_at_return') and
               res.get('abandon_holds_after_window', 0) > res.get('abandon_holds_at_return', 0) and
               res.get('stat_after_window') == 'ENOENT' and res.get('stat_after_seal') == 'ENOENT' and
               res.get('late_appear_seconds') is None and res.get('stat_after_release') == 'ENOENT')
elif arm == 'sealed':
    red = not (res.get('open') == 'EIO' and res.get('stat_after_return') == 'ENOENT' and
               res.get('late_appear_seconds') is None and res.get('retry') == 'OK')
else:
    red = res.get('late_appear_seconds') is not None
out.update(res)
out['verdict'] = 'RED' if red else 'GREEN'
print('K372 red ' + json.dumps(out), flush=True)
sys.exit(1 if red else 0)
