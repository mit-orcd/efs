#!/usr/bin/env python3
"""K176: on a full cluster write(), fsync() and close() report ENOSPC.

Three private daemons, each at a 24 MiB quota (about 48 MiB of file data), one
mount with a small buffer budget, no spare member for any chunk.
- A first mount fills the cluster through the real refusal path and gives its
  refused chunks up.
- Every member then answers a fragment PUT only after SLOW_MS (the
  EFS_FAULT_DEST_FILE `slow:<ms> put` hook), so no call can collect 128
  refusals inside its 30 s: the case that returned EAGAIN and EIO.
- Four writers each write blocking 1 MiB requests. Every write() that accepts
  nothing must answer ENOSPC; a short count is followed by ENOSPC; fsync() and
  close() answer ENOSPC, or 0 with every accepted byte stored (read back
  through a second mount).
- On a further mount, with an empty cache, one small write is accepted and
  cannot be stored: fsync() on one file and close() on another answer ENOSPC.
- The fault is lifted. A further mount overwrites 6 MiB it had stored before the
  fill, and cannot store the new bytes; its log gains no refused PUT once the
  refusal is final. `efs-fuse --stop` there is refused
  after one drain pass.
- The writers' mount logs each member's verdict once, nothing per refused
  write(), and a line when room is seen again.
- The files are removed: the members' ledgers drop, that mount sends nothing by
  itself, then fsync() and close() of the overwriting descriptor return 0 with
  the new bytes stored. New files are written, fsynced, closed and read back.
Every call's result and the client's pressure lines are printed before the
checks, and every violation is collected, so one run shows all of them.
The writers run the production client: their calls reach their own 30 s end
before the verdict. The other mounts only need a final verdict and run
tests/faults/fullwait-client with a 1 s wait. That the flush thread parks is
pinned by tests/test_k176_flush_park.py: here an old build may stop sending too.
Skipped (NOTRUN) without FUSE.
"""
import collections, errno, os, re, subprocess, sys, tempfile, threading, time
from pathlib import Path
import k33_daemons
from k33_daemons import Cluster, Mount, fuse_ok, give_up_held, mgmt, payload

if sys.argv[1:2] == ['--hold']:
    # A process of its own holds the descriptor: any process spawned by one that
    # holds it (efs-mgmt) closes it before exec, and that close() flushes.
    fd = os.open(sys.argv[2], os.O_WRONLY)

    def result(fn, *args):
        try:
            got = fn(*args)
        except OSError as e:
            return errno.errorcode.get(e.errno, str(e.errno))
        return 'OK' if got is None else str(got)

    print(*[result(os.write, fd, payload('held', 1 << 20)) for _ in range(int(sys.argv[3]))], flush=True)
    sys.stdin.readline()
    print(result(os.fsync, fd), result(os.close, fd), flush=True)
    raise SystemExit(0)

if not fuse_ok():
    print('K176 full store: NOTRUN (FUSE unavailable)')
    raise SystemExit(0)
QUOTA = 24 << 20
REQ = 1 << 20
WRITERS = 4
PER_WRITER = 96 << 20   # twice what the cluster holds: no writer can finish
SLOW_MS = 1000          # 128 refusals take at least 134 s; one call has 30 s
HELD = 6                # MiB overwritten: whole chunks of a stored file, the flush thread's work
HUNG_S = 300            # only ends a hung run
LINES = ('put quota backpressure', 'dcache-pressure', 'write-pressure-exhausted',
         'write-admission-fail', 'background-pressure', 'dcache-flush-fail')
work = Path(tempfile.mkdtemp(prefix='efs-k176-', dir=os.environ.get('TMPDIR')))
env = {k: v for k, v in os.environ.items() if not k.startswith('EFS_FAULT_')}
fault = work / 'slow-put'
env.update(EFS_FAULT_PACK_MIN_AGE_MS='600000',  # the packer must not free room under the test
           EFS_FAULT_DEST_FILE=str(fault))
