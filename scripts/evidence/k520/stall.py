#!/usr/bin/env python3
"""K520: which calls hang on ONE mount when processes of it wait for a lock, and whether they go on again.

Run like waiters.py (built tree, EFS_STORE_ROOT, TMPDIR):  python3 -u scripts/evidence/k520/stall.py [--rounds 3]
Each case uses a fresh mount 'w' and files of its own. N processes on w wait for a lock on file x; the holder is on mount 'h' (other) or on
w itself (same). Probe processes opened their files before the waiters started; then each makes ONE call:
stat, open, read, write, fsync, close, and unlock of a lock it holds on another file. Then one waiter is SIGKILLed,
then the holder unlocks x. A call that has not returned after BOUND is 'hung'; the case ends by killing this run's own
efs-fuse of w. One JSON line per case. Call times are seconds after the probes were told to go.
Last, per round: with 0 or 1 process waiting, another takes and releases a free lock 40 times ('span').
First, per round, the holder's LOCK_UN, close() and exit with 16, 17 or 20 waiting in flock(), and with one waiter
after 15 locks of a free file ('unlock_case').
"""
import argparse, json, os, signal, subprocess, sys, tempfile, threading, time
from pathlib import Path
sys.path.insert(0, 'tests')
import k33_daemons as k  # noqa: E402

BOUND = 10.0
OPS = ('stat', 'open', 'read', 'write', 'fsync', 'close', 'unlock')

# argv: kind path op. Says 'ready' after its set-up, makes the call on a line from stdin, says 'done <errno>'.
ACTOR = r'''
import fcntl, os, sys
kind, path, op = sys.argv[1:4]
f = fcntl.flock if kind == 'flock' else fcntl.lockf
fd = -1
if op not in ('stat', 'open', 'wait'):
    fd = os.open(path, os.O_RDWR)
if op in ('hold', 'unlock'):
    f(fd, fcntl.LOCK_EX)
if op in ('fsync', 'close'):
    os.pwrite(fd, b'd' * 4096, 0)
if op == 'wait':
    fd = os.open(path, os.O_RDWR)
print('ready', flush=True)
if op != 'wait':
    sys.stdin.readline()
err = 0
try:
    if op == 'stat': os.stat(path)
    elif op == 'open': os.open(path, os.O_RDONLY)
    elif op == 'read': os.posix_fadvise(fd, 0, 0, os.POSIX_FADV_DONTNEED); os.pread(fd, 4096, 0)
    elif op == 'write': os.pwrite(fd, b'w' * 4096, 0)
    elif op == 'fsync': os.fsync(fd)
    elif op == 'close': os.close(fd)
    elif op in ('unlock', 'hold'): f(fd, fcntl.LOCK_UN)
    elif op == 'wait': f(fd, fcntl.LOCK_EX)
except OSError as e:
    err = e.errno
print('done', err, flush=True)
if op in ('wait', 'hold'):
    sys.stdin.readline()                # keep the lock (and the descriptor) until told
    if op == 'wait' and not err:
        f(fd, fcntl.LOCK_UN); print('unlocked', flush=True)
sys.stdin.readline()
'''


class Actor:
    def __init__(self, kind, path, op):
        self.p = subprocess.Popen([sys.executable, '-c', ACTOR, kind, str(path), op], stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, text=True)
        self.lines = []             # (monotonic time, text)
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self):
        for line in self.p.stdout:
            self.lines.append((time.monotonic(), line.strip()))

    def line(self, prefix):
        return next(((t, s) for t, s in list(self.lines) if s.startswith(prefix)), None)

    def wait(self, prefix, bound):
        end = time.monotonic() + bound
        while time.monotonic() < end:
            if self.line(prefix) or self.p.poll() is not None:
                break
            time.sleep(0.01)
        return self.line(prefix)

    def go(self):
        try:
            self.p.stdin.write('\n'); self.p.stdin.flush()
        except OSError:
            pass

    def state(self):
        try:
            return Path(f'/proc/{self.p.pid}/stat').read_text().rsplit(')', 1)[1].split()[0]
        except OSError:
            return 'gone'


def seen(probes, since):
    """Per probe: seconds after `since` at which its call returned (with errno when not 0), else 'hung'."""
    out = {}
    for op, a in probes.items():
        r = a.line('done')
        if not r:
            out[op] = 'hung'
        else:
            err = int(r[1].split()[1])
            out[op] = round(r[0] - since, 3) if not err else f'errno {err}'
    return out


