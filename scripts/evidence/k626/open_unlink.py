#!/usr/bin/env python3
"""K626: open() on one mount while another mount unlinks the last link through the transaction path.

Fault build (`make tests/faults/symlink-replay-client tests/faults/efsd`), FUSE, TCP, 3 loopback members, mounts A (unlinks),
B (opens) and C (creates). Arms, all in one cluster:
  held      unlink forced to the transaction path and parked between its lease read and its PREPAREs
            (EFS_FAULT_UNLINK_HOLD_DECIDED_FILE); B opens in the park. `after`: B writes after the unlink returned.
            `during`: B writes and fsyncs while it is parked.
  loop      no hold, no forcing: A unlinks and B opens N files, printed groups and lease decision per transaction unlink.
  control   single-entry unlink parked at EFS_FAULT_UNLINK_HOLD_CAPTURED_FILE; B opens in the park.
  prepared  unlink parked after its PREPAREs, before DECIDE (EFS_FAULT_REMOVE_HOLD_PREPARED_FILE); B holds a descriptor
            opened before the unlink, or opened in the window of arm held; B writes and fsyncs in the park.
Prints `K626 {json}` per case; `K626 HEAVY` when pwrite() and fsync() succeeded and the bytes did not read back.
Deletes nothing. K626_ARMS selects arms (default prepared,held,loop,control). Exit 1 on a hit (B's open succeeded and a
later call failed or read other bytes), 0 with none, 2 on a setup failure."""
import errno, json, os, random, re, sys, tempfile, threading, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'tests'))
import k33_daemons as k  # noqa: E402
import test_k121_late_entry as le  # noqa: E402

DECIDED, CAPTURED = 'EFS_FAULT_UNLINK_HOLD_DECIDED_FILE', 'EFS_FAULT_UNLINK_HOLD_CAPTURED_FILE'
PREPARED = 'EFS_FAULT_REMOVE_HOLD_PREPARED_FILE'
ARMS = os.environ.get('K626_ARMS', 'prepared,held,loop,control').split(',')
HITS = []
LINE = r'unlink decided ino=(\d+) last=(\d) held=(\d) pg=(\d+) dg=(\d+) ig=(\d+)'
N = int(os.environ.get('K626_N', '1000'))
NEW, OLD = b'B' * 100, b'A' * 4096


def call(out, name, fn):
    """One call: its value, or its errno."""
    try:
        v = fn()
        out[name] = v
        return v
    except OSError as e:
        out[name] = errno.errorcode.get(e.errno, e.errno)


def said(b):
    """What a read of 4096 bytes at 0 returned."""
    if b == NEW + OLD[100:]:
        return 'B100+A3996'
    if b == OLD:
        return 'A4096'
    return f'len={len(b)} B={b.count(66)} A={b.count(65)} zero={b.count(0)}'


def read(fd, off=0):
    os.posix_fadvise(fd, 0, 0, os.POSIX_FADV_DONTNEED)   # so that the bytes come from the servers
    return said(os.pread(fd, 4096, off))


def use(out, fd, write=True, off=0):
    if write:
        call(out, 'pwrite', lambda: os.pwrite(fd, NEW, 0))
        call(out, 'fsync', lambda: os.fsync(fd))
    call(out, 'pread', lambda: read(fd, off))
    call(out, 'fstat', lambda: (lambda s: f'size={s.st_size} nlink={s.st_nlink}')(os.fstat(fd)))


def create(mount, rel):
    with open(mount.path / rel, 'wb') as f:
        f.write(OLD)
        f.flush()
        os.fsync(f.fileno())
    return os.stat(mount.path / rel).st_ino


def unlinker(out, path):
    t = threading.Thread(target=lambda: call(out, 'unlink', lambda: os.unlink(path)), daemon=True)
    t.start()
    return t


def parked(c, a, path, hook, gate, out):
    os.mkfifo(gate)
    n = le.count(c, hook + ' held')
    t = unlinker(out, path)
    le.wait_until('the unlink parked', lambda: le.count(c, hook + ' held') > n)
    return t


