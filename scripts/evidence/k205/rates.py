#!/usr/bin/env python3
"""python3 rates.py <built tree> [seconds] [op:workers,...]: utimens() and O_APPEND write() calls per second on a healthy cluster.

Six members on one host (group 0 led by member 2, group 2 by member 3, as forced_prepare.py), one mount through member
1. Each worker is a process with its own file; cells: utimens, append (4 KiB write() on an O_APPEND descriptor) and
append+fsync, each with 1 and 8 workers, `seconds` (default 15) a cell. Prints `K205 rates {...}`: calls per second
per cell and the calls that failed, by errno; the third argument runs only those cells (utimens:8). EFS_K205_KEEP=1
keeps the stores and logs and prints their directory. EFS_K205_PORTS=lo-hi bounds the listeners. Needs
`make all tests/faults/efsd`: the cluster helper starts the EFS_FAULTS build, with no fault armed. Linux, FUSE."""
import collections, json, os, shutil, socket, subprocess, sys, tempfile, time
from pathlib import Path

tree = Path(sys.argv[1]).resolve()
SECONDS = float(sys.argv[2]) if len(sys.argv) > 2 else 15
CELLS = [(x.split(':')[0], int(x.split(':')[1])) for x in sys.argv[3].split(',')] if len(sys.argv) > 3 else \
    [(op, n) for op in ('utimens', 'append', 'append+fsync') for n in (1, 8)]
sys.path.insert(0, str(tree / 'tests'))
import k33_daemons as k  # noqa: E402

if os.environ.get('EFS_K205_PORTS'):
    first, last = (int(x) for x in os.environ['EFS_K205_PORTS'].split('-'))
    pool = iter(range(first, last + 1))

    def free_port(host=k.HOST, udp=False):
        for port in pool:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM if udp else socket.SOCK_STREAM) as s:
                s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                try:
                    s.bind((host, port))
                except OSError:
                    continue
            return port
        raise AssertionError('EFS_K205_PORTS exhausted')

    k.free_port = free_port

# argv: path, op, start (wall clock), seconds
WORKER = r'''
import errno, os, sys, time
path, op, start, seconds = sys.argv[1], sys.argv[2], float(sys.argv[3]), float(sys.argv[4])
fd = os.open(path, os.O_WRONLY | os.O_APPEND)
body = b'x' * 4096
time.sleep(max(0, start - time.time()))
done = 0
failed = []
end = time.monotonic() + seconds
while time.monotonic() < end:
    try:
        if op == 'utimens':
            os.utime(path, ns=(1700000000000000000 + done, 1700000000000000000 + done))
        else:
            assert os.write(fd, body) == len(body)
            if op == 'append+fsync':
                os.fsync(fd)
        done += 1
    except OSError as e:
        failed.append(errno.errorcode.get(e.errno, str(e.errno)))
os.close(fd)
print(done, ','.join(failed))
'''

assert k.fuse_ok(), 'FUSE unavailable'
IDS = (1, 2, 3, 4, 5, 6)
work = Path(tempfile.mkdtemp(prefix='efs-k205r-', dir=os.environ.get('TMPDIR')))
env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
c = k.Cluster(work, 'c', IDS, env)
out = {'seconds': SECONDS, 'cells': {}}
try:
    for i in IDS:
        c.start(i, join=None if i == 1 else 1, quota='8G')
        if i == 3:
            c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)}, timeout=120)
        if i > 3:
            c.wait_log(i, r'raft-host: up raft_id=%d n=%d formed' % (i - 1, i), timeout=60)
    c.wait_members(IDS, 6, timeout=120)
    c.wait_voters(IDS, lambda i, v: k.voters_ok(i, v, 6), timeout=90)
    k.place_leaders(c, 2, groups=(0,))
    k.place_leaders(c, 3, groups=(2,))
    m = k.Mount(c, 1, 'mnt')
    for op, n in CELLS:
        files = [m.path / f'{op}-{n}-{w}' for w in range(n)]
        for f in files:
            with open(f, 'wb') as h:
                h.write(b'0' * 4096)
                h.flush()
                os.fsync(h.fileno())
        start = time.time() + 1.5
        workers = [subprocess.Popen([sys.executable, '-c', WORKER, str(f), op, str(start), str(SECONDS)],
                                    stdout=subprocess.PIPE, text=True) for f in files]
        said = [w.communicate(timeout=SECONDS + 120)[0].split() for w in workers]
        assert all(w.returncode == 0 for w in workers), f'{op} x{n}: a worker failed'
        done = sum(int(s[0]) for s in said)
        errnos = collections.Counter(x for s in said if len(s) > 1 for x in s[1].split(','))
        out['cells'][f'{op} x{n}'] = {'per_s': round(done / SECONDS, 1), 'failed': dict(errnos)}
        print(f'{op} x{n}: {out["cells"][f"{op} x{n}"]}', file=sys.stderr, flush=True)
    assert c.leader_placement(1) == {0: 2, 2: 3}, 'a leader moved during the run'
    print('K205 rates ' + json.dumps(out), flush=True)
finally:
    c.stop_all()
    if os.environ.get('EFS_K205_KEEP'):
        print('kept', work, file=sys.stderr)
    else:
        shutil.rmtree(work, ignore_errors=True)
