#!/usr/bin/env python3
"""k96-setup-probe.py TREE RUNS [fastpoll] [all] [together]: where test_k96_status_slots_live spends its time before and after the
writers. Runs the test's own setup and stop (no writers) on TREE's harness and binaries, times every step and every
efs-mgmt call, and timestamps each member log line as it appears (5 ms tail). `fastpoll` caps the harness's own
sleeps at 20 ms; the total of a run without writers can hide what that saves, because a joiner's stop waits until
2 s after its admission. `all` prints every run's member log lines, efs-mgmt
results and step ends (default: run 0, without the calls). `together` signals all three members to stop before
waiting for any, as the test does since this change. Needs loopback only (run in a network namespace)."""
import os, shutil, signal, statistics, sys, tempfile, threading, time, types
from pathlib import Path

tree = Path(sys.argv[1]).resolve()
runs = int(sys.argv[2])
sys.path.insert(0, str(tree / 'tests'))
import k33_daemons as k

k.EFSD = tree / 'efsd'
env = {key: value for key, value in os.environ.items() if not key.startswith('EFS_')}
env['EFS_TRANSPORT'] = 'tcp'
if 'fastpoll' in sys.argv[3:]:
    k.time = types.SimpleNamespace(time=time.time, monotonic=time.monotonic, sleep=lambda s: time.sleep(min(s, 0.02)))
calls, answers, said = [], [], {}
real_mgmt = k.mgmt


def mgmt(e, *args):
    t = time.monotonic()
    out = real_mgmt(e, *args)
    calls.append((args[0], time.monotonic() - t, out[0]))
    # what the call answered, only when it changed: the leaders line of status, a step-down's reply
    line = next((x.strip() for x in out[1].splitlines() if x.startswith('leaders:') or 'step' in x or ' leads ' in x), '')
    if args[0] == 'status':
        line = ' | '.join(x.strip() for x in out[1].splitlines() if 'leaders:' in x or ': leads ' in x)
    if args[0] != 'raft-status' and said.get(args[:2]) != (out[0], line):
        said[args[:2]] = out[0], line
        answers.append((time.monotonic(), f'{args[0]} {" ".join(args[1:])} -> rc={out[0]} {line}'))
    return out


k.mgmt = mgmt
steps = {}
for run in range(runs):
    answers.clear()
    said.clear()
    work = Path(tempfile.mkdtemp(prefix='efs-k96sp-'))
    c = k.Cluster(work, 'k96', [1, 2, 3], env)
    t0 = time.monotonic()
    lines, done = [], threading.Event()

    def tail():
        at = {}
        while True:
            last = done.is_set()
            for i in (1, 2, 3):
                p = c.dir / f'n{i}.log'
                if p.exists():
                    with p.open('rb') as f:
                        f.seek(at.get(i, 0))
                        data = f.read()
                    end = data.rfind(b'\n') + 1
                    at[i] = at.get(i, 0) + end
                    lines.extend((time.monotonic() - t0, i, x.decode(errors='replace'))
                                 for x in data[:end].split(b'\n') if x)
            if last:
                return
            time.sleep(0.005)

    th = threading.Thread(target=tail)
    th.start()
    mark, marks = t0, []

    def step(name, fn):
        global mark
        n = len(calls)
        fn()
        now = time.monotonic()
        steps.setdefault(name, []).append((now - mark, len(calls) - n, sum(x[1] for x in calls[n:])))
        marks.append((now - t0, name))
        mark = now

    try:
        for i in (1, 2, 3):
            step(f'start {i}', lambda: c.start(i, join=None if i == 1 else 1, quota='4G'))
        step('wait_members', lambda: c.wait_members((1, 2, 3), 3))
        step('wait_voters', lambda: c.wait_voters((1, 2, 3), lambda n, v: k.voters_ok(n, v, 3)))
        step('place g0 on 1', lambda: k.place_leaders(c, 1, groups=(0,)))
        step('place g2 on 2', lambda: k.place_leaders(c, 2, groups=(2,)))
        step('placement', lambda: c.leader_placement(1))
        if 'together' in sys.argv[3:]:
            def signal_all():
                c.expected.update(c.procs)
                for p in c.procs.values():
                    p.send_signal(signal.SIGTERM)

            step('signal all', signal_all)
        for i in (1, 2, 3):
            step(f'stop {i}', lambda: c.stop(i))
        step('stop_all rest', c.stop_all)
        step('rmtree', lambda: shutil.rmtree(work))
    finally:
        done.set()
        th.join()
        c.stop_all()
    if run == 0 or 'all' in sys.argv[3:]:
        print(f'--- run {run}: member log lines and step ends (s from first start)')
        extra = [(t - t0, '??', x) for t, x in answers] if 'all' in sys.argv[3:] else []
        for t, who, text in sorted([(t, f'n{i}', x) for t, i, x in lines] + [(t, '==', n) for t, n in marks] + extra):
            print(f'{t:7.3f} {who} {text[:230]}')
print(f'--- {runs} runs, {"fast polling" if "fastpoll" in sys.argv[3:] else "harness polling"}: median (min-max) seconds, '
      'efs-mgmt calls and their seconds')
total = [sum(v[r][0] for v in steps.values()) for r in range(runs)]
for name, v in steps.items():
    s = [x[0] for x in v]
    print(f'{name:16} {statistics.median(s):6.3f} ({min(s):.3f}-{max(s):.3f})  calls {statistics.median(x[1] for x in v):g}  '
          f'in calls {statistics.median(x[2] for x in v):.3f}')
print(f'{"total":16} {statistics.median(total):6.3f} ({min(total):.3f}-{max(total):.3f})')
by = {}
for name, sec, rc in calls:
    by.setdefault(name, []).append((sec, rc))
for name, v in by.items():
    print(f'efs-mgmt {name:16} calls {len(v):4}  median {statistics.median(x[0] for x in v):.3f} s  non-zero {sum(1 for x in v if x[1])}')
