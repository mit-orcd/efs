#!/usr/bin/env python3
"""K520: after the unlock, do all 16 waiters get the lock in turn, and does anybody hold a lock it was not told of?

Run like stall.py:  python3 -u scripts/evidence/k520/chain.py [--rounds 3] [--variants ex,sh,cut]
Mount w: 16 processes wait in flock(x, LOCK_EX); five others hold flock(LOCK_EX) on five other files. x is held on w by
one LOCK_EX holder ('ex', 'cut') or four LOCK_SH holders ('sh'). 'cut': while they wait, each of the three members is
SIGKILLed and started again in turn, which cuts every connection of the mount. Then the five unlock at once, then the
holders of x at once. Every waiter keeps the lock 50 ms, unlocks, and stays alive with its descriptor open. At the end
mount h takes flock(LOCK_EX|LOCK_NB) on all six files. One JSON line per case; 'bad' lists what broke.
"""
import argparse, fcntl, json, os, signal, subprocess, sys, tempfile, threading, time
from pathlib import Path
sys.path.insert(0, 'tests')
import k33_daemons as k  # noqa: E402

# argv: path mode. Locks (mode sh|ex|wait), says what happened, unlocks on a line from stdin (wait: by itself), stays.
PROC = r'''
import fcntl, json, os, sys, time
fd = os.open(sys.argv[1], os.O_RDWR)
mode = sys.argv[2]
def call(op):
    try:
        fcntl.flock(fd, op); return 0
    except OSError as e:
        return e.errno
print('ready', flush=True)
r = {'lock': call(fcntl.LOCK_SH if mode == 'sh' else fcntl.LOCK_EX), 'got': time.monotonic()}
if mode == 'wait':
    if not r['lock']:
        time.sleep(0.05); r['rel'] = time.monotonic(); r['unlock'] = call(fcntl.LOCK_UN)
    print(json.dumps(r), flush=True)
else:
    print(json.dumps(r), flush=True)
    sys.stdin.readline()
    t = time.monotonic()
    print(json.dumps({'unlock': call(fcntl.LOCK_UN), 'rel': t}), flush=True)
sys.stdin.readline()
'''


class Proc:
    def __init__(self, path, mode):
        self.p = subprocess.Popen([sys.executable, '-c', PROC, str(path), mode], stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, text=True)
        self.lines = []
        threading.Thread(target=lambda: self.lines.extend(iter(self.p.stdout.readline, '')), daemon=True).start()

    def nth(self, n, bound):
        end = time.monotonic() + bound
        while len(self.lines) <= n and time.monotonic() < end:
            time.sleep(0.01)
        return self.lines[n].strip() if len(self.lines) > n else None

    def go(self):
        self.p.stdin.write('\n'); self.p.stdin.flush()


def takes(path):
    try:
        fd = os.open(path, os.O_RDWR)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB); fcntl.flock(fd, fcntl.LOCK_UN)
        finally:
            os.close(fd)
        return 0
    except OSError as e:
        return e.errno


def case(c, name, h, variant):
    m = k.Mount(c, 1, name)
    files = [m.path / f'{name}-{i}' for i in range(6)]
    for path in files:
        path.write_bytes(b'0' * 4096)
    res, bad, procs = {'variant': variant}, [], []

    def start(path, mode):
        p = Proc(path, mode)
        procs.append(p)
        assert p.nth(0, 30) == 'ready'
        return p
    try:
        others = [start(files[i], 'ex') for i in range(1, 6)]
        holders = [start(files[0], 'sh' if variant == 'sh' else 'ex') for _ in range(4 if variant == 'sh' else 1)]
        for p in others + holders:
            assert json.loads(p.nth(1, 30))['lock'] == 0
        waiters = [start(files[0], 'wait') for _ in range(16)]
        time.sleep(3)
        if any(len(p.lines) > 1 for p in waiters):
            bad.append('a waiter returned before any unlock: ' + str([p.lines[1].strip() for p in waiters
                                                                     if len(p.lines) > 1][:3]))
        if variant == 'cut':
            for i in (1, 2, 3):
                c.stop(i, signal.SIGKILL)
                time.sleep(2)
                c.restart(i)
                c.wait_members([1, 2, 3], 3)
                time.sleep(5)
            res['returned_during_cut'] = [p.lines[1].strip()[:80] for p in waiters if len(p.lines) > 1][:4]
        for group in (others, holders):           # each group unlocks at once
            for p in group:
                p.go()
            got = [p.nth(2, 60) for p in group]
            errs = ['hung' if g is None else json.loads(g)['unlock'] for g in got]
            res.setdefault('unlocks', []).append(sorted({str(e) for e in errs}))
            if any(e != 0 for e in errs):
                bad.append(f'unlock: {errs}')
        freed = max(json.loads(p.lines[2])['rel'] for p in holders if len(p.lines) > 2)
        out = [p.nth(1, 90) for p in waiters]
        rs = [json.loads(o) for o in out if o]
        res['returned'] = len(rs)
        res['granted'] = sum(r['lock'] == 0 for r in rs)
        res['released'] = sum(r.get('unlock') == 0 for r in rs)
        errs = sorted({f"lock errno {r['lock']}" for r in rs if r['lock']} |
                      {f"unlock errno {r['unlock']}" for r in rs if r.get('unlock')})
        if res['returned'] != 16 or res['granted'] != 16 or res['released'] != 16:
            bad.append(f"waiters returned {res['returned']} granted {res['granted']} released {res['released']} {errs}")
        spans = sorted((r['got'], r['rel']) for r in rs if r['lock'] == 0)
        if spans and spans[0][0] < freed:
            bad.append('a waiter was granted before the holders of x began to unlock')
        if any(spans[i + 1][0] < spans[i][1] for i in range(len(spans) - 1)):
            bad.append('two waiters held x at once')
        if spans:
            res['chain_s'] = round(spans[-1][1] - freed, 3)
        time.sleep(1)
        res['h_takes'] = [takes(h / f.name) for f in files]
        if any(res['h_takes']):
            bad.append(f"h cannot take a free file (errno per file): {res['h_takes']}")
    finally:
        m.p.kill(); m.p.wait(30)
        subprocess.run(['fusermount3', '-uz', str(m.path)], capture_output=True)
        c.mounts.remove(m)
        m.log.close()
        for p in procs:
            p.p.kill()
    res['bad'] = bad
    return res


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--rounds', type=int, default=3)
    ap.add_argument('--variants', default='ex,sh,cut')
    a = ap.parse_args()
    env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
    env['EFS_TRANSPORT'] = 'tcp'
    work = Path(tempfile.mkdtemp(prefix='efs-k520-', dir=os.environ['TMPDIR']))
    c = k.Cluster(work, 'k520', [1, 2, 3], env)
    try:
        for n in (1, 2, 3):
            c.start(n, join=None if n == 1 else 1)
        c.wait_members([1, 2, 3], 3)
        for i in (1, 2, 3):
            c.wait_log(i, r'raft-host: formed: 3 members')
        h = Path(k.Mount(c, 2, 'h').path)
        for rnd in range(1, a.rounds + 1):
            for variant in a.variants.split(','):
                print(json.dumps({**case(c, f'c{rnd}-{variant}', h, variant), 'round': rnd}), flush=True)
    finally:
        c.stop_all()
    print('DONE')


if __name__ == '__main__':
    main()
