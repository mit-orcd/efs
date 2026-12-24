# K485 stress: 100,000 files under a small client table (META_MB=64), walked while files are rewritten and read beside;
# state "io" adds fio write then read on the same mount; "slow" also stops member 2 for 300 ms of every second.
import collections, os, random, re, signal, subprocess, sys, tempfile, threading, time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
tree, name = sys.argv[1:3]
sys.path.insert(0, tree + '/tests')
import k33_daemons as k
DIRS, PER, THREADS, SIZE = 100, 1000, 16, 4096
work = Path(tempfile.mkdtemp(prefix='efs-k485s-', dir=os.environ['TMPDIR']))
env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
env.update(EFS_TRANSPORT='tcp', EFS_RPC_PROF='1', EFS_CLIENT_META_MB='64')
c = k.Cluster(work, 'c', (1, 2, 3), env)
KEYS = ('REFUSED', 'FLOOR', 'PULL', 'AGAIN', 'EVICT', 'DROPTAB', 'ENDED')
def counts(m):
    time.sleep(3)
    try: os.stat(str(m.path / ('probe-%f' % time.time())))
    except OSError: pass
    time.sleep(1)
    log = m.logp.read_text(errors='replace')
    hit = re.findall(r'RPC-PROF .*? getchunks=(\d+)/', log)
    runs = [int(x) for x in re.findall(r'K485-AGAIN run=(\d+)', log)]
    return [int(hit[-1]) if hit else 0] + [log.count('K485-' + x) for x in KEYS], max(runs or [0])
def path(m, n): return str(m.path / ('d%d' % (n // PER)) / ('f%d' % n))
def body(n): return (b'%d;' % n * SIZE)[:SIZE]
fails = []
def call(what, fn):
    try: return fn()
    except OSError as e: fails.append('%s errno=%d' % (what, e.errno)); return 1
def write(m, n):
    def go():
        fd = os.open(path(m, n), os.O_WRONLY | os.O_CREAT, 0o644)
        try: os.write(fd, body(n))
        finally: os.close(fd)
        return 0
    return call('write', go)
def read(m, n):
    def go():
        fd = os.open(path(m, n), os.O_RDONLY)
        try: return int(os.read(fd, SIZE) != body(n))
        finally: os.close(fd)
    return call('read', go)
def run(m, label, fn, state):
    stop = threading.Event()
    bad_beside, io_rc = [0], []
    def beside():
        rnd = random.Random(seed.pop())
        for _ in range(5000):
            n = rnd.randrange(DIRS * PER)
            write(m, n); bad_beside[0] += read(m, n) == 1
    def io():
        j = ['fio', '--name=b', '--directory=' + str(m.path / ('io-' + label + '-' + state)), '--bs=1M', '--size=1g', '--numjobs=2',
             '--group_reporting', '--verify=crc32c', '--do_verify=1', '--end_fsync=1', '--rw=write', '--output=/dev/null']
        (m.path / ('io-' + label + '-' + state)).mkdir()
        io_rc.append(subprocess.run(j, timeout=900).returncode)
    def slow():
        pid = c.procs[2].pid
        while not stop.is_set():
            os.kill(pid, signal.SIGSTOP); time.sleep(0.3); os.kill(pid, signal.SIGCONT); time.sleep(0.7)
    before = counts(m)[0]
    at = len(m.logp.read_text(errors='replace'))
    seed = [1, 2, 3, 4]
    t0 = time.time()
    side = [threading.Thread(target=beside) for _ in range(4)]
    if state != 'walk': side.append(threading.Thread(target=io))
    if state == 'slow': side.append(threading.Thread(target=slow))
    for t in side: t.start()
    had = len(fails)
    w0 = time.time()
    with ThreadPoolExecutor(THREADS) as pool:
        bad = sum(pool.map(lambda n: fn(n), range(DIRS * PER), chunksize=50))
    walk_secs = time.time() - w0
    stop.set()
    for t in side: t.join()
    secs = time.time() - t0
    after, longest = counts(m)
    who = collections.Counter(re.findall(r'^K485-REQ (.*)$', m.logp.read_text(errors='replace')[at:], re.M))
    for stack, num in who.most_common(12):
        print('WHO %s %s-%s %d %s' % (name, label, state, num, stack), flush=True)
    print('WALKTIME %s %s-%s secs=%.2f files/s=%.0f' % (name, label, state, walk_secs, DIRS * PER / walk_secs), flush=True)
    d = dict(zip(('getchunks',) + KEYS, (a - b for a, b in zip(after, before))))
    print('WALK %s %s-%s bad=%d bad-beside=%d failed=%d %s fio=%s secs=%.0f %s longest-run=%d' % (
        name, label, state, bad, bad_beside[0], len(fails) - had, sorted(set(fails[had:]))[:5], io_rc, secs,
        ' '.join('%s=%d' % x for x in d.items()), longest), flush=True)
try:
    for i in (1, 2, 3):
        c.start(i, join=None if i == 1 else 1, quota='16G')
    c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
    a = k.Mount(c, 1, 'a')
    for dd in range(DIRS): (a.path / ('d%d' % dd)).mkdir()
    with ThreadPoolExecutor(THREADS) as pool:
        list(pool.map(lambda n: write(a, n), range(DIRS * PER), chunksize=50))
    print('WALK %s written failed=%d' % (name, len(fails)), flush=True)
    for state in ('io',):
        run(a, 'find', lambda n: (call('stat', lambda: os.stat(path(a, n)).st_size != SIZE) or 0), state)
        run(a, 'read', lambda n: read(a, n), state)
finally:
    c.stop_all()
