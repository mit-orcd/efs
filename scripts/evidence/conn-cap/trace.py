#!/usr/bin/env python3
"""What programs see when members reach EFS_SERVER_MAX_CONNS, and whether it heals. Three private members on one
host; mounts A.. with writers are added until a capped member refuses; then: the cap held (one more mount R, probes,
the oldest mount forced to dial), recovery (older mounts unmounted), rebuild, and every written file read back through
a fresh mount. Run from the root of a tree whose server_internal.h has the cap lowered and with client_marks.py
applied (scratch trees only). ARM=all (every member capped), ARM=one (member ONE=1 capped, STOCK=<tree with the stock
cap, same marks> runs the other two) or ARM=stock (run from the stock tree: the control).
  ARM=all EFS_STORE_ROOT=... TMPDIR=... LOGS=<dir> python3 scripts/evidence/conn-cap/trace.py
Each arm stays under 300 s. Linux, FUSE, no root."""
import collections, errno, os, re, shutil, subprocess, sys, tempfile, threading, time
from multiprocessing import get_context
from pathlib import Path
sys.path.insert(0, str(Path.cwd() / 'tests'))
import k33_daemons as k  # noqa: E402

ARM = os.environ.get('ARM', 'all')
CAP = 4096 if ARM == 'stock' else int(os.environ.get('CAP', 128))
WRITERS = int(os.environ.get('WRITERS', 4))
ONE = int(os.environ.get('ONE', 1))
STOCK = Path(os.environ['STOCK']) / 'tests/faults/efsd' if os.environ.get('STOCK') else None
assert ARM != 'one' or STOCK, 'ARM=one needs STOCK'
mp = get_context('fork')
SIZE = 1 << 20
T0 = time.monotonic()
now = lambda: time.monotonic() - T0
work = Path(tempfile.mkdtemp(prefix='cap-'))
logs = Path(os.environ.get('LOGS', work)); logs.mkdir(parents=True, exist_ok=True)
env = dict(os.environ)
c = k.Cluster(work, 'c', (1, 2, 3), env)


def say(*a):
    print(f'[{now():7.1f}]', *a, flush=True)


def conns():
    out = subprocess.run(['ss', '-Htn', 'state', 'established'], capture_output=True, text=True).stdout
    n = collections.Counter(line.split()[2].rsplit(':', 1)[1] for line in out.splitlines())
    return [n[str(c.ports[i])] for i in (1, 2, 3)]


def proc_stat(i):
    s = Path(f'/proc/{c.procs[i].pid}/status').read_text()
    return tuple(int(re.search(rf'^{f}:\s+(\d+)', s, re.M)[1]) for f in ('Threads', 'VmRSS'))


ok = {}


def timed(log, name, fn, *a):
    t = time.monotonic()
    ok.setdefault(threading.get_ident(), True)
    if name == 'open':
        ok[threading.get_ident()] = True
    log.write(f'{t - T0:.2f} {name} start\n')
    try:
        r = fn(*a)
    except OSError as e:
        ok[threading.get_ident()] = False
        log.write(f'{time.monotonic() - T0:.2f} {name} {errno.errorcode.get(e.errno, e.errno)} {time.monotonic() - t:.2f}\n')
        return None
    log.write(f'{time.monotonic() - T0:.2f} {name} ok {time.monotonic() - t:.2f}'
              + (f' n={r if isinstance(r, int) else len(r)}' if name in ('read', 'write') else '') + '\n')
    return r