def held_case(c, a, b, gates, when, rel, off=0):
    """The creator's mount is closed by the caller before this runs: no lease of the creator is left.
    off > 0: the 4096 bytes written and read are at off (another chunk, which the creator already wrote)."""
    out = {'arm': 'held', 'write': when, 'off': off}
    ino = os.stat(b.path / rel).st_ino
    t = parked(c, a, a.path / rel, DECIDED, gates[DECIDED], out)
    fd = call(out, 'open', lambda: os.open(b.path / rel, os.O_RDWR))
    if fd is not None and when in ('during', 'buffered'):
        call(out, 'pwrite', lambda: os.pwrite(fd, NEW, off))
        if when == 'during':
            call(out, 'fsync', lambda: os.fsync(fd))
    le.release(c, gates[DECIDED])
    t.join(60)
    gates[DECIDED].unlink(missing_ok=True)
    out['unlink_returned'] = not t.is_alive()
    if fd is not None:
        if when == 'after':
            use(out, fd)
        else:
            if when == 'buffered':
                call(out, 'fsync', lambda: os.fsync(fd))
            use(out, fd, write=False, off=off)
        time.sleep(30)                                    # the reaper
        late = {}
        use(late, fd, write=False, off=off)
        call(late, 'fsync', lambda: os.fsync(fd))
        call(late, 'close', lambda: os.close(fd))
        out['after_30s'] = late
    print('K626 ' + json.dumps(out), flush=True)
    judge(out)
    print('K626 decided %s' % [x[1:] for x in re.findall(LINE, le.logs(c)) if int(x[0]) == ino], flush=True)


def judge(out):
    """B's open succeeded: every later call must succeed and every read must return what was written."""
    if not isinstance(out.get('open'), int):
        return
    late = out.get('after_30s', {})
    reads = [out.get('pread'), late.get('pread')]
    errors = [k for d in (out, late) for k, v in d.items() if isinstance(v, str) and v.startswith('E')]
    if errors or any(r != 'B100+A3996' for r in reads):
        HITS.append(out)
        if out.get('pwrite') == 100 and 'fsync' in out and out['fsync'] is None:
            print('K626 HEAVY ' + json.dumps(out), flush=True)


def prepared_case(c, a, b, gates, opened, rel, off):
    out = {'arm': 'prepared', 'opened': opened, 'off': off}
    ino = os.stat(b.path / rel).st_ino
    fd = None
    if opened == 'before':
        fd = call(out, 'open', lambda: os.open(b.path / rel, os.O_RDWR))
        os.mkfifo(gates[PREPARED])
        n = le.count(c, PREPARED + ' held')
        t = unlinker(out, a.path / rel)
    else:
        t = parked(c, a, a.path / rel, DECIDED, gates[DECIDED], out)
        fd = call(out, 'open', lambda: os.open(b.path / rel, os.O_RDWR))
        os.mkfifo(gates[PREPARED])
        n = le.count(c, PREPARED + ' held')
        le.release(c, gates[DECIDED])
    le.wait_until('the unlink prepared', lambda: le.count(c, PREPARED + ' held') > n)

    def write():
        call(out, 'pwrite', lambda: os.pwrite(fd, NEW, off))
        call(out, 'fsync', lambda: os.fsync(fd))
    wt = threading.Thread(target=write, daemon=True)
    wt.start()
    wt.join(3)                                            # a write that waits for the intents returns after the release
    out['fsync_answered_while_prepared'] = not wt.is_alive()
    le.release(c, gates[PREPARED])
    wt.join(60)
    t.join(60)
    for g in (DECIDED, PREPARED):
        gates[g].unlink(missing_ok=True)
    out['unlink_returned'] = not t.is_alive()
    out['write_returned'] = not wt.is_alive()
    use(out, fd, write=False, off=off)
    time.sleep(30)
    late = {}
    use(late, fd, write=False, off=off)
    call(late, 'fsync', lambda: os.fsync(fd))
    call(late, 'close', lambda: os.close(fd))
    out['after_30s'] = late
    print('K626 ' + json.dumps(out), flush=True)
    judge(out)
    print('K626 decided %s' % [x[1:] for x in re.findall(LINE, le.logs(c)) if int(x[0]) == ino], flush=True)


