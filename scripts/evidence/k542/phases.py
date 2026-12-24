#!/usr/bin/env python3
"""K542: where tests/test_e3_catchup.py spends its time. Runs the test unchanged but for timers around its steps.

Usage (from the tree, built as for make test-long): python3 scripts/evidence/k542/phases.py [MEMBERS]
Prints one PHASE line per step (calls, seconds) after the test ends. "outer" steps do not contain each other, so
they add up; the others are parts of them. The rounds' two fixed waits (DOWN_S 4 s, TAIL_S 3 s) are not wrapped.
"""
import sys
from pathlib import Path

test = Path(__file__).resolve().parents[3] / 'tests/test_e3_catchup.py'
timers = r'''
import atexit, collections
T = collections.defaultdict(lambda: [0, 0.0])
T_t0 = time.monotonic()
def timed(name, fn, label=None):
    def run(*a, **kw):
        t = time.monotonic()
        try:
            return fn(*a, **kw)
        finally:
            key = label(*a) if label else name
            T[key][0] += 1
            T[key][1] += time.monotonic() - t
    return run
form = timed('outer form the cluster', form)
_verify = verify
def verify(m, names, what):
    t = time.monotonic()
    _verify(m, names, what)
    print(f'VERIFY {what}: {len(names)} files {time.monotonic() - t:.2f} s', flush=True)
    T['outer verify every acknowledged file'][0] += 1
    T['outer verify every acknowledged file'][1] += time.monotonic() - t
_payload = k.payload
def payload(name, size):
    if threading.current_thread() is not threading.main_thread():
        return _payload(name, size)
    return timed('  of verify: recompute expected bytes', _payload)(name, size)
k.payload = payload
k.assert_replicas_identical = timed('outer replica digests equal', k.assert_replicas_identical)
k.Mount.__init__ = timed('outer mount', k.Mount.__init__)
k.Mount.close = timed('outer unmount', k.Mount.close)
c.stop = timed('outer stop the victim', c.stop)
c.restart = timed('outer restart the victim', c.restart)
c.wait_log = timed('outer wait for a log line', c.wait_log)
c.stop_all = timed('outer stop the cluster', c.stop_all)
wait_until = timed('', wait_until, lambda what, *a: 'outer wait: ' + what.split(':')[-1].split(' of ')[0].strip()
                   if ': ' in what else 'outer wait: ' + what)
Load.done = timed('outer stop the writers', Load.done)
shutil.rmtree = timed('outer remove the work directory', shutil.rmtree)
rs = timed('  efs-mgmt raft-status calls', rs)
def T_report():
    wall = time.monotonic() - T_t0
    for name, (n, s) in sorted(T.items(), key=lambda x: -x[1][1]):
        print(f'PHASE {name}: calls={n} seconds={s:.1f}', flush=True)
    outer = sum(s for name, (n, s) in T.items() if name.startswith('outer'))
    print(f'PHASE total={wall:.1f} in-outer-steps={outer:.1f}', flush=True)
atexit.register(T_report)
'''
source = test.read_text()
mark = '\n\ntry:\n    form()\n'
assert source.count(mark) == 1
sys.path.insert(0, str(test.parent))
sys.argv = [str(test)] + sys.argv[1:]
exec(compile(source.replace(mark, '\n' + timers + mark), str(test), 'exec'), {'__name__': '__main__', '__file__': str(test)})
