#!/usr/bin/env python3
"""The client's part of one run (one arm, one transport) of the 1.0.4 comparison, on fcstor004.
usage: speed.py RUN ARM T BORN SCALE     BORN: epoch second member 1 was started; SCALE shrinks the counts (smoke)
speed.py follow RUN ARM BORN SCALE       the follower read alone (TCP): two mounts on this host
speed.py hold RUN ARM T   on fcstor005: a second mount that keeps the shared-mode files open
Prints one line per cell and one RESULT line. Barrier start and timing as guard102/guard.py. Deletes only what the
unlink cells time (the workload, not cleanup)."""
import json, os, random, re, signal, statistics, subprocess, sys, time

MiB, FILE = 1 << 20, 64 << 20
ADDR = '10.1.223.61:18900'
MEMBERS = ['10.1.223.61:18900', '10.1.223.62:18900', '10.1.223.63:18900']
AGE = 75
STATF = 100
# cell: (operation, processes, count per process) -- the 1.0.3 counts; lookup is new (stat() of a name that is not there)
CELLS = [('create1', 'create', 1, 3000), ('create16', 'create', 16, 200), ('unlink1', 'unlink', 1, 20000),
         ('unlink16', 'unlink', 16, 1300), ('small1', 'small', 1, 2300), ('small16', 'small', 16, 330),
         ('stat1', 'stat', 1, 22000), ('stat16', 'stat', 16, 11000), ('lookup1', 'lookup', 1, 8000),
         ('lookup16', 'lookup', 16, 2000), ('shared1', 'shared', 1, 8), ('shared8', 'shared', 8, 8),
         ('read-onedir', 'read64', 8, 16), ('read-shared', 'read64', 8, 32)]
TCP_CELLS = [c[0] for c in CELLS if not c[0].startswith('read-')]
RDMA_CELLS = ['small1', 'small16', 'read-onedir', 'read-shared']
FOLLOW = 42                 # samples of the follower read; a multiple of 3, so both leaders end on member 1
SHARED = 8                  # files of the shared-mode cells
COUNTED = ('read64', 'shared')   # operations whose requests are counted
LOOKUP = 43
WANT = {'tcp': 'transport tcp (EFS_TRANSPORT=tcp)', 'rdma': 'transport rdma: rdma on mlx5_2 '}
SESSION, GETATTR = 95, 47   # frame type bytes: a session command (RAFT_MKFS), INODE_GETATTR


def worker(op, d, k, n):
    data = b'z' * 4096
    if op == 'read64':
        fd = os.open(d, os.O_RDONLY)
    print('ready', flush=True)
    assert sys.stdin.readline() == 'go\n'
    t0 = time.monotonic()
    if op == 'create':
        for i in range(n):
            os.close(os.open(f'{d}/e{k}-{i}', os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644))
    elif op == 'stat':
        for i in range(n):
            os.stat(f'{d}/s{k}-{i % STATF}')
    elif op == 'lookup':
        for i in range(n):
            try:
                os.stat(f'{d}/none{k}-{i}')
                raise AssertionError('the name exists')
            except FileNotFoundError:
                pass
    elif op == 'unlink':
        for i in range(n):
            os.unlink(f'{d}/u{k}-{i}')
    elif op == 'small':
        for i in range(n):
            f = os.open(f'{d}/m{k}-{i}', os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
            assert os.write(f, data) == 4096
            os.fsync(f)
            os.close(f)
    elif op == 'read64':
        for _ in range(n):
            for off in range(0, FILE, 65536):
                assert len(os.pread(fd, 65536, off)) == 65536
    print(f'done {t0} {time.monotonic()}', flush=True)


def timed(op, dirs, n, ready=None):
    ps = [subprocess.Popen([sys.executable, __file__, 'worker', op, d, str(k), str(n)], text=True,
                           stdin=subprocess.PIPE, stdout=subprocess.PIPE) for k, d in enumerate(dirs)]
    try:
        for p in ps:
            assert p.stdout.readline() == 'ready\n', f'{op}: a worker did not start'
        if ready:
            ready()                        # every file is open, nothing is read yet
        for p in ps:
            p.stdin.write('go\n')
            p.stdin.flush()
        ts = []
        for p in ps:
            out = p.communicate(timeout=300)[0].split()
            assert p.returncode == 0 and out[:1] == ['done'], f'{op}: worker exit {p.returncode} {out}'
            ts.append((float(out[1]), float(out[2])))
    finally:
        for p in ps:
            if p.poll() is None:
                p.kill()
    return max(t[1] for t in ts) - min(t[0] for t in ts)


def put(path, data=b''):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT, 0o644)
    if data:
        assert os.write(fd, data) == len(data)
        os.fsync(fd)
    os.close(fd)


