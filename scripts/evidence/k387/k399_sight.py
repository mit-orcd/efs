#!/usr/bin/env python3
"""K399 mounted sighting (scratch): a leader whose followers cannot reach it, while its heartbeats still go out.

Run at a tree root (member_listener.py lines applied; make, make tests/faults/efsd):
  EFS_STORE_ROOT=<dir> TMPDIR=<dir> EFS_EVIDENCE_PORTS=21000-21099 python3 k399_sight.py [control]
Three members, both groups led by member 1, a mount through member 2 writing and fsyncing from two threads. Then
member 1's accept() is made to fail (LD_PRELOAD, as in k106), and one raft frame from each follower is held in member
1's handler (EFS_FAULT_HOLD_REQUEST_FILE, never released), so each follower's 250 ms reply wait drops its link and the
redial cannot be accepted. `control`: the frames are held but accept() works. Watched for 90 s."""
import os, re, subprocess, sys, tempfile, threading, time
from pathlib import Path
sys.path.insert(0, 'tests')
import k33_daemons as k  # noqa: E402

control = sys.argv[1:] == ['control']
src = Path('tests/test_k106_accept_starved.py').read_text()
SHIM = src[src.index("SHIM = r'''") + len("SHIM = r'''"):src.index("'''\nif sys.platform")]
work = Path(tempfile.mkdtemp(prefix='efs-k399-', dir=os.environ['TMPDIR']))
(work / 'noaccept.c').write_text(SHIM)
subprocess.run(['cc', '-shared', '-fPIC', '-O1', '-o', str(work / 'noaccept.so'), str(work / 'noaccept.c'), '-ldl'], check=True)
flag, gate = work / 'noaccept1', work / 'gate'
env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
env['EFS_TRANSPORT'] = 'tcp'
IDS = (1, 2, 3)
c = k.Cluster(work, 'c', IDS, env)
ops, stop = [], threading.Event()


def status(i):
    try:  # a member that accepts nothing answers no new status connection
        rc, out = k.mgmt(c.env, 'raft-status', c.ep(i))
    except subprocess.TimeoutExpired:
        return 'no answer'
    if rc:
        return 'refused or failed'
    return ' | '.join(f'g{g} {role} leader={ld} term={t} commit={cm}' for g, role, ld, t, cm in
                      re.findall(r'group (\d+) hosted=1 role=(\w+) leader=(-?\d+) term=(\d+) .*?commit=(\d+)', out))


def writer(m, t):
    n = 0
    while not stop.is_set():
        n += 1
        start = time.time()
        err = 0
        try:
            fd = os.open(f'{m.path}/w{t}-{n}', os.O_CREAT | os.O_WRONLY, 0o644)
            try:
                os.write(fd, b'x' * 4096)
                os.fsync(fd)
            finally:
                os.close(fd)
        except OSError as e:
            err = e.errno
        ops.append((start, time.time() - start, err))
        time.sleep(0.02)


try:
    for i in IDS:
        extra = {'LD_PRELOAD': str(work / 'noaccept.so'), 'K106_NOACCEPT': str(flag), 'EFS_FAULT_HOLD_REQUEST_FILE': str(gate)} if i == 1 else {}
        c.start(i, join=None if i == 1 else 1, quota='1G', extra_env=extra)
        if i == 3:
            c.wait_voters(IDS, lambda i, v: len(v) >= 2 and all(sv and m == 7 for sv, m in v.values()), timeout=120)
    k.place_leaders(c, 1)
    m = k.Mount(c, 2, f'mnt-{time.time_ns()}')
    th = [threading.Thread(target=writer, args=(m, t), daemon=True) for t in range(2)]
    [t.start() for t in th]
    time.sleep(10)
    print(f'before: {len(ops)} calls, {sum(1 for o in ops if o[2])} failed; n1 {status(1)}', flush=True)
    at = {i: len(c.log(i)) for i in IDS}
    t0 = time.time()
    for n in (1, 2):  # both holds first: a dial refused while a follower still answers hands leadership over at once
        fifo = work / f'fifo{n}'
        os.mkfifo(fifo)
        gate.write_text(f'93 -1 0 {fifo}\n')  # 93 = EFS_MSG_RAFT
        end = time.time() + 5
        while gate.exists():
            assert time.time() < end, f'hold {n} never matched'
            time.sleep(0.005)
    if not control:
        flag.touch()  # inside the 250 ms the followers wait before they drop their link
    for t in (2, 10, 40, 90):
        time.sleep(max(0, t0 + t - time.time()))
        done = [o for o in ops if o[0] + o[1] >= t0]
        bad = [o for o in done if o[2]]
        hung = [t for t in th if t.is_alive()]
        print(f't+{t}s: calls ended {len(done)}, failed {len(bad)} (errno {sorted({o[2] for o in bad})}, '
              f'longest {max((o[1] for o in done), default=0):.1f} s), last ended {time.time() - max((o[0] + o[1] for o in ops), default=t0):.1f} s ago, '
              f'writers alive {len(hung)}', flush=True)
        for i in IDS if control else IDS[1:]:
            print(f'   n{i} {status(i)}', flush=True)
    for i in IDS:
        lines = c.log(i)[at[i]:].splitlines()
        keep = [x for x in lines if re.search(r'accept-starved|k387-peer|steps down|became leader|prevote|handed|stayed leader|HOLD_REQUEST', x)]
        print(f'-- n{i}: {len(keep)} lines of interest', flush=True)
        for x in keep[:6]:
            print('  ', x[:180], flush=True)
        print('   declfail/connectfail:', sum('k387-peer' in x for x in keep), flush=True)
    stop.set()
    flag.unlink(missing_ok=True)
    for n in (1, 2):  # release the held handlers
        try:
            os.close(os.open(work / f'fifo{n}', os.O_WRONLY | os.O_NONBLOCK))
        except OSError:
            pass
    time.sleep(10)
    print(f'healed +10 s: calls ended since t0 {sum(1 for o in ops if o[0] > t0)}; n1 {status(1)}', flush=True)
    m.close()
finally:
    stop.set()
    flag.unlink(missing_ok=True)
    c.stop_all()
