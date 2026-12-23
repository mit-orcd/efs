#!/usr/bin/env python3
"""K475 live cell: three loopback members. `efs-mgmt status` names a silent voter and never prints
full protection over one.

Arms: all healthy; idle for EFS_K475_IDLE seconds (600); a follower SIGSTOPped and continued; a follower whose Raft
receive persist is held while another process writes (it answers probes and stores nothing); one server stopped; the
first server restarted on an emptied directory. Uses one FUSE mount. Run from a built tree (make all
tests/faults/efsd) with EFS_STORE_ROOT and TMPDIR set."""
import os
import re
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import k33_daemons as k  # noqa: E402

SILENT = r'raft-host: group \d+: voter node %d is silent'
BACK = r'raft-host: group \d+: voter node %d answers again'
RESULT = []


def status(c, i):
    rc, out = k.mgmt(c.env, 'status', c.ep(i))
    return rc, out


def brief(out):
    return ' | '.join(l.strip() for l in out.splitlines()
                      if l.startswith(('Cluster state', 'Protection', 'Silent member', 'Not ', 'Behind', 'Receiving',
                                       'Group ')))


def until(c, i, pred, what, timeout=40):
    """The first status that satisfies pred, else the last one after timeout (the arm's check then fails)."""
    end, out = time.time() + timeout, ''
    while time.time() < end:
        rc, out = status(c, i)
        if pred(out):
            return out
        time.sleep(0.5)
    print(f'note: {what}: not seen in {timeout} s', flush=True)
    return out


def check(arm, ok, text):
    RESULT.append((arm, ok))
    print(f'{"PASS" if ok else "FAIL"} {arm}: {text}', flush=True)


def lines(c, pattern, ids=(1, 2, 3)):
    return sum(len(re.findall(pattern, c.log(i))) for i in ids if (c.dir / f'n{i}.log').exists())


def leaders(c):
    rc, out = k.mgmt(c.env, 'status', c.ep(1))
    led = {}
    for line in out.splitlines():
        m = re.match(r'\s*node (\d+): leads (.*)', line)
        if m:
            led[int(m.group(1))] = m.group(2) != 'none'
    return led


def cluster(env, holds):
    work = Path(tempfile.mkdtemp(prefix='efs-k475-', dir=os.environ.get('TMPDIR')))
    c = k.Cluster(work, 'k475', [1, 2, 3], env)
    for n in (1, 2, 3):
        c.start(n, join=None if n == 1 else 1,
                extra_env={'EFS_FAULT_RECV_PERSIST_FILE': str(holds[n])})
    c.wait_members([1, 2, 3], 3)
    return c


