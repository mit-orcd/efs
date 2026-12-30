#!/usr/bin/env python3
"""The client's part of one run (one arm, one transport) of the 1.0.3 comparison, on fcstor004.
usage: speed.py RUN ARM T BORN SCALE     BORN: epoch second member 1 was started; SCALE shrinks the counts (smoke)
speed.py hold RUN ARM T   on fcstor005: a second mount that keeps the shared-mode files open
Prints one line per cell and one RESULT line. Barrier start and timing as guard102/guard.py. Deletes only what the
unlink cells time."""
import json, os, random, re, signal, subprocess, sys, time

MiB, FILE = 1 << 20, 64 << 20
ADDR = '10.1.223.61:18600'
MEMBERS = ['10.1.223.61:18600', '10.1.223.62:18600', '10.1.223.63:18600']
AGE = 75
STATF, RENF, MANY = 100, 100, 1000
# cell: (operation, processes, count per process) -- about 8 s of work on 1.0.2, unlink and small files 16 s
CELLS = [('cached1', 'cached', 1, 8), ('cached8', 'cached', 8, 8), ('cached32', 'cached', 32, 8),
         ('read-onedir', 'read64', 8, 16), ('read-eightdirs', 'read64', 8, 24), ('read-shared', 'read64', 8, 32),
         ('random1000', 'rand', 8, 12000),
         ('shared1', 'shared', 1, 8), ('shared8', 'shared', 8, 8),
         ('create1', 'create', 1, 3000), ('create16', 'create', 16, 200), ('stat1', 'stat', 1, 22000),
         ('stat16', 'stat', 16, 11000), ('rename1', 'rename', 1, 3000), ('rename16', 'rename', 16, 200),
         ('unlink1', 'unlink', 1, 20000), ('unlink16', 'unlink', 16, 1300), ('trunc1', 'trunc', 1, 1800),
         ('trunc16', 'trunc', 16, 400), ('small1', 'small', 1, 2300), ('small16', 'small', 16, 330),
         ('pwrite1', 'pwrite', 1, 1800), ('pwrite16', 'pwrite', 16, 600), ('seqwrite', 'seqw', 1, 1024),
         ('seqread', 'seqr', 1, 1024)]
RDMA_CELLS = ('cached', 'read', 'random', 'small', 'pwrite', 'seq')
SHARED = 8                  # files of the shared-mode cells
GAIN = ('cached', 'read64', 'rand', 'shared')   # operations whose requests are counted
SESSION, GETATTR = 95, 47   # frame type bytes: a session command (RAFT_MKFS), INODE_GETATTR


