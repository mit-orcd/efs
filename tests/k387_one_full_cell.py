#!/usr/bin/env python3
"""K387 cell, BY HAND (not a gate): ONE member at its 4096-connection cap, two healthy, writers that fsync().
By the accepted design every call succeeds, the stripes written with two of three fragments.
The cap is filled as in tests/k395_real_limit.py (claude/hunt-k075-k048-7b1a9b): connections held until the
member logs its cap; here a thread keeps it full, so a slot a mount or peer gives up is taken again.
ARM warm: the mount has written through the member before it is full, then idles 40 s. ARM cold: the mount
starts after.
Run from a built tree: python3 tests/k387_one_full_cell.py warm|cold   (env EFS_STORE_ROOT, TMPDIR; Linux).
K387_WATCH seconds of writing under the cap (default 60). K387_SETTLE (cold): seconds between the fill and the
mount. The cold arm also prints member 2's listen queue during the mount (ss) and the host's listen drop counters.
ARM two: members 2 AND 3 full, the mount started after that so it holds no connection to either; 4 writers,
one write+fsync each. EXPECT EIO from fsync(), not before 30 s: one fragment cannot be published (quorum 2),
and both refusals are "busy", so only the 30 s progress bound may end the call (attempts end at their own
boundary, so up to 45 s). ARM two-free: the same, member 3 freed 10 s into the calls. EXPECT fsync() 0.
ARM four: cold with four members, member 2 full. EXPECT no failed call and 0 degraded acknowledgements.
ARM kill (K465's cell, a measurement): three mounts that already hold connections, then member 1 (both metadata
leaders) is filled. On mount mv, K387_KILLERS processes (64) in stat()/open()/open(O_CREAT) are kill -9ed every
0.2 s; all three mounts run the writers. Printed: the others' failed calls, later mounts, connections held, node lines.
ARM one (a measurement): member 1 (both leaders) is filled but for one slot, then a mount (seed member 2) comes
up, one slot is freed for it, and it reads files made before and creates new ones."""
import collections, errno, os, re, resource, socket, subprocess, sys, tempfile, threading, time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import k33_daemons as k  # noqa: E402

ARM = sys.argv[1]
assert ARM in ('warm', 'cold', 'two', 'two-free', 'kill', 'one', 'four'), ARM
WATCH, WRITERS, FULL = int(os.environ.get('K387_WATCH', '60')), 6, 2
# four: the fill's queued dials drain first, or the mount's own dial goes unanswered and it marks the member down
SETTLE = float(os.environ.get('K387_SETTLE', '20' if sys.argv[1] == 'four' else '0'))
work = Path(tempfile.mkdtemp(prefix='efs-k387one-', dir=os.environ.get('TMPDIR')))
env = {x: v for x, v in os.environ.items() if not x.startswith(('EFS_FAULT_', 'EFS_TEST_'))}
soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
resource.setrlimit(resource.RLIMIT_NOFILE, (min(hard, 20000), hard))
MEMBERS = [1, 2, 3, 4] if ARM == 'four' else [1, 2, 3]
c = k.Cluster(work, 'c', MEMBERS, env)
ops, stop, filled = [], threading.Event(), {}  # member -> (held, its filler's stop event)


def closed(s):
    try:
        return s.recv(1, socket.MSG_PEEK | socket.MSG_DONTWAIT) == b''
    except BlockingIOError:
        return False
    except OSError:
        return True


def dial(port):
    s = socket.create_connection(('127.0.0.1', port), timeout=5)
    s.settimeout(None)  # a socket with a timeout waits before recv, MSG_DONTWAIT or not
    return s


def keep_full(port, held, full_stop):
    """Hold every slot the member gives up: dial, and keep what it does not close."""
    while not full_stop.wait(0.05):
        for s in [s for s in held if closed(s)]:
            held.remove(s)
            s.close()
        try:
            s = dial(port)
        except OSError:
            continue
        time.sleep(0.02)
        if closed(s):
            s.close()
        else:
            held.append(s)


