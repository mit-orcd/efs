#!/usr/bin/env python3
"""python3 six_forced.py <built tree> <leader of group 0> <leader of group 2> <stopped member> <hold|before> [stall s]

K205 F1 at six members: one ftruncate() through a mount while one member is stopped.
hold: the forced case of tests/test_k205_forward_cut.py. The truncate is held, just before it proposes, on whichever
member coordinates it; the stopped member gets SIGSTOP; the hold is released.
before: no hold; the member gets SIGSTOP and ftruncate() is called at once.
The stop lasts the whole stall whatever ftruncate() returns, so an uncut forward ends by itself. One JSON line; BROKEN
if the setup failed. EFS_K205_PORTS=lo-hi bounds the listeners. Forward lines need
scripts/evidence/k205/trace_forward.py in the build.
"""
import errno, json, os, re, signal, socket, sys, tempfile, threading, time
from pathlib import Path

tree = Path(sys.argv[1]).resolve()
LEAD0, LEAD2 = int(sys.argv[2]), int(sys.argv[3])
STOP, MODE = int(sys.argv[4]), sys.argv[5]
assert MODE in ('hold', 'before')
STALL = float(sys.argv[6]) if len(sys.argv) > 6 else 40
sys.path.insert(0, str(tree / 'tests'))
import k33_daemons as k  # noqa: E402
import test_k205_forward_cut as t3  # noqa: E402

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

N = 6
IDS = tuple(range(1, N + 1))
work = Path(tempfile.mkdtemp(prefix='efs-k205-six-', dir=os.environ.get('TMPDIR')))
env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
env.setdefault('EFS_TRANSPORT', 'tcp')
env['EFS_RAFT_DBG'] = '1'
gate = work / 'hold-propose'
c = k.Cluster(work, 'c', IDS, env)
out = {'work': str(work), 'lead0': LEAD0, 'lead2': LEAD2, 'stopped': STOP, 'mode': MODE, 'stall_s': STALL, 'verdict': 'BROKEN'}


def errname(e):
    return errno.errorcode.get(e, e)


try:
    for i in IDS:
        c.start(i, join=None if i == 1 else 1, extra_env={t3.HOOK: str(gate)} if MODE == 'hold' else None)
        if i == 3:
            c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
        if i > 3:
            c.wait_log(i, r'raft-host: up raft_id=%d n=%d formed' % (i - 1, i), timeout=60)
    c.wait_members(IDS, N, timeout=120)
    assert all(c.node_id(i) == i for i in IDS)
    c.wait_voters(IDS, lambda i, v: k.voters_ok(i, v, N), timeout=90)
    out['status'] = {i: c.status(i) for i in IDS}
    k.place_leaders(c, LEAD0, groups=(0,), timeout=30)
    k.place_leaders(c, LEAD2, groups=(2,), timeout=30)
    m = k.Mount(c, LEAD0, 'mnt')
    body = k.payload('k205', t3.SIZE)
    fd = os.open(m.path / 'f', os.O_RDWR | os.O_CREAT | os.O_EXCL, 0o644)
    assert os.pwrite(fd, body, 0) == t3.SIZE
    os.fsync(fd)
    out['ino'] = os.fstat(fd).st_ino
    out['leaders_before'] = c.leader_placement(LEAD0)
    assert out['leaders_before'] == {0: LEAD0, 2: LEAD2}, out['leaders_before']
    if MODE == 'hold':
        os.mkfifo(gate)
    call = {}

    def cut():
        at = time.monotonic()
        try:
            os.ftruncate(fd, t3.CUT)
            call['errno'] = None
        except OSError as e:
            call['errno'] = errname(e.errno)
        call['s'] = round(time.monotonic() - at, 2)

    th = threading.Thread(target=cut, daemon=True)
    if MODE == 'hold':
        th.start()
        held = lambda: [i for i in IDS if t3.HOOK + ' held' in c.last_run(i)]
        t3.wait_until('the truncate held on its coordinator', held)
        out['coordinator'] = held()
        assert STOP not in out['coordinator'], 'the stopped member is the coordinator'
    c.procs[STOP].send_signal(signal.SIGSTOP)
    stopped = time.monotonic()
    try:
        if MODE == 'hold':
            t3.release(gate)
        else:
            th.start()
        th.join(STALL)
        time.sleep(max(0, STALL - (time.monotonic() - stopped)))  # the length of the stall under test
    finally:
        c.procs[STOP].send_signal(signal.SIGCONT)
    th.join(60)
    assert not th.is_alive(), 'ftruncate() did not return within 60 s of SIGCONT'
    out['ftruncate'] = call
    out['size_on_fd'] = os.fstat(fd).st_size
    try:
        os.fsync(fd)
        out['fsync'] = 'OK'
    except OSError as e:
        out['fsync'] = errname(e.errno)
    os.close(fd)
    view = k.Mount(c, 1 if STOP != 1 else 3, 'chk')
    data = (view.path / 'f').read_bytes()
    out['fresh_mount'] = {'size': len(data), 'bytes': 'cut prefix' if data == body[:t3.CUT] else
                          'old file' if data == body else 'OTHER'}
    out['verdict'] = 'PASS' if call['errno'] is None and data == body[:t3.CUT] else 'FAIL'
finally:
    lines = {}
    for i in IDS:
        try:
            text = (c.dir / f'n{i}.log').read_text(errors='replace')
        except OSError:
            continue
        lines[i] = [x[x.find('raft-host: ') + 11:][:240] for x in text.splitlines()
                    if re.search(r'forward-cut |forward-slow |truncate-end |became leader', x)][:60]
    out['member_lines'] = lines
    print('K205 six_forced', json.dumps(out), flush=True)
    c.stop_all()
