#!/usr/bin/env python3
"""K475 live cell: three loopback members. `efs-mgmt status` names a silent voter and never prints
full protection over one.

Arms: all healthy; idle for EFS_K475_IDLE seconds (600); a follower SIGSTOPped and continued; a follower whose Raft
receive persist is held while another process writes (it answers probes and stores nothing); one server stopped; the
first server started on an emptied directory (it refuses) and then on its own again. Uses one FUSE mount. Run from a built tree (make all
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
                                       'Group ', 'Image ', 'Importing')))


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


def raft_status(c, i):
    return k.mgmt(c.env, 'raft-status', c.ep(i))[1]


def leaders(c):
    rc, out = k.mgmt(c.env, 'status', c.ep(1))
    led = {}
    for line in out.splitlines():
        m = re.match(r'\s*node (\d+): leads (.*)', line)
        if m:
            led[int(m.group(1))] = m.group(2) != 'none'
    return led


def heard(c, f):
    """The groups whose leader has an append reply from node f younger than 100 ticks."""
    got = set()
    for n in (1, 2, 3):
        if n == f:
            continue
        for g, block in re.findall(r'^  group (\d+) (.*(?:\n    .*)*)', raft_status(c, n), re.M):
            if 'role=LEADER' in block and any(
                    int(a) < 100 for a in re.findall(rf'peer {f - 1} .* ack_age=(\d+)', block)):
                got.add(int(g))
    return got


def cluster(env, holds):
    work = Path(tempfile.mkdtemp(prefix='efs-k475-', dir=os.environ.get('TMPDIR')))
    c = k.Cluster(work, 'k475', [1, 2, 3], env)
    for n in (1, 2, 3):
        c.start(n, join=None if n == 1 else 1,
                extra_env={'EFS_FAULT_RECV_PERSIST_FILE': str(holds[n])})
    c.wait_members([1, 2, 3], 3)
    return c


def mkdir(c, members, name, timeout=40):
    """A directory made through whichever of members leads: one more row the metadata group must hold everywhere."""
    end = time.time() + timeout
    while True:
        for i in members:   # raft-create does not forward: only the leader answers status=0
            rc, out = k.mgmt(c.env, 'raft-create', c.ep(i), '1', name, '040700')
            if rc == 0 and 'status=0 ' in out:
                return True
        if time.time() > end:
            return False
        time.sleep(0.5)


def digests_differ(c, timeout=60):
    """None once members 1, 2 and 3 give one kvdigest for every group, else what was last seen."""
    end, last = time.time() + timeout, None
    while time.time() < end:
        try:
            got = [k.digest_verdict({i: k.kv_digest(c, i, g) for i in (1, 2, 3)}) for g in (0, 2)]
            if all(v == 'same' for v, _ in got):
                return None
            last = got
        except RuntimeError as e:
            last = str(e)[-200:]
        time.sleep(0.5)
    return last


def emptied_seed(env, holds):
    """6. the first server on an emptied directory does not start (K498) and says to check its drives; the other two
    go on, and status names it down, never full protection. With its directory back it is the old member again."""
    for p in holds.values():
        p.write_text('')
    c = cluster(env, holds)
    try:
        for i in (1, 2, 3):
            c.wait_log(i, r'raft-host: formed: 3 members')
        due = time.time() + 60
        while k.mgmt(c.env, 'raft-mkfs', c.ep(1))[0] != 0 and time.time() < due:
            time.sleep(0.5)
        made = mkdir(c, (1, 2, 3), 'before')
        for i in (1, 2, 3):
            c.stop(i)
        (c.dir / 'n1').rename(c.dir / 'n1.aside')
        c.start(2, join=1)
        c.start(3, join=1)
        c.start(1)
        c.expect_exit(1)        # after start(), which clears it
        try:
            code = c.wait_exit(1)
        except subprocess.TimeoutExpired:
            check('emptied-seed', False, 'the seed started on the emptied directory and is still running')
            return
        said = c.log(1)
        out = until(c, 2, lambda o: '2 up, 1 down' in o, 'emptied seed down')
        made = made and mkdir(c, (2, 3), 'without-the-seed')      # also: 2 and 3 have a leader by now
        rc, out = status(c, 2)
        (c.dir / 'n1').rename(c.dir / 'n1.emptied')
        (c.dir / 'n1.aside').rename(c.dir / 'n1')
        c.start(1)
        until(c, 2, lambda o: 'Cluster state: OK' in o, 'seed back')
        differ = digests_differ(c)
        check('emptied-seed', made and code == 1 and 'has no member identity' in said
              and 'check that its drives are mounted' in said and rc == 1 and '2 up, 1 down' in out
              and 'Protection: DEGRADED: node 1 is not up' in out and differ is None,
              f'exit {code}; directories made {made}; kvdigest after its directory is back: '
              f'{"same on 1, 2 and 3" if differ is None else differ}; rc={rc} ' + brief(out))
    finally:
        c.stop_all()


def slow_import(env, tmp, steps=False):
    """7. a follower behind the log floor gets an image and its import is held for EFS_K475_HOLD seconds (8):
    status says it is being imported, never stalled, and the leader hears a reply throughout.
    8. STEPS: instead the install itself is slowed to one step per 150 ms, from the start to its end: the same, never
    silent either.
    New silent lines count from the first reply of each group's leader on, which also covers an import begun before it.
    No longer covered: a silent line between the restarted process's start and its first reply.
    EFS_K475_STOP=1 (off by default) runs arm 8 alone and stops the member for 3 s in the install: it must FAIL."""
    hold = tmp / f'import-hold{int(steps)}'
    stop = frozen = None
    c = cluster(dict(env, EFS_FAULT_SNAP_BYTES=str(1 << 20), EFS_FAULT_IMPORT_HOLD_FILE=str(hold)),
                {n: tmp / f'ihold{int(steps)}{n}' for n in (1, 2, 3)})
    try:
        for i in (1, 2, 3):
            c.wait_log(i, r'raft-host: formed: 3 members')
        until(c, 1, lambda o: 'Cluster state: OK' in o, 'import cluster healthy')
        led = leaders(c)
        f = next(n for n in (1, 2, 3) if not led.get(n))
        other = next(n for n in (1, 2, 3) if n != f)
        c.stop(f)
        bench = Path(__file__).resolve().parents[2] / 'efs-bench'
        for r in range(1, 41):  # until both leaders' logs no longer hold what node f lacks
            subprocess.run([str(bench), c.ep(other), '--meta', '--files', '2000', '--dirs', '16', '--workers', '16',
                            '--phases', 'mkdir,create', '--keep', '--id', str(r)], env=c.env, check=True,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=600)
            floors = [int(x) for n in (1, 2, 3) if n != f
                      for x in re.findall(r'role=LEADER.*log_floor=(\d+)', raft_status(c, n))]
            if len(floors) == 2 and min(floors) > 20000:
                break
        hold.write_text('steps' if steps else '')
        c.start(f)
        start, seen, ages, acks, stalled = time.time(), set(), [], [], []
        # a silence about the time f was stopped may be logged late: count only once both leaders have heard it.
        # Latched per group, as a member moving an image may answer no append again.
        answered, due = set(), time.time() + 30
        while not {0, 2} <= answered:
            if time.time() > due:
                check('slow-install' if steps else 'slow-import', False,
                      f'no answer from node {f} to the leaders of both groups in 30 s; heard by {sorted(answered)}')
                return
            status(c, other)    # its reads are all a member taking an image answers with success; without them no ack
            answered |= heard(c, f)
            time.sleep(0.05)
        silent0 = lines(c, r'voter node . is silent')
        limit = float(os.environ.get('EFS_K475_HOLD', '8'))
        first_import = None
        stop = steps and os.environ.get('EFS_K475_STOP')
        while time.time() - start < 120:
            if stop and first_import:
                if frozen is None:
                    c.procs[f].send_signal(signal.SIGSTOP)
                    frozen = time.time()
                elif time.time() - frozen >= 3:
                    c.procs[f].send_signal(signal.SIGCONT)
                    stop = None
            for n in (1, 2, 3):
                if n != f:
                    for l in re.findall(rf'peer {f - 1} .*image=3', raft_status(c, n)):
                        ages += [int(a) for a in re.findall(r'match_age=(\d+)', l)]
                        acks += [int(a) for a in re.findall(r' ack_age=(\d+)', l)]
            rc, out = status(c, other)
            seen.update(l.split(':')[0] for l in out.splitlines() if 'image' in l.lower())
            if 'stalled' in out or first_import and 'Silent member' in out:
                stalled.append(brief(out))
            if 'Image sent, being imported' in out and first_import is None:
                first_import = time.time()
            if not steps and first_import and time.time() - first_import >= limit:
                hold.unlink(missing_ok=True)
            if 'Cluster state: OK' in out and (steps or not hold.exists()):
                break
            time.sleep(0.2)
        held = first_import and time.time() - first_import
        applied = re.findall(r'import applied .*steps=\d+ step_max_us=\d+ total_ms=\d+', c.log(f))
        fell_silent = lines(c, r'voter node . is silent') - silent0
        check('slow-install' if steps else 'slow-import',
              first_import is not None and held >= limit and not stalled and bool(applied)
              and fell_silent == 0
              and 'Cluster state: OK' in out and max(ages, default=999) < 100
              and lines(c, r'an image, stalled') == 0,
              f'held {limit} s, back to OK {held and round(held, 1)} s after the first import line; lines seen='
              f'{sorted(seen)}; stalled={stalled[:1]}; longest gap between replies={max(ages, default=None)} ticks '
              f'of 5 ms over {len(ages)} samples, since the last append reply at most {max(acks, default=None)}; '
              f'new silent lines={fell_silent}; {applied}')
    finally:
        hold.unlink(missing_ok=True)
        if frozen and stop:     # left the loop while the member was still stopped
            c.procs[f].send_signal(signal.SIGCONT)
        c.stop_all()


def summary():
    bad = [a for a, ok in RESULT if not ok]
    print(f'K475 live: {len(RESULT) - len(bad)}/{len(RESULT)} arms passed' + (f'; failed: {bad}' if bad else ''))
    return 1 if bad else 0


def main():
    env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
    env['EFS_TRANSPORT'] = 'tcp'
    tmp = Path(tempfile.mkdtemp(prefix='efs-k475-h-', dir=os.environ.get('TMPDIR')))
    if os.environ.get('EFS_K475_STOP'):     # the forced red of arm 8, alone
        slow_import(env, tmp, steps=True)
        return summary()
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
            sparse = []  # polls further apart than the bound: nothing but status's own reads reach the member
            for _ in range(4):
                time.sleep(5)
                sparse.append(status(c, other))
            check('held-sparse', all(rc == 1 and 'Cluster state: DEGRADED' in o and 'Protection: full' not in o
                                     for rc, o in sparse), '; '.join(f'rc={rc} {brief(o)[:90]}' for rc, o in sparse))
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

    emptied_seed(env, holds)
    slow_import(env, tmp)
    slow_import(env, tmp, steps=True)
    return summary()


if __name__ == '__main__':
    sys.exit(main())