def writers(mnt, name, stop, threads):
    log = open(logs / f'{name}.ops', 'a', buffering=1)
    res = open(logs / f'{name}.files', 'a', buffering=1)
    def run(t):
        n = 0
        while not stop.exists():
            n += 1
            f = f'{name}-{t}-{n}'
            data = k.payload(f, SIZE)
            fd = timed(log, 'open', os.open, mnt / f, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
            if fd is None:
                time.sleep(0.2)
                continue
            w = timed(log, 'write', os.write, fd, data)
            y = timed(log, 'fsync', os.fsync, fd)
            z = timed(log, 'close', os.close, fd)
            res.write(f'{f} {"ok" if w == SIZE and y is None and z is None and ok[threading.get_ident()] else "failed"}\n')
            time.sleep(0.2)
    ts = [threading.Thread(target=run, args=(t,)) for t in range(threads)]
    [t.start() for t in ts]
    [t.join() for t in ts]


def one(log, path, data):
    fd = timed(log, 'open', os.open, path, os.O_WRONLY | os.O_CREAT, 0o644)
    if fd is None:
        return
    timed(log, 'write', os.write, fd, data)
    timed(log, 'fsync', os.fsync, fd)
    timed(log, 'close', os.close, fd)


def probe_body(mnt, name):
    log = open(logs / f'{name}.ops', 'a', buffering=1)
    timed(log, 'stat', os.stat, mnt / 'pre')
    fd = timed(log, 'open-r', os.open, mnt / 'pre', os.O_RDONLY)
    if fd is not None:
        timed(log, 'read', os.read, fd, SIZE)
        timed(log, 'close', os.close, fd)
    one(log, mnt / f'{name}-{time.monotonic_ns()}', os.urandom(SIZE))


def probe(mnt, tag):
    """One pass of open, write, fsync, read, stat in a child; returns the result lines (a hang is named)."""
    name = f'probe-{tag}'
    p = mp.Process(target=probe_body, args=(mnt, name)); p.start()
    p.join(60)
    out = (logs / f'{name}.ops').read_text().split('\n') if (logs / f'{name}.ops').exists() else []
    (logs / f'{name}.ops').unlink(missing_ok=True)
    res = [x.split(' ', 1)[1] for x in out if x and not x.endswith(' start')]
    if p.is_alive():
        res.append(f'HUNG>60s in {out[-2] if len(out) > 1 else "?"}')
        p.kill()
    say(f'probe {tag}:', '; '.join(res))
    return res


def degraded():
    try:
        out = k.mgmt(env, 'status', c.ep(1))[1]
    except subprocess.TimeoutExpired:
        return 'mgmt status: timeout'
    m = re.search(r'^Degraded chunks: .*', out, re.M)
    return m[0] if m else 'mgmt status: ' + out.strip().replace('\n', ' | ')[:160]


def capped_now():
    return any('accept-starved: set' in (c.dir / f'n{i}.log').read_text(errors='replace') for i in (1, 2, 3))


samples = []
done = threading.Event()


def sample():
    while not done.wait(2):
        try:
            samples.append((now(), conns(), [proc_stat(i) for i in (1, 2, 3)]))
            say('conns=%s threads=%s rss_kb=%s' % (samples[-1][1], [x[0] for x in samples[-1][2]],
                                                   [x[1] for x in samples[-1][2]]))
        except (OSError, KeyError):
            pass


mounts, procs, stops = {}, {}, {}


def mount(name, member=1):
    t = time.monotonic()
    try:
        m = k.Mount(c, member, name, path_name=f'{name}-{int(t * 1000)}')
    except AssertionError as e:
        say(f'mount {name}: FAILED after {time.monotonic() - t:.1f}s: {str(e).splitlines()[0]}')
        for line in str(e).splitlines()[-8:]:
            say('   ', line[:200])
        return None
    say(f'mount {name}: up after {time.monotonic() - t:.1f}s')
    mounts[name] = m
    return m


def load(name):
    stops[name] = work / f'stop-{name}'
    procs[name] = mp.Process(target=writers, args=(mounts[name].path, name, stops[name], WRITERS))
    procs[name].start()


def stop_load(name):
    stops[name].touch()
    procs[name].join(90)
    if procs[name].is_alive():
        say(f'writers {name}: still blocked after 90 s')
        procs[name].kill()


def rebuilt():
    t = [(c.dir / f'n{i}.log').read_text(errors='replace') for i in (1, 2, 3)]
    return sum(len(re.findall(r'raft-host: rebuilt ino=', x)) for x in t)


def state(tag):
    say(f'{tag}: {degraded()} | rebuilt-lines={rebuilt()} conns={conns()}')


def unmount(names):
    for x in names:
        if x in mounts:
            if x in procs:
                stop_load(x)
            mounts[x].close()
            gone[x] = mounts[x].text()
            del mounts[x]
    say(f'unmounted {names}, conns={conns()}')


gone = {}
try:
    say('T0 wall', time.strftime('%H:%M:%S', time.gmtime()), 'UTC')
    for i in (1, 2, 3):
        k.EFSD = STOCK if ARM == 'one' and i != ONE else k.root / 'tests/faults/efsd'
        c.start(i, join=None if i == 1 else 1, quota='12G')
        if i == 3:
            c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)}, timeout=60)
    k.place_leaders(c, 1, groups=(0, 2), timeout=15)
    time.sleep(3)
    say(f'ARM={ARM} cap={CAP}{f" on member {ONE}" if ARM == "one" else ""} writers/mount={WRITERS}; no mounts: '
        f'conns={conns()} threads,rss_kb={[proc_stat(i) for i in (1, 2, 3)]}')
    threading.Thread(target=sample, daemon=True).start()
    a = mount('A')
    (a.path / 'pre').write_bytes(os.urandom(SIZE))
    load('A')
    time.sleep(6)
    for name in 'BCDEFG':
        if capped_now() or (ARM == 'stock' and name == 'F'):
            break
        if mount(name):
            load(name)
        time.sleep(6)
    say('PHASE cap-held', 'at cap' if capped_now() else 'cap not reached', conns())
    r = mount('R')
    for n in range(2):
        state('cap held')
        if r:
            probe(r.path, f'R{n}')
        probe(a.path, f'A{n}')
        time.sleep(3)
    if ARM == 'one' and mount('N', member=ONE % 3 + 1):  # joins through a member that is not capped
        load('N')
        for n in range(3):
            time.sleep(4)
            state('new mount N')
        probe(mounts['N'].path, 'N')
        unmount(['N'])
    stops['A-burst'] = work / 'stop-burst'
    procs['A-burst'] = mp.Process(target=writers, args=(a.path, 'A-burst', stops['A-burst'], 16))
    procs['A-burst'].start()
    time.sleep(5)
    stop_load('A-burst')
    for n in range(4):
        state('cap held')
        time.sleep(5)

    say('PHASE recovery')
    if r:
        unmount(['R'])
    unmount(['B', 'C'])
    r = mount('R')
    for n in range(5):
        state('after B,C')
        if r:
            probe(r.path, f'R-after{n}')
        probe(a.path, f'A-after{n}')
        time.sleep(5)
    if not r:
        r = mount('R')
    unmount(['D', 'E', 'F', 'G'])
    if not r:
        r = mount('R')
    for n in range(2):
        state('after D..')
        probe(a.path, f'A-last{n}')
        time.sleep(4)

    say('PHASE rebuild')
    for name in list(mounts):
        if name in procs:
            stop_load(name)
    t = time.monotonic()
    while time.monotonic() - t < 40:
        d = degraded()
        if re.search(r'^Degraded chunks: 0 ', d):
            break
        time.sleep(2)
    say(f'{d} ({time.monotonic() - t:.1f}s after the last writer stopped, rebuilt-lines={rebuilt()})')

    say('PHASE read-back')
    for x in list(mounts):
        mounts[x].close()
        gone[x] = mounts[x].text()
        del mounts[x]
    v = mount('V')
    seen = collections.Counter()
    t = time.monotonic()
    for f in sorted(logs.glob('*.files')):
        for line in f.read_text().split('\n'):
            if not line:
                continue
            fname, res = line.split()
            if time.monotonic() - t > 110:
                seen[f'{res}: not read (time)'] += 1
                continue
            try:
                got = (v.path / fname).read_bytes()
                seen[f'{res}: ' + ('exact' if got == k.payload(fname, SIZE) else
                                   'short' if len(got) < SIZE else 'WRONG')] += 1
            except OSError as e:
                seen[f'{res}: {errno.errorcode.get(e.errno, e.errno)}'] += 1
    say('read back through a fresh mount (writer result: content)', dict(sorted(seen.items())))
    state('end')
