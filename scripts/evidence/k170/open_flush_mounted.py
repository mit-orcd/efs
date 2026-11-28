#!/usr/bin/env python3
"""K170 open paths on a mount: writer processes on one small-cache client of 3 loopback members. One
attempt per call; Linux, cluster lifecycle from scripts/evidence/ior/ior_scaling.py's Cell.

  run       --tree T --arm NAME --attempt N --out DIR --work W --port-base P --hard-mib H --drain-mib D
            --per-shape N [--pulse HOLD_S GAP_S] [--no-kick] [--trace] [--readback]
  summarize --out DIR
  selftest

--per-shape writers per shape, each with write() calls of 1 MiB less 8 KiB on its own file, no O_DIRECT; a writer stops at its
first failing call:
  unit    unaligned pwrite()s in sequence (offset 4096 + i calls): one publication unit passes 64 chunks.
  append  O_APPEND writes: the periodic publication.
  mixed   an unaligned pwrite() inside a 16 MiB head, then an O_APPEND write on the same file: the append
          reservation finds unpublished data.
  sync    unaligned pwrite()s on an O_SYNC (odd ranks) or O_DSYNC (even ranks) descriptor.
Then fsync, close, read back and compare. --hard-mib and --drain-mib set the client's EFS_DCACHE_HARD_BYTES and
_DRAIN_BYTES (32 MiB is the minimum of each). A run proves something only if the base build fails in it and the
fixed build logs flush-room-wait lines (--trace sets EFS_DCACHE_TRACE, which prints them and every append
reservation; builds before that line was behind the switch printed write-room-wait).

--pulse HOLD GAP forces the condition (client built with make EFS_FAULTS=1): while writers write, a marker
file exists for HOLD seconds out of every HOLD+GAP; EFS_FAULT_DRAIN_FILE makes the client keep every free
drain buffer for that time. The client notices the marker is gone only when a thread next allocates or
reserves, and with every writer waiting none does: after each removal one new 4 KiB write() makes that call.
result.json reports the longest hold the client logged; a hold near 30 s means the release was missed and the
run shows deadline behaviour instead. --no-kick leaves that write out, to get that deadline behaviour on
purpose. fsync and close run only after the last pulse. Keep --per-shape at 4 with --pulse: the client has 32
FUSE workers and some must stay free.

--readback asks what a failed O_APPEND write() left in the file. The append writers' bytes are then never
zero and name their writer, call and position; a writer whose call fails does one more 4 KiB append after the
last pulse and closes. After all writers the client is unmounted and mounted again, and result.json lists, per
append file, its size, the bytes write() accepted, every run of zero bytes, and the first byte differing from
what was accepted. The client's append-abandon lines are listed beside them.
Bound the whole attempt from outside: timeout -k 15 600 python3 open_flush_mounted.py run ...
"""
import argparse, collections, errno, json, multiprocessing, os, re, shutil, signal, subprocess, sys, tempfile, threading, time
from pathlib import Path

MIB = 1 << 20
SHAPES = ('unit', 'append', 'mixed', 'sync')
# One write() is one FUSE request (at most 256 pages, wherever the buffer starts), so a refused request returns its
# errno; split in two, the second half's failure would show only as a short write.
CALL = MIB - 8192
WRITES, SYNC_WRITES, HEAD, SKEW = 128, 48, 16 * MIB, 4096
WRITERS_S = 360
PORTS = range(19000, 19200)


def put(model, off, data):
    if len(model) < off + len(data):
        model.extend(bytes(off + len(data) - len(model)))
    model[off:off + len(data)] = data


