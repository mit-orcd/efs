#!/usr/bin/env python3
"""python3 cases.py run <built tree> <out dir> <GiB per member> <cell> <runs>
python3 cases.py report <out dir> [<out dir> ...]
python3 cases.py chunk <copy of a tree> <chunk bytes>

run: one three-member loopback TCP cluster filled as window.py fills it, mounts on member 1, then <runs> runs of one
cell. All times in the results are seconds from t0, the moment all three members answer `efs-mgmt raft-status` after
the restart, unless named otherwise.
  stop2-idle stop2-busy  SIGTERM member 2, wait for its exit, then member 3; down EFS_DOWN_S (10) s; start both
  stop3-idle stop3-busy  the same for members 3, 2 and 1; start all three
  kill3-idle             SIGKILL all three members; start all three
  idle: a new 128 KiB file every EFS_EVERY (0.5) s from t0. busy: from 3 s before the first stop on, so calls run into the stop and
  the outage. Either series ends 20 s after t0 at the earliest and 5 s after the last fence of a recovery that started.
  stop1-load             as stop2-load for member 2 alone (the control: inside the one-member-down promise)
  stop2-load stop3-load  as idle, with LOADERS (8) processes writing, fsync()ing and removing 256 MiB files from 5 s
                         before the first stop until the series ends
  stop-recovering        SIGKILL one member, start it, SIGTERM it 10 s into its fragment pass, start it again
  one                    SIGKILL one member (2 and 3 in turn); files every 0.5 s from t0 until its fence + 5 s, then no
                         file call while `Degraded chunks` is polled until 0. The last EFS_VERIFY (5) runs then SIGKILL
                         the other non-mount member and read those files on a new mount
  bulk                   as one, but what is written from t0 is one file of EFS_BULK_GIB (2) GiB
chunk: rewrite EFS_DEFAULT_CHUNK_SIZE in a COPY of a tree, for a measurement build only (`make clean`, build, then run
window.py on it). The product has no setting for it.
Forced stops: with EFS_FORCE_PARK=packer|raft-host every SIGTERM of a member ends in the daemon's own forced path
(exit 3 at its deadline). <tree>/efsd must then be the fault-hook build (`make tests/faults/efsd`, copied over efsd).
packer is the product's test hook and stops before the PUT-sync barrier; raft-host stops after it and exists only after
`cases.py park <copy of a tree>` (one added line before the host stop's first step, so the Raft host itself runs on
until the deadline; `make tests/faults/efsd` again). Not `conn`: that hook parks every connection that closes.
EFS_EVIDENCE_PORTS=lo-hi is required; stores are deleted with EFS_RUN_RM. Linux, FUSE.
"""
import hashlib, json, os, re, signal, subprocess, sys, threading, time
from pathlib import Path

import restart as r
import window as w

RESTART_CELLS = {'stop2-idle': ([2, 3], signal.SIGTERM), 'stop2-busy': ([2, 3], signal.SIGTERM),
                 'stop3-idle': ([3, 2, 1], signal.SIGTERM), 'stop3-busy': ([3, 2, 1], signal.SIGTERM),
                 'stop1-load': ([2], signal.SIGTERM), 'stop2-load': ([2, 3], signal.SIGTERM),
                 'stop3-load': ([3, 2, 1], signal.SIGTERM),
                 'kill3-idle': ([1, 2, 3], signal.SIGKILL)}
BLOCK, LOADERS, LOAD_FILE = 4 << 20, 8, 256 << 20


def chunk(tree, size):
    """Two edits: the default chunk size, and the client's assertion that it is 128 KiB (its parity buffer reserve is
    chunks times the pipeline depth, so it grows with the chunk). Not a supported build: only what a run reads back and
    what recovery verifies is trusted."""
    assert size & (size - 1) == 0 and 128 << 10 <= size <= 128 << 20
    for name, old, new in (
            ('include/efs/common.h', '#define EFS_DEFAULT_CHUNK_SIZE (128 * 1024)\n',
             '#define EFS_DEFAULT_CHUNK_SIZE (%d)\n' % size),
            ('src/client/bufpool.c', '_Static_assert(EFS_CHUNK_SIZE == 128 * 1024, '
             '"BUF_PARITY_RESERVE assumes 128 KiB chunks: re-derive it");\n', '')):
        p = tree / name
        s = p.read_text()
        assert s.count(old) == 1, 'not the expected line in %s' % name
        p.write_text(s.replace(old, new))


