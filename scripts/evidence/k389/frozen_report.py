#!/usr/bin/env python3
"""python3 frozen_report.py <built tree> trial | red

K389: bytes of a call that returned EIO and were discarded appear later, when a REPORT copy held at a member runs after
the discard and the client's reject of the ticket has not committed yet.

Three loopback members (the EFS_FAULTS efsd), a writer mount through member 1, a peer mount through member 3; groups 0
and 2 led by member 2. File f holds 1 MiB OLD, stored. The writer then overwrites it with 1 MiB NEW and fsync()s:
  1. member 1 holds the writer's REPORT frame before dispatch (EFS_FAULT_HOLD_REQUEST_FILE, type 67) and is stopped;
  2. EFS_FAULT_REPORT_REFUSE_FILE ("<ino> 0") makes every member refuse chunk 0's record STALE at pack, so the client's
     resend is refused each time until it gives the record up (report-stuck): fsync() returns EIO, the bytes are
     discarded (report-drop);
  3. (red only) member 2 holds the client's ticket settle (type 95, byte 1 = 42) before Raft;
  4. (red only) the refuse gate goes, the id window (60 s) passes, member 1 continues and its held REPORT runs.
trial: steps 1 and 2 only; prints the lines and the errno. On devel be599ac54 the trial's discard is not report-stuck but
report-no-progress -> report-sync-fail rc=-14 -> report-refused-discard -> shared-take-back (K236), fsync() EIO. red: the peer's read: NEW bytes = the discarded bytes
appeared (red on devel); OLD = the baseline stayed. Prints one JSON line `K389 frozen {...}`. Linux, FUSE, loopback.
Build first: make efsd efs-fuse efs-mgmt tests/faults/efsd."""
import json, os, re, signal, subprocess, sys, tempfile, time
from pathlib import Path

tree = Path(sys.argv[1]).resolve()
mode = sys.argv[2]
assert mode in ('trial', 'red')
sys.path.insert(0, str(tree / 'tests'))
import k33_daemons as k  # noqa: E402

assert k.fuse_ok(), 'FUSE unavailable'
IDS = (1, 2, 3)
SIZE = 1 << 20
REPORT_TYPE, MKFS_TYPE = 67, 95
SETTLE_TAG = int(os.environ.get('K389_SETTLE_TAG', 91))  # 91 = SETTLE_BATCH (K32: the streams of one group), 42 = single SETTLE
HOLD_AT = int(os.environ.get('K389_HOLD_AT', 1))  # member that holds the REPORT copy; 2 = the lane primary (no SIGSTOP)
RELEASE_ON = os.environ.get('K389_RELEASE_ON', 'window')  # 'window' (arms A, B) or 'takeback' (arm C)
SETTLE_WAIT_S = int(os.environ.get('K389_SETTLE_WAIT_S', 20))  # 0: skip the wait, so arm B releases inside 30 s
WINDOW_S = int(os.environ.get('K389_WINDOW_S', 65))  # hold time of the REPORT copy
work = Path(tempfile.mkdtemp(prefix='efs-k389f-', dir=os.environ.get('TMPDIR')))
env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
env.setdefault('EFS_TRANSPORT', 'tcp')
refuse, gate_rep, gate_set = work / 'refuse', work / 'gate-report', work / 'gate-settle'
fifo_rep, fifo_set = work / 'fifo-report', work / 'fifo-settle'
env['EFS_FAULT_REPORT_REFUSE_FILE'] = str(refuse)
out = {'mode': mode, 'work': str(work)}
procs = []


def step(what):
    now = time.time()
    print(f'step {time.strftime("%H:%M:%S", time.gmtime(now))}.{int(now % 1 * 1000):03d} {what}', file=sys.stderr, flush=True)


