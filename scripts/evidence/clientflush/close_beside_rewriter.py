#!/usr/bin/env python3
"""close()/fsync() of a file while another thread keeps writing it. Evidence, not a gate test.

Question (K171 observation, Dec 4): the first form of read_beside_put.py saw close() of a file
return EIO after 34-46 s (dcache-flush-fail stage=put-window) while a writer kept rewriting it.
Is that reproducible by a clean run, and in which shapes?

Three members (./efsd of this tree, TCP), both Raft groups led by node 1, one mount on node 1,
no EFS_* variable but EFS_TRANSPORT=tcp (default cache). Chunk 128 KiB. One shape per run:
  1  writer thread: pwrite() 1 MiB runs over chunks 1..64 of a published file, nonstop, no fsync;
     main thread: CALLS times open(O_RDONLY), pread 4 KiB at 0, close(); each close() timed.
  2  as 1, but the main thread: open(O_WRONLY), fsync(), close(); both calls timed.
  3  writer: write() 1 MiB runs at the end of a new file through one descriptor (the streaming case,
     no O_APPEND), nonstop (at most CAP_MIB, then it stops);
     main thread: as 1 on that file.
  4  control: the writer of 1 runs RUN_S seconds, stops, and its own close() is timed (must be 0).
The writer starts WARM_S before the first call. Every call of the main thread runs under a
120 s SIGALRM. On every exit the writer is told to stop and joined (120 s bound), its own
close() is timed, and the cluster is stopped. Then, with the writer stopped and every descriptor
closed: stat() size and every byte read back, against what the writer last wrote.
Per call one line 'call {...}': call, return value, errno, seconds, the mount log lines
written during it, and how many of the writer's write()/pwrite() calls returned while it ran
('writer_done_during'; piece 4: does fsync() hold the writer off?). Then 'writer {...}',
'verify {...}' (the first mount), 'verify2 {...}': a second mount, on node 2, opened at the start
and read only after the writer stopped (size and every byte), and 'result {...}'.

--trace (piece 4 revision): the processes get EFS_DCACHE_TRACE=1, the existing cache trace (write.c
dcache_trace_on): one 'snap-copy' line per chunk taken for a PUT and one 'put-record' line per PUT
recorded as the chunk's object, so the mount log counts how many PUTs were recorded beside the writer.

Usage: TMPDIR=<run dir> python3 scripts/evidence/clientflush/close_beside_rewriter.py SHAPE [--cap-mib=N] [--keep] [--trace]
"""
import errno
import json
import os
import signal
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / 'tests'))
import k33_daemons as k  # noqa: E402

CS = 128 * 1024
MIB = 1 << 20
WRAP = 64          # shapes 1, 2, 4: chunks 1..64
CAP_MIB = int(next((a.split('=')[1] for a in sys.argv if a.startswith('--cap-mib=')), 512))  # shape 3: the writer stops at this size
CALLS = 5
WARM_S = 2.0
RUN_S = 5.0        # shape 4
BOUND_S = 120
SHAPE = int(sys.argv[1]) if len(sys.argv) > 1 and sys.argv[1].isdigit() else 0
KEEP = '--keep' in sys.argv
assert SHAPE in (1, 2, 3, 4), __doc__

k.EFSD = ROOT / 'efsd'
env = {key: v for key, v in os.environ.items() if not key.startswith('EFS_')}
env['EFS_TRANSPORT'] = 'tcp'
if '--trace' in sys.argv:
    env['EFS_DCACHE_TRACE'] = '1'
work = Path(tempfile.mkdtemp(prefix='efs-cf-cbr-', dir=os.environ.get('TMPDIR')))
c = k.Cluster(work, 'c', [1, 2, 3], env)
t_start = time.monotonic()
calls, result = [], {'shape': SHAPE}
ok = False


class Alarm(Exception):
    pass


def alarm(signum, frame):
    raise Alarm()


signal.signal(signal.SIGALRM, alarm)


def out(kind, obj):
    print('%s %s' % (kind, json.dumps(obj, separators=(',', ':'))), flush=True)


def log_mark(m):
    return m.logp.stat().st_size


def log_since(m, at):
    with open(m.logp, 'rb') as f:
        f.seek(at)
        return f.read().decode('utf-8', 'replace').splitlines()[:40]


def timed(m, name, fn, *args):
    """One call under the 120 s alarm: its value or errno, seconds, and the mount log meanwhile."""
    at = log_mark(m)
    t0 = time.monotonic()
    rv, err = None, None
    signal.alarm(BOUND_S)
    try:
        rv = fn(*args)
    except OSError as x:
        err = errno.errorcode.get(x.errno, str(x.errno))
    except Alarm:
        err = 'ALARM_%ds' % BOUND_S
    finally:
        signal.alarm(0)
    t1 = time.monotonic()
    during = None
    if w is not None and name != 'writer_close':
        during = sum(1 for x in w.done_at[-200000:] if t0 <= x <= t1)
    row = {'call': name, 'rv': rv if isinstance(rv, (int, type(None))) else len(rv), 'errno': err,
           's': round(t1 - t0, 3), 't': round(t0 - t_start, 1), 'writer_done_during': during,
           'log': log_since(m, at)}
    calls.append(row)
    out('call', row)
    return rv, err