def writer(m, t, until, out=None):
    out = ops if out is None else out
    n = 0
    while not stop.is_set() and time.monotonic() < until:
        n += 1
        fd = None
        for name in ('open', 'write', 'fsync', 'close'):
            err, t0 = 0, time.monotonic()
            try:
                if name == 'open':
                    fd = os.open(f'{m.path}/{ARM}-{until:.0f}-w{t}-{n}', os.O_CREAT | os.O_WRONLY | os.O_EXCL, 0o644)
                elif name == 'write':
                    os.write(fd, b'x' * 65536)
                elif name == 'fsync':
                    os.fsync(fd)
                else:
                    f, fd = fd, None
                    os.close(f)
            except OSError as e:
                err = e.errno
            out.append((name, err, time.monotonic() - t0))
            if err:
                break
        if fd is not None:
            try:
                os.close(fd)
            except OSError:
                pass


def run(m, seconds):
    ths = [threading.Thread(target=writer, args=(m, t, time.monotonic() + seconds), daemon=True) for t in range(WRITERS)]
    [t.start() for t in ths]
    [t.join(seconds + 120) for t in ths]
    return sum(t.is_alive() for t in ths)


def fill(i):
    held, full_stop = filled.setdefault(i, ([], threading.Event()))
    port, log = c.ports[i], c.dir / f'n{i}.log'
    end = time.monotonic() + 60
    while 'accept-starved: set (connection cap' not in log.read_text(errors='replace'):
        assert time.monotonic() < end and len(held) < 9000, f'no cap line, {len(held)} held'
        held.extend(dial(port) for _ in range(200))
    time.sleep(0.5)
    for s in [s for s in held if closed(s)]:  # those past the cap
        held.remove(s)
        s.close()
    threading.Thread(target=keep_full, args=(port, held, full_stop), daemon=True).start()
    print(f'K387ONE {ARM}: member {i} at its cap, {len(held)} held by the test', flush=True)


def free(i):
    held, full_stop = filled[i]
    full_stop.set()
    time.sleep(0.2)
    for s in held:
        s.close()
    held.clear()


def held_by_mount(m):
    """The mount process's established connections per member."""
    port = {str(p): i for i, p in c.ports.items()}
    out = subprocess.run(['ss', '-tnpH', 'state', 'established'], capture_output=True, text=True).stdout
    got = collections.Counter()
    for line in out.splitlines():
        f = line.split()
        if f'pid={m.p.pid},' in line and f[3].rsplit(':', 1)[1] in port:
            got[port[f[3].rsplit(':', 1)[1]]] += 1
    return dict(sorted(got.items()))


def listen_drops():
    rows = [l.split() for l in Path('/proc/net/netstat').read_text().splitlines() if l.startswith('TcpExt:')]
    d = dict(zip(rows[0][1:], map(int, rows[1][1:])))
    return d['ListenOverflows'], d['ListenDrops']


def listen_queue(port, seen, done):
    while not done.wait(0.05):
        f = subprocess.run(['ss', '-ltnH', f'( sport = :{port} )'], capture_output=True, text=True).stdout.split()
        if len(f) > 2:
            seen.append((int(f[1]), int(f[2])))  # Recv-Q (waiting for accept), Send-Q (backlog)


def once(m, t, t0):
    fd = None
    for name in ('open', 'write', 'fsync'):
        err, begin = 0, time.monotonic()
        try:
            if name == 'open':
                fd = os.open(f'{m.path}/{ARM}-{t}', os.O_CREAT | os.O_WRONLY | os.O_EXCL, 0o644)
            elif name == 'write':
                os.write(fd, b'x' * 65536)
            else:
                os.fsync(fd)
        except OSError as e:
            err = e.errno
        ops.append((name, err, time.monotonic() - begin))
        print(f'K387TWO {ARM}: writer {t} {name} {errno.errorcode.get(err, err) if err else 0} after '
              f'{time.monotonic() - begin:.1f} s (at +{time.monotonic() - t0:.1f})', flush=True)
        if err:
            break
    if fd is not None:
        try:
            os.close(fd)
        except OSError:
            pass