def case(c, w_name, h, kind, n, where):
    m = k.Mount(c, 1, w_name)
    w = m.path
    res = {'kind': kind, 'n': n, 'holder': where}
    actors = []

    def start(path, op):
        a = Actor(kind, path, op)
        actors.append(a)
        return a
    try:
        f = {name: w / f'{w_name}-{name}' for name in ('x', *OPS)}
        for path in f.values():
            path.write_bytes(b'0' * 4096)
        holder = start((h if where == 'other' else w) / f['x'].name, 'hold')
        probes = {op: start(f[op], op) for op in OPS}
        for a in [holder, *probes.values()]:
            assert a.wait('ready', 30), 'set-up did not finish'
        waiters = [start(f['x'], 'wait') for _ in range(n)]
        for a in waiters:
            a.wait('ready', 30 if a is waiters[0] else 5)   # past the pool's size even open() does not return
        res['waiters_ready'] = sum(bool(a.line('ready')) for a in waiters)
        time.sleep(3)
        res['refused'] = sum(bool(a.line('done')) and a.line('done')[1] != 'done 0' for a in waiters)
        t0 = time.monotonic()
        for a in probes.values():
            a.go()
        time.sleep(BOUND)
        res['calls'] = seen(probes, t0)
        # one waiter leaves: killed
        victim = waiters[0]
        t1 = time.monotonic()
        victim.p.send_signal(signal.SIGKILL)
        time.sleep(BOUND)
        res['after_kill'] = {'killed_process': 'exited' if victim.p.poll() is not None else 'state ' + victim.state(),
                             'calls': seen(probes, t0)}
        # the holder unlocks: on the full mount this is itself a call that needs a worker
        t2 = time.monotonic()
        holder.go()
        time.sleep(BOUND)
        r = holder.line('done')
        granted = [a for a in waiters if a.line('done') and a.line('done')[1] == 'done 0']
        res['after_unlock'] = {'holder_unlock': round(r[0] - t2, 3) if r else 'hung',
                               'granted': len(granted), 'calls': seen(probes, t0)}
        # one waiter leaves by getting the lock; it keeps it, so only its own return frees anything. Then it unlocks.
        if granted:
            t3 = time.monotonic()
            granted[0].go()
            u = granted[0].wait('unlocked', BOUND)
            res['granted_unlock'] = round(u[0] - t3, 3) if u else 'hung'
        if any(v == 'hung' for v in res['calls'].values()):
            time.sleep(60)          # does anything give up by itself?
            res['after_60s_more'] = {'calls': seen(probes, t0),
                                     'waiters_returned': sum(bool(a.line('done')) for a in waiters)}
    finally:
        m.p.kill()                  # this run's own efs-fuse; a stalled mount cannot be unmounted otherwise
        m.p.wait(30)
        subprocess.run(['fusermount3', '-uz', str(w)], capture_output=True)
        res['mount_left'] = m.mounted()
        c.mounts.remove(m)
        m.log.close()
        for a in actors:
            a.p.kill()
        res['actors_not_exited'] = 0
        for a in actors:
            try:
                a.p.wait(10)
            except subprocess.TimeoutExpired:
                res['actors_not_exited'] += 1
    return res


# argv: kind path count: take and release a free lock `count` times with blocking calls
LOOP = r'''
import fcntl, os, sys
f = fcntl.flock if sys.argv[1] == 'flock' else fcntl.lockf
fd = os.open(sys.argv[2], os.O_RDWR)
for i in range(1, int(sys.argv[3]) + 1):
    try:
        f(fd, fcntl.LOCK_EX); f(fd, fcntl.LOCK_UN)
    except OSError as e:
        print('failed call', i, 'errno', e.errno); break
    print('ok', i, flush=True)
'''


def span(c, w_name, h, kind, waiting):
    m = k.Mount(c, 1, w_name)
    x, y = m.path / f'{w_name}-x', m.path / f'{w_name}-y'
    for path in (x, y):
        path.write_bytes(b'0' * 4096)
    holder = Actor(kind, h / x.name, 'hold')
    assert holder.wait('ready', 30)
    ws = [Actor(kind, x, 'wait') for _ in range(waiting)]
    for a in ws:
        assert a.wait('ready', 30)
    time.sleep(2)
    p = subprocess.Popen([sys.executable, '-c', LOOP, kind, str(y), '40'], stdout=subprocess.PIPE, text=True)
    try:
        out = p.communicate(timeout=BOUND)[0].split('\n')
        last = [line for line in out if line][-1]
    except subprocess.TimeoutExpired:
        p.kill()
        done = [line for line in p.communicate()[0].split('\n') if line]
        last = f"hung after {done[-1] if done else 'ok 0'}"
    holder.go()
    time.sleep(3)
    res = {'span': kind, 'waiting': waiting, 'free_lock_loop_of_40': last,
           'waiter_returned_after_unlock': sum(bool(a.line('done')) for a in ws)}
    m.p.kill()
    m.p.wait(30)
    subprocess.run(['fusermount3', '-uz', str(m.path)], capture_output=True)
    c.mounts.remove(m)
    m.log.close()
    for a in [holder, *ws]:
        a.p.kill()
        a.p.wait(10)
    return res