mount_env = dict(env, EFS_DCACHE_HARD_BYTES=str(32 << 20),
                 EFS_DCACHE_DRAIN_BYTES=str(32 << 20), EFS_DCACHE_BYTES=str(4 << 20))
c = Cluster(work, 'full', [1, 2, 3], env)


def quick(name):
    """A mount whose full verdict is final after 1 s."""
    prod, k33_daemons.FUSE = k33_daemons.FUSE, k33_daemons.root / 'tests/faults/fullwait-client'
    try:
        return Mount(c, 1, name, env=dict(mount_env, EFS_FAULT_FULL_WAIT_MS='1000'))
    finally:
        k33_daemons.FUSE = prod


def used(node):
    rc, text = mgmt(env, 'gc-status', c.ep(node))
    m = re.search(r'\bdata_usage_bytes=(\d+)', text)
    assert rc == 0 and m, text
    return int(m[1])


def refusals(m):
    """Refused PUTs the mount has logged. Its own log: a member's io-stats can
    trail by up to 63 completions per worker until the worker exits."""
    return m.text().count('put quota backpressure')


def parked(m, before):
    """The count once it has moved past `before` and then stayed the same for
    two seconds of polling; None if the mount never stops sending."""
    end = time.monotonic() + 120   # only ends a hung run
    last, same = None, 0
    while time.monotonic() < end:
        now = refusals(m)
        same = same + 1 if now == last else 0
        last = now
        if same == 4 and now > before:
            return now
        time.sleep(0.5)
    return None


def call(fn, *args):
    """(value, 0) or (None, errno)."""
    try:
        return fn(*args), 0
    except OSError as e:
        return None, e.errno


def name_of(code):
    return errno.errorcode.get(code, str(code)) if code else 'OK'