finally:
    done.set()
    for name, p in procs.items():
        stops[name].touch()
        if p.is_alive():
            p.kill()
    for name, text in sorted({**gone, **{x: m.text() for x, m in mounts.items()}}.items()):
        say(f'mount {name} log: dial-failed={text.count("cap-dial-failed")} down-marks={text.count("cap-down-mark")} '
            f'silent-marks={text.count("node-dial-silent")} "incompatible server"={text.count("incompatible server")} '
            f'eio-publish={text.count("fsync: I/O error")} need-2={text.count("need 2")} '
            f'eio-noquorum={text.count("fsync: no quorum")} '
            f'degraded-lines={len(re.findall("degraded acknowledgement, fragment|marked degraded for rebuild", text))} '
            f'no-quorum={text.count("cannot reach EC quorum")}')
        for x in [l for l in text.splitlines() if 'cap-down-mark' in l][:4]:
            say('   ', x[:160])
    for name in sorted(x.name[:-4] for x in logs.glob('*.ops')):
        rows = [x.split() for x in (logs / f'{name}.ops').read_text().splitlines() if not x.endswith(' start')]
        err = collections.Counter(f'{x[1]}:{x[2]}' for x in rows if x[2] != 'ok')
        short = sum(1 for x in rows if x[1] in ('write', 'read') and x[2] == 'ok' and x[-1] != f'n={SIZE}')
        slow = max((float(x[3]) for x in rows), default=0)
        bad = [float(x[0]) for x in rows if x[2] != 'ok']
        say(f'ops {name}: calls={len(rows)} errors={dict(err)} error-times={(min(bad), max(bad)) if bad else None} '
            f'short={short} slowest={slow:.2f}s')
    for i in (1, 2, 3):
        t = (c.dir / f'n{i}.log').read_text(errors='replace')
        st = [l for l in t.splitlines() if 'accept-starved' in l]
        say(f'member {i}: peer-dial-failed={t.count("cap-peer-dial-failed")} '
            f'handovers={t.count("leadership handed to member")} rebuild-fail={len(re.findall("rebuil[^ ]* fail|fail[^ ]* rebuil", t))} '
            f'accept-starved lines={len(st)} first={st[:1]} '
            f'leader-changes={len(re.findall("became leader|stepping down|step down", t))}')
    say('peak conns per member', [max((s[1][i] for s in samples), default=0) for i in range(3)])
    for name in list(mounts):
        mounts[name].close()
    c.stop_all()
    for f in c.dir.glob('*.log'):
        shutil.copy(f, logs / f.name)
