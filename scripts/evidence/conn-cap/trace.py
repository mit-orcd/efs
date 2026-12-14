#!/usr/bin/env python3
"""What programs see when members reach EFS_SERVER_MAX_CONNS. Three private members on one host, mounts added until
a member refuses; then one more mount (R). Run from the root of a tree whose server_internal.h has the cap lowered
and whose client has client_marks.py applied (scratch trees only). ARM=all (every member capped), ARM=one (member 3
capped, STOCK=<tree with the stock cap> runs 1 and 2) or ARM=stock (run from the stock tree: the control).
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


def timed(log, name, fn, *a):
    t = time.monotonic()
    log.write(f'{t - T0:.2f} {name} start\n')
    try:
        r = fn(*a)
    except OSError as e:
        log.write(f'{time.monotonic() - T0:.2f} {name} {errno.errorcode.get(e.errno, e.errno)} {time.monotonic() - t:.2f}\n')
        return None
    log.write(f'{time.monotonic() - T0:.2f} {name} ok {time.monotonic() - t:.2f}'
              + (f' n={r if isinstance(r, int) else len(r)}' if name in ('read', 'write') else '') + '\n')
    return r


def one(log, path, data):
    fd = timed(log, 'open', os.open, path, os.O_WRONLY | os.O_CREAT, 0o644)
    if fd is None:
        return
    timed(log, 'write', os.write, fd, data)
    timed(log, 'fsync', os.fsync, fd)
    timed(log, 'close', os.close, fd)


def writers(mnt, name, stop, threads):
    data = os.urandom(SIZE)
    log = open(logs / f'{name}.ops', 'a', buffering=1)
    def run(t):
        n = 0
        while not stop.exists():
            n += 1
            one(log, mnt / f'{name}-{t}-{n % 16}', data)
            time.sleep(0.05)
    ts = [threading.Thread(target=run, args=(t,)) for t in range(threads)]
    [t.start() for t in ts]
    [t.join() for t in ts]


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
        m = k.Mount(c, member, name)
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


try:
    for i in (1, 2, 3):
        k.EFSD = STOCK if ARM == 'one' and i != 3 else k.root / 'tests/faults/efsd'
        c.start(i, join=None if i == 1 else 1, quota='8G')
        if i == 3:
            c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)}, timeout=60)
    k.place_leaders(c, 1, groups=(0, 2), timeout=15)
    time.sleep(3)
    say(f'ARM={ARM} cap={CAP} writers/mount={WRITERS}; no mounts: conns={conns()} '
        f'threads,rss_kb={[proc_stat(i) for i in (1, 2, 3)]}')
    threading.Thread(target=sample, daemon=True).start()
    a = mount('A')
    (a.path / 'pre').write_bytes(os.urandom(SIZE))
    load('A')
    time.sleep(8)
    for name in 'BCDE':
        if capped_now() or (ARM == 'stock' and name == 'D'):
            break
        if mount(name):
            load(name)
        time.sleep(8)
    say('at cap' if capped_now() else 'cap not reached', conns())
    r = mount('R')
    say(degraded())
    for n in range(3):
        if r:
            probe(r.path, f'R{n}')
        probe(a.path, f'A{n}')
        time.sleep(3)
    # make the oldest mount dial: 16 more writers for 5 s
    stops['A-burst'] = work / 'stop-burst'
    procs['A-burst'] = mp.Process(target=writers, args=(a.path, 'A-burst', stops['A-burst'], 16))
    procs['A-burst'].start()
    time.sleep(5)
    stop_load('A-burst')
    say(degraded())
    older = next((x for x in 'DCB' if x in mounts), None)
    if older:
        stop_load(older)
        t = time.monotonic()
        mounts[older].close(); del mounts[older]
        say(f'unmounted {older}, conns={conns()}')
        if not r:
            r = mount('R')
        while r and time.monotonic() - t < 60:
            res = probe(r.path, 'R-after')
            if res and all(' ok ' in x for x in res):
                say(f'R: every call ok {time.monotonic() - t:.1f}s after the unmount of {older}')
                break
            time.sleep(2)
    for name in list(procs):
        if name != 'A-burst':
            stop_load(name)
    for _ in range(10):
        d = degraded()
        if re.search(r'^Degraded chunks: 0 ', d):
            break
        time.sleep(2)
    say(d)
finally:
    done.set()
    for name, p in procs.items():
        stops[name].touch()
        if p.is_alive():
            p.kill()
    for name, m in mounts.items():
        text = m.text()
        say(f'mount {name} log: dial-failed={text.count("cap-dial-failed")} down-marks={text.count("cap-down-mark")} '
            f'silent-marks={text.count("node-dial-silent")} "incompatible server"={text.count("incompatible server")} '
            f'degraded-lines={len(re.findall("degraded acknowledgement, fragment|marked degraded for rebuild", text))} '
            f'no-quorum={text.count("cannot reach EC quorum")}')
        for x in [l for l in text.splitlines() if 'cap-down-mark' in l][:4]:
            say('   ', x[:160])
    for name in sorted(x.name[:-4] for x in logs.glob('*.ops')):
        rows = [x.split() for x in (logs / f'{name}.ops').read_text().splitlines() if not x.endswith(' start')]
        err = collections.Counter(f'{x[1]}:{x[2]}' for x in rows if x[2] != 'ok')
        short = sum(1 for x in rows if x[1] in ('write', 'read') and x[2] == 'ok' and x[-1] != f'n={SIZE}')
        slow = max((float(x[3]) for x in rows), default=0)
        say(f'ops {name}: calls={len(rows)} errors={dict(err)} short={short} slowest={slow:.2f}s')
    for i in (1, 2, 3):
        t = (c.dir / f'n{i}.log').read_text(errors='replace')
        st = [l for l in t.splitlines() if 'accept-starved' in l]
        say(f'member {i}: accept-starved lines={len(st)} first={st[:1]} last={st[-1:]} '
            f'leader-changes={len(re.findall("became leader|stepping down|step down", t))}')
    say('peak conns per member', [max((s[1][i] for s in samples), default=0) for i in range(3)])
    for name in list(mounts):
        mounts[name].close()
    c.stop_all()
    for f in c.dir.glob('*.log'):
        shutil.copy(f, logs / f.name)
