#!/usr/bin/env python3
"""K190: many multi-chunk files dirty on one mount, then one sync step. Run for each tree.

many_files.py --self-check    the reader's rules on hand-made reads, no cluster
many_files.py CASE...   CASE = MODE:FILES, e.g. fsync:64 stop:1024. Run from the root of a built, unpatched tree
(make efsd efs-fuse efs-mgmt); the release efsd is used. Three members on one host, TCP, one cluster per call, a fresh
writer mount per case. 16 threads write K190_CHUNKS (3) chunks of 128 KiB into their own new files, one pwrite() per
chunk (K190_ONE_WRITE=1: one pwrite() per file, which makes the file's records one publication unit on every tree),
every file stays open (the writer mount's three dcache budgets are 1 GiB; K190_DEFAULT_CACHE=1 leaves them at their
defaults), then:

fsync   one thread fsync()s the files in order, then they are closed.
pfsync  16 threads fsync() them, then they are closed.
close   one thread close()s the files in order, with no fsync().
stop    SIGTERM to efs-fuse with every file open: the unmount drain publishes what is unpublished.

Then a fresh mount on another member reads every file back.

K190_READERS=N (stop cases): a mount on another member is up before the first write() and N threads, each over its own share
of the files, loop open(), fstat(), pread() to the end, fstat(), close() until the writer's efs-fuse has gone, then
once more. The first pass ends before the writing starts. A second line per case counts the reads by what they showed (see judge), the errnos and the longest time per
call, and how far apart the files were first seen whole. With EFS_RAFT_OBS=1 it also prints the members' last
publication-unit counters (read 6 s after the case). The reader samples: a state shorter than one of its passes can be missed. K190_LOGS=DIR keeps
the members' logs and the writer mount's log of each case there.

One line per case: write phase and sync step wall seconds, per-call times, errno counts, read-back counts, the writer
mount's report lines, and from the members' logs of the case: REPORTs of 256 records or more ("report-split nrec="),
their sizes, the mount's REPORTs whose 8 s send budget expired ("outcome not known": it then asks for the receipt, 8 s
more) and what that lookup said, the logged REPORT times and those of 8 s or more (the client's sync budget), and for the four largest
REPORTs of 256 records or more their record count, total ms and ms in the transaction sets (units_us). A member logs
those times only for a REPORT of 100 ms or more.
"""
import collections, errno, faulthandler, hashlib, os, re, resource, shutil, signal, subprocess, sys, tempfile
import threading, time
from pathlib import Path

sys.path.insert(0, str(Path.cwd() / 'tests'))
import k33_daemons  # noqa: E402
from k33_daemons import Cluster, Mount, SLOW, fuse_ok  # noqa: E402

k33_daemons.EFSD = k33_daemons.root / 'efsd'
CHUNK = 128 * 1024
CHUNKS = int(os.environ.get('K190_CHUNKS', '3'))
ONE = os.environ.get('K190_ONE_WRITE') == '1'
THREADS = 16


def stats(v):
    v = sorted(v)
    return f'{len(v)}/{v[len(v) // 2]:.1f}/{v[-1]:.1f}' if v else '0/-/-'


def content(name):
    return hashlib.shake_256(name.encode()).digest(CHUNKS * CHUNK)


def each(items, threads, fn, errors, limit):
    """fn(item) on every item from `threads` threads; returns each call's ms. OSErrors are counted, not raised."""
    ms, queue, mu = [], collections.deque(items), threading.Lock()

    def work():
        while True:
            with mu:
                if not queue:
                    return
                item = queue.popleft()
            began = time.monotonic()
            try:
                fn(item)
            except OSError as e:
                errors[errno.errorcode.get(e.errno, str(e.errno))] += 1
            ms.append((time.monotonic() - began) * 1000.0)

    pool = [threading.Thread(target=work, daemon=True) for _ in range(threads)]
    for t in pool:
        t.start()
    end = time.monotonic() + limit
    for t in pool:
        t.join(max(0.0, end - time.monotonic()))
    assert not any(t.is_alive() for t in pool), f'a call did not return in {limit:.0f} s'
    return ms


def judge(data, before, after, want, longest):
    """What one read of a new file showed. data: all bytes to end of file; before, after: st_size around the read;
    longest: the longest this thread saw the file before. A file written by one pwrite() has two states: empty, whole."""
    found = []
    if len(data) < before:
        found.append('size_over_missing')
    if len(data) > after:
        found.append('bytes_over_size')
    if data != want[:len(data)]:
        bad = [data[i:i + 4096] for i in range(0, len(data), 4096) if data[i:i + 4096] != want[i:i + 4096]]
        found.append('zeros_under_size' if bad and not any(any(b) for b in bad) else 'wrong_bytes')
    elif 0 < len(data) < len(want):
        found.append('part')
    if len(data) < longest:
        found.append('went_back')
    return found or ['whole' if data else 'empty']


