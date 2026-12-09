#!/usr/bin/env python3
"""K270 gate: eight readers of different files at once, every byte compared, on a private three-member 2+1 cluster.

  EFS_TRANSPORT=rdma EFS_RDMA_DEV=rxe0 EFS_K263_IP=<netdev address> python3 gate_readers.py PHASE...   (built tree)
PHASE: healthy  all members up
       flap     member 3 SIGSTOPped STOP_S (3) s, then 5 s running, while the readers run (late replies for abandoned requests)
       dead     member 3 ended: degraded reads (name it last)
FILES (8), MIB per file (192), PASSES per phase (3), READERS (FILES). FILES=1 with READERS=16 or 32 is the K264
decoded-cache check: O_DIRECT, readers start evenly spread over one file larger than 512 MiB. Each pass uses a new mount; even passes read 1 MiB buffered,
odd passes read O_DIRECT at random 4 KiB-aligned offsets and lengths. Every file and every 4 KiB block has its own
bytes, so a reply written into another reader's buffer shows. Exit 1 on a wrong byte, an errno or a dead mount."""
import hashlib, mmap, os, random, signal, subprocess, sys, tempfile, threading, time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'tests'))
from k33_daemons import Cluster, Mount, HOST  # noqa: E402

M = 1 << 20
FILES, MIB, PASSES = (int(os.environ.get(k, d)) for k, d in (('FILES', 8), ('MIB', 192), ('PASSES', 3)))
env = {k: v for k, v in os.environ.items() if not k.startswith('EFS_FAULT_')}
IP = env.get('EFS_K263_IP', HOST)
work = Path(tempfile.mkdtemp(prefix='k270r-', dir=os.environ.get('TMPDIR')))
# one SHAKE call per MiB: digest() refuses lengths of 512 MiB and up
data = [b''.join(hashlib.shake_256(f'k270 file {i} {j}'.encode()).digest(M) for j in range(MIB))[:-777] for i in range(FILES)]
bad = []
READERS = int(os.environ.get('READERS', FILES))
slowest = []  # seconds of every pread


def reader(path, want, direct, seed, count, start=None):
    rnd = random.Random(seed)
    try:
        one = start is not None  # one-file mode: O_DIRECT on every pass, so each read reaches efs-fuse
        fd = os.open(path, os.O_RDONLY | (os.O_DIRECT if direct or one else 0))
        buf = mmap.mmap(-1, 4 * M)
        if direct:
            spans = [(rnd.randrange(len(want) // 4096) * 4096, rnd.randrange(1, 513) * 4096) for _ in range(300)]
        elif one:
            step = M // 8
            n = len(want) // step + 1
            spans = [((start // step + j) % n * step, step) for j in range(n)]
        else:
            spans = [(off, M) for off in range(0, len(want), M)]
        for off, n in spans:
            t0 = time.monotonic()
            got = os.preadv(fd, [memoryview(buf)[:n]], off)
            slowest.append(time.monotonic() - t0)
            expect = want[off:off + n]
            if buf[:got] != expect:
                first = next((k for k in range(min(got, len(expect))) if buf[k] != expect[k]), min(got, len(expect)))
                bad.append(f'{path.name} off={off} n={n} got={got} want={len(expect)} first_diff={first}')
                break
            count.append(got)
        os.close(fd)
    except OSError as e:
        bad.append(f'{path.name} errno={e.errno} {e}')


SEED, STOP_PID = os.environ.get('SEED'), int(os.environ.get('STOP_PID', 0))


class Existing:
    """A mount of a cluster someone else runs (SEED=ip:port); STOP_PID is the member the phases stop, on this host."""

    def __init__(self, name):
        self.path = work / name
        self.path.mkdir()
        self.logp = work / (name + '.log')
        with open(self.logp, 'wb') as log:
            self.p = subprocess.Popen([str(Path(__file__).resolve().parents[3] / 'efs-fuse'), SEED, str(self.path), '-f'],
                                      stdout=log, stderr=subprocess.STDOUT, env=env)
        for _ in range(300):
            if os.path.ismount(self.path):
                return
            assert self.p.poll() is None, self.text()[-2000:]
            time.sleep(0.1)
        raise AssertionError('no mount: ' + self.text()[-2000:])

    def text(self):
        return self.logp.read_text(errors='replace')

    def close(self):
        subprocess.run(['fusermount3', '-u', str(self.path)], check=True)
        self.p.wait(60)


c = None
if SEED:
    mount = Existing
    member_signal = lambda sig: os.kill(STOP_PID, sig)
else:
    c = Cluster(work, 'c', [1, 2, 3], env, hosts={i: IP for i in (1, 2, 3)})
    mount = lambda name: Mount(c, 1, name)
    member_signal = lambda sig: c.procs[3].send_signal(sig)
mount_logs = []
try:
    if c:
        c.start(1, quota='16G')
        for i in (2, 3):
            c.start(i, join=1, quota='16G')
        for i in (1, 2, 3):
            c.wait_log(i, r'raft-host: formed: 3 members')
    w = mount('w')
    for i in range(FILES):
        with open(w.path / f'f{i}', 'wb') as f:
            f.write(data[i])
            f.flush()
            os.fsync(f.fileno())
    w.close()
    for phase in sys.argv[1:]:
        if phase == 'dead':
            if c:
                c.expect_exit(3)
                c.stop(3)
            else:
                member_signal(signal.SIGKILL)
        for p in range(PASSES):
            m = mount(f'{phase}{p}')
            count, stop, stops = [], threading.Event(), [0]
            slowest.clear()

            def flap():
                hold = float(os.environ.get('STOP_S', 3))
                while not stop.wait(0.2 if not stops[0] else 5):
                    member_signal(signal.SIGSTOP)
                    stops[0] += 1
                    stop.wait(hold)
                    member_signal(signal.SIGCONT)

            flapper = threading.Thread(target=flap)
            if phase == 'flap':
                flapper.start()
            t0, before = time.monotonic(), len(bad)
            ts = [threading.Thread(target=reader, args=(m.path / f'f{i % FILES}', data[i % FILES], p % 2, 100 * p + i, count,
                                                        i * len(data[0]) // READERS if FILES == 1 else None))
                  for i in range(READERS)]
            for t in ts:
                t.start()
            for t in ts:
                t.join(600)
            stop.set()
            if phase == 'flap':
                flapper.join()
            if any(t.is_alive() for t in ts):
                bad.append(f'{phase} pass {p}: a reader did not return in 600 s')
            alive = m.p.poll() is None
            text = m.text()
            m.close()
            mount_logs.append(m.logp)
            if not alive or m.p.returncode:
                bad.append(f'{phase} pass {p}: efs-fuse alive={alive} exit={m.p.returncode}')
            probe = [x for x in text.splitlines() if 'k270gate' in x]
            print(f'{phase} pass {p} {"direct-random" if p % 2 else "direct-sequential" if FILES == 1 else "buffered"} bytes={sum(count)} '
                  f's={time.monotonic() - t0:.1f} stops={stops[0]} slowest_read_s={max(slowest, default=0):.2f} new_bad={len(bad) - before} '
                  f'{probe[-1] if probe else ""}', flush=True)
        said = sorted({x for f in ([c.dir / 'n1.log'] if c else []) + mount_logs for x in f.read_text(errors='replace').splitlines()
                       if ': transport ' in x})
        print('transport lines:', said[:3])
finally:
    if c:
        c.stop_all()
for x in bad[:20]:
    print('BAD', x)
print('work', work)
print('RESULT', 'FAIL' if bad else 'PASS', f'bad={len(bad)}')
sys.exit(1 if bad else 0)