def one(a, b, rel, delay):
    out = {}
    start = threading.Barrier(2)

    def un():
        start.wait()
        time.sleep(max(-delay, 0))
        call(out, 'unlink', lambda: os.unlink(a.path / rel))
    t = threading.Thread(target=un, daemon=True)
    t.start()
    start.wait()
    time.sleep(max(delay, 0))
    fd = call(out, 'open', lambda: os.open(b.path / rel, os.O_RDWR))
    t.join(60)
    if fd is not None:
        use(out, fd)
        call(out, 'close', lambda: os.close(fd))
    return out


def good(o):
    return (o.get('open') == 'ENOENT' or
            (o.get('pwrite') == 100 and o.get('fsync') is None and o.get('pread') == 'B100+A3996' and
             str(o.get('fstat', '')).startswith('size=4096') and o.get('close') is None))


def loop_arm(c, a, b, moved):
    """No hold. Ten directories, so the placements are a sample. moved: each file is renamed into the next directory
    before the loop, as `mv` does (its inode stays on the shard it was created on)."""
    top = 'mv' if moved else 'st'
    w = k.Mount(c, 1, 'creator-' + top)
    for d in range(10):
        (w.path / f'{top}{d}').mkdir()
    inos, rels = {}, []
    for i in range(N):
        rel = f'{top}{i % 10}/f{i}'
        ino = create(w, rel)
        if moved:
            dst = f'{top}{(i + 1) % 10}/f{i}'
            os.rename(w.path / rel, w.path / dst)
            rel = dst
        inos[ino] = rel
        rels.append(rel)
    w.close()
    seen0 = len(re.findall(LINE, le.logs(c)))
    t0 = time.monotonic()
    unlinker({}, a.path / rels[0]).join(60)
    span = time.monotonic() - t0
    tally = {'arm': 'loop', 'renamed': moved, 'files': N - 1, 'open_enoent': 0, 'open_ok_good': 0, 'hits': 0, 'other': 0,
             'span_s': round(span, 4)}
    rng, errs, hit_inos = random.Random(626), {}, []
    ino_of = {rel: ino for ino, rel in inos.items()}
    for rel in rels[1:]:
        o = one(a, b, rel, rng.uniform(-span, span))
        if o.get('unlink') is not None or 'unlink' not in o:
            e = str(o.get('unlink', 'hung'))
            errs[e] = errs.get(e, 0) + 1
        if o.get('open') == 'ENOENT':
            tally['open_enoent'] += 1
        elif good(o):
            tally['open_ok_good'] += 1
        else:
            tally['hits' if isinstance(o.get('open'), int) else 'other'] += 1
            HITS.append(o)
            hit_inos.append(ino_of[rel])
            print('K626 hit ' + json.dumps({'rel': rel, 'ino': ino_of[rel], **o}), flush=True)
    lines = [tuple(map(int, x)) for x in re.findall(LINE, le.logs(c))[seen0:]]
    txn = {x[0]: x for x in lines if x[0] in inos and x[1] == 1}
    tally['unlink_errors'] = errs
    tally['txn_last_link_unlinks'] = len(txn)
    tally['txn_of_them_lease_seen'] = sum(x[2] for x in txn.values())
    tally['hits_on_txn_path'] = sum(i in txn for i in hit_inos)
    groups = {}
    for x in txn.values():
        key = 'pg=%d dg=%d ig=%d' % x[3:]
        groups[key] = groups.get(key, 0) + 1
    tally['txn_groups'] = groups
    print('K626 ' + json.dumps(tally), flush=True)