def self_check():
    want = bytes(range(1, 256)) * 65
    n = len(want)
    assert judge(b'', 0, 0, want, 0) == ['empty'] and judge(want, 0, n, want, 0) == ['whole']
    assert judge(want[:4096], 4096, 4096, want, 0) == ['part']
    assert judge(b'', n, n, want, 0) == ['size_over_missing']
    assert judge(want, 0, 0, want, 0) == ['bytes_over_size']
    assert judge(want[:4096] + bytes(n - 4096), n, n, want, 0) == ['zeros_under_size']
    assert judge(want[:4096] + b'x' * (n - 4096), n, n, want, 0) == ['wrong_bytes']
    assert judge(b'', 0, 0, want, n) == ['went_back']
    print('self-check PASS')


def reader_thread(root, names, wants, done, out):
    """One thread's share. out: counts, errnos, longest ms per call, first time each file was seen whole."""
    longest, last = dict.fromkeys(names, 0), False

    def timed(what, f, *a):
        began = time.monotonic()
        try:
            return f(*a)
        finally:
            ms = (time.monotonic() - began) * 1000.0
            out['ms'][what] = max(out['ms'].get(what, 0.0), ms)
    while True:
        began = time.monotonic()
        for n in names:
            what = 'open'
            try:
                fd = timed(what, os.open, root / n, os.O_RDONLY)
                try:
                    what = 'fstat'
                    before = timed(what, os.fstat, fd).st_size
                    what, data = 'pread', b''
                    while True:
                        part = timed(what, os.pread, fd, len(wants[n]) + 4096 - len(data), len(data))
                        data += part
                        if not part or len(data) > len(wants[n]):
                            break
                    what = 'fstat'
                    after = timed(what, os.fstat, fd).st_size
                finally:
                    os.close(fd)
            except OSError as e:
                out['errnos'][f'{what}:{errno.errorcode.get(e.errno, str(e.errno))}'] += 1
                continue
            found = judge(data, before, after, wants[n], longest[n])
            out['counts'].update(found)
            if found != ['whole'] and found != ['empty'] and len(out['examples']) < 5:
                out['examples'].append((n, found, len(data), before, after, round(time.time(), 3)))
            longest[n] = max(longest[n], len(data))
            if data == wants[n]:
                out['first_whole'].setdefault(n, time.monotonic())
        out['passes_ms'].append((time.monotonic() - began) * 1000.0)
        if last:
            return
        last = done.is_set()