def two():
    global m
    fill(2)
    fill(3)
    time.sleep(15)  # the fill's own queued dials drain (100 a second)
    m = k.Mount(c, 1, 'm1', env=env)  # after the fill: an idle mount kept a connection to each member
    print(f'K387TWO {ARM}: the mount holds, per member: {held_by_mount(m)}', flush=True)
    before = len(m.text())
    t0 = time.monotonic()
    ths = [threading.Thread(target=once, args=(m, t, t0), daemon=True) for t in range(4)]
    [t.start() for t in ths]
    if ARM == 'two-free':
        time.sleep(10)
        print(f'K387TWO {ARM}: freeing member 3 at +10 s; calls done so far: {len(ops)}', flush=True)
        free(3)
    [t.join(150) for t in ths]
    text = m.text()[before:]
    for pat in (r'only \d+/3 peers live', r'marked down', r'degraded acknowledgement', r'did not answer the protocol'):
        hits = [l for l in text.splitlines() if re.search(pat, l)]
        print(f'K387TWO {ARM}: {pat}: {len(hits)}{"  e.g. " + hits[0][:200] if hits else ""}', flush=True)
    syncs = [(e, s) for n, e, s in ops if n == 'fsync']
    assert len(syncs) == 4, f'fsync calls: {len(syncs)} of 4'
    if ARM == 'two':
        assert all(e == errno.EIO and 29 <= s <= 45 for e, s in syncs), syncs
    else:
        assert all(e == 0 for e, _ in syncs), syncs
    print(f'K387TWO {ARM}: PASS', flush=True)


KILLER = r'''
import os, signal, sys, time
root, n, end = sys.argv[1], int(sys.argv[2]), time.monotonic() + float(sys.argv[3])
def loop(i):
    c = 0
    while True:
        c += 1
        try:
            if i % 3 == 0:
                os.stat(f'{root}/absent-{os.getpid()}-{c}')
            elif i % 3 == 1:
                os.close(os.open(f'{root}/seed', os.O_RDONLY))
            else:
                os.close(os.open(f'{root}/k-{os.getpid()}-{c}', os.O_CREAT | os.O_WRONLY, 0o644))
        except OSError:
            pass
killed, slowest = 0, 0.0
while time.monotonic() < end:
    kids = []
    for i in range(n):
        p = os.fork()
        if not p:
            loop(i)
        kids.append(p)
    time.sleep(0.2)
    t0 = time.monotonic()
    for p in kids:
        os.kill(p, signal.SIGKILL)
    for p in kids:
        os.waitpid(p, 0)
    killed, slowest = killed + n, max(slowest, time.monotonic() - t0)
print(f'killed {killed}, slowest wait for a killed batch {slowest:.1f} s')
'''


def kill_cell():
    mounts = {x: k.Mount(c, 1, x, env=env) for x in ('mv', 'm2', 'm3')}
    extra, got, victim = [], {x: [] for x in ('mv', 'm2', 'm3')}, None  # mv: writers that are not killed
    try:
        with open(f'{mounts["mv"].path}/seed', 'w'):
            pass

        def load(seconds, out):
            ths = [threading.Thread(target=writer, daemon=True,
                                    args=(mounts[x], 100 * j + t, time.monotonic() + seconds, out[x]))
                   for j, x in enumerate(out) for t in range(WRITERS)]
            [t.start() for t in ths]
            return ths

        for t in load(3, {x: [] for x in mounts}):
            t.join(60)
        fill(1)
        print(f'K387KILL held after the fill: {[(x, held_by_mount(v)) for x, v in mounts.items()]}', flush=True)
        before = {x: len(v.text()) for x, v in mounts.items()}
        victim = subprocess.Popen([sys.executable, '-c', KILLER, str(mounts['mv'].path),
                                   os.environ.get('K387_KILLERS', '64'), str(WATCH)], stdout=subprocess.PIPE, text=True)
        ths = load(WATCH, got)
        for step in (1, 2, 3):
            time.sleep(WATCH / 4)
            print(f'K387KILL held at +{step * WATCH // 4} s: {[(x, held_by_mount(v)) for x, v in mounts.items()]}', flush=True)
            t0 = time.monotonic()
            try:
                extra.append(k.Mount(c, 2, f'late{step}', env=env))  # seed 2: member 1 is full
                print(f'K387KILL late mount {step}: ok after {time.monotonic() - t0:.1f} s', flush=True)
            except Exception as e:
                print(f'K387KILL late mount {step}: REFUSED after {time.monotonic() - t0:.1f} s: {str(e)[:200]}', flush=True)
        [t.join(WATCH + 120) for t in ths]
        try:
            print(f'K387KILL victim: {victim.communicate(timeout=120)[0].strip()}', flush=True)
        except subprocess.TimeoutExpired:
            print('K387KILL victim: a killed batch did not exit within 120 s', flush=True)
        for x, out in got.items():
            bad = collections.Counter(f'{n} {errno.errorcode.get(e, e)}' for n, e, _ in out if e)
            print(f'K387KILL {x}: {sum(n == "fsync" for n, _, _ in out)} fsync(), slowest call '
                  f'{max((s for _, _, s in out), default=0):.1f} s (by call: '
                  f'{ {k: round(max(s for n, _, s in out if n == k), 1) for k in sorted({n for n, _, _ in out})} }), failed {dict(bad)}, unfinished writers '
                  f'{sum(t.is_alive() for t in ths)}', flush=True)
        for x, v in mounts.items():
            text = v.text()[before[x]:]
            print(f'K387KILL {x} log: ' + ', '.join(
                f'{name} {len(re.findall(pat, text))}' for name, pat in (
                    ('node-full', r'node-full: '), ('node-full-ended', r'node-full-ended'), ('marked down', r'(?<!not )marked down'),
                    ('no quorum', r'peers live|no quorum'), ('degraded', r'degraded acknowledgement'))), flush=True)
    finally:
        if victim and victim.poll() is None:
            victim.kill()
        stop.set()
        for i in list(filled):
            free(i)
        for v in extra + list(mounts.values()):
            try:
                v.close()
            except Exception as e:
                print('close failed', e)