def fill(m):
    """Write and fsync 1 MiB at a time until the cluster refuses one."""
    fd = os.open(m.path / 'fill', os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
    data = payload('fill', REQ)
    for _ in range(PER_WRITER // REQ):
        e = call(os.write, fd, data)[1] or call(os.fsync, fd)[1]
        if e:
            break
    call(os.close, fd)
    left = [QUOTA - used(i) for i in (1, 2, 3)]
    assert e and max(left) < REQ // 16, ('the fill did not fill the cluster', name_of(e), left)


def writer(m, i, out):
    """Blocking writes until one is refused, then one more, fsync and close."""
    name = f'w{i}'
    data = payload(name, REQ)
    fd = os.open(m.path / name, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
    out.update(name=name, accepted=0, writes=[], shorts=0)
    refused = 0
    while out['accepted'] < PER_WRITER and refused < 2:
        at = out['accepted'] % REQ
        t = time.monotonic()
        n, e = call(os.write, fd, data[at:])
        if e or n < REQ - at:
            out['writes'].append((out['accepted'], n, name_of(e), round(time.monotonic() - t, 1)))
        if e:
            refused += 1
        else:
            out['shorts'] += n < REQ - at
            out['accepted'] += n
    out['fsync'] = name_of(call(os.fsync, fd)[1])
    out['close'] = name_of(call(os.close, fd)[1])


def small(m, name, how):
    """A write that fits the cache on a full store; `how` reports its fate."""
    fd = os.open(m.path / name, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
    n, e = call(os.write, fd, payload(name, 300000))
    got = {'write': name_of(e) if e else str(n)}
    if how == 'fsync':
        got['fsync'] = name_of(call(os.fsync, fd)[1])
    got['close'] = name_of(call(os.close, fd)[1])
    return got


try:
    quota = str(QUOTA >> 20) + 'M'
    c.start(1, quota=quota); c.start(2, join=1, quota=quota); c.start(3, join=1, quota=quota)
    for i in (1, 2, 3):
        c.wait_log(i, r'raft-host: formed: 3 members')
    # A file stored while there is room; its mount overwrites it once there is none.
    p = quick('mnt-p')
    fd = os.open(p.path / 'held', os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
    for _ in range(HELD):
        assert os.write(fd, payload('old', REQ)) == REQ
    os.fsync(fd)
    os.close(fd)
    filler = quick('mnt-f')
    fill(filler)
    print(f'filled: ledgers {[used(i) for i in (1, 2, 3)]}; the filler unmounted '
          f'(exit, chunks given up) {give_up_held(filler)}', flush=True)
    m = Mount(c, 1, 'mnt-w', env=mount_env)
    fault.write_text(f'slow:{SLOW_MS} put\n')
    outs = [{} for _ in range(WRITERS)]
    ts = [threading.Thread(target=writer, args=(m, i, outs[i]), daemon=True) for i in range(WRITERS)]
    t0 = time.monotonic()
    for t in ts:
        t.start()
    for t in ts:
        t.join(max(0.0, t0 + HUNG_S - time.monotonic()))
    hung = [i for i, t in enumerate(ts) if t.is_alive()]
    wall = time.monotonic() - t0
    # A mount with an empty cache, so the write is accepted and only the PUT is refused.
    late = quick('mnt-l')
    by_fsync = small(late, 'late-fsync', 'fsync') if not hung else {}
    by_close = small(late, 'late-close', 'close') if not hung else {}

    # What the application got, before any check.
    tally = collections.Counter()
    for o in outs:
        tally.update(w[2] if w[2] != 'OK' else 'short' for w in o.get('writes', []))
        print(f'{o.get("name")}: accepted={o.get("accepted")} fsync={o.get("fsync")} '
              f'close={o.get("close")} refused_or_short={o.get("writes")}')
    print(f'writers {wall:.1f} s hung={hung} write results {dict(tally)}')
    print(f'late fsync file {by_fsync}; late close file {by_close}')
    text = m.text()
    print('client lines: ' + ', '.join(f'{k!r}={text.count(k)}' for k in LINES))
    print('ledgers: ' + str([used(i) for i in (1, 2, 3)]), flush=True)

    # Every violation is collected, so one run shows all of them and still
    # exercises the room-again half.
    bad = []

    def check(ok, *what):
        if not ok:
            bad.append(what)

    check(not hung, f'writers {hung} still blocked after {HUNG_S} s')
    assert not hung, bad   # nothing below can run with writers inside write()
    for o in outs:
        errors = [w for w in o['writes'] if w[2] != 'OK']
        check(len(errors) == 2, 'writer was not refused', o['name'], errors)
        check(all(w[2] == 'ENOSPC' for w in errors), 'write() on a full store', o['name'], errors)
        for how in ('fsync', 'close'):
            check(o[how] in ('OK', 'ENOSPC'), how + '() on a full store', o['name'], o[how])
    check(by_fsync['write'] == '300000' and by_fsync['fsync'] == 'ENOSPC', 'late fsync', by_fsync)
    check(by_close['write'] == '300000' and by_close['close'] == 'ENOSPC', 'late close', by_close)
    # The log says once that each member is full; a refused write() says nothing.
    said = re.findall(r'put-full-verdict node=(\d+) full=(\d)', text)
    check({n for n, full in said if full == '1'} == {'1', '2', '3'} and len(said) <= 12, 'verdict lines', said)
    check(not re.search(r'write-admission-fail.* rc=-28 ', text), 'a log line per refused write()')
    v = Mount(c, 1, 'mnt-v')
    for o in outs:
        if o['fsync'] == 'OK' and o['close'] == 'OK':
            want = payload(o['name'], REQ) * (o['accepted'] // REQ + 1)
            check((v.path / o['name']).read_bytes() == want[:o['accepted']], 'stored bytes', o['name'])

    fault.unlink()
    # New bytes accepted for stored chunks: the flush thread sends them, is
    # refused, and has to park once the verdict is final.
    before = refusals(p)
    held = subprocess.Popen([sys.executable, __file__, '--hold', str(p.path / 'held'), str(HELD)],
                            stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    n = held.stdout.readline().split()
    check(n == [str(REQ)] * HELD, 'writes the cache takes', n)
    t = time.monotonic()
    quiet = parked(p, before)
    print(f'held file: refused PUTs {before} -> {quiet} (parked after {time.monotonic() - t:.1f} s)', flush=True)
    check(quiet, 'refused chunks are sent again for ever', before, refusals(p))
    # `efs-fuse --stop` with those bytes unsent: one drain pass, refused, the mount kept.
    ctl = [str(k33_daemons.root / 'tests/faults/fullwait-client')]
    t = time.monotonic()
    r = subprocess.run(ctl + ['--stop', str(p.path)], env=mount_env, capture_output=True, text=True, timeout=HUNG_S)
    refusal = re.findall(r'stop-refused: .*', p.text())
    print(f'stop on the full store: exit {r.returncode} in {time.monotonic() - t:.1f} s: '
          f'{r.stderr.strip()!r}; {refusal}', flush=True)
    check(r.returncode == 1 and len(refusal) == 1 and ' passes=1 ' in refusal[0]
          and ' data-rc=-11 ' in refusal[0], '--stop on a full store', r.returncode, refusal)
    r = subprocess.run(ctl + ['--resume', str(p.path)], env=mount_env, capture_output=True, text=True, timeout=HUNG_S)
    check(r.returncode == 0, '--resume', r.stderr)
    t = time.monotonic()
    quiet = parked(p, quiet or before)
    print(f'after --resume: refused PUTs {quiet} (parked after {time.monotonic() - t:.1f} s)', flush=True)
    check(quiet, 'chunks are sent again for ever after the refused stop', refusals(p))

    # Room again: removed files free the members, new writes succeed.
    full = [used(i) for i in (1, 2, 3)]
    for name in [o['name'] for o in outs] + ['late-fsync', 'late-close', 'fill']:
        check(not call(os.unlink, m.path / name)[1], 'unlink', name)
    t = time.monotonic()
    end = t + 60   # only ends a hung run
    while not all(used(i) < full[i - 1] // 2 for i in (1, 2, 3)) and time.monotonic() < end:
        time.sleep(0.1)
    print(f'ledgers after unlink: {[used(i) for i in (1, 2, 3)]} of {full} after {time.monotonic() - t:.1f} s', flush=True)
    check(time.monotonic() < end, 'room never came back')
    # A refused send logs a line; an accepted one clears the full verdict and logs that.
    check(refusals(p) == quiet and not re.search(r'put-full-verdict node=\d+ full=0 ', p.text()),
          'a parked mount sent a chunk when room returned', quiet, refusals(p))
    t = time.monotonic()
    got = held.communicate('go\n', timeout=HUNG_S)[0].split()
    print(f'held file after room: fsync, close = {got} in {time.monotonic() - t:.1f} s', flush=True)
    check(got == ['OK', 'OK'], 'fsync of the held file once there is room', got)
    data, e = call((v.path / 'held').read_bytes)
    check(data == payload('held', REQ) * HELD, 'the held bytes are stored', name_of(e))
    for name in ('again-0', 'again-1'):
        fd = os.open(m.path / name, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
        t = time.monotonic()
        n, e = call(os.write, fd, payload(name, REQ))
        got = [n if not e else name_of(e), name_of(call(os.fsync, fd)[1]), name_of(call(os.close, fd)[1])]
        print(f'{name}: write, fsync, close = {got} in {time.monotonic() - t:.1f} s', flush=True)
        check(got == [REQ, 'OK', 'OK'], 'write after room', name, got)
        data, e = call((v.path / name).read_bytes)
        check(data == payload(name, REQ), 'read back after room', name, name_of(e))
    check(re.search(r'put-full-verdict node=\d+ full=0 ', m.text()), 'no line for room coming back')
    assert not bad, bad
    print('K176 full store: every refused write ENOSPC, fsync and close ENOSPC, '
          'writes succeed after the files are removed: PASS')
finally:
    c.stop_all()