# argv: path: hold flock(LOCK_EX); each 'un' line makes one LOCK_UN and prints its errno; 'close' closes the descriptor
HOLDER = r'''
import fcntl, os, sys
fd = os.open(sys.argv[1], os.O_RDWR); fcntl.flock(fd, fcntl.LOCK_EX); print('held', flush=True)
for line in sys.stdin:
    if line.startswith('close'):
        os.close(fd); print('closed', flush=True); continue
    try:
        fcntl.flock(fd, fcntl.LOCK_UN); print('unlock errno 0', flush=True)
    except OSError as e:
        print('unlock errno', e.errno, flush=True)
'''


def unlock(c, w_name, h, n, where, form='unlock', window=False):
    """n processes of w wait in flock() for x, whose holder is on w or on h; then the holder calls LOCK_UN ('unlock'),
    only closes ('close') or is only killed ('exit'). Reports what the call returned, how long it took, and how long
    until one waiter had the lock. window: one process waits (n is 1) and another first takes and releases a free file
    15 times, which uses up the mount's 16 wait numbers."""
    m = k.Mount(c, 1, w_name)
    x, y = m.path / f'{w_name}-x', m.path / f'{w_name}-y'
    for path in (x, y):
        path.write_bytes(b'0' * 4096)
    holder = subprocess.Popen([sys.executable, '-c', HOLDER, str((h if where == 'other' else m.path) / x.name)],
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    lines = []
    threading.Thread(target=lambda: lines.extend(line.strip() for line in iter(holder.stdout.readline, '')),
                     daemon=True).start()
    ws = []

    def got():
        return sum(bool(a.line('done')) and a.line('done')[1] == 'done 0' for a in ws)

    def granted_after(t0):
        while time.monotonic() - t0 < BOUND:
            for a in ws:
                if a.line('done') and a.line('done')[1] == 'done 0':
                    return round(a.line('done')[0] - t0, 3)
            time.sleep(0.005)
        return 'no grant'
    try:
        time.sleep(2)
        assert lines == ['held']
        ws = [Actor('flock', x, 'wait') for _ in range(n)]
        for a in ws:
            assert a.wait('ready', 30)
        time.sleep(3)
        refused = [a.line('done')[1] for a in ws if a.line('done')]
        res = {'unlock_case': n, 'holder': where, 'form': form, 'window': window, 'refused': len(refused),
               'refused_with': sorted(set(refused))}
        if window:
            p = subprocess.run([sys.executable, '-c', LOOP, 'flock', str(y), '15'], capture_output=True, text=True,
                               timeout=BOUND)
            res['free_locks_beside'] = p.stdout.split('\n')[-2]
        t0 = time.monotonic()
        if form == 'exit':
            holder.kill(); holder.wait(BOUND)
            res['call'], res['call_s'] = 'exit', round(time.monotonic() - t0, 3)
        else:
            have = len(lines)
            holder.stdin.write(('un' if form == 'unlock' else 'close') + '\n'); holder.stdin.flush()
            while len(lines) == have and time.monotonic() - t0 < BOUND:
                time.sleep(0.005)
            res['call'] = lines[have] if len(lines) > have else 'hung'
            res['call_s'] = round(time.monotonic() - t0, 3)
        res['waiter_granted_s'] = granted_after(t0)
        res['granted'] = got()
    finally:
        m.p.kill(); m.p.wait(30)
        subprocess.run(['fusermount3', '-uz', str(m.path)], capture_output=True)
        c.mounts.remove(m)
        m.log.close()
        holder.kill()
        for a in ws:
            a.p.kill()
    return res


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--rounds', type=int, default=3)
    ap.add_argument('--span-only', action='store_true')
    ap.add_argument('--unlock-only', action='store_true')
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
        cases = [] if a.span_only else [('fcntl', n, where) for n in (33, 127, 128, 140) for where in ('other', 'same')]
        cases += [] if a.span_only else [('flock', 140, where) for where in ('other', 'same')]
        for rnd in range(1, a.rounds + 1):
            forms = ('unlock', 'close', 'exit')
            cases_u = [(n, 'same', f, False) for n in (16, 17, 20) for f in forms]
            cases_u += [(1, 'same', f, True) for f in forms]
            cases_u += [(n, where, 'unlock', False) for n, where in ((15, 'same'), (16, 'other'))]
            for i, (n, where, form, window) in enumerate(cases_u):
                print(json.dumps({**unlock(c, f'u{rnd}-{i}', h, n, where, form, window), 'round': rnd}), flush=True)
            if a.unlock_only:
                continue
            for i, (kind, n, where) in enumerate(cases):
                r = case(c, f'w{rnd}-{i}', h, kind, n, where)
                r['round'] = rnd
                print(json.dumps(r), flush=True)
            for i, (kind, waiting) in enumerate((('flock', 0), ('flock', 1), ('fcntl', 0), ('fcntl', 1))):
                print(json.dumps({**span(c, f's{rnd}-{i}', h, kind, waiting), 'round': rnd}), flush=True)
    finally:
        c.stop_all()
    print('DONE')


if __name__ == '__main__':
    main()
