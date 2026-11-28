#!/usr/bin/env python3
"""K176: on a full cluster write(), fsync() and close() report ENOSPC.

Three private daemons, each at a 24 MiB quota (about 48 MiB of file data), one
mount with a small buffer budget, no spare member for any chunk.
- Four writers each write blocking 1 MiB requests toward 96 MiB, more than the
  cluster holds. Every write() that accepts nothing must answer ENOSPC; a short
  count is followed by ENOSPC; fsync() and close() answer ENOSPC, or 0 with
  every accepted byte stored (read back through a second mount).
- On the full store one small write is accepted into the cache and cannot be
  stored: fsync() on one file and close() on another answer ENOSPC.
- The files are removed, the members' ledgers drop, and new files are written,
  fsynced, closed and read back.
Every call's result and the client's pressure lines are printed before the
checks, so a failing run shows what an application got.
Skipped (NOTRUN) without FUSE.
"""
import collections, errno, os, re, tempfile, threading, time
from pathlib import Path
from k33_daemons import Cluster, Mount, fuse_ok, mgmt, payload

if not fuse_ok():
    print('K176 full store: NOTRUN (FUSE unavailable)')
    raise SystemExit(0)
QUOTA = 24 << 20
REQ = 1 << 20
WRITERS = 4
PER_WRITER = 96 << 20   # twice what the cluster holds: no writer can finish
HUNG_S = 300            # only ends a hung run
LINES = ('put quota backpressure', 'dcache-pressure', 'write-pressure-exhausted',
         'write-admission-fail', 'background-pressure', 'dcache-flush-fail')
work = Path(tempfile.mkdtemp(prefix='efs-k176-', dir=os.environ.get('TMPDIR')))
env = {k: v for k, v in os.environ.items() if not k.startswith('EFS_FAULT_')}
env.update(EFS_FAULT_PACK_MIN_AGE_MS='600000')  # the packer must not free room under the test
mount_env = dict(env, EFS_DCACHE_HARD_BYTES=str(32 << 20),
                 EFS_DCACHE_DRAIN_BYTES=str(32 << 20), EFS_DCACHE_BYTES=str(4 << 20))
c = Cluster(work, 'full', [1, 2, 3], env)


def used(node):
    rc, text = mgmt(env, 'gc-status', c.ep(node))
    m = re.search(r'\bdata_usage_bytes=(\d+)', text)
    assert rc == 0 and m, text
    return int(m[1])


def call(fn, *args):
    """(value, 0) or (None, errno)."""
    try:
        return fn(*args), 0
    except OSError as e:
        return None, e.errno


def name_of(code):
    return errno.errorcode.get(code, str(code)) if code else 'OK'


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
    m = Mount(c, 1, 'mnt-w', env=mount_env)
    outs = [{} for _ in range(WRITERS)]
    ts = [threading.Thread(target=writer, args=(m, i, outs[i]), daemon=True) for i in range(WRITERS)]
    t0 = time.monotonic()
    for t in ts:
        t.start()
    for t in ts:
        t.join(max(0.0, t0 + HUNG_S - time.monotonic()))
    hung = [i for i, t in enumerate(ts) if t.is_alive()]
    wall = time.monotonic() - t0
    by_fsync = small(m, 'late-fsync', 'fsync') if not hung else {}
    by_close = small(m, 'late-close', 'close') if not hung else {}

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

    assert not hung, f'writers {hung} still blocked after {HUNG_S} s'
    for o in outs:
        errors = [w for w in o['writes'] if w[2] != 'OK']
        assert len(errors) == 2, ('writer was not refused', o)
        assert all(w[2] == 'ENOSPC' for w in errors), ('write() on a full store', o)
        assert o['fsync'] in ('OK', 'ENOSPC') and o['close'] in ('OK', 'ENOSPC'), o
    assert by_fsync['fsync'] == 'ENOSPC', by_fsync
    assert by_close['close'] == 'ENOSPC', by_close
    v = Mount(c, 1, 'mnt-v')
    for o in outs:
        if o['fsync'] == 'OK' and o['close'] == 'OK':
            want = payload(o['name'], REQ) * (o['accepted'] // REQ + 1)
            assert (v.path / o['name']).read_bytes() == want[:o['accepted']], o['name']

    # Room again: removed files free the members, new writes succeed.
    full = [used(i) for i in (1, 2, 3)]
    for name in [o['name'] for o in outs] + ['late-fsync', 'late-close']:
        os.unlink(m.path / name)
    end = time.monotonic() + 60   # only ends a hung run
    while not all(used(i) < full[i - 1] // 2 for i in (1, 2, 3)):
        assert time.monotonic() < end, f'room never came back: {[used(i) for i in (1, 2, 3)]} of {full}'
        time.sleep(0.1)
    for name in ('again-0', 'again-1'):
        fd = os.open(m.path / name, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
        assert os.write(fd, payload(name, REQ)) == REQ
        os.fsync(fd)
        os.close(fd)
        assert (v.path / name).read_bytes() == payload(name, REQ), name
    print('K176 full store: every refused write ENOSPC, fsync and close ENOSPC, '
          'writes succeed after the files are removed: PASS')
finally:
    c.stop_all()