def worker(op, d, k, n):
    data = b'z' * 4096
    if op in ('pwrite', 'trunc'):
        fd = os.open(f'{d}/{"p" if op == "pwrite" else "t"}{k}', os.O_WRONLY)
    elif op == 'read64':
        fd = os.open(d, os.O_RDONLY)
    elif op == 'rand':
        fds = [os.open(f'{d}/{i}', os.O_RDONLY) for i in range(MANY)]
        pick = random.Random(k)
    print('ready', flush=True)
    assert sys.stdin.readline() == 'go\n'
    t0 = time.monotonic()
    if op == 'create':
        for i in range(n):
            os.close(os.open(f'{d}/e{k}-{i}', os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644))
    elif op == 'stat':
        for i in range(n):
            os.stat(f'{d}/s{k}-{i % STATF}')
    elif op == 'rename':
        for i in range(n):
            a, b = f'{d}/r{k}-{i % RENF}', f'{d}/r{k}-{i % RENF}x'
            os.rename(*((b, a) if i // RENF % 2 else (a, b)))
    elif op == 'unlink':
        for i in range(n):
            os.unlink(f'{d}/u{k}-{i}')
    elif op == 'small':
        for i in range(n):
            f = os.open(f'{d}/m{k}-{i}', os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
            assert os.write(f, data) == 4096
            os.fsync(f)
            os.close(f)
    elif op == 'pwrite':
        for i in range(n):
            assert os.pwrite(fd, data, (i % 256) * 4096) == 4096
            os.fsync(fd)
    elif op == 'trunc':
        for _ in range(n):
            os.ftruncate(fd, MiB // 2)
            os.ftruncate(fd, MiB)
    elif op == 'read64':
        for _ in range(n):
            for off in range(0, FILE, 65536):
                assert len(os.pread(fd, 65536, off)) == 65536
    elif op == 'rand':
        for _ in range(n):
            assert len(os.pread(fds[pick.randrange(MANY)], 4096, 0)) == 4096
    elif op == 'seqw':
        f = os.open(d, os.O_WRONLY | os.O_CREAT, 0o644)
        block = b'q' * MiB
        for _ in range(n):
            assert os.write(f, block) == MiB
        os.fsync(f)
        os.close(f)
    elif op == 'seqr':
        f = os.open(d, os.O_RDONLY)
        for _ in range(n):
            assert len(os.read(f, MiB)) == MiB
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
    for i in range(RENF):
        put(f'{m}/rename16/r{k}-{i}')      # one set a cell: a cell leaves its names renamed
        if k == 0:
            put(f'{m}/rename1/r0-{i}')
    for i in range(counts['unlink16']):
        put(f'{m}/unlink16/u{k}-{i}')
    if k == 0:
        for i in range(counts['unlink1']):
            put(f'{m}/unlink1/u0-{i}')


def setup(m, counts, names):
    for d in ('k', 'sk', 'one', 'many', 'stat', 'rename1', 'rename16', 'unlink1', 'unlink16', 'work', *(f'eight/{i}' for i in range(8))):
        os.makedirs(f'{m}/{d}')
    block = os.urandom(MiB)
    for p in [f'{m}/one/{i}' for i in range(8)] + [f'{m}/eight/{i}/f' for i in range(8)] + [f'{m}/shared']:
        put(p, block * (FILE // MiB))
    for i in range(32):
        put(f'{m}/k/k310-{i}', block[:4096])
    for i in range(MANY):
        put(f'{m}/many/{i}', block[:4096])
    for i in range(SHARED):
        put(f'{m}/sk/k310-{i}', block[:4096])
    for i in range(16):
        put(f'{m}/work/p{i}', block)
        put(f'{m}/work/t{i}', block)
    if not names:                              # the name cells run over TCP only
        return
    ps = [subprocess.Popen([sys.executable, __file__, 'fill', m, json.dumps(counts), str(k)]) for k in range(16)]
    assert [p.wait(timeout=600) for p in ps] == [0] * 16


def flag(run, what, wait=0):
    """Flag files in the NFS home, between the two client hosts. wait: seconds to wait for it instead of setting it."""
    d = os.path.expanduser('~/efs/speed103-c60d/ctl')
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
        self.home = os.path.expanduser('~/efs/speed103-c60d')
        self.bin = f'{self.home}/bin-{arm}'
        self.dir = f'/data1/02/speed103-c60d/{run}'
        self.t = t
        self.mnt = '/tmp/efs/mounts/speed103-c60d/a'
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

    def place(self):
        """Both groups led by member 1 (node id 1), by the operator's transfer."""
        end = time.time() + 60
        while time.time() < end:
            now = self.leaders()
            if now == {0: 1, 2: 1}:
                return
            for g, i in now.items():
                if i != 1:
                    self.mgmt('raft-step-down', MEMBERS[i - 1], str(g), '1')
            time.sleep(1)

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
    cells = [c for c in CELLS if t == 'tcp' or c[0].startswith(RDMA_CELLS)]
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
            if op in ('cached', 'shared'):
                if op == 'shared':
                    flag(run, 'held', 120)
                d = f'{m}/{"k" if op == "cached" else "sk"}'
                rate, sec = probe(r, d, procs, n), n
                again = lambda start: (start(), int(probe(r, d, procs, 1)))[1]
            else:
                if op == 'read64':
                    dirs = [{'read-onedir': f'{m}/one/{k}', 'read-eightdirs': f'{m}/eight/{k}/f',
                             'read-shared': f'{m}/shared'}[name] for k in range(procs)]
                elif op == 'rand':
                    dirs = [f'{m}/many'] * procs
                elif op in ('seqw', 'seqr'):
                    dirs = [f'{m}/seq']
                    if op == 'seqr':
                        r.umount()
                        r.mount()
                elif op in ('create', 'small'):
                    dirs = [f'{m}/{name}'] * procs
                    os.mkdir(f'{m}/{name}')
                elif op in ('pwrite', 'trunc'):
                    dirs = [f'{m}/work'] * procs
                else:
                    dirs = [f'{m}/{name if op in ("unlink", "rename") else op}'] * procs
                sec = timed(op, dirs, n)
                unit = FILE / MiB if op == 'read64' else 1     # MiB/s for the 64 KiB and sequential cells
                rate = procs * n * unit / sec
                if op in ('read64', 'rand'):   # the counted repeat: one pass, or a fiftieth of the random reads
                    k = 1 if op == 'read64' else max(1, n // 50)
                    again = lambda start: (timed(op, dirs, k, start), procs * k * (FILE // 65536 if op == 'read64' else 1))[1]
            out['cells'][name] = rate
            if op in GAIN and t == 'tcp':
                out['requests'][name] = q = requests(r, again)
                print(f'REQUESTS {name} {q}', flush=True)
            print(f'CELL {name} rate={rate:.1f} sec={sec:.2f} wall={time.monotonic() - t1:.1f}', flush=True)
        end = r.leaders()
        print(f'leaders at end {end}', flush=True)
        if start != {0: 1, 2: 1} or end != start:
            out['bad'].append(f'leaders {start} -> {end}')
        text = open(r.log, errors='replace').read()
        want = 'transport tcp (EFS_TRANSPORT=tcp)' if t == 'tcp' else 'transport rdma: rdma on mlx5_2 '
        if want not in text:
            out['bad'].append('mount: no transport line')
    finally:
        flag(run, 'done')
        r.umount()
    print('RESULT ' + json.dumps(out), flush=True)


if __name__ == '__main__':
    if sys.argv[1] == 'worker':
        worker(sys.argv[2], sys.argv[3], int(sys.argv[4]), int(sys.argv[5]))
    elif sys.argv[1] == 'hold':
        hold(*sys.argv[2:])
    elif sys.argv[1] == 'fill':
        fill(sys.argv[2], json.loads(sys.argv[3]), int(sys.argv[4]))
    else:
        main(*sys.argv[1:])