def stamp(rank, call, size=CALL):
    """size bytes with no zero in them: 16-byte records naming the writer, the call and the position."""
    return ''.join('%02d:%05d:%06d\n' % (rank, call, k) for k in range(size // 16 + 1)).encode()[:size]


def zero_runs(data):
    """[(offset, length)] of every run of zero bytes."""
    return [(m.start(), m.end() - m.start()) for m in re.finditer(rb'\x00+', data)]


def writer(shape, rank, path, gates, out, writes, readback=False):
    ready, go, written, quiet = gates
    readback = readback and shape == 'append'
    r = {'shape': shape, 'rank': rank, 'ino': None, 'calls': 0, 'error': None, 'short_writes': 0, 'max_call_s': 0,
         'mismatch_at': None, 'verified_bytes': None}
    model, fds, call = bytearray(), [], 'open'
    t0 = time.monotonic()

    def write(fd, off, data):
        """One write of all of data; off None is an O_APPEND descriptor. The model holds what was accepted."""
        view = memoryview(data)
        while view:
            at = len(model) if off is None else off
            began = time.monotonic()
            try:
                n = os.write(fd, view) if off is None else os.pwrite(fd, view, at)
            except OSError:
                r['failed_call'] = {'seconds': round(time.monotonic() - began, 3), 'offset': at, 'length': len(view)}
                raise
            r['max_call_s'] = max(r['max_call_s'], round(time.monotonic() - began, 3))
            r['calls'] += 1
            r['short_writes'] += n < len(view)
            if n <= 0:
                raise OSError(errno.EIO, 'write returned %d' % n)
            put(model, at, view[:n])
            view = view[n:]
            if off is not None:
                off += n
    try:
        extra = {'unit': 0, 'append': os.O_APPEND, 'mixed': 0,
                 'sync': os.O_SYNC if rank % 2 else os.O_DSYNC}[shape]
        fds.append(os.open(path, os.O_WRONLY | os.O_CREAT | extra, 0o644))
        r['ino'] = os.fstat(fds[0]).st_ino
        if shape == 'mixed':
            fds.append(os.open(path, os.O_WRONLY | os.O_APPEND))
        if shape == 'mixed':  # the head is set up before any pulse
            call = 'setup'
            write(fds[0], 0, os.urandom(HEAD))
            os.fsync(fds[0])
        ready.set()
        go.wait()
        t0 = time.monotonic()
        call = 'write'
        for i in range(writes):
            if readback:
                write(fds[0], None, stamp(rank, i))
            elif shape == 'append':
                write(fds[0], None, os.urandom(CALL))
            elif shape == 'mixed':
                write(fds[0], SKEW + i % (HEAD // CALL - 1) * CALL, os.urandom(CALL))
                write(fds[1], None, os.urandom(CALL))
            else:
                write(fds[0], SKEW + i * CALL, os.urandom(CALL))
        written.set()
        quiet.wait()
        call = 'fsync'
        os.fsync(fds[0])
        call = 'close'
        while fds:
            os.close(fds.pop())
        call = 'read'
        if readback:  # compared through a fresh mount (run), not through this client's cache
            return
        with open(path, 'rb') as f:
            got = f.read()
        r['verified_bytes'] = len(got)
        if got != model:
            r['mismatch_at'] = next((i for i, (a, b) in enumerate(zip(got, model)) if a != b), min(len(got), len(model)))
    except OSError as e:
        r['error'] = {'call': call, 'errno': errno.errorcode.get(e.errno, str(e.errno)), 'accepted_end': len(model),
                      'after_s': round(time.monotonic() - t0, 3)}
        if readback and call == 'write' and fds:
            written.set()
            quiet.wait()
            try:  # one more append, so a hole left by the failed call shows inside the file
                write(fds[0], None, stamp(rank, 99999, 4096))
                r['after_error'] = 'appended'
                call = 'close'
                os.close(fds.pop())
            except OSError as again:
                r['after_error'] = call + ' ' + errno.errorcode.get(again.errno, str(again.errno))
    finally:
        ready.set()
        written.set()
        for fd in fds:
            try:
                os.close(fd)
            except OSError:
                pass
        r['elapsed_s'] = round(time.monotonic() - t0, 3)
        r['accepted'] = len(model)
        Path(out).write_text(json.dumps(r))


def expected(r):
    """The file a --readback append writer's accepted write() calls describe."""
    tail = stamp(r['rank'], 99999, 4096) if r.get('after_error') == 'appended' else b''
    n = r['error']['accepted_end'] if r['error'] else r['accepted']
    return b''.join(stamp(r['rank'], i, min(CALL, n - i * CALL)) for i in range((n + CALL - 1) // CALL)) + tail


def read_back(d, ranks):
    out = []
    for r in ranks:
        if r['shape'] != 'append':
            continue
        data, want = (d / f"append.{r['rank']}").read_bytes(), expected(r)
        differs = next((o + next(i for i, (a, b) in enumerate(zip(data[o:o + MIB], want[o:o + MIB])) if a != b)
                        for o in range(0, min(len(data), len(want)), MIB)
                        if any(a != b for a, b in zip(data[o:o + MIB], want[o:o + MIB]))), None)
        out.append({k: r.get(k) for k in ('rank', 'ino', 'error', 'failed_call', 'after_error')} |
                   {'st_size': len(data), 'accepted': len(want), 'zero_runs': zero_runs(data),
                    'first_difference': differs})
    return out


def run_writers(d, out, per_shape, writes=WRITES, sync_writes=SYNC_WRITES, limit=WRITERS_S, pulse=None, marker=None,
                kicking=True, readback=False):
    ctx = multiprocessing.get_context('fork')
    go, quiet = ctx.Event(), ctx.Event()
    procs, ready, written = [], [], []
    for s in SHAPES:
        for i in range(per_shape):
            ready.append(ctx.Event())
            written.append(ctx.Event())
            procs.append(ctx.Process(target=writer, args=(
                s, i, str(d / f'{s}.{i}'), (ready[-1], go, written[-1], quiet), str(out / f'writer-{s}-{i}.json'),
                sync_writes if s == 'sync' else writes, readback)))
    res = {'writers': len(procs), 'timed_out': False, 'pulses': 0, 'kick_errors': []}
    kicks, kick_fds = [], []

    def kick(fd):
        """Its admission reservation is the call at which the client sees that the pulse ended."""
        try:
            os.pwrite(fd, b'k' * 4096, 0)
        except OSError as e:
            res['kick_errors'].append(errno.errorcode.get(e.errno, str(e.errno)))
    t0 = time.monotonic()
    end = t0 + limit

    def all_written(seconds):
        until = min(end, time.monotonic() + seconds)
        return all(e.wait(max(0, until - time.monotonic())) for e in written)
    try:
        for p in procs:
            p.start()
        if not all(e.wait(max(0, end - time.monotonic())) for e in ready):
            raise RuntimeError('writers not ready in time')
        if pulse:  # opened before any pulse: creating a file under one would wait too
            kick_fds += [os.open(d / f'kick.{i}', os.O_WRONLY | os.O_CREAT, 0o644) for i in range(8)]
        go.set()
        if pulse:
            hold, gap = pulse
            while not all_written(gap) and time.monotonic() < end:
                marker.write_text('k170')
                res['pulses'] += 1
                try:
                    time.sleep(hold)
                finally:
                    marker.unlink()
                if kicking:
                    kicks.append(threading.Thread(target=kick, args=(kick_fds[res['pulses'] % len(kick_fds)],), daemon=True))
                    kicks[-1].start()
            time.sleep(2)  # the last release is seen before any fsync
        else:
            all_written(limit)
        quiet.set()
        for p in procs:
            p.join(max(0, end - time.monotonic()))
        res['timed_out'] = any(p.is_alive() for p in procs)
    finally:
        quiet.set()
        for p in procs:
            if p.pid and p.is_alive():
                p.kill()
        for p in procs:
            if p.pid:
                p.join(5)
        res['unreaped'] = [p.pid for p in procs if p.pid and p.is_alive()]
        for t in kicks:
            t.join(max(0, min(end - time.monotonic(), 40)))
        res['kicks_stuck'] = sum(t.is_alive() for t in kicks)
        if not res['kicks_stuck']:
            for fd in kick_fds:
                os.close(fd)
    res['wall_s'] = round(time.monotonic() - t0, 3)
    res['ranks'] = [json.loads(f.read_text()) for f in sorted(out.glob('writer-*.json'))]
    return res


def tally(w):
    c = collections.Counter()
    for r in w['ranks']:
        if r['error']:
            c[f"{r['shape']} {r['error']['call']} {r['error']['errno']}"] += 1
        if r['mismatch_at'] is not None:
            c[r['shape'] + ' mismatch'] += 1
    return {'reported': len(w['ranks']), 'failed': dict(c), 'short_writes': sum(r['short_writes'] for r in w['ranks']),
            'max_call_s': max((r['max_call_s'] for r in w['ranks']), default=None),
            'verified_bytes': sum(r['verified_bytes'] or 0 for r in w['ranks'])}


def client_log(text, inos):
    """Counts from the client's log. inos: ino -> shape, to say which shapes waited."""
    waits, fails, holds, held_at = {}, collections.Counter(), [], None
    abandons, stops, reserves = [], [], collections.defaultdict(list)
    for line in text.splitlines():
        if m := re.search(r'T(\d\d):(\d\d):([\d.]+)Z buf-fault drain (held|released)=', line):
            at = int(m[1]) * 3600 + int(m[2]) * 60 + float(m[3])
            if m[4] == 'held':
                held_at = at
            elif held_at is not None:
                holds.append(round(at - held_at, 3))
                held_at = None
        if 'append-abandon ino=' in line:
            abandons.append(line.strip())
        if 'retry-stop type=71 ' in line:
            stops.append(line.strip())
        if m := re.search(r'append-reserve ino=(\d+) seq=\d+ start=\d+ end=\d+ len=\d+', line):
            reserves[int(m[1])].append(line.strip())
        if m := re.search(r'flush-room-wait caller=(\w+) ino=(\d+) passes=(\d+) waited_ms=(\d+) rc=(-?\d+)', line):
            caller, (ino, passes, ms, rc) = m[1], map(int, m.groups()[1:])
            w = waits.setdefault(f'{caller} {inos.get(ino, "?")} rc={rc}', {'lines': 0, 'max_passes': 0, 'max_waited_ms': 0})
            w['lines'] += 1
            w['max_passes'] = max(w['max_passes'], passes)
            w['max_waited_ms'] = max(w['max_waited_ms'], ms)
        elif m := re.search(r'(write-admission-fail) entry=(\S+) stage=(\S+) .*?rc=(-?\d+)', line):
            fails[' '.join(m.groups())] += 1
        elif m := re.search(r'(dcache-flush-fail|flush-prepare-fail|flush-meta) .*?stage=(\S+) .*?rc=(-?\d+)', line):
            fails[' '.join(m.groups())] += 1
        elif m := re.search(r'efs-fuse (\S+): .*\(efs_rc=(-?\d+)\)', line):
            fails[f'efs-fuse {m[1]} rc={m[2]}'] += 1
        elif m := re.search(r'buf-budget .*', line):
            fails[m[0].strip()] += 1
        elif m := re.search(r'buf-fault drain (held|released)=(\d+)', line):
            fails['buf-fault ' + m[1]] += 1
    failed = {int(m[1]) for a in abandons if (m := re.search(r'ino=(\d+)', a))}
    return {'room_waits': waits, 'lines': dict(fails), 'holds': len(holds), 'max_hold_s': max(holds, default=None),
            'abandons': abandons, 'append_retry_stops': stops,
            'reserves_before_abandon': {i: reserves[i][-4:] for i in failed if i in reserves}}


def run(a):
    sys.path.insert(0, str(Path(a.tree) / 'scripts/evidence/ior'))
    import ior_scaling as H
    if any(k.startswith('EFS_') and k != 'EFS_FUSE_PREFIX' for k in os.environ):
        raise SystemExit('refusing to run with inherited EFS_* variables')
    if a.port_base not in PORTS or a.port_base + 2 not in PORTS:
        raise SystemExit('port base outside 19000..19199')
    busy = H.foreign_procs(a.work)
    if busy:
        raise SystemExit('host not free, nothing started: ' + json.dumps(sorted(busy)))
    rundir = Path(a.out) / f'{a.arm}-{a.attempt}'
    rundir.mkdir(parents=True, exist_ok=False)
    marker = Path(a.out) / f'{a.arm}-{a.attempt}.marker'
    if marker.exists():
        raise SystemExit('stale pulse marker: %s' % marker)
    cell = H.Cell(argparse.Namespace(
        tree=a.tree, work=a.work, mounts=1, port_base=a.port_base, quota='200G', rdma_dev=None, efsd_arg=None,
        start_deadline=60, set_env=[f'EFS_DCACHE_HARD_BYTES={a.hard_mib * MIB}', f'EFS_DCACHE_DRAIN_BYTES={a.drain_mib * MIB}',
                                    'EFS_BUF_BUDGET_TRACE=1'] + (['EFS_DCACHE_TRACE=1'] if a.trace else []) +
                ([f'EFS_FAULT_DRAIN_FILE={marker}'] if a.pulse else [])),
        3, rundir)
    res = {'arm': a.arm, 'attempt': a.attempt, 'commit': (Path(a.tree) / '.commit').read_text().strip(),
           'hard_mib': a.hard_mib, 'drain_mib': a.drain_mib, 'per_shape': a.per_shape, 'pulse': a.pulse,
           'kick': not a.no_kick, 'trace': a.trace, 'port_base': a.port_base, 'start': time.strftime('%Y-%m-%d %H:%M:%S %z'),
           'load_before': open('/proc/loadavg').read().strip(), 'errors': []}
    for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        signal.signal(sig, lambda *_: (_ for _ in ()).throw(KeyboardInterrupt()))
    try:
        cell.start()
        cell.mount()
        d = cell.mnts[0] / 'k170'
        d.mkdir()
        res['writers'] = run_writers(d, rundir, a.per_shape, pulse=a.pulse, marker=marker, kicking=not a.no_kick,
                                     readback=a.readback)
        res['tally'] = tally(res['writers'])
        if a.readback:
            if cell.unmount():
                raise RuntimeError('unmount before the read-back failed')
            cell.mount()  # a fresh client: only what the cluster holds
            res['readback'] = read_back(d, res['writers']['ranks'])
        res['foreign_after'] = sorted(H.foreign_procs(a.work))
    except BaseException as e:
        res['errors'].append(f'{type(e).__name__}: {e}')
    finally:
        for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
            signal.signal(sig, signal.SIG_IGN)
        if marker.exists():
            marker.unlink()
        res['members_alive_at_end'] = [p.poll() is None for p in cell.procs]
        res['unmount_rc'] = cell.unmount()
        for pid in H.pids_with(f'{cell.work}/mnt'):  # ours: its argv names our work tree
            if H.comm(pid) == 'efs-fuse':
                res['errors'].append(f'killed our left-over efs-fuse {pid}')
                os.kill(pid, signal.SIGKILL)
        res['efsd_rc'] = cell.stop()
        res['errors'] += cell.cleanup_errors
        text = ''
        for lg in cell.work.glob('*.log'):
            shutil.copy(lg, rundir / lg.name)
            text += lg.read_text(errors='replace')
        res['client_log'] = client_log(text, {r['ino']: r['shape'] for r in res.get('writers', {}).get('ranks', [])})
        left = [p for p in H.pids_with(str(cell.work)) if p != os.getpid()]
        if left or any(str(cell.work) in l for l in open('/proc/mounts')):
            res['errors'].append(f'work tree kept: processes {left} or a mount remain')
        elif cell.work.exists():
            r = subprocess.run([os.path.expanduser('~/bin/edelete'), '--force', '--delete', str(cell.work)],
                               capture_output=True, text=True, timeout=60)
            if r.returncode:
                res['errors'].append(f'edelete rc={r.returncode}')
        res['end'] = time.strftime('%Y-%m-%d %H:%M:%S %z')
        (rundir / 'result.json').write_text(json.dumps(res, indent=1))
    print(json.dumps({k: res.get(k) for k in ('arm', 'attempt', 'tally', 'client_log', 'readback', 'unmount_rc', 'efsd_rc',
                                               'errors', 'load_before', 'foreign_after')}
                     | {k: res.get('writers', {}).get(k) for k in ('timed_out', 'wall_s', 'pulses', 'kick_errors', 'kicks_stuck')}))


def summarize(out):
    for f in sorted(Path(out).glob('*/result.json'), key=lambda f: json.loads(f.read_text())['start']):
        r = json.loads(f.read_text())
        w, t, lg = r.get('writers', {}), r.get('tally', {}), r.get('client_log', {})
        print(r['arm'], r['attempt'], r['commit'][:9], f"hard={r.get('hard_mib')} drain={r.get('drain_mib')}",
              'pulses', w.get('pulses'), 'timed_out' if w.get('timed_out') else '', 'writers',
              t.get('reported'), 'failed', t.get('failed'), 'short', t.get('short_writes'), 'max_call_s',
              t.get('max_call_s'), 'MiB', (t.get('verified_bytes') or 0) // MIB, 'wall_s', w.get('wall_s'),
              'waits', lg.get('room_waits'), 'holds', lg.get('holds'), 'max_hold_s', lg.get('max_hold_s'),
              'run-errors', r['errors'])


def selftest():
    for pulse in (None, (.05, .05)):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            out = d / 'out'
            out.mkdir()
            w = run_writers(d, out, 2, writes=3, sync_writes=2, limit=60, pulse=pulse, marker=d / 'marker')
            t = tally(w)
            assert t['reported'] == 8 and not t['failed'] and not w['timed_out'] and not (d / 'marker').exists(), (w, t)
            assert not w['kick_errors'] and not w['kicks_stuck'] and (d / 'kick.1').exists() == bool(pulse), w
            assert (d / 'unit.0').stat().st_size == SKEW + 3 * CALL and (d / 'append.1').stat().st_size == 3 * CALL
            assert (d / 'mixed.0').stat().st_size == HEAD + 3 * CALL and (d / 'sync.0').stat().st_size == SKEW + 2 * CALL
    with tempfile.TemporaryDirectory() as d:  # read-back: what the writers were told is what the files hold
        d = Path(d)
        (d / 'out').mkdir()
        w = run_writers(d, d / 'out', 1, writes=2, sync_writes=1, limit=60, readback=True)
        back = read_back(d, w['ranks'])
        assert len(back) == 1 and back[0]['st_size'] == back[0]['accepted'] == 2 * CALL, back
        assert back[0]['first_difference'] is None and not back[0]['zero_runs'], back
        failed = {'rank': 0, 'shape': 'append', 'error': {'accepted_end': CALL + 100}, 'after_error': 'appended'}
        want = expected(failed)
        assert len(want) == CALL + 100 + 4096 and want[CALL:CALL + 100] == stamp(0, 1, 100) and 0 not in want
        (d / 'append.0').write_bytes(want[:CALL + 100] + bytes(5000) + want[CALL + 100:])
        got = read_back(d, [failed])[0]
        assert got['zero_runs'] == [(CALL + 100, 5000)] and got['first_difference'] == CALL + 100, got
    log = client_log('flush-room-wait caller=unit ino=7 passes=3 waited_ms=12 rc=0\n'
                     'flush-room-wait caller=unit ino=7 passes=2 waited_ms=40 rc=0\n'
                     'append-reserve ino=7 seq=1 start=0 end=8 len=8\nappend-abandon ino=7 seq=2 len=8 rc=0 retired=1\n'
                     'write-admission-fail entry=write stage=buffer ino=7 size=1 offset=0 elapsed_ms=1 rc=-12\n'
                     'dcache-flush-fail ino=7 stage=put rc=-2\nefs-fuse fsync: x (efs_rc=-2) ino=7 off=0 len=0\n', {7: 'unit'})
    assert log['room_waits'] == {'unit unit rc=0': {'lines': 2, 'max_passes': 3, 'max_waited_ms': 40}}, log
    assert len(log['abandons']) == 1 and log['reserves_before_abandon'] == {7: ['append-reserve ino=7 seq=1 start=0 end=8 len=8']}, log
    assert log['lines'] == {'write-admission-fail write buffer -12': 1, 'dcache-flush-fail put -2': 1,
                            'efs-fuse fsync rc=-2': 1}, log
    held = client_log('2026-11-28T03:00:59.500Z buf-fault drain held=1\n2026-11-28T03:01:01.000Z buf-fault drain released=1\n', {})
    assert held['holds'] == 1 and held['max_hold_s'] == 1.5 and held['lines'] == {'buf-fault held': 1, 'buf-fault released': 1}, held
    assert client_log('2026-11-28T02:55:08.410Z buf-budget hard=1 drain=2 slab=3\n', {})['lines'] == {'buf-budget hard=1 drain=2 slab=3': 1}
    print('selftest ok')


def main():
    ap = argparse.ArgumentParser()
    sp = ap.add_subparsers(dest='cmd', required=True)
    r = sp.add_parser('run')
    for k in ('tree', 'arm', 'out', 'work'):
        r.add_argument('--' + k, required=True)
    r.add_argument('--attempt', type=int, required=True)
    r.add_argument('--port-base', type=int, required=True)
    r.add_argument('--hard-mib', type=int, required=True)
    r.add_argument('--drain-mib', type=int, required=True)
    r.add_argument('--per-shape', type=int, required=True)
    r.add_argument('--pulse', type=float, nargs=2, metavar=('HOLD_S', 'GAP_S'))
    for k in ('no-kick', 'trace', 'readback'):
        r.add_argument('--' + k, action='store_true')
    sp.add_parser('summarize').add_argument('--out', required=True)
    sp.add_parser('selftest')
    a = ap.parse_args()
    if a.cmd == 'run':
        return run(a)
    return summarize(a.out) if a.cmd == 'summarize' else selftest()


if __name__ == '__main__':
    main()