def case(c, env, run, mode, files):
    name = f'{mode}-{files}-{run}'
    budget = {k: str(1 << 30) for k in ('EFS_DCACHE_BYTES', 'EFS_DCACHE_HARD_BYTES', 'EFS_DCACHE_DRAIN_BYTES')}
    if os.environ.get('K190_DEFAULT_CACHE') == '1':
        budget = {}
    hold = int(os.environ.get('K190_HOLD_MS', '0')) if mode == 'stop' else 0
    slow = int(os.environ.get('K190_SLOW_MS', '0')) if mode == 'stop' else 0
    fail_sync = int(os.environ.get('K190_FAIL_SYNC', '1'))
    if hold or slow:  # K190 piece C: fullwait-client, whose first background whole-set REPORT keeps the dirty files for
        # hold ms and whose synchronous whole-set REPORTs take slow ms for each record
        hookf = c.dir / f'{name}.hold'
        hookf.write_text(f'{hold} {fail_sync if hold else 0} {slow}\n')
        budget['EFS_FAULT_REPORT_HOLD'] = str(hookf)
        import k33_daemons
        plain = k33_daemons.FUSE
        k33_daemons.FUSE = k33_daemons.root / 'tests/faults/fullwait-client'
    try:
        m = Mount(c, 1, f'{name}-w', env=dict(env, **budget))  # the files stay cached: write() does not wait for room
    finally:
        if hold or slow:
            k33_daemons.FUSE = plain
    marks = [len(c.log(i)) for i in (1, 2, 3)]
    names = [f'{name}-{i}' for i in range(files)]
    fds, errors, exit_status, calls = {}, collections.Counter(), None, []
    nread = int(os.environ.get('K190_READERS', '0')) if mode == 'stop' else 0
    watch, threads, outs, done = None, [], [], threading.Event()
    try:
        for n in names:
            fds[n] = os.open(m.path / n, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)

        def write(n):
            data = content(n)
            step = len(data) if ONE else CHUNK
            for at in range(0, len(data), step):
                assert os.pwrite(fds[n], data[at:at + step], at) == step, 'short write'

        if nread:  # before the first write(): a background REPORT publishes files long before the stop
            watch = Mount(c, 2, f'{name}-watch', env=env)
            wants = {n: content(n) for n in names}
            for i in range(nread):
                outs.append(dict(counts=collections.Counter(), errnos=collections.Counter(), ms={}, first_whole={},
                                 passes_ms=[], examples=[]))
                threads.append(threading.Thread(target=reader_thread, daemon=True,
                                                args=(watch.path, names[i::nread], wants, done, outs[-1])))
                threads[-1].start()
            end = time.monotonic() + 60 * SLOW
            while not all(o['passes_ms'] for o in outs):  # every file read once while empty
                assert time.monotonic() < end, 'the first pass of the readers did not end'
                time.sleep(0.01)
        began = time.monotonic()
        writes = each(names, THREADS, write, errors, 150 * SLOW)
        write_s = time.monotonic() - began
        began = time.monotonic()
        if mode in ('fsync', 'pfsync'):
            calls = each(names, 1 if mode == 'fsync' else THREADS, lambda n: os.fsync(fds[n]), errors, 150 * SLOW)
        elif mode == 'close':
            calls = each(names, 1, lambda n: os.close(fds.pop(n)), errors, 150 * SLOW)
        else:
            assert mode == 'stop', mode
            if hold:  # metadata operations until the op-count threshold sends a background REPORT, which takes the files
                end = time.monotonic() + 60 * SLOW
                while 'fault-report-hold' not in m.text() and time.monotonic() < end:
                    for k in range(512):
                        os.chmod(m.path / names[0], 0o644 + (k & 1))
                if 'fault-report-hold' not in m.text():
                    # The precondition, not a result: the forced hold never took the files, so nothing was tested.
                    print('NOTRUN: no background REPORT took the files within %d s (the hold precondition)' % (60 * SLOW), flush=True)
                    sys.exit(0)
            m.p.send_signal(signal.SIGTERM)
            try:
                exit_status = m.p.wait(timeout=90 * SLOW)
            except subprocess.TimeoutExpired:
                exit_status = 'running after 90 s'
        sync_s = time.monotonic() - began
        done.set()
        for t in threads:
            t.join(120 * SLOW)
        assert not any(t.is_alive() for t in threads), 'a reader call did not return'
    finally:
        done.set()
        if watch:
            watch.close()
        for fd in fds.values():
            try:
                os.close(fd)
            except OSError as e:
                if mode != 'stop':
                    errors['close:' + errno.errorcode.get(e.errno, str(e.errno))] += 1
        m.close()
    client = m.text()

    read = collections.Counter()
    r = Mount(c, 2, f'{name}-r', env=env)
    try:
        def check(n):
            try:
                got = (r.path / n).read_bytes()
            except OSError as e:
                read[errno.errorcode.get(e.errno, str(e.errno))] += 1
                return
            want = content(n)
            read['ok' if got == want else 'short' if len(got) < len(want) and want.startswith(got) else 'differs'] += 1

        each(names, THREADS, check, errors, 120 * SLOW)
    finally:
        r.close()

    if os.environ.get('EFS_RAFT_OBS'):
        time.sleep(6)  # the members print their counters every 5 s
    logs = ''.join(c.log(i)[marks[i - 1]:] for i in (1, 2, 3))
    nrec = sorted(int(x) for x in re.findall(r'report-split nrec=(\d+)', logs) if int(x) >= 256)
    phases = [(int(n), int(t) / 1000.0, int(u) / 1000.0) for n, t, u in
              re.findall(r'report-phases nrec=(\d+) total_us=(\d+) .*?units_us=(\d+)', logs)]
    total = [t for _, t, _ in phases]
    big = ' '.join(f'{n}/{t:.0f}/{u:.0f}' for n, t, u in sorted(phases, reverse=True)[:4] if n >= 256)
    fails = [int(x) for x in re.findall(r'report-sync-fail .*?total_ms=(\d+)', client)]
    late = collections.Counter(re.findall(r'report-resolve .*?outcome=(\w+)', client)).most_common()
    print(f'{name}: chunks={CHUNKS} one_write={int(ONE)} write_s={write_s:.3f} file_write_n/med/max_ms={stats(writes)} '
          f'sync_s={sync_s:.3f} call_n/med/max_ms={stats(calls)} exit={exit_status} errors={dict(errors)} '
          f'read={dict(read)} sync-fail={len(fails)} sync-fail>=8s={sum(x >= 8000 for x in fails)} '
          f'slot-timeout={client.count("report-slot-timeout")} budget-expired={client.count("outcome not known")} '
          f'late-outcomes={late} '
          f'admission-timeout={client.count("report-admission timeout")} '
          f'pressure={client.count("report-pressure ")} stale-rounds={client.count("report-stale: ")} '
          f'report-stuck={client.count("report-stuck ")} no-progress={client.count("report-no-progress")} '
          f'data-loss={client.count("UNMOUNT DATA LOSS")} gave-up={client.count("the drain gave up")} slow-reports={client.count("fault-report-slow")} discard={client.count("force-discard ")} '
          f'reports>=256rec={len(nrec)} their_nrec_sum/med/max={sum(nrec)}/{nrec[len(nrec) // 2] if nrec else 0}/'
          f'{nrec[-1] if nrec else 0} logged_total_n/med/max_ms={stats(total)} '
          f'member_reports>=8s={sum(x >= 8000 for x in total)} '
          f'largest_nrec/total_ms/units_ms=[{big}]', flush=True)
    count = lambda pattern: len(re.findall(pattern, logs))  # noqa: E731
    if os.environ.get('K190_LOGS'):
        keep = Path(os.environ['K190_LOGS'])
        keep.mkdir(parents=True, exist_ok=True)
        (keep / f'{name}.writer.log').write_text(client)
        for i in (1, 2, 3):
            (keep / f'{name}.n{i}.log').write_text(c.log(i)[marks[i - 1]:])
    obs = []
    for i in (1, 2, 3):
        got = re.findall(r'raft-obs-w77: (.*)', c.log(i))
        obs.append(f'n{i}: {got[-1] if got else "-"}')
    print(f'{name}: txn-recover={count("txn-recover ")} txn-sweep={count("txn-sweep ")} '
          f'unit-refused-lines={count("raft-host: publication unit ino=")} counters_since_start=[{"; ".join(obs)}]',
          flush=True)
    if nread:
        total, errnos, longest, first, passes, examples = collections.Counter(), collections.Counter(), {}, [], [], []
        for o in outs:
            total.update(o['counts'])
            errnos.update(o['errnos'])
            for k, v in o['ms'].items():
                longest[k] = max(longest.get(k, 0.0), v)
            first += o['first_whole'].values()
            passes += o['passes_ms']
            examples += o['examples']
        print(f'{name}: reader threads={nread} reads={dict(total)} errnos={dict(errnos)} '
              f'longest_ms={ {k: round(v, 1) for k, v in longest.items()} } files_seen_whole={len(first)}/{files} '
              f'first_to_last_whole_s={max(first) - min(first) if first else -1:.2f} '
              f'pass_med/max_ms={stats(passes)} examples={examples[:5]}', flush=True)
    if os.environ.get('K190_SHOW'):
        for line in [x for x in client.splitlines() if re.search('(?i)report|unmount|force-discard|resolve|deadline', x)][:20]:
            print('  client: ' + line[:300])
        for line in [x for x in logs.splitlines() if re.search('report-(split|phases)', x)][:12]:
            print('  member: ' + line[:260])