class Writer:
    """Rewrites chunks 1..WRAP (extend=False) or appends (extend=True) in 1 MiB runs until told to stop.
    Keeps what each byte range last got: runs[i] is the buffer index written at MiB run i."""

    def __init__(self, path, extend):
        self.path, self.extend = path, extend
        self.bufs = [os.urandom(MIB) for _ in range(4)]
        self.stop = threading.Event()
        self.runs = {}
        self.n = 0
        self.done_at = []  # monotonic time each write()/pwrite() returned
        self.err = None
        self.fd = os.open(path, os.O_WRONLY)  # shape 3 streams with write() at the file position, not O_APPEND
        self.t = threading.Thread(target=self.run, daemon=True)

    def run(self):
        try:
            while not self.stop.is_set():
                b = self.n % 4
                if self.extend:
                    if self.n >= CAP_MIB:
                        break
                    os.write(self.fd, self.bufs[b])
                    self.done_at.append(time.monotonic())
                    self.runs[self.n] = b
                else:
                    i = self.n % (WRAP // 8)
                    os.pwrite(self.fd, self.bufs[b], CS + i * MIB)
                    self.done_at.append(time.monotonic())
                    self.runs[i] = b
                self.n += 1
        except OSError as x:
            self.err = errno.errorcode.get(x.errno, str(x.errno))

    def expected(self, head):
        if self.extend:
            return b''.join(self.bufs[self.runs[i]] for i in sorted(self.runs))
        img = bytearray(head)
        for i, b in sorted(self.runs.items()):
            end = CS + (i + 1) * MIB
            if len(img) < end:
                img.extend(b'\0' * (end - len(img)))
            img[CS + i * MIB:end] = self.bufs[b]
        return bytes(img)


w = None
m = None
m2 = None
try:
    for i in (1, 2, 3):
        c.start(i, join=None if i == 1 else 1, quota='4G')
    c.wait_voters((1, 2, 3), lambda n, v: k.voters_ok(n, v, 3))
    k.place_leaders(c, 1, groups=(0, 2), timeout=30)
    m = k.Mount(c, 1, 'load')
    m2 = k.Mount(c, 2, 'second')
    f = m.path / 'f'
    head = b''
    fd = os.open(f, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
    if SHAPE != 3:
        head = os.urandom(CS)
        os.write(fd, head)
        os.fsync(fd)
    os.close(fd)
    out('phase', {'what': 'published', 't': round(time.monotonic() - t_start, 1)})
    w = Writer(f, SHAPE == 3)
    w.t.start()
    time.sleep(WARM_S if SHAPE != 4 else RUN_S)  # the writer's running time before the first call, not a wait for an event
    if SHAPE in (1, 3):
        for n in range(CALLS):
            rfd, e = timed(m, 'open_rdonly', os.open, f, os.O_RDONLY)
            if e:
                continue
            timed(m, 'pread_4k', os.pread, rfd, 4096, 0)
            timed(m, 'close', os.close, rfd)
            result.setdefault('writer_running_at_close', []).append(w.t.is_alive())
    elif SHAPE == 2:
        for n in range(CALLS):
            wfd, e = timed(m, 'open_wronly', os.open, f, os.O_WRONLY)
            if e:
                continue
            timed(m, 'fsync', os.fsync, wfd)
            timed(m, 'close', os.close, wfd)
            result.setdefault('writer_running_at_close', []).append(w.t.is_alive())
    ok = True
finally:
    signal.alarm(0)
    if w:
        w.stop.set()
        w.t.join(BOUND_S)
        alive = w.t.is_alive()
        res = {'stopped': not alive, 'writes': w.n, 'error': w.err}
        if not alive:
            _, e = timed(m, 'writer_close', os.close, w.fd)
            res['close_errno'] = e
        out('writer', res)
        result['writer'] = res
        if not alive and m:
            try:
                want = w.expected(head)
                got_size = os.stat(f).st_size
                rfd = os.open(f, os.O_RDONLY)
                got, off = bytearray(), 0
                while True:
                    b = os.pread(rfd, 8 * MIB, off)
                    if not b:
                        break
                    got += b
                    off += len(b)
                os.close(rfd)
                first = next((i for i in range(min(len(got), len(want))) if got[i] != want[i]), None) \
                    if got != want else None
                v = {'size': got_size, 'want_size': len(want), 'read': len(got), 'equal': bytes(got) == want,
                     'first_diff': first}
            except OSError as x:
                v = {'error': errno.errorcode.get(x.errno, str(x.errno))}
            out('verify', v)
            result['verify'] = v
            if m2:
                try:
                    f2 = m2.path / 'f'
                    size2 = os.stat(f2).st_size
                    with open(f2, 'rb') as g:
                        got2 = g.read()
                    v2 = {'size': size2, 'want_size': len(want), 'read': len(got2), 'equal': got2 == want,
                          'first_diff': None if got2 == want else next(
                              (i for i in range(min(len(got2), len(want))) if got2[i] != want[i]), min(len(got2), len(want)))}
                except OSError as x:
                    v2 = {'error': errno.errorcode.get(x.errno, str(x.errno))}
                out('verify2', v2)
                result['verify2'] = v2
        else:
            ok = False
    result['calls'] = [{key: r[key] for key in ('call', 'rv', 'errno', 's', 'writer_done_during')} for r in calls]
    out('result', result)
    (work / 'result.json').write_text(json.dumps({'result': result, 'calls': calls}, indent=1))
    c.stop_all()
    if ok and not KEEP:
        subprocess.run([str(Path.home() / 'bin/edelete'), '--force', '--delete', str(work)], capture_output=True)
    else:
        print('kept %s' % work, file=sys.stderr)
sys.exit(0 if ok else 1)