def park(tree):
    """One added line: the test hook that parks a worker, in the Raft host stop phase."""
    p = tree / 'src/server/efsd.c'
    s, old = p.read_text(), '    server_peer_pool_stop(); /* K223'
    assert s.count(old) == 1, 'not the expected line in efsd.c'
    p.write_text(s.replace(old, '    server_shutdown_fault_park("raft-host"); /* measurement build */\n' + old))


def block(seed, n):
    return hashlib.shake_128(('%s bulk %d' % (seed, n)).encode()).digest(BLOCK)


def bulk_write(path, size, seed):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
    for n in range(int(size) // BLOCK):
        data = memoryview(block(seed, n))
        while data:
            data = data[os.write(fd, data):]
    os.fsync(fd)
    os.close(fd)


def bulk_look(path, size, seed):
    try:
        with open(path, 'rb') as f:
            for n in range(size // BLOCK):
                if f.read(BLOCK) != block(seed, n):
                    return 'different in block %d' % n
            return 'equal' if not f.read(1) else 'too long'
    except OSError as e:
        return r.name_of(e)


def load_write(prefix, stopfile):
    """Write, fsync, close and remove 256 MiB files until the stop file exists. Prints one record per file (when it
    began) and, per failed call and per short write(), its name, result and wall-clock start and end."""
    data, files, n = os.urandom(BLOCK), [], 0
    while not os.path.exists(stopfile):
        path, fd, n = '%s-%d' % (prefix, n), None, n + 1
        rec = {'begun': time.time(), 'written': 0, 'bad': []}
        files.append(rec)

        def call(name, f, *args):
            a = time.time()
            try:
                got = f(*args)
            except OSError as e:
                rec['bad'].append([name, r.name_of(e), a, time.time()])
                raise
            if name == 'write' and got != len(args[1]):
                rec['bad'].append([name, 'short %d' % got, a, time.time()])
            return got
        try:
            fd = call('open', os.open, path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
            for _ in range(LOAD_FILE // BLOCK):
                rec['written'] += call('write', os.write, fd, data)
                if os.path.exists(stopfile):
                    break
            call('fsync', os.fsync, fd)
            call('close', os.close, fd)
            fd = None
            call('unlink', os.unlink, path)
        except OSError:
            if fd is not None:
                try:
                    call('close', os.close, fd)
                except OSError:
                    pass
    print(json.dumps(files))


def all_answer(k, c):
    end = time.monotonic() + 180
    while not all(k.mgmt(c.env, 'raft-status', c.ep(i))[0] == 0 for i in (1, 2, 3)):
        assert time.monotonic() < end, 'a member never answered'
        c.check_alive()
        time.sleep(0.05)
    return time.monotonic()


def start(c, victims, quota):
    for i in sorted(victims):  # member 1 is the seed: by its endpoint, before the others join it
        c.start(i, join=None if i == 1 else 1, quota=quota)


def shut(c, i):
    """The ordinary stop. Never SIGKILL: a stop that takes too long is a failed run, not a silent kill."""
    p = c.procs.pop(i)
    s = time.monotonic()
    p.send_signal(signal.SIGTERM)
    try:
        rc = p.wait(timeout=90)
    except subprocess.TimeoutExpired:
        c.procs[i] = p
        raise
    took = round(time.monotonic() - s, 3)
    said = [x for x in w.last_start(c, i).splitlines() if 'shutdown: outcome=' in x or 'stopped clean' in x or
            'stopped UNCLEAN' in x]
    return {'member': i, 'rc': rc, 'seconds': took, 'said': [x[-300:] for x in said]}


def recoveries(c, members, t0_wall):
    out = {}
    for v in members:
        text = w.last_start(c, v)
        x = w.recovery(text)
        x['started'] = 'recovery: started after an unclean stop' in text
        x['phases'] = {p: round(t - t0_wall, 3) for p, t in x['phases'].items()}
        if 'fence' in x:
            x['fence'] = round(x['fence'] - t0_wall, 3)
        out[v] = x
    return out


def restart_run(k, c, a, worker, cell, down_s, quota, res):
    victims, sig = RESTART_CELLS[cell]
    busy = cell.endswith('busy')
    loadstop, loaders = c.dir / ('loadstop-%d' % res['n']), []
    if cell.endswith('load'):
        loaders = [subprocess.Popen([sys.executable, __file__, 'loadwrite', str(a.path / ('load%d-%d' % (res['n'], i))),
                                     str(loadstop)], stdout=subprocess.PIPE, text=True) for i in range(LOADERS)]
        time.sleep(5)  # the load runs before the first stop
    stopfile = c.dir / ('stop-%d' % res['n'])
    base = time.monotonic()
    if busy:
        worker.send('series', base, str(stopfile), 0)
        time.sleep(3)  # files before the first stop
    first = time.monotonic()
    if sig == signal.SIGTERM:
        res['stops'] = [shut(c, i) for i in victims]
    else:
        for i in victims:
            c.stop(i, sig)
    down = time.monotonic()
    time.sleep(down_s)  # the length of the outage, from the last exit
    restart = time.monotonic()
    start(c, victims, quota)
    t0 = all_answer(k, c)
    if not busy:
        base = t0
        worker.send('series', base, str(stopfile), 0)
    t0_wall = time.time() - (time.monotonic() - t0)
    res.update(first_stop=round(first - t0, 3), all_down=round(down - t0, 3), restart=round(restart - t0, 3),
               t0_wall=t0_wall)
    while True:
        rec = recoveries(c, victims, t0_wall)
        fences = [x['fence'] for x in rec.values() if 'fence' in x]
        now = time.monotonic() - t0
        if now >= max([20.0] + [f + 5 for f in fences]) and all('fence' in x for x in rec.values() if x['started']):
            break
        assert now < 3600, 'no fence after an hour'
        c.check_alive()
        time.sleep(0.5)
    stopfile.touch()
    got = worker.answer()
    res['recovery'] = recoveries(c, victims, t0_wall)
    assert not got['stuck'], ('calls still blocked after 120 s', got['stuck'])
    if loaders:
        loadstop.touch()
        res['load'] = [json.loads(p.communicate(timeout=300)[0]) for p in loaders]
        for x in (x for files in res['load'] for x in files):
            x['begun'] = round(x['begun'] - t0_wall, 3)
            x['bad'] = [[a, b, round(c_ - t0_wall, 3), round(d - t0_wall, 3)] for a, b, c_, d in x['bad']]
    recs, off = got['files'], t0 - base
    for x in recs:
        for call in x['calls']:
            call[3] = [round(call[3][0] - off, 3), round(call[3][1] - off, 3)]
    other = k.Mount(c, 1, 'mntc%d' % res['n'])
    seed = res['seed']
    for x in recs:
        x['failed'] = r.failed(x)
        x['stored'] = r.look(other.path / x['name'], r.content(seed, x['name']))
    worker.send('retry', base)
    retried = worker.answer()
    for x in recs:
        if x['failed']:
            x.update(retried.get(x['name'], {}))
            x['stored_after_retry'] = r.look(other.path / x['name'], r.content(seed, x['name']))
    for x in recs:
        try:
            os.unlink(other.path / x['name'])
        except FileNotFoundError:
            pass
    for p in other.path.glob('load%d-*' % res['n']):
        p.unlink()
    other.close()
    res['records'] = recs
    w.settle(k, c, [v for v in victims if res['recovery'][v]['started']])


def recovering_run(k, c, down_s, quota, res):
    """Is an ordinary stop of a member that is still recovering clean?"""
    victim = 2 + (res['n'] - 1) % 2
    res['victim'] = victim
    c.stop(victim, signal.SIGKILL)
    time.sleep(down_s)
    start(c, [victim], quota)
    end = time.monotonic() + 120
    while 'recovery: phase fragments' not in w.last_start(c, victim):
        assert time.monotonic() < end, 'no fragment pass'
        time.sleep(0.2)
    time.sleep(10)  # into the walk
    assert 'fence cleared' not in w.last_start(c, victim), 'recovery had already finished'
    res['stops'] = [shut(c, victim)]
    time.sleep(down_s)
    restart = time.monotonic()
    start(c, [victim], quota)
    t0 = all_answer(k, c)
    t0_wall = time.time() - (time.monotonic() - t0)
    res.update(restart=round(restart - t0, 3), t0_wall=t0_wall)
    while True:
        rec = recoveries(c, [victim], t0_wall)
        if 'fence' in rec[victim] or (not rec[victim]['started'] and time.monotonic() > t0 + 20):
            break
        assert time.monotonic() - t0 < 3600, 'no fence after an hour'
        c.check_alive()
        time.sleep(0.5)
    res['recovery'] = rec
    w.settle(k, c, [victim] if rec[victim]['started'] else [])


def one_run(k, c, a, worker, bulk, verify, down_s, quota, res):
    victim = 2 + (res['n'] - 1) % 2
    res['victim'] = victim
    c.stop(victim, signal.SIGKILL)
    time.sleep(down_s)
    restart = time.monotonic()
    start(c, [victim], quota)
    t0 = all_answer(k, c)
    t0_wall = time.time() - (time.monotonic() - t0)
    res.update(restart=round(restart - t0, 3), t0_wall=t0_wall)
    polls, done = [], threading.Event()

    def poll():
        while not done.is_set():
            d = w.degraded(k, c)
            polls.append([round(time.monotonic() - t0, 3)] + (d or [None, None, None, None]))
            done.wait(0.5)

    watch = threading.Thread(target=poll, daemon=True)
    watch.start()
    stopfile = c.dir / ('stop-%d' % res['n'])
    bulk_gib = int(os.environ.get('EFS_BULK_GIB', '2'))
    name = 'bulk%d' % res['n']
    try:
        if bulk:
            writer = subprocess.Popen([sys.executable, __file__, 'bulkwrite', str(a.path / name),
                                       str(bulk_gib << 30), res['seed']])
            assert writer.wait(timeout=1800) == 0, 'the bulk writer failed'
            res['written_by'] = round(time.monotonic() - t0, 3)
        else:
            worker.send('series', t0, str(stopfile), 0)
        while 'fence' not in recoveries(c, [victim], t0_wall)[victim]:
            assert time.monotonic() - t0 < 3600, 'no fence after an hour'
            c.check_alive()
            time.sleep(0.5)
        fence = recoveries(c, [victim], t0_wall)[victim]['fence']
        if not bulk:
            time.sleep(max(0.0, t0 + fence + 5 - time.monotonic()))  # files after the fence
            stopfile.touch()
            got = worker.answer()
            assert not got['stuck'], ('calls still blocked after 120 s', got['stuck'])
            res['records'] = got['files']
            res['written_by'] = round(time.monotonic() - t0, 3)
        end = time.monotonic() + 900
        while not (len(polls) >= 10 and all(p[1] == 0 for p in polls[-10:]) and polls[-10][0] > fence):
            assert time.monotonic() < end, ('still degraded', polls[-3:])
            time.sleep(0.5)
    finally:
        done.set()
        watch.join(60)
        res['polls'] = polls
    res['recovery'] = recoveries(c, [victim], t0_wall)
    seed = res['seed']
    names = [name] if bulk else [x['name'] for x in res['records']]
    if not bulk:
        for x in res['records']:
            x['failed'] = r.failed(x)
    back = [victim]
    if verify:
        other = 5 - victim
        c.stop(other, signal.SIGKILL)
        fresh = k.Mount(c, 1, 'mntv%d' % res['n'])
        res['read_with_other_down'] = [bulk_look(fresh.path / n, bulk_gib << 30, seed) if bulk else
                                       r.look(fresh.path / n, r.content(seed, n)) for n in names]
        res['other_killed'] = other
        fresh.close()
        start(c, [other], quota)
        all_answer(k, c)
        back.append(other)
    w.settle(k, c, back)
    for n in names:
        os.unlink(a.path / n)
    w.settle(k, c, back)


def run(k, tree, out, env, gib, cell, runs):
    assert cell in RESTART_CELLS or cell in ('one', 'bulk', 'stop-recovering')
    quota = '%dG' % (2 * gib + (32 if cell.endswith('load') else 8))  # removed load files are reclaimed late
    down_s = float(os.environ.get('EFS_DOWN_S', '10'))
    result = {'gib_per_member': gib, 'cell': cell, 'runs': []}
    save = lambda: (out / 'result.json').write_text(json.dumps(result, indent=1))
    work, c = w.cluster(k, tree, env, quota)
    try:
        a = k.Mount(c, 1, 'mnta')
        began = time.monotonic()
        w.fill_cluster(a.path, gib)
        result.update(fill_s=round(time.monotonic() - began, 1),
                      stores={i: w.store_size(c.dir / ('n%d' % i)) for i in (1, 2, 3)})
        print('filled', result['fill_s'], 's', result['stores'], flush=True)
        save()
        seed = os.urandom(8).hex()
        worker = w.Worker(a.path, seed, w.SMALL)
        try:
            for n in range(1, runs + 1):
                res = {'n': n, 'verdict': 'NOTRUN', 'seed': seed if cell != 'bulk' else '%s-%d' % (seed, n)}
                result['runs'].append(res)
                # file names repeat from run to run; every run removes its files
                try:
                    if cell in RESTART_CELLS:
                        restart_run(k, c, a, worker, cell, down_s, quota, res)
                    elif cell == 'stop-recovering':
                        recovering_run(k, c, down_s, quota, res)
                    else:
                        verify = n > runs - int(os.environ.get('EFS_VERIFY', '5'))
                        one_run(k, c, a, worker, cell == 'bulk', verify, down_s, quota, res)
                    res['verdict'] = 'RUN'
                except Exception as e:
                    res['error'] = repr(e)[-3000:]
                save()
                print(line(cell, res), flush=True)
                if res['verdict'] != 'RUN':
                    break  # the cluster's state is unknown; keep its logs
        finally:
            worker.close()
    finally:
        w.finish(c, work, out)
    print('DONE', sum(x['verdict'] == 'RUN' for x in result['runs']), 'of', runs, 'runs completed', flush=True)


def after_t0(rec):
    return rec['calls'][0][3][0] >= 0


def first_bad(rec):
    return next(c for c in rec['calls'] if c[1] != 'ok' or (c[0] == 'write' and c[2] != w.SMALL))


def line(cell, res):
    head = 'run %d %s' % (res['n'], res['verdict'])
    if res['verdict'] != 'RUN':
        return head + ' ' + res.get('error', '')[:600]
    if cell in RESTART_CELLS:
        recs = res['records']
        bad = [x for x in recs if x['failed'] and after_t0(x)]
        return '%s stops %s recovery started %s fences %s files %d failed after t0 %d %s last %s before t0 %d' % (
            head, [(s['rc'], s['seconds']) for s in res.get('stops', [])],
            [v for v, x in res['recovery'].items() if x['started']],
            sorted(x['fence'] for x in res['recovery'].values() if 'fence' in x), len(recs), len(bad),
            sorted({'%s %s' % tuple(first_bad(x)[:2]) for x in bad}),
            max((first_bad(x)[3][1] for x in bad), default=None),
            sum(x['failed'] and not after_t0(x) for x in recs))
    if cell == 'stop-recovering':
        v = list(res['recovery'].values())[0]
        return '%s victim %d stop rc %s %s; next start: recovery %s verified_ms %s' % (
            head, res['victim'], res['stops'][0]['rc'], res['stops'][0]['said'], v['started'], v.get('verified_ms'))
    s = degraded_summary(res)
    return '%s victim %d fence %s peak %s zero %.2f s after fence rebuilt/retired/failures %s failed %d read %s' % (
        head, res['victim'], s['fence'], s['peak'], s['zero_after_fence'], s['counters'],
        sum(x['failed'] for x in res.get('records', [])), sorted(set(res.get('read_with_other_down', []))))


def degraded_summary(res):
    """From the polls of one `one` or `bulk` run."""
    rec = res['recovery']  # member keys are strings once read back from JSON
    fence = (rec.get(res['victim']) or rec[str(res['victim'])])['fence']
    seen = [p for p in res['polls'] if p[1] is not None]
    high = [i for i, p in enumerate(seen) if p[1]]
    zero = next((p[0] for p in seen[high[-1] + 1:] if p[1] == 0), None) if high else None
    before = [p[1] for p in seen if p[0] <= fence]
    return {'fence': fence, 'peak': max((p[1] for p in seen), default=None),
            'at_fence': before[-1] if before else None,
            'first_nonzero': seen[high[0]][0] if high else None,
            'drops_before_fence': sum(b < a for a, b in zip(before, before[1:])),
            'zero_after_fence': round(zero - fence, 3) if zero is not None else 0.0,
            'counters': tuple(seen[-1][i] - seen[0][i] for i in (2, 3, 4))}


def span(xs):
    return w.span(xs)


def against_fence(pairs):
    """pairs: (a run's records, a fence time). Counts of fsync() calls: returned 0 before the fence, began after it and
    failed, ran across it and returned 0, ran across it and failed."""
    n = [0, 0, 0, 0]
    for records, f in pairs:
        for x in records:
            call = next((c for c in x['calls'] if c[0] == 'fsync'), None)
            if not call:
                continue
            ok, begin, end = call[1] == 'ok', call[3][0], call[3][1]
            n[0] += ok and end < f
            n[1] += not ok and begin > f
            n[2] += ok and begin <= f <= end
            n[3] += not ok and begin <= f <= end
    return tuple(n)


def report_load(runs):
    loads = [y for y in runs if y.get('load')]
    if not loads:
        return
    files = [(y, x) for y in loads for writer in y['load'] for x in writer]
    print('  load writers: MiB written per run %s; files %d (%d begun from t0 on)' %
          (span([sum(x['written'] for writer in y['load'] for x in writer) / (1 << 20) for y in loads]), len(files),
           sum(x['begun'] >= 0 for _, x in files)))
    for label, late in (('begun before t0', False), ('begun from t0 on', True)):
        kinds = {}
        for _, x in files:
            for name, got, a, b in x['bad']:
                if (a >= 0) == late:
                    kinds.setdefault('%s %s' % (name, got.split()[0]), []).append((a, b))
        for key, at in sorted(kinds.items()):
            print('  calls %s: %s: %d; began %s; returned %s; took %s' %
                  (label, key, len(at), span([a for a, _ in at]), span([b for _, b in at]),
                   span([b - a for a, b in at])))
        if not kinds:
            print('  calls %s: none failed or short' % label)
    print('  runs with a failed load call: %d of %d; files with one: %d' %
          (sum(any(x['bad'] for writer in y['load'] for x in writer) for y in loads), len(loads),
           sum(bool(x['bad']) for _, x in files)))


def report_recovering(runs):
    stops = [x['stops'][0] for x in runs]
    print('  stops during recovery: exit codes %s, seconds %s; lines %s' %
          (sorted({x['rc'] for x in stops}), span([x['seconds'] for x in stops]),
           sorted({t.split('stopped ')[1].split(' durable')[0] for x in stops for t in x['said'] if 'stopped ' in t})))
    rec = [v for x in runs for v in x['recovery'].values()]
    print('  the next start ran a recovery in %d of %d; `verified` s %s' %
          (sum(v['started'] for v in rec), len(rec), span([v['verified_ms'] / 1000 for v in rec if v['started']])))


def report_restart(runs):
    n = len(runs)
    stops = [s for x in runs for s in x.get('stops', [])]
    if stops:
        print('  stops: %d; exit codes %s; seconds %s' % (len(stops), sorted({s['rc'] for s in stops}),
                                                          span([s['seconds'] for s in stops])))
        words = sorted({' '.join(p for p in t.split() if p.split('=')[0] in ('outcome', 'rc', 'put_sync'))
                        for s in stops for t in s['said'] if 'shutdown: outcome=' in t})
        print('  exit lines: %s; roots stopped clean: %d of %d stops' %
              (words, sum(any('stopped clean' in t for t in s['said']) for s in stops), len(stops)))
    rec = [v for x in runs for v in x['recovery'].values()]
    started = [v for v in rec if v['started']]
    print('  restarted members that started a recovery: %d of %d; `verified` s %s' %
          (len(started), len(rec), span([v['verified_ms'] / 1000 for v in started if 'verified_ms' in v])))
    print('  restart to "all answer", s: %s' % span([-x['restart'] for x in runs]))
    fences = [sorted(v['fence'] for v in x['recovery'].values() if 'fence' in v) for x in runs]
    for i, label in enumerate(('first', 'second', 'third')):
        got = [f[i] for f in fences if len(f) > i]
        if got:
            print('  %s fence cleared: %s (%d runs)' % (label, span(got), len(got)))
    after = [[x for x in y['records'] if after_t0(x)] for y in runs]
    bad = [[x for x in y if x['failed']] for y in after]
    print('  files started from t0 on: %d, failed %d, in %d of %d runs; kinds %s' %
          (sum(map(len, after)), sum(map(len, bad)), sum(bool(y) for y in bad), n,
           sorted({'%s %s' % tuple(first_bad(x)[:2]) for y in bad for x in y})))
    print('  last such failed call returned: %s' % span([max(first_bad(x)[3][1] for x in y) for y in bad if y]))
    print('  first file from t0 with every call ok, its close returned: %s' %
          span([min((x['calls'][-1][3][1] for x in y if not x['failed']), default=None) for y in after]))
    if any(len(f) > 1 for f in fences):
        for i, label in ((1, 'second minus first'), (2, 'third minus second')):
            got = [f[i] - f[i - 1] for f in fences if len(f) > i]
            if got:
                print('  fence spread, %s: %s; runs above 0.1 s: %d' % (label, span(got), sum(x > 0.1 for x in got)))
        for i, label in ((0, 'first'), (1, 'second'), (2, 'third')):
            pairs = [(y, f[i]) for y, f in zip(after, fences) if len(f) > i]
            if not pairs:
                continue
            c = against_fence(pairs)
            print('  against the %s fence: fsync() returned 0 before it %d; fsync() began after it and failed %d; '
                  'running across it: returned 0 %d, failed %d' % ((label,) + c))
    early = [x for y in runs for x in y['records'] if not after_t0(x)]
    if early:
        failed = [x for x in early if x['failed']]
        print('  files started before t0 (busy): %d, failed %d; kinds %s; last such call returned %s' %
              (len(early), len(failed), sorted({'%s %s' % tuple(first_bad(x)[:2]) for x in failed}),
               span([first_bad(x)[3][1] for x in failed])))
    every = [x for y in runs for x in y['records']]
    print('  longest single call s: %.3f; files with every call ok that read back different: %d' %
          (max(c[3][1] - c[3][0] for x in every for c in x['calls']),
           sum(not x['failed'] and x['stored'] != 'equal' for x in every)))
    retry = {}
    for x in every:
        if x['failed']:
            key = '%s, content %s' % (x.get('retry_fsync', ['no descriptor'])[0], x['stored_after_retry'][:60])
            retry[key] = retry.get(key, 0) + 1
    if retry:
        print('  failed files, fsync() retried at the end of the run: %s' % retry)


def mount_causes(d, runs):
    """Per run, from the writing mount's log: stripes a PUT acknowledged with a member left out, and stripes an fsync()
    marked degraded (both counting the client's `N more` lines)."""
    logs = sorted((d / 'logs').glob('*-mnta.log'))
    if len(logs) != 1:
        return None
    lines, at = [], None
    for x in logs[0].read_text(errors='replace').splitlines():
        at = w.stamp(x) if w.TS.search(x) else at
        lines.append((at, x))
    out = []
    for y in runs:
        mine = [x for t, x in lines if t and y['t0_wall'] - 0.001 <= t <= y['t0_wall'] + y['polls'][-1][0]]
        count = []
        for one, more in (('degraded acknowledgement', r'(\d+) more degraded acknowledgements'),
                          ('marked degraded for rebuild', r'(\d+) more stripes marked degraded')):
            extra = sum(int(m.group(1)) for m in (re.search(more, x) for x in mine) if m)
            plain = sum(one in x and not re.search(more, x) for x in mine)
            count.append(plain + extra)
        out.append(tuple(count))
    return out


def report_degraded(runs, d):
    s = [degraded_summary(x) for x in runs]
    files = [x for y in runs for x in y.get('records', [])]
    if files:
        early = sum(x['calls'][0][3][0] < v['fence'] for y, v in zip(runs, s) for x in y['records'])
        print('  files: %d (%d started before the fence), failed %d' %
              (len(files), early, sum(x['failed'] for x in files)))
    print('  restart to "all answer", s: %s' % span([-x['restart'] for x in runs]))
    for key, label in (('fence', 'fence cleared'), ('written_by', 'writes finished'),
                       ('first_nonzero', 'first poll with a degraded chunk'), ('peak', 'highest degraded count'),
                       ('at_fence', 'degraded count at the last poll before the fence'),
                       ('drops_before_fence', 'polls before the fence with a lower count than the one before'),
                       ('zero_after_fence', 'count back to 0, s after the fence')):
        print('  %s: %s' % (label, span([x.get(key) if key == 'written_by' else v[key]
                                         for x, v in zip(runs, s)])))
    print('  count 0 reached after the fence: rebuilt per second %s' %
          span([v['counters'][0] / v['zero_after_fence'] for v in s if v['zero_after_fence'] > 0]))
    print('  rebuilt / retired / failures over the run: %s' % sorted({v['counters'] for v in s}))
    rec = [v for x in runs for v in x['recovery'].values()]
    print('  recovery of the killed member, `verified` s: %s; fragments checked %s' %
          (span([v['verified_ms'] / 1000 for v in rec]), span([v['checked'] for v in rec])))
    causes = mount_causes(d, runs)
    if causes:
        print('  stripes a PUT acknowledged with the member left out: %s; stripes an fsync() marked (those included): %s' %
              (span([a for a, _ in causes]), span([b for _, b in causes])))
    reads = [v for y in runs for v in y.get('read_with_other_down', [])]
    if reads:
        print('  read with the other member killed: %d runs, %d files, results %s' %
              (sum('read_with_other_down' in y for y in runs), len(reads), sorted(set(reads))))


def report(d):
    result = json.loads((d / 'result.json').read_text())
    runs = [x for x in result['runs'] if x['verdict'] == 'RUN']
    print('## %s: cell %s, %d of %d runs completed; stores %s' %
          (d.name, result['cell'], len(runs), len(result['runs']), result.get('stores')))
    for x in result['runs']:
        if x['verdict'] != 'RUN':
            print('NOTRUN run', x['n'], x.get('error', '')[:600])
    if not runs:
        return
    if result['cell'] in RESTART_CELLS:
        report_restart(runs)
        report_load(runs)
    elif result['cell'] == 'stop-recovering':
        report_recovering(runs)
    else:
        report_degraded(runs, d)


def selftest():
    res = {'victim': 2, 'recovery': {'2': {'fence': 10.0}},
           'polls': [[0, 0, 0, 0, 0], [1, 3, 0, 0, 0], [5, 7, 0, 0, 0], [9.9, 7, 0, 0, 0], [10.5, 4, 3, 0, 0],
                     [12.0, 0, 7, 0, 0]]}
    s = degraded_summary(res)
    assert s['peak'] == 7 and s['at_fence'] == 7 and s['zero_after_fence'] == 2.0 and s['counters'] == (7, 0, 0)
    assert s['first_nonzero'] == 1 and s['drops_before_fence'] == 0
    rec = {'failed': True, 'calls': [['open', 'ok', None, [-1.0, -0.9]], ['write', 'ok', w.SMALL, [-0.9, -0.8]],
                                     ['fsync', 'EIO', None, [-0.8, 2.0]]]}
    assert not after_t0(rec) and first_bad(rec)[:2] == ['fsync', 'EIO']
    two = [{'calls': [['fsync', 'ok', None, [1.0, 2.0]]]}, {'calls': [['fsync', 'EIO', None, [4.0, 5.0]]]},
           {'calls': [['fsync', 'EIO', None, [2.9, 3.1]]]}, {'calls': [['open', 'EIO', None, [0, 1]]]}]
    assert against_fence([(two, 3.0)]) == (1, 1, 0, 1)


def main():
    mode, args = sys.argv[1], sys.argv[2:]
    if mode == 'bulkwrite':
        return bulk_write(*args)
    if mode == 'loadwrite':
        return load_write(*args)
    r.SIZE = w.SMALL
    selftest()
    if mode == 'chunk':
        return chunk(Path(args[0]).resolve(), int(args[1]))
    if mode == 'park':
        return park(Path(args[0]).resolve())
    if mode == 'report':
        for a in args:
            report(Path(a))
        return
    tree, out = Path(args[0]).resolve(), Path(args[1]).resolve()
    assert mode == 'run' and 'EFS_EVIDENCE_PORTS' in os.environ
    sys.path.insert(0, str(tree / 'tests'))
    import k33_daemons as k
    k.EFSD = tree / 'efsd'  # the product daemon, not the tests' fault-hook build
    assert k.fuse_ok(), 'FUSE unavailable'
    out.mkdir(parents=True)
    env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
    env['EFS_TRANSPORT'] = 'tcp'
    if os.environ.get('EFS_FORCE_PARK'):
        env['EFS_FAULT_SHUTDOWN_PARK'] = os.environ['EFS_FORCE_PARK']
    run(k, tree, out, env, int(args[2]), args[3], int(args[4]))


if __name__ == '__main__':
    main()