def timed(label, got, fn):
    t0 = time.monotonic()
    try:
        r = fn()
    except OSError as e:
        got[f'{label} {errno.errorcode.get(e.errno, e.errno)}'].append(time.monotonic() - t0)
        return None
    got[label].append(time.monotonic() - t0)
    return r


def read_one(path, got):
    fd = timed('open', got, lambda: os.open(path, os.O_RDONLY))
    if fd is None:
        return
    if timed('read', got, lambda: os.read(fd, 65536)) not in (None, b'x' * 65536):
        got['read wrong'].append(0.0)
    timed('close', got, lambda: os.close(fd))


def one_cell():
    m0 = k.Mount(c, 1, 'm0', env=env)
    for i in range(64):
        with open(f'{m0.path}/f{i}', 'wb') as f:
            f.write(b'x' * 65536)
            f.flush()
            os.fsync(f.fileno())
    m0.close()
    fill(1)
    held, full_stop = filled[1]
    full_stop.set()
    time.sleep(0.5)
    t0 = time.monotonic()
    mv = k.Mount(c, 2, 'mv', env=env)
    try:
        held.pop().close()  # one slot, after the mount: its next probe takes it
        time.sleep(3)
        print(f'K387FRESH mounted after {time.monotonic() - t0:.1f} s, holds per member {held_by_mount(mv)}', flush=True)

        def say(what, got):
            print(f'K387FRESH {what}: ' + '; '.join(
                f'{k_} n={len(v)} median {sorted(v)[len(v) // 2]:.3f} s max {max(v):.1f} s' for k_, v in sorted(got.items()))
                + f'; holds {held_by_mount(mv)}', flush=True)

        got = collections.defaultdict(list)
        for i in range(16):
            read_one(f'{mv.path}/f{i}', got)
        say('one reader, 16 files', got)
        got = collections.defaultdict(list)
        ths = [threading.Thread(target=lambda j=j: [read_one(f'{mv.path}/f{16 + 4 * j + i}', got) for i in range(4)],
                                daemon=True) for j in range(8)]
        [t.start() for t in ths]
        [t.join(300) for t in ths]
        say(f'8 readers, 32 files, unfinished {sum(t.is_alive() for t in ths)}', got)
        got = collections.defaultdict(list)
        for i in range(8):
            fd = timed('open(O_CREAT)', got, lambda: os.open(f'{mv.path}/new{i}', os.O_CREAT | os.O_WRONLY, 0o644))
            if fd is not None:
                timed('write', got, lambda: os.write(fd, b'x' * 65536))
                timed('fsync', got, lambda: os.fsync(fd))
                timed('close', got, lambda: os.close(fd))
        say('one writer, 8 files', got)
        print('K387FRESH log: ' + ', '.join(f'{name} {len(re.findall(pat, mv.text()))}' for name, pat in (
            ('node-full', r'node-full: '), ('node-full-ended', r'node-full-ended'), ('checkout deadline', r'checkout deadline'))),
              flush=True)
    finally:
        free(1)
        mv.close()


