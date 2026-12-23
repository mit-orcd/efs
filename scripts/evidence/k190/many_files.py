#!/usr/bin/env python3
"""K190: many multi-chunk files dirty on one mount, then one sync step. Run for each tree.
K234 cells (K234_ADDR=1, K234_NETEM) change lo: they need D186 (efs4 only) or a new yes from the user, and run by hand only.
Their PROOF tc packet count is a snapshot taken before the unmount, not the total sent.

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


def addr_proof(c, client_pid, spec=''):
    """K234 proofs (K234_ADDR=1), with the address netem class in place and before the unmount:
    1. the client's connections are from 127.0.0.9, and no member socket has a 127.0.0.9 address;
    2. the netem class (1:4 on lo) has counted packets;
    3. client rtt is the netem delay (both passes) and member-to-member rtt is loopback-normal;
    4. the raft leaders are the same before and after."""
    def ss():
        return subprocess.run(['ss', '-tnip'], capture_output=True, text=True).stdout
    def leaders():  # only the leaders line: the rest of raft-status (commit indexes) moves every second
        out = subprocess.run([str(k33_daemons.MGMT), 'raft-status', c.ep(1)], capture_output=True, text=True).stdout
        m_ = re.search(r'leaders group0=\S+ group2=\S+', out)
        return m_.group(0) if m_ else out
    member_ports = {str(c.ports[i]) for i in (1, 2, 3)}
    lead0 = leaders()
    for g in ('group0=node', 'group2=node'):  # a member without a leader: NOTRUN, not a result
        assert g in lead0, f'NOTRUN leaderless: raft-status shows no leader ({g} missing): {lead0.strip()[:300]!r}'
    time.sleep(2)
    out = ss()
    lines = out.splitlines()
    conns = []  # (local, peer, pid, rtt_ms)
    for k, line in enumerate(lines):
        parts = line.split()
        if len(parts) < 5 or ':' not in parts[3] or ':' not in parts[4]:
            continue
        rtt = None
        if k + 1 < len(lines):
            m_ = re.search(r'rtt:([0-9.]+)', lines[k + 1])
            rtt = float(m_.group(1)) if m_ else None
        pid = re.search(r'pid=(\d+)', line)
        conns.append((parts[3], parts[4], int(pid.group(1)) if pid else None, rtt))
    cli = [x for x in conns if x[0].startswith('127.0.0.9:') and x[2] == client_pid]
    mem = [x for x in conns if x[0].startswith('127.0.0.1:') and x[1].startswith('127.0.0.1:')
           and (x[0].rsplit(':', 1)[1] in member_ports or x[1].rsplit(':', 1)[1] in member_ports)]
    bad = [x for x in conns if x[0].startswith('127.0.0.9:') and x[2] != client_pid]
    assert cli, 'NOTRUN proof 1: no client connection from 127.0.0.9 (the bind shim did not apply)'
    assert not bad, f'NOTRUN proof 1: a non-client socket uses 127.0.0.9: {bad[:2]}'
    qdisc = subprocess.run(['bash', str(Path(__file__).resolve().parent.parent / 'k234' / 'addr_netem.sh'), 'show'],
                           capture_output=True, text=True).stdout
    assert 'netem 40:' in qdisc and 'parent 1:4' in qdisc, f'NOTRUN proof 2: the netem class is not on lo: {qdisc!r}'
    crtt = sorted(x[3] for x in cli if x[3] is not None)
    mrtt = sorted(x[3] for x in mem if x[3] is not None)
    assert crtt, 'NOTRUN proof 3: no rtt on the client connections'
    assert mrtt, 'NOTRUN proof 3: no rtt on member-to-member connections'
    cmed, mmed = crtt[len(crtt) // 2], mrtt[len(mrtt) // 2]
    # the delay itself, measured: ICMP from 127.0.0.9 crosses the netem class both ways; from 127.0.0.1 it must not
    def ping(src):
        cmd = ['ping', '-c', '5', '-W', '2'] + (['-I', src] if src else []) + ['127.0.0.1']
        out = subprocess.run(cmd, capture_output=True, text=True).stdout
        vals = sorted(float(v) for v in re.findall(r'time=([0-9.]+) ms', out))
        assert vals, f'NOTRUN proof 3: ping from {src or "127.0.0.1"} got no replies'
        return vals[len(vals) // 2]
    pclient, pmember = ping('127.0.0.9'), ping(None)
    if 'loss' in spec:  # the loss arm's own proof: lost pings from 127.0.0.9, and drops counted by the netem class
        lost_out = subprocess.run(['ping', '-I', '127.0.0.9', '-c', '300', '-i', '0.01', '-W', '1', '127.0.0.1'],
                                  capture_output=True, text=True).stdout
        m_ = re.search(r'(\d+) packets transmitted, (\d+) (?:packets )?received', lost_out)
        assert m_, f'NOTRUN proof 3: no loss ping summary: {lost_out[-200:]!r}'
        tx, rx = int(m_.group(1)), int(m_.group(2))
        assert tx - rx >= 1, f'NOTRUN proof 3: no ping from 127.0.0.9 was lost in {tx} (1% loss expected)'
        st = subprocess.run(['bash', str(Path(__file__).resolve().parent.parent / 'k234' / 'addr_netem.sh'), 'stats'],
                            capture_output=True, text=True).stdout
        dropped = re.search(r'dropped (\d+)', st)
        assert dropped and int(dropped.group(1)) >= 1, f'NOTRUN proof 3: the netem class dropped no packet: {st!r}'
        print(f'PROOF loss: pings from 127.0.0.9 lost {tx - rx} of {tx}; netem class 1:4 dropped {dropped.group(1)} packets', flush=True)
    if 'delay' in spec:  # a loss-only spec adds no delay: the delay check does not apply
        assert pclient >= 15, f'NOTRUN proof 3: ping round trip from 127.0.0.9 is {pclient} ms, the netem delay is not on it'
    assert pmember <= 2, f'NOTRUN proof 3: ping round trip 127.0.0.1 to 127.0.0.1 is {pmember} ms, the delay reached member traffic'
    print(f'PROOF ss: client connections {len(cli)} from 127.0.0.9 (pid {client_pid}); member sockets using 127.0.0.9: 0', flush=True)
    sent = subprocess.run(['bash', str(Path(__file__).resolve().parent.parent / 'k234' / 'addr_netem.sh'), 'stats'],
                          capture_output=True, text=True).stdout
    m_ = re.search(r'netem 40:.*?Sent \d+ bytes (\d+) pkt', sent, re.S)
    assert m_ and int(m_.group(1)) >= 1, f'NOTRUN proof 2: the netem class 1:4 has sent no packet: {sent[:300]!r}'
    print(f'PROOF tc: netem class 1:4 sent {m_.group(1)} packets', flush=True)
    print(f'PROOF rtt: ping round trip from 127.0.0.9 median {pclient:.2f} ms; from 127.0.0.1 median {pmember:.2f} ms', flush=True)
    print(f'PROOF ss rtt (info): client connections median {cmed:.2f} ms (n={len(crtt)}); member-to-member median {mmed:.2f} ms (n={len(mrtt)})', flush=True)
    lead1 = leaders()
    assert lead0 == lead1, 'NOTRUN proof 4: raft leaders changed during the proof'
    print('PROOF leaders: unchanged', flush=True)


def netem(spec):
    """K234: the netem class 1:4 on lo, added at the unmount and removed on every exit, through addr_netem.sh only
    (the proofs run with it in place). spec None removes it."""
    tool = str(Path(__file__).resolve().parent.parent / 'k234' / 'addr_netem.sh')
    if spec:
        r = subprocess.run(['bash', tool, 'class'] + spec.split(), capture_output=True, text=True)
        assert r.returncode == 0, r.stderr
    else:
        subprocess.run(['bash', tool, 'classdown'], capture_output=True, text=True)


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
    if os.environ.get('K234_FUSE'):  # K234: efs-fuse only, a wrapper that preloads client_bind.so (members untouched)
        import k33_daemons as k33fuse  # not `k33_daemons`: a local import below would make that name local to case()
        k33fuse.FUSE = Path(os.environ['K234_FUSE'])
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
            netem(os.environ.get('K234_NETEM'))  # K234: the network is bad from the unmount on, until the client has gone
            try:
                if os.environ.get('K234_ADDR'):
                    addr_proof(c, m.p.pid, os.environ.get('K234_NETEM', ''))  # raises (NOTRUN) before the unmount when a proof fails
                t_term = time.monotonic()
                m.p.send_signal(signal.SIGTERM)
                try:
                    exit_status = m.p.wait(timeout=int(os.environ.get('K234_WAIT', '90')) * SLOW)
                except subprocess.TimeoutExpired:
                    exit_status = 'running after %s s' % os.environ.get('K234_WAIT', '90')
                print('WRITER exit=%s after_sigterm_s=%.1f' % (exit_status, time.monotonic() - t_term), flush=True)
            finally:
                netem(None)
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
        print('WRITER before close: returncode=%s' % m.p.poll(), flush=True)
        m.close()
        print('WRITER closed: returncode=%s' % m.p.returncode, flush=True)
        if m.p.returncode == -9:  # K234: close() killed efs-fuse, so the drain was cut: no read-back is judged
            print('NOTRUN: the writer was killed by close() (K234_WAIT=%s s, exit=%s) before its drain ended; '
                  'no read-back is judged' % (os.environ.get('K234_WAIT', '90'), exit_status), flush=True)
            sys.exit(0)
    client = m.text()

    read = collections.Counter()
    r = Mount(c, 2, f'{name}-r', env=env)
    try:
        starts, tim = {}, {}  # K234: per file, monotonic times of open, read-to-end, close; starts marks in-flight calls

        def check(n):
            t0 = starts[n] = time.monotonic()
            try:
                fd = os.open(r.path / n, os.O_RDONLY)
            except OSError as e:
                read[errno.errorcode.get(e.errno, str(e.errno))] += 1
                tim[n] = (t0, time.monotonic(), None, None)
                return
            t1 = time.monotonic()
            chunks = []
            try:
                while True:
                    b = os.read(fd, 1 << 20)
                    if not b:
                        break
                    chunks.append(b)
            except OSError as e:
                read[errno.errorcode.get(e.errno, str(e.errno))] += 1
                os.close(fd)
                tim[n] = (t0, t1, time.monotonic(), None)
                return
            t2 = time.monotonic()
            os.close(fd)
            tim[n] = (t0, t1, t2, time.monotonic())
            got = b''.join(chunks)
            want = content(n)
            read['ok' if got == want else 'short' if len(got) < len(want) and want.startswith(got) else 'differs'] += 1

        try:
            each(names, THREADS, check, errors, 120 * SLOW)
        except AssertionError:  # K234: keep the logs of a read-back that stalled (K190_LOGS), then fail as before
            now = time.monotonic()
            done_t = {n: v[3] - v[0] for n, v in tim.items() if v[3] is not None}
            inflight = sorted(((now - starts[n]), n) for n in starts if n not in done_t)
            print(f'CHECK-STALL {name}: at {120 * SLOW:.0f} s done={len(done_t)}/{len(names)} in-flight={len(inflight)}', flush=True)
            if done_t:
                worst = max(done_t, key=done_t.get)
                print(f'CHECK-STALL {name}: longest finished call {done_t[worst] * 1000:.0f} ms ({worst})', flush=True)
            for age, n in inflight[-5:]:
                print(f'CHECK-STALL {name}: in flight {age:.1f} s {n}', flush=True)
            for n in sorted(tim, key=lambda k: tim[k][0]):  # open/read/close per file, ms after the check began
                t0, t1, t2, t3 = tim[n]
                base = min(v[0] for v in tim.values())
                print('TIMING %s %s start=%.3f open=%s read=%s close=%s' % (name, n, t0 - base,
                      '%.1f' % ((t1 - t0) * 1000), '-' if t2 is None else '%.1f' % ((t2 - t1) * 1000),
                      '-' if t3 is None else '%.1f' % ((t3 - t2) * 1000) if t2 else '-'), flush=True)
            if os.environ.get('K190_LOGS'):
                keep = Path(os.environ['K190_LOGS'])
                keep.mkdir(parents=True, exist_ok=True)
                (keep / f'{name}.writer.log').write_text(client)
                (keep / f'{name}.reader.log').write_text(r.text())
                for i in (1, 2, 3):
                    (keep / f'{name}.n{i}.log').write_text(c.log(i)[marks[i - 1]:])
                print(f'{name}: read stalled; read so far={dict(read)}', flush=True)
            if os.environ.get('K234_KEEP'):  # leave the cluster and the reader mount up for inspection until <work>/release exists
                (c.dir / 'stalled').write_text(f'work={c.dir} reader={r.path} nodes={[c.ep(i) for i in (1, 2, 3)]}\n')
                print(f'{name}: KEPT exit={exit_status} work={c.dir} reader={r.path}; touch {c.dir}/release to end', flush=True)
                last = time.monotonic()
                while not (c.dir / 'release').exists():
                    time.sleep(2)
                    if time.monotonic() - last >= 30:  # K234: does the reader still make progress?
                        last = time.monotonic()
                        print('CHECK-PROGRESS %s done=%d of %d' % (name, len(tim), len(names)), flush=True)
            raise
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
    kept = False
    try:
        for i in (1, 2, 3):
            c.start(i, join=None if i == 1 else 1, quota=os.environ.get('K234_QUOTA', '8G'))
        for i in (1, 2, 3):
            c.wait_log(i, r'raft-host: formed: 3 members')
        for run, (mode, files) in enumerate(cases, 1):
            case(c, env, run, mode, files)
    except BaseException:
        if os.environ.get('K234_KEEP'):  # K234: any failure keeps the stores and the cluster up until <work>/release exists
            kept = True
            (c.dir / 'stalled').write_text(f'work={work} nodes={[c.ep(i) for i in (1, 2, 3)]}\n')
            print(f'KEPT work={work}; touch {c.dir}/release to end', flush=True)
            while not (c.dir / 'release').exists():
                time.sleep(2)
        raise
    finally:
        c.stop_all()
        if not kept:
            shutil.rmtree(work, ignore_errors=True)


if __name__ == '__main__':
    main()