def main():
    k.FUSE = k.root / 'tests/faults/symlink-replay-client'
    if not k.fuse_ok():
        print('NOTRUN: needs FUSE and tests/faults/symlink-replay-client'); return 2
    work = Path(tempfile.mkdtemp(prefix='efs-k626-', dir=os.environ.get('TMPDIR')))
    gates = {h: work / (h + '.fifo') for h in (DECIDED, CAPTURED, PREPARED)}
    force = work / 'force_txn'
    env = {x: v for x, v in os.environ.items() if not x.startswith(('EFS_FAULT_', 'EFS_TEST_'))}
    env.update(EFS_TRANSPORT='tcp', EFS_RAFT_DBG='1')
    extra = {h: str(g) for h, g in gates.items()}
    extra['EFS_FAULT_UNLINK_TXN_FILE'] = str(force)
    c = k.Cluster(work, 'c', (1, 2, 3), env)
    rc = 2
    try:
        for n in (1, 2, 3):
            c.start(n, join=None if n == 1 else 1, extra_env=extra)
        c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
        k.place_leaders(c, 3, groups=(0, 2), timeout=15)
        a, b = k.Mount(c, 1, 'unlinker'), k.Mount(c, 2, 'opener')
        print('K626 work ' + str(c.dir), flush=True)

        def setup(name, off):
            """A file written and synced by a mount that is gone again: no lease of the creator is left."""
            w = k.Mount(c, 1, 'creator-' + name)
            (w.path / name).mkdir()
            create(w, name + '/f')
            if off:
                with open(w.path / name / 'f', 'r+b') as f:
                    os.pwrite(f.fileno(), OLD, off)
                    os.fsync(f.fileno())
            w.close()
            return name + '/f'

        offs = [0] + [m << 20 for m in (1, 4, 16, 64, 256)]
        force.touch()
        if 'prepared' in ARMS:
            for i, (opened, off) in enumerate((o, f) for o in ('in-window', 'before') for f in offs):
                prepared_case(c, a, b, gates, opened, setup(f'p{i}', off), off)
        if 'held' in ARMS:
            for i, (when, off) in enumerate([('after', 0), ('during', 0), ('buffered', 0)] + [('during', f) for f in offs[1:]]):
                held_case(c, a, b, gates, when, setup(f'h{i}', off), off)
        force.unlink()

        if 'loop' in ARMS:
            for moved in (False, True):
                loop_arm(c, a, b, moved)

        if 'control' in ARMS:
            # arm control: files whose unlink prints no transaction line took the single entry
            w = k.Mount(c, 1, 'creator-control')
            (w.path / 'ctl').mkdir()
            cands = [(create(w, f'ctl/f{i}'), f'ctl/f{i}') for i in range(40)]
            w.close()
            singles = 0
            for ino, rel in cands:
                out = {'arm': 'control', 'rel': rel}
                t = parked(c, a, a.path / rel, CAPTURED, gates[CAPTURED], out)
                fd = call(out, 'open', lambda: os.open(b.path / rel, os.O_RDWR))
                le.release(c, gates[CAPTURED])
                t.join(60)
                gates[CAPTURED].unlink(missing_ok=True)
                if fd is not None:
                    use(out, fd)
                    call(out, 'close', lambda: os.close(fd))
                if any(int(x[0]) == ino for x in re.findall(LINE, le.logs(c))):
                    continue
                singles += 1
                print('K626 ' + json.dumps(out), flush=True)
                if singles == 3:
                    break
            print(f'K626 control single-entry cases {singles}', flush=True)
        a.close(); b.close()
        print(f'K626 hits {len(HITS)}', flush=True)
        rc = 1 if HITS else 0
    except AssertionError as e:
        print('K626 SETUP: %s' % e)
    finally:
        for g in gates.values():
            if g.exists():
                fd2 = os.open(g, os.O_RDWR | os.O_NONBLOCK); g.unlink(); os.close(fd2)
        c.stop_all()
        print('K626 logs ' + str(c.dir), flush=True)
    return rc


if __name__ == '__main__':
    sys.exit(main())
