"""The switch experiment for the slow write mode: the unforced rate run with a chosen pause between the cluster
forming and the mount, then two files written in turn by that mount. argv: tree size_MiB; RATE_WAIT seconds (0).
RATE_LEAD1=1 puts both leaders on member 1 before the wait; RATE_KILL=1 kills member 2 and starts it again just
before the write. Prints each file's write+fsync MiB/s, how old the cluster was when its first write began, and each
group's commits during the first write."""
import json, os, re, signal, sys, tempfile, time
from pathlib import Path
tree = Path(sys.argv[1]).resolve()
sys.path.insert(0, str(tree / 'tests'))
import k33_daemons as k
k.EFSD = tree / 'efsd'  # the plain daemon, not the fault build
n = int(sys.argv[2])
block = os.urandom(1 << 20)
work = Path(tempfile.mkdtemp(prefix='efs-rate-', dir=os.environ['TMPDIR']))
c = k.Cluster(work, 'c', [1, 2, 3], dict(os.environ))
mounts = []


def commits(i=1):
    return {g: int(x) for g, x in re.findall(r'group (\d) hosted=1 .*?commit=(\d+)',
                                              k.mgmt(c.env, 'raft-status', c.ep(i))[1])}


try:
    born = time.monotonic()
    c.start(1); c.start(2, join=1); c.start(3, join=1)
    for i in (1, 2, 3):
        c.wait_log(i, r'raft-host: formed: 3 members')
    c.wait_members([1, 2, 3], 3)
    if os.environ.get('RATE_NOQUERY'):   # commands-policy mask 0: the query publisher builds nothing
        for i in (1, 2, 3):   # only the meta leader accepts it
            rc, text = k.mgmt(dict(os.environ), 'commands-policy', c.ep(i), 'set', '0', '0')
            if not rc:
                break
        print('POLICY', i, rc, text.strip())
        assert not rc, text
    if os.environ.get('RATE_LEAD1'):
        k.place_leaders(c, 1, groups=(0, 2), timeout=30)
    time.sleep(float(os.environ.get('RATE_WAIT', '0')))
    w = k.Mount(c, 1, 'w'); mounts.append(w)
    if os.environ.get('RATE_MOVE'):   # both groups' leaders to the member that led neither, just before the write
        led = set(c.leader_placement(1).values())
        k.place_leaders(c, next(i for i in (2, 3, 1) if c.node_id(i) not in led), groups=(0, 2), timeout=30)
        print('MOVED', sorted(led), sorted(c.leader_placement(1).values()))
    restarted = None
    if os.environ.get('RATE_KILL'):
        c.stop(2, signal.SIGKILL)
        restarted = time.monotonic()
        c.restart(2)
        c.wait_members([1, 2, 3], 3)
    before = commits()
    # member 2 is back when both its groups have committed what the leader had just before the write
    m2 = commits(2) if os.environ.get('RATE_LEAD1') else None
    back = None if m2 is None else all(m2.get(g, -1) >= x for g, x in before.items())
    age = time.monotonic() - born
    since = None if restarted is None else round(time.monotonic() - restarted, 2)
    fd = os.open(w.path / 'f', os.O_WRONLY | os.O_CREAT, 0o644)
    marks = [('open', time.time())]
    t = time.monotonic()
    for i in range(n):
        assert os.write(fd, block) == len(block)
        if (i + 1) * len(block) % (64 << 20) == 0:
            marks.append((f'{(i + 1) * len(block) >> 20}M', time.time()))
    marks.append(('fsync', time.time()))
    os.fsync(fd)
    tw = time.monotonic() - t
    marks.append(('done', time.time()))
    delta = {g: x - before[g] for g, x in commits().items()}
    print('MARKS', json.dumps(marks))
    os.close(fd)
    fd = os.open(w.path / 'g', os.O_WRONLY | os.O_CREAT, 0o644)
    t = time.monotonic()
    for i in range(n):
        assert os.write(fd, block) == len(block)
    os.fsync(fd)
    tw2 = time.monotonic() - t
    os.close(fd)
    r = k.Mount(c, 2, 'r'); mounts.append(r)  # a second mount: nothing cached on it
    fd = os.open(r.path / 'f', os.O_RDONLY)
    got, last = 0, b''
    t = time.monotonic()
    while True:
        b = os.read(fd, 1 << 20)
        if not b:
            break
        got += len(b); last = b
    tr = time.monotonic() - t
    os.close(fd)
    assert got == n << 20 and last[-4096:] == block[-4096:], (got,)
    run = {'m2_back': back, 'm2': m2, 'before': before, 'delta': delta, 'since_restart': since, 'wait': float(os.environ.get('RATE_WAIT', '0')), 'age': round(age, 2), 'second': round(n / tw2, 1), 'tree': tree.name, 'write_fsync': round(n / tw, 1), 'read': round(n / tr, 1), 'mount_member': 1,
           'leaders': c.leader_placement(1)}
    run['commit'] = commits()
    run['raft_log_bytes'] = sum(p.stat().st_size for p in (c.dir / 'n1/mdraft').resolve().rglob('raft*.log'))
    print('RUN ' + json.dumps(run), flush=True)
    print(f'RATE write+fsync {n / tw:.1f} MiB/s ({tw:.2f} s), read {n / tr:.1f} MiB/s ({tr:.2f} s)', flush=True)
finally:
    for m in reversed(mounts):
        m.close()
    c.stop_all()