def main():
    env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
    env['EFS_TRANSPORT'] = 'tcp'
    tmp = Path(tempfile.mkdtemp(prefix='efs-k475-h-', dir=os.environ.get('TMPDIR')))
    holds = {n: tmp / f'hold{n}' for n in (1, 2, 3)}
    c = cluster(env, holds)
    try:
        # 1. healthy
        out = until(c, 1, lambda o: 'Cluster state: OK' in o and 'Protection: full' in o, 'healthy OK')
        time.sleep(3)
        outs = [status(c, i)[1] for i in (1, 2, 3)]
        check('healthy', all('Cluster state: OK' in o and 'Protection: full' in o and 'Silent member' not in o
                             for o in outs) and lines(c, r'voter node \d+ is silent') == 0,
              brief(outs[1]) + f'; silent log lines={lines(c, r"voter node . is silent")}')
        led = leaders(c)
        f = next(n for n in (1, 2, 3) if not led.get(n))
        other = next(n for n in (1, 2, 3) if n != f)
        print(f'follower chosen: node {f}; leaders {led}')

        # 2. idle control: nothing is written, so nobody is ever "not storing"
        idle, bad, end = int(os.environ.get('EFS_K475_IDLE', '600')), [], None
        end = time.time() + idle
        while time.time() < end:
            rc, out = status(c, other)
            if rc or 'Cluster state: OK' not in out:
                bad.append(brief(out))
            time.sleep(5)
        check('idle', not bad and lines(c, r'voter node . (is silent|stores nothing)') == 0,
              f'{idle} s, bad polls={len(bad)} {bad[:1]}')

        # 3. frozen follower and its return: it answers nobody, so it is DOWN only; the leader still logs it
        c.procs[f].send_signal(signal.SIGSTOP)
        out = until(c, other, lambda o: '2 up, 1 down' in o, 'frozen follower down')
        time.sleep(3)
        rc, out = status(c, other)
        check('frozen', rc == 1 and 'Cluster state: DEGRADED' in out and 'Silent member' not in out
              and f'Protection: DEGRADED: node {f} is not up' in out
              and lines(c, SILENT % f) >= 1, f'rc={rc} ' + brief(out) + f'; log lines={lines(c, SILENT % f)}')
        c.procs[f].send_signal(signal.SIGCONT)
        out = until(c, other, lambda o: 'Cluster state: OK' in o, 'frozen return')
        time.sleep(3)
        check('frozen-return', 'Protection: full' in out and lines(c, BACK % f) >= 1,
              brief(out) + f'; return lines={lines(c, BACK % f)}')

        # 4. held persist: the follower answers every probe and stores nothing, while another process writes.
        # status is polled once a second for a minute: that polling is what used to hide it.
        m = k.Mount(c, other, 'm0', env=env)
        writer = subprocess.Popen(['sh', '-c', 'i=0; while :; do mkdir "$0/d$i"; i=$((i+1)); sleep 0.2; done',
                                   str(m.path)])
        try:
            time.sleep(3)
            rc, out = status(c, other)
            check('writing', rc == 0 and 'Cluster state: OK' in out, f'rc={rc} ' + brief(out))
            holds[f].write_text('PAUSE\n')
            start, polls = time.time(), []
            while time.time() - start < 60:
                t = time.time() - start
                rc, out = status(c, other)
                named = f'Not storing: node {f},' in out or f'Silent member: node {f},' in out
                polls.append((t, rc == 1 and named and 'Cluster state: DEGRADED (3 up' in out
                              and 'Protection: full' not in out, brief(out)))
                time.sleep(1)
            late = [x for x in polls if x[0] >= 4]
            first = next((x[0] for x in polls if x[1]), None)
            check('held-persist', bool(late) and all(x[1] for x in late) and (tmp / f'hold{f}.entered').exists(),
                  f'polls={len(polls)} first DEGRADED at {first and round(first, 1)} s, misses after 4 s='
                  f'{[(round(x[0]), x[2]) for x in late if not x[1]][:2]}; last: {polls[-1][2]}')
            holds[f].write_text('')
            out = until(c, other, lambda o: 'Cluster state: OK' in o, 'held return')
            time.sleep(1)
            stuck = lines(c, r'voter node %d stores nothing' % f)
            again = lines(c, r'voter node %d stores again' % f)
            check('held-return', 'Protection: full' in out and stuck >= 1 and again == stuck,
                  brief(out) + f'; log lines stores nothing={stuck} stores again={again}')
        finally:
            writer.kill()
            writer.wait()
            m.close()

        # 5. one server stopped: listed as DOWN only, the protection line as before
        c.stop(f)
        out = until(c, other, lambda o: '2 up, 1 down' in o, 'one stopped')
        time.sleep(3)
        rc, out = status(c, other)
        check('one-down', rc == 1 and 'Cluster state: DEGRADED' in out and 'Silent member' not in out
              and f'Protection: DEGRADED: node {f} is not up' in out
              and 'Not storing' not in out, f'rc={rc} ' + brief(out))
    finally:
        c.stop_all()

    # 6. the first server on an emptied directory (status_show.py of K352)
    for p in holds.values():
        p.write_text('')
    c = cluster(env, holds)
    try:
        for i in (1, 2, 3):
            c.wait_log(i, r'raft-host: formed: 3 members')
        for i in (1, 2, 3):
            c.stop(i)
        (c.dir / 'n1').rename(c.dir / 'n1.aside')
        c.start(2, join=1)
        c.start(3, join=1)
        c.start(1)
        out = until(c, 2, lambda o: 'Silent member: node 1' in o, 'emptied seed named', timeout=30)
        rc, _ = status(c, 2)
        check('emptied-seed', 'Cluster state: DEGRADED' in out and 'Silent member: node 1' in out
              and 'Protection: full' not in out, f'rc={rc} ' + brief(out))
    finally:
        c.stop_all()
    bad = [a for a, ok in RESULT if not ok]
    print(f'K475 live: {len(RESULT) - len(bad)}/{len(RESULT)} arms passed' + (f'; failed: {bad}' if bad else ''))
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main())