def main():
    if sys.argv[1:] == ['--self-check']:
        return self_check()
    cases = [(a.split(':')[0], int(a.split(':')[1])) for a in sys.argv[1:]]
    assert cases, __doc__
    assert fuse_ok(), 'NOTRUN: FUSE unavailable'
    hard = resource.getrlimit(resource.RLIMIT_NOFILE)[1]
    resource.setrlimit(resource.RLIMIT_NOFILE, (hard, hard))
    faulthandler.dump_traceback_later(int(os.environ.get('K190_HANG', '240')))
    work = Path(tempfile.mkdtemp(prefix='efs-k190m-', dir=os.environ.get('TMPDIR'))).resolve()
    env = {k: v for k, v in os.environ.items() if not k.startswith(('EFS_FAULT_', 'EFS_TEST_'))}
    env['EFS_TRANSPORT'] = 'tcp'
    c = Cluster(work, 'k190m', [1, 2, 3], env)
    try:
        for i in (1, 2, 3):
            c.start(i, join=None if i == 1 else 1, quota='8G')
        for i in (1, 2, 3):
            c.wait_log(i, r'raft-host: formed: 3 members')
        for run, (mode, files) in enumerate(cases, 1):
            case(c, env, run, mode, files)
    finally:
        c.stop_all()
        shutil.rmtree(work, ignore_errors=True)


if __name__ == '__main__':
    main()