CHILD = r'''
import errno, json, os, sys, time
path, new = sys.argv[1], sys.argv[2]
body = open(new, 'rb').read()
r = {}
t = time.monotonic()
fd = os.open(path, os.O_WRONLY)
try:
    r['write'] = os.pwrite(fd, body, 0)
    os.fsync(fd)
    r['fsync'] = 0
except OSError as e:
    r['errno'] = errno.errorcode.get(e.errno, e.errno)
r['seconds'] = round(time.monotonic() - t, 3)
try:
    os.close(fd)
except OSError as e:
    r['close_errno'] = errno.errorcode.get(e.errno, e.errno)
print(json.dumps(r))
'''


def read_all(path):
    fd = os.open(path, os.O_RDONLY)
    try:
        chunks = []
        while True:
            b = os.read(fd, 1 << 20)
            if not b:
                return b''.join(chunks)
            chunks.append(b)
    finally:
        os.close(fd)


def release(fifo):
    step(f'release {fifo.name}')
    fd = os.open(fifo, os.O_WRONLY)
    os.close(fd)


c = k.Cluster(work, 'c', IDS, env)
try:
    for i in IDS:
        extra = {}
        if i == HOLD_AT:
            extra['EFS_FAULT_HOLD_REQUEST_FILE'] = str(gate_rep)
        c.start(i, join=None if i == 1 else 1, extra_env=extra)
    c.wait_voters(IDS, lambda i, v: v == {0: (1, 7), 2: (1, 7)}, timeout=120)
    k.place_leaders(c, 2)
    a, b = k.Mount(c, 1, 'writer'), k.Mount(c, 3, 'peer')
    old, new = k.payload('old', SIZE), k.payload('new', SIZE)
    (work / 'new.bin').write_bytes(new)
    with open(a.path / 'f', 'wb') as f:
        f.write(old)
        f.flush()
        os.fsync(f.fileno())
    assert read_all(b.path / 'f') == old, 'baseline not stored'
    ino = os.stat(a.path / 'f').st_ino
    out['ino'] = ino
    time.sleep(3)  # the baseline's own ticket settles pass before the settle gate is armed
    refuse.write_text(f'{ino} 0\n')
    if mode == 'red':
        os.mkfifo(fifo_rep)
        os.mkfifo(fifo_set)
        gate_rep.write_text(f'{REPORT_TYPE} 4 8 {fifo_rep}\n')  # count == 8: the REPORT with the chunk records; the first REPORT is size/mtime only (diag)
    step('start the overwriting call')
    p = subprocess.Popen([sys.executable, '-c', CHILD, str(a.path / 'f'), str(work / 'new.bin')],
                         stdout=subprocess.PIPE, text=True)
    procs.append(p)
    if mode == 'red':
        c.wait_log(HOLD_AT, r'EFS_FAULT_HOLD_REQUEST_FILE holds type=%d' % REPORT_TYPE, timeout=60)
        held_at = time.monotonic()
        out['hold_at'] = time.time()
        # the REPORT hold unlinked the gate file: arm the settle hold at once, before the call fails, so the client's
        # ticket settle after the discard is held too (it used to slip through before this was armed)
        gate_rep.write_text(f'{MKFS_TYPE} 1 {SETTLE_TAG} {fifo_set}\n')
        if HOLD_AT == 1:
            c.procs[1].send_signal(signal.SIGSTOP)
        out['report_held'] = True
    if mode == 'red' and RELEASE_ON == 'takeback':
        import threading

        def watch():  # arm C: release the held copy as soon as the writer logs its take-back line
            t_end = time.monotonic() + 150
            while time.monotonic() < t_end and 'shared-take-back' not in a.text() and p.poll() is None:
                time.sleep(0.02)
            out['takeback_seen_at'] = time.time() if 'shared-take-back' in a.text() else None
            out['release_mono_from_hold'] = round(time.monotonic() - held_at, 3)
            refuse.unlink(missing_ok=True)  # the copy must meet no test refusal: the gate goes before the release
            out['refuse_removed_at'] = time.time()
            out['release_at'] = time.time()
            release(fifo_rep)
        threading.Thread(target=watch, daemon=True).start()
    text, _ = p.communicate(timeout=240)
    out['call'] = json.loads(text)
    mt = a.text()
    out['report_stuck'] = re.findall(r'[^\n]*report-stuck[^\n]*', mt)[:2]
    out['report_drop'] = re.findall(r'[^\n]*report-drop[^\n]*', mt)[:2]
    out['refused_discard'] = re.findall(r'[^\n]*(?:report-refused-discard|shared-take-back)[^\n]*', mt)[:3]
    out['stale_lines'] = sum(len(re.findall('host-fault: report record', c.last_run(i))) for i in IDS)
    if mode == 'red':
        # the writer's own member (1) is stopped: the client's settle, if one is sent, waits in its socket. Its gate file
        # was unlinked when the REPORT hold fired; arm the settle hold there for the first settle after the continue.
        refuse.unlink(missing_ok=True)
        if RELEASE_ON != 'takeback':
            wait = WINDOW_S - (time.monotonic() - held_at)
            step(f'id window: {wait:.0f} s more')
            time.sleep(max(0, wait))
            out['release_at'] = time.time()
            if HOLD_AT == 1:
                c.procs[1].send_signal(signal.SIGCONT)
        try:  # does the client's settle reach the member at all before the REPORT copy runs?
            c.wait_log(HOLD_AT, r'EFS_FAULT_HOLD_REQUEST_FILE holds type=%d' % MKFS_TYPE, timeout=SETTLE_WAIT_S)
            out['settle_held'] = True
        except AssertionError:
            out['settle_held'] = False
        if RELEASE_ON != 'takeback':
            release(fifo_rep)
        c.wait_log(HOLD_AT, r'EFS_FAULT_HOLD_REQUEST_FILE dispatched type=%d' % REPORT_TYPE, timeout=30)
        time.sleep(5)  # the copy's run on the members has no log line that says it ended
        got = read_all(b.path / 'f')
        out['peer_len'] = len(got)
        out['peer_is_new'] = got == new
        out['peer_is_old'] = got == old
        out['peer_new_bytes'] = sum(x == y for x, y in zip(got, new))
        out['peer_old_bytes'] = sum(x == y for x, y in zip(got, old))
        fresh = k.Mount(c, 3, 'fresh')  # a mount with no cache of the baseline: is the peer's OLD only its cache?
        got = read_all(fresh.path / 'f')
        out['fresh_is_new'] = got == new
        out['fresh_is_old'] = got == old
        out['fresh_new_bytes'] = sum(x == y for x, y in zip(got, new))
        if out['settle_held']:
            release(fifo_set)
        time.sleep(3)
        got = read_all(b.path / 'f')
        out['peer_after_settle_is_new'] = got == new
        out['peer_after_settle_is_old'] = got == old
    out['verdict'] = ('TRIAL ' + ('EIO and report-stuck' if out['call'].get('errno') == 'EIO' and out['report_stuck']
                                    else 'DID NOT DRIVE report-stuck (EIO via take-back)'
                                    if out['call'].get('errno') == 'EIO' and out['refused_discard'] else
                                    'DID NOT DRIVE a discard')) if mode == 'trial' else \
        ('RED: the discarded bytes appeared' if out.get('peer_is_new') or out.get('fresh_is_new') else
         'green: the baseline stayed')
finally:
    for p in procs:
        if p.poll() is None:
            p.kill()
    print('K389 frozen ' + json.dumps(out), flush=True)
    for i in IDS:
        if i in c.procs and c.procs[i].poll() is None:
            try:
                c.procs[i].send_signal(signal.SIGCONT)
            except OSError:
                pass
    for f in (fifo_rep, fifo_set):
        if f.exists():
            try:
                fd = os.open(f, os.O_WRONLY | os.O_NONBLOCK)
                os.close(fd)
            except OSError:
                pass
    c.stop_all()