m = None
try:
    for i in MEMBERS:
        c.start(i, join=None if i == 1 else 1, quota=os.environ.get('K387_QUOTA', '4G'))  # 64 KiB a file: 4G ends at 65536 files
    c.wait_members(MEMBERS, len(MEMBERS))
    if ARM != 'four':  # member 2 is the full one, so where the leaders sit does not matter
        k.place_leaders(c, 1)
    if ARM.startswith('two'):
        two()
        sys.exit(0)
    if ARM == 'kill':
        kill_cell()
        sys.exit(0)
    if ARM == 'one':
        one_cell()
        sys.exit(0)
    if ARM == 'warm':
        m = k.Mount(c, 1, 'm1', env=env)
        run(m, 3)
        ops.clear()
    fill(FULL)
    if ARM in ('cold', 'four'):
        time.sleep(SETTLE)
        seen, done, drops = [], threading.Event(), listen_drops()
        sampler = threading.Thread(target=listen_queue, args=(c.ports[FULL], seen, done), daemon=True)
        sampler.start()
        t0 = time.monotonic()
        m = k.Mount(c, 1, 'm1', env=env)
        took = time.monotonic() - t0
        done.set()
        sampler.join(5)
        after = listen_drops()
        print(f'K387ONE {ARM}: mounted after {took:.1f} s, settle {SETTLE:.0f} s; member {FULL} listen queue '
              f'(waiting, backlog) first {seen[:1]}, max waiting {max((q for q, _ in seen), default=None)}, '
              f'{len(seen)} samples; host listen overflows +{after[0] - drops[0]}, drops +{after[1] - drops[1]}; '
              f'marked down at mount: {"marked down at mount" in m.text()}', flush=True)
    else:
        time.sleep(40)  # past the client's 30 s idle reap: the mount's next PUT has to dial the full member
    before = len(m.text())
    stuck = run(m, WATCH)
    text = m.text()[before:]
    bad = collections.Counter(f'{n} {errno.errorcode.get(e, e)}' for n, e, _ in ops if e)
    secs = sorted(s for n, _, s in ops if n == 'fsync')
    print(f'K387ONE {ARM}: {len(secs)} fsync() calls, median {secs[len(secs) // 2] if secs else 0:.3f} s, '
          f'max {secs[-1] if secs else 0:.1f} s; failed calls {dict(bad)}; slowest failed '
          f'{max((s for _, e, s in ops if e), default=0):.1f} s; unfinished writers {stuck}', flush=True)
    for name, pat in (('degraded acknowledgements', r'degraded acknowledgement'), ('marked down', r'(?<!not )marked down'),
                      ('no quorum or peers live', r'NO_QUORUM|no quorum|peers live'),
                      ('PUT busy', r'stage=put.*rc=-13|efs_rc=-13'), ('declaration unanswered', r'did not answer the protocol')):
        hits = [l for l in text.splitlines() if re.search(pat, l)]
        print(f'K387ONE {ARM}: {name}: {len(hits)}{"  e.g. " + hits[0][:200] if hits else ""}', flush=True)
finally:
    stop.set()
    for i in list(filled):
        free(i)
    if m is not None:
        try:
            m.close()
        except Exception as e:
            print('close failed', e)
        for line in re.findall(r'degraded acknowledgements at unmount.*', m.text()):
            print(f'K387ONE {ARM}: {line}', flush=True)
            if ARM == 'four':
                assert not re.search(r'(?<!not )marked down|marks=\S*D', m.text()), 'a down mark on a healthy member'  # a fourth member takes the full one's fragment: nothing goes out with two copies
                assert set(re.findall(r'=(\d+)', line)) == {'0'}, line
    c.stop_all()
    print('kept', work)