def fill(m, counts, k):
    """One of 16 setup processes: the name sets the guard cells work on."""
    for i in range(STATF):
        put(f'{m}/stat/s{k}-{i}')
    for i in range(counts['unlink16']):
        put(f'{m}/unlink16/u{k}-{i}')
    if k == 0:
        for i in range(counts['unlink1']):
            put(f'{m}/unlink1/u0-{i}')


def setup(m, counts, names):
    for d in ('sk', 'one', 'stat', 'unlink1', 'unlink16'):
        os.makedirs(f'{m}/{d}')
    block = os.urandom(MiB)
    for p in [f'{m}/one/{i}' for i in range(8)] + [f'{m}/shared']:
        put(p, block * (FILE // MiB))
    for i in range(SHARED):
        put(f'{m}/sk/k310-{i}', block[:4096])
    if not names:                              # the name cells run over TCP only
        return
    ps = [subprocess.Popen([sys.executable, __file__, 'fill', m, json.dumps(counts), str(k)]) for k in range(16)]
    assert [p.wait(timeout=600) for p in ps] == [0] * 16


def flag(run, what, wait=0):
    """Flag files in the NFS home, between the two client hosts. wait: seconds to wait for it instead of setting it."""
    d = os.path.expanduser('~/efs/speed104-d253/ctl')
    os.makedirs(d, exist_ok=True)
    name = f'{run.replace("/", "-")}.{what}'
    if not wait:
        open(f'{d}/{name}', 'w').close()
        return
    end = time.time() + wait
    while name not in os.listdir(d):
        assert time.time() < end, f'no {what} flag'
        time.sleep(1)


def hold(run, arm, t):
    r = Run(run, arm, t)
    r.log = f'{r.dir}/b.log'
    flag(run, 'ready', 600)
    r.mount()
    fds = [os.open(f'{r.mnt}/sk/k310-{i}', os.O_RDONLY) for i in range(SHARED)]
    assert all(len(os.pread(f, 4096, 0)) == 4096 for f in fds)
    flag(run, 'held')
    try:
        flag(run, 'done', 900)
    finally:
        for f in fds:
            os.close(f)
        r.umount()


def requests(r, work):
    """The mount's session and GETATTR requests during work(start), from the frame headers strace sees (TCP only; the
    timed run is not traced). work calls start() when its opens are done and returns the reads it made."""
    pid = sh('pgrep', '-u', str(os.getuid()), '-f', f'efs-fuse {ADDR} {r.mnt}$')[1].split()[0]
    out = f'{r.dir}/strace.out'
    got = []

    def start():
        got.append(subprocess.Popen(['timeout', '90', 'strace', '-f', '-qq', '-xx', '-s', '8', '-e',
                                     'trace=sendmsg,sendto,writev', '-o', out, '-p', pid]))
        time.sleep(1)
        got.append(time.monotonic())
    reads = work(start)
    s, t0 = got
    sec = time.monotonic() - t0
    s.send_signal(signal.SIGINT)
    s.wait(timeout=30)
    kinds = [int(k[-2:], 16) for k in re.findall(r'iov_base="((?:\\x..){5})", iov_len=5\}', open(out).read())]
    return {'session': kinds.count(SESSION), 'getattr': kinds.count(GETATTR), 'reads': reads, 'sec': round(sec, 2)}


def probe(r, d, threads, secs):
    text = sh(f'{r.home}/probe', 'read', d, str(threads), str(secs))[1]
    return float(text.split('calls_per_s=')[1].split()[0])


def sh(*cmd, **kw):
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=120, **kw)
    return r.returncode, r.stdout + r.stderr


class Run:
    def __init__(self, run, arm, t):
        self.home = os.path.expanduser('~/efs/speed104-d253')
        self.bin = f'{self.home}/bin-{arm}'
        self.dir = f'/data1/05/speed104-d253/{run}'
        self.t = t
        self.mnt = '/tmp/efs/mounts/speed104-d253/a'
        self.log = f'{self.dir}/a.log'
        os.makedirs(self.dir, exist_ok=True)
        os.makedirs(self.mnt, exist_ok=True)
        self.env = dict(os.environ, EFS_TRANSPORT=t)
        if t == 'rdma':
            self.env['EFS_RDMA_DEV'] = 'mlx5_2'

    def mgmt(self, *a):
        return sh(f'{self.bin}/efs-mgmt', *a, env=self.env)

    def leaders(self):
        """{group: member index 1..3} for groups 0 and 2, from each member's own raft-status."""
        got = {}
        for i, ep in enumerate(MEMBERS, 1):
            out = self.mgmt('raft-status', ep)[1]
            for g in (0, 2):
                if f'group {g} hosted=1 role=LEADER' in out:
                    got[g] = i
        return got

    def place(self, to=1):
        """Both groups led by member `to` (its node id), by the operator's transfer."""
        end = time.time() + 60
        while time.time() < end:
            now = self.leaders()
            if now == {0: to, 2: to}:
                return
            for g, i in now.items():
                if i != to:
                    self.mgmt('raft-step-down', MEMBERS[i - 1], str(g), str(to))
            time.sleep(1)
        raise AssertionError(f'leaders not on member {to}: {now}')

    def mount(self):
        with open(self.log, 'a') as f:
            subprocess.run(['timeout', '60', f'{self.bin}/efs-fuse', ADDR, self.mnt], stdout=f, stderr=f, env=self.env,
                           cwd=self.bin)
        for _ in range(60):
            if os.path.ismount(self.mnt):
                return
            time.sleep(1)
        raise AssertionError(f'mount failed, see {self.log}')

    def umount(self):
        assert sh('fusermount3', '-u', self.mnt)[0] == 0, 'unmount failed'
        for _ in range(120):
            if sh('pgrep', '-u', str(os.getuid()), '-f', f'efs-fuse {ADDR} {self.mnt}$')[0]:
                return
            time.sleep(1)
        raise AssertionError('client still running')


def main(run, arm, t, born, scale):
    r, scale = Run(run, arm, t), float(scale)
    cells = [c for c in CELLS if c[0] in (TCP_CELLS if t == 'tcp' else RDMA_CELLS)]
    counts = {c[0]: max(1, int(c[3] * scale)) for c in CELLS}
    out = {'run': run, 'arm': arm, 't': t, 'cells': {}, 'requests': {}, 'bad': []}
    for _ in range(30):
        rc, text = r.mgmt('raft-mkfs', ADDR)
        if 'raft-mkfs rc=0 ' in text:
            break
        time.sleep(2)
    assert 'raft-mkfs rc=0 ' in text, text[-300:]
    r.place()
    t0 = time.time()
    r.mount()
    setup(r.mnt, counts, t == 'tcp')
    r.umount()
    r.mount()                                  # nothing below was written by this mount before its own cells
    flag(run, 'ready')
    print(f'setup {time.time() - t0:.0f} s', flush=True)
    time.sleep(max(0, AGE - (time.time() - int(born))))
    start = r.leaders()
    print(f'cluster age {time.time() - int(born):.0f} s, leaders {start}', flush=True)
    m = r.mnt
    try:
        for name, op, procs, _ in cells:
            n, t1 = counts[name], time.monotonic()
            if op == 'shared':
                flag(run, 'held', 120)
                d = f'{m}/sk'
                rate, sec = probe(r, d, procs, n), n
                again = lambda start: (start(), int(probe(r, d, procs, 1)))[1]
            else:
                if op == 'read64':
                    dirs = [f'{m}/one/{k}' if name == 'read-onedir' else f'{m}/shared' for k in range(procs)]
                elif op in ('create', 'small'):
                    dirs = [f'{m}/{name}'] * procs
                    os.mkdir(f'{m}/{name}')
                else:
                    dirs = [f'{m}/{name if op == "unlink" else "stat"}'] * procs
                sec = timed(op, dirs, n)
                unit = FILE / MiB if op == 'read64' else 1     # MiB/s for the 64 KiB cells
                rate = procs * n * unit / sec
                if op == 'read64':   # the counted repeat: one pass
                    again = lambda start: (timed(op, dirs, 1, start), procs * (FILE // 65536))[1]
            out['cells'][name] = rate
            if op in COUNTED and t == 'tcp':
                out['requests'][name] = q = requests(r, again)
                print(f'REQUESTS {name} {q}', flush=True)
            print(f'CELL {name} rate={rate:.1f} sec={sec:.2f} wall={time.monotonic() - t1:.1f}', flush=True)
        end = r.leaders()
        print(f'leaders at end {end}', flush=True)
        if start != {0: 1, 2: 1} or end != start:
            out['bad'].append(f'leaders {start} -> {end}')
        text = open(r.log, errors='replace').read()
        if WANT[t] not in text:
            out['bad'].append('mount: no transport line')
    finally:
        flag(run, 'done')
        r.umount()
    print('RESULT ' + json.dumps(out), flush=True)


def follow(run, arm, born, scale):
    """One read() by a second mount, through a member that just gave its leadership away, of a file the first mount
    just created. The mount's frames show which member its first LOOKUP or GETATTR went to; only a sample whose first
    one went to a member that did not lead counts."""
    a = Run(run, arm, 'tcp')
    b = Run(run, arm, 'tcp')
    b.mnt, b.log = a.mnt[:-1] + 'b', f'{a.dir}/b.log'
    os.makedirs(b.mnt, exist_ok=True)
    out = {'run': run, 'arm': arm, 't': 'fol', 'cells': {}, 'requests': {}, 'bad': []}
    for _ in range(30):
        if 'raft-mkfs rc=0 ' in a.mgmt('raft-mkfs', ADDR)[1]:
            break
        time.sleep(2)
    a.place()
    a.mount()
    b.mount()
    time.sleep(max(0, AGE - (time.time() - int(born))))
    start = a.leaders()
    pid = sh('pgrep', '-u', str(os.getuid()), '-f', f'efs-fuse {ADDR} {b.mnt}$')[1].split()[0]
    trace = f'{a.dir}/strace.out'
    s = subprocess.Popen(['timeout', '600', 'strace', '-f', '-qq', '-ttt', '-yy', '-xx', '-s', '8', '-e',
                          'trace=sendmsg,sendto,writev', '-o', trace, '-p', pid])
    time.sleep(1)
    windows = []
    try:
        for i in range(max(3, int(FOLLOW * scale)) // 3 * 3):
            # members 2, 3, 1 in turn: with two, a request the mount keeps routing to one member met the leader every
            # second time. New names in the root, so the name's LOOKUP has no remembered route
            to = (i + 1) % 3 + 1
            a.place(to)
            put(f'{a.mnt}/f{i}', b'r' * 4096)          # the first mount asks the new leader
            w0, t0 = time.time(), time.monotonic()
            fd = os.open(f'{b.mnt}/f{i}', os.O_RDONLY)
            assert os.pread(fd, 4096, 0) == b'r' * 4096
            sec = time.monotonic() - t0
            windows.append((w0, time.time(), to, sec))
            os.close(fd)
    finally:
        s.send_signal(signal.SIGINT)
        s.wait(timeout=30)
        end = a.leaders()
        b.umount()
        a.umount()
    good = follower_samples(open(trace, errors='replace'), windows)
    out['cells']['follow'] = 1 / statistics.median(good) if good else 0
    out['requests']['follow'] = {'follower': len(good), 'samples': len(windows)}
    if start != {0: 1, 2: 1} or end != start:
        out['bad'].append(f'leaders {start} -> {end}')
    if 2 * len(good) < len(windows):
        out['bad'].append(f'only {len(good)} of {len(windows)} reads went to a follower first')
    if any(WANT['tcp'] not in open(r.log, errors='replace').read() for r in (a, b)):
        out['bad'].append('mount: no transport line')
    print('RESULT ' + json.dumps(out), flush=True)


FRAME = re.compile(r'^\d+ +(\d+\.\d+) \w+\(\d+<TCP:\[[^]>]*->([0-9.]+:\d+)\]>.*?iov_base="((?:\\x..){5})", iov_len=5\}')


def follower_samples(lines, windows):
    """Seconds of the samples whose first LOOKUP or GETATTR frame went to a member that did not lead then."""
    frames = [(float(m[1]), m[2], int(m[3][-2:], 16)) for m in map(FRAME.match, lines) if m]
    good = []
    for w0, w1, lead, sec in windows:
        first = next((peer for at, peer, kind in frames if w0 <= at <= w1 and kind in (LOOKUP, GETATTR)), None)
        if first in MEMBERS and first != MEMBERS[lead - 1]:
            good.append(sec)
    return good


def selftest():
    line = ('7 100.5 sendmsg(12<TCP:[10.1.223.64:40000->10.1.223.61:18900]>, {msg_iov=[{iov_base="\\x00\\x00\\x00\\x10\\x2b", '
            'iov_len=5}, {iov_base="", iov_len=0}]}, 0) = 5')
    assert follower_samples([line], [(100, 101, 2, 0.25)]) == [0.25]
    assert follower_samples([line], [(100, 101, 1, 0.25)]) == [] and follower_samples([line], [(101, 102, 2, 1)]) == []
    print('selftest: PASS')


if __name__ == '__main__':
    if sys.argv[1] == 'worker':
        worker(sys.argv[2], sys.argv[3], int(sys.argv[4]), int(sys.argv[5]))
    elif sys.argv[1] == 'hold':
        hold(*sys.argv[2:])
    elif sys.argv[1] == 'follow':
        follow(*sys.argv[2:4], sys.argv[4], float(sys.argv[5]))
    elif sys.argv[1] == 'selftest':
        selftest()
    elif sys.argv[1] == 'fill':
        fill(sys.argv[2], json.loads(sys.argv[3]), int(sys.argv[4]))
    else:
        main(*sys.argv[1:])
