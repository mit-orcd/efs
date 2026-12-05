#!/usr/bin/env python3
"""pread() of chunk 0 while another thread streams whole chunks into the same file. Evidence, not a gate test.

Question (clientflush piece 2): a read() waits for the PUT windows of its inode. Before the
piece it waits for a window of any chunk of the file; after it only for windows of the
chunks it reads. How long does a pread() of chunk 0 take while chunks 1.. of the same file
are being uploaded, and are its bytes right?

Three members (./efsd of this tree, TCP), both Raft groups led by node 1, one mount on node 1.
The file's chunk 0 is written, fsync()ed and closed (published). Then for HOLD seconds:
  writer  one thread: pwrite() a whole 1 MiB run (8 chunks) from chunk 1 on, extending the
          file (each chunk written once, at most MAX_CHUNKS), then fsync(), and again: the
          full-image PUTs of new chunks are in flight for the whole window;
  reader  one thread on its own descriptor: pread(4096 bytes at offset 0); every call's
          time is kept, a failed call is counted with its errno and its time, and every
          byte returned is compared with what chunk 0 holds.
--idle: the reader alone (no writer), the floor.
Then the writer stops (joined) and STRADDLE rounds of the posix case writev_readv_chunk_straddle
(tests/posix) run on the mount (not with --idle). A run that has not ended HOLD + 240 s after its
start raises in the main thread (SIGALRM) and stops the cluster; each phase prints a line.
Prints one line: reader calls, failures by errno, median/p90/p99/max ms, calls over 1 ms (and their total time) and over 100 ms,
byte mismatches, writer MiB and fsync() calls, straddle passes.

Usage: TMPDIR=<run dir> python3 scripts/evidence/clientflush/read_beside_put.py [HOLD_S] [--idle] [--keep]
"""
import errno
import json
import signal
import os
import statistics
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / 'tests'))
sys.path.insert(0, str(ROOT / 'tests/posix'))
import k33_daemons as k  # noqa: E402

CS = 128 * 1024
MAX_CHUNKS = 16384
STRADDLE = 20
HOLD = float(sys.argv[1]) if len(sys.argv) > 1 and sys.argv[1][0].isdigit() else 10.0
IDLE = '--idle' in sys.argv
KEEP = '--keep' in sys.argv
k.EFSD = ROOT / 'efsd'
env = {key: v for key, v in os.environ.items() if not key.startswith('EFS_')}
env['EFS_TRANSPORT'] = 'tcp'
work = Path(tempfile.mkdtemp(prefix='efs-cf-rbp-', dir=os.environ.get('TMPDIR')))
c = k.Cluster(work, 'c', [1, 2, 3], env)
ok = False


def alarm(signum, frame):
    raise TimeoutError('run did not end in time')


def phase(what):
    print('phase %s t=%.1f' % (what, time.monotonic() - t_start), flush=True)


t_start = time.monotonic()
signal.signal(signal.SIGALRM, alarm)
signal.alarm(int(HOLD) + 240)
try:
    for i in (1, 2, 3):
        c.start(i, join=None if i == 1 else 1, quota='4G')
    c.wait_voters((1, 2, 3), lambda n, v: k.voters_ok(n, v, 3))
    k.place_leaders(c, 1, groups=(0, 2), timeout=30)
    m = k.Mount(c, 1, 'load')
    phase('mounted')
    f = m.path / 'f'
    head = os.urandom(CS)
    fd = os.open(f, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
    os.write(fd, head)
    os.fsync(fd)
    os.close(fd)
    phase('published')
    end = time.monotonic() + HOLD
    stop = threading.Event()
    wrote = [0, 0]

    def writer():
        wfd = os.open(f, os.O_WRONLY)
        data = os.urandom(8 * CS)
        ci = 1
        while not stop.is_set() and ci + 8 <= MAX_CHUNKS:
            wrote[0] += os.pwrite(wfd, data, ci * CS)
            os.fsync(wfd)
            wrote[1] += 1
            ci += 8
        os.close(wfd)

    times, bad, fails = [], 0, {}
    wt = None if IDLE else threading.Thread(target=writer)
    if wt:
        wt.start()
    rfd = os.open(f, os.O_RDONLY)
    while time.monotonic() < end:
        t0 = time.monotonic()
        try:
            b = os.pread(rfd, 4096, 0)
        except OSError as x:
            times.append(time.monotonic() - t0)
            fails.setdefault(errno.errorcode.get(x.errno, str(x.errno)), []).append(round(times[-1], 3))
            continue
        times.append(time.monotonic() - t0)
        bad += b != head[:4096]
    os.close(rfd)
    phase('read')
    stop.set()
    if wt:
        wt.join()
    phase('writer joined')
    passes = 0
    if not IDLE:
        import posix_suite  # noqa: E402
        for r in range(STRADDLE):
            d = m.path / ('s%d' % r)
            d.mkdir()
            posix_suite.writev_readv_chunk_straddle(str(d))
            passes += 1
        phase('straddle')
    signal.alarm(0)
    ms = sorted(t * 1000 for t in times)
    res = {'hold_s': HOLD, 'idle': IDLE, 'reads': len(ms), 'failed': fails,
           'median_ms': round(statistics.median(ms), 3), 'p90_ms': round(ms[int(len(ms) * 0.9)], 3),
           'p99_ms': round(ms[int(len(ms) * 0.99)], 3), 'max_ms': round(ms[-1], 3),
           'over_1ms': sum(t > 1 for t in ms), 'over_1ms_total_s': round(sum(t for t in ms if t > 1) / 1000, 3),
           'over_100ms': sum(t > 100 for t in ms), 'mismatch': bad,
           'writer_mib': wrote[0] >> 20, 'writer_fsyncs': wrote[1], 'straddle_passes': passes}
    print(' '.join('%s=%s' % (key, json.dumps(v, separators=(',', ':'))) for key, v in res.items()), flush=True)
    (work / 'result.json').write_text(json.dumps(res, indent=1))
    ok = bad == 0
finally:
    c.stop_all()
    if ok and not KEEP:
        subprocess.run([str(Path.home() / 'bin/edelete'), '--force', '--delete', str(work)], capture_output=True)
    else:
        print('kept %s' % work, file=sys.stderr)
sys.exit(0 if ok else 1)
