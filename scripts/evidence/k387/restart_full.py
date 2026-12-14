#!/usr/bin/env python3
"""K387 proof 2: restart one member while the other two are at their connection cap.

Three members on one host (TCP loopback), built with EFS_SERVER_MAX_CONNS=128 (scratch sed). `filler`
holds raw connections to the two members that stay up until they refuse, and keeps them there (a new
dial every 0.2 s, so a freed slot is taken again). The third member is stopped and started again, and
its own raft-status, its peer connections and the three logs are read for WINDOW seconds, then again
after the filler lets go.

Usage, from a built tree: EFS_STORE_ROOT=<dir> TMPDIR=<dir> EFS_EVIDENCE_PORTS=21000-21099 \
    python3 scripts/evidence/k387/restart_full.py follower|leader [full|empty]
`empty` is the control: the same restart with nothing filled."""
import collections, os, re, select, socket, subprocess, sys, tempfile, threading, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'tests'))
import k33_daemons as k  # noqa: E402

who, mode = sys.argv[1], (sys.argv[2] if len(sys.argv) > 2 else 'full')
WINDOW = int(os.environ.get('WINDOW', 60))
IDS = (1, 2, 3)
work = Path(tempfile.mkdtemp(prefix='efs-k387-restart-', dir=os.environ.get('TMPDIR')))
env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
env.setdefault('EFS_TRANSPORT', 'tcp')
c = k.Cluster(work, 'c', IDS, env)
held, refused, stop = {i: [] for i in IDS}, collections.Counter(), threading.Event()


def dial(i, wait=0.1):
    """One connection to member i: kept if the member keeps it, counted if it closes it."""
    s = socket.socket()
    s.settimeout(2)
    try:
        s.connect(('127.0.0.1', c.ports[i]))
        if select.select([s], [], [], wait)[0] and not s.recv(1):
            raise ConnectionError
    except OSError:
        s.close()
        refused[i] += 1
        return False
    held[i].append(s)
    return True


def filler(ids):
    while not stop.is_set():
        for i in ids:
            for s in held[i][:]:  # drop the ones whose member went away
                if select.select([s], [], [], 0)[0]:
                    try:
                        gone = not s.recv(1)
                    except OSError:
                        gone = True
                    if gone:
                        held[i].remove(s)
                        s.close()
            while dial(i, 0.02):
                pass
        time.sleep(0.2)


def status(i):
    rc, out = k.mgmt(c.env, 'raft-status', c.ep(i))
    if rc:
        return 'raft-status refused or failed: ' + out.strip()[:200]
    return ' | '.join(re.sub(r'\s+', ' ', ln.strip())[:170] for ln in out.splitlines() if 'hosted=1' in ln)


def peer_conns(i):
    """Established connections member i opened to each other member."""
    out = subprocess.run(['ss', '-Htnp', 'state', 'established'], capture_output=True, text=True).stdout
    pid = f'pid={c.procs[i].pid},'
    n = collections.Counter()
    for ln in out.splitlines():
        f = ln.split()
        if pid in ln:
            for j in IDS:
                if j != i and f[3].endswith((f':{c.ports[j]}', f':{c.ports[j] + 5000}')):  # +5000: member_listener.py
                    n[j] += 1
    return dict(n)


def lines(i, since):
    """Log lines of member i after `since` characters, numbers folded, most frequent first."""
    n, sample = collections.Counter(), {}
    for ln in c.log(i)[since:].splitlines():
        key = re.sub(r'0x[0-9a-f]+|\d+', 'N', re.sub(r'^\S*\d\d:\d\d:\d\d\S*', '', ln))[:110]
        n[key] += 1
        sample.setdefault(key, ln[:210])
    return [(v, sample[key]) for key, v in n.most_common(14)]


try:
    for i in IDS:
        c.start(i, join=None if i == 1 else 1, quota='1G')
        if i == 3:
            c.wait_voters(IDS, lambda i, v: len(v) >= 2 and all(sv and m == 7 for sv, m in v.values()), timeout=120)
    k.place_leaders(c, 3)
    r = 3 if who == 'leader' else 1
    others = [i for i in IDS if i != r]
    nids = {i: c.node_id(i) for i in IDS}
    time.sleep(3)
    print(f'case {who} {mode}: node ids {nids}; restart member {r}; before: n{r} {status(r)}', flush=True)
    print(f'peer connections before: {({i: peer_conns(i) for i in IDS})}', flush=True)
    at = {i: len(c.log(i)) for i in IDS}
    if mode == 'full':
        threading.Thread(target=filler, args=(others,), daemon=True).start()
        end = time.time() + 20
        while not all(refused[i] for i in others):
            assert time.time() < end, 'members never refused'
            time.sleep(0.1)
        print(f'full: held {({i: len(held[i]) for i in others})}', flush=True)
    c.stop(r)
    time.sleep(8)  # the outage: an election among the two, and every slot member r freed is taken again
    print(f'down 8 s: held {({i: len(held[i]) for i in others})}', flush=True)
    t0 = time.time()
    c.start(r, join=None)
    for t in (3, 10, 30, WINDOW):
        time.sleep(max(0, t0 + t - time.time()))
        print(f't+{t}s n{r}: {status(r)}', flush=True)
        print(f't+{t}s peer connections {({i: peer_conns(i) for i in IDS if i in c.procs})} '
              f'held {({i: len(held[i]) for i in others})} refused {dict(refused)}', flush=True)
    for i in IDS:
        print(f'-- n{i} log during the window:', flush=True)
        for v, ln in lines(i, at[i]):
            print(f'{v:6d}  {ln}', flush=True)
    for ln in [x for x in c.log(r)[at[r]:].splitlines() if re.search(r'raft-host: up|rejoined|Rejoined|joined cluster|ready', x)][:6]:
        print(f'n{r} milestone: {ln[:200]}', flush=True)
    stop.set()
    time.sleep(1)
    for i in IDS:
        for s in held[i]:
            s.close()
    time.sleep(10)
    for i in IDS:
        print(f'released +10 s n{i}: {status(i)}', flush=True)
finally:
    stop.set()
    c.stop_all()
