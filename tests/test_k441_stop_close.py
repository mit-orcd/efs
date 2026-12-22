#!/usr/bin/env python3
"""K441 side note, red-first cell: a writer's close() that reaches the mount while `client.sh stop --force-discard` runs.

main.c ll_flush takes its "stopping client" branch once the stop has quiesced the mount; FUSE_FLUSH carries no open flags
(libfuse lib/fuse_lowlevel.c _do_flush: fi->flags is 0), so that branch answers 0 for a writable descriptor too, where the
code's own comment says EIO. The question this cell asks: is anything lost without a word? Per round (a fresh mount): a writer
write()s 4 MiB with no fsync and keeps the file open; `client.sh stop --force-discard` starts; the writer calls close() D ms
later (D steps through the stop's window); the stop ends; a new mount reads the file. Recorded per round: D, close()'s result,
the stop's exit code, whether the client log has a data-loss line ("UNMOUNT DATA LOSS" or a force-discard REPORT with
pending > 0), and the read-back.
The invariant (asserted, no timing): close() returns 0, ENOTCONN or ECONNABORTED; afterwards the read-back is identical, or the
stop exited non-zero and the client log has a loss line. Anything else is RED.
The two errnos come from the kernel's FUSE connection teardown (upstream v5.14 fs/fuse/dev.c; the hosts' RHEL 5.14.0-687 backport
observed, not read). fuse_abort_conn (dev.c:2110) clears fc->connected (:2121) and ends the requests of the connection with
-ECONNABORTED: the one being read or written by the server (fpq->io, :2133), the ones in flight (fpq->processing, spliced at
:2147) and the queued ones (fiq->pending, spliced at :2160); end_requests (:2065-2075) sets the error (:2070) and completes
them. A close()'s FUSE_FLUSH caught by the abort therefore returns ECONNABORTED (3 to 5 of 1,584 rounds, devel and branch
alike). A request made after the abort finds the connection gone and fails -ENOTCONN: fuse_get_req (:122, !fc->connected),
__fuse_request_send (:422, !fiq->connected), fuse_simple_background (:578). Neither errno is in close(2)'s list; no data effect. K441_STEP_MS (default 25), K441_ROUNDS (default 11).
NOTRUN without FUSE.
"""
import errno, os, re, subprocess, sys, tempfile, threading, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import k33_daemons as k

ROOT = Path(__file__).resolve().parents[1]
STEP = float(os.environ.get('K441_STEP_MS', '25')) / 1000
ROUNDS = int(os.environ.get('K441_ROUNDS', '11'))
if os.getuid() == 0 or not k.fuse_ok():
    print('K441 stop-time close: NOTRUN (FUSE as non-root)')
    raise SystemExit(0)
work = Path(tempfile.mkdtemp(prefix='k441s-', dir=os.environ.get('TMPDIR')))
env = {n: v for n, v in os.environ.items() if not n.startswith('EFS_FAULT_')}
env.setdefault('EFS_TRANSPORT', 'tcp')
c = k.Cluster(work, 'c', [1, 2, 3], env)
bad, rows = [], []
try:
    for i in (1, 2, 3):
        c.start(i, join=None if i == 1 else 1, quota='256M')
    c.wait_members((1, 2, 3), 3, timeout=120)
    for r in range(ROUNDS):
        d = r * STEP
        m = k.Mount(c, 1, f'm{r}')
        fd = os.open(m.path / 'f', os.O_WRONLY | os.O_CREAT, 0o644)
        written = b''.join(os.urandom(1 << 20) for _ in range(4))
        assert os.write(fd, written) == len(written)
        res = {}

        def stop():
            t = time.time()
            p = subprocess.run(['scripts/client.sh', 'stop', '--force-discard', str(m.path)], cwd=ROOT, capture_output=True, text=True, timeout=180, **k.NO_COPY)
            res['stop'] = (p.returncode, time.time() - t, p.stdout + p.stderr)
        th = threading.Thread(target=stop)
        th.start()
        time.sleep(d)
        t1 = time.monotonic()
        try:
            os.close(fd)
            ce = 0
        except OSError as e:
            ce = e.errno
        cl = time.monotonic() - t1
        th.join(200)
        try:
            m.p.wait(timeout=15)
        except subprocess.TimeoutExpired:
            m.p.terminate()
            m.p.wait(30)
        log = m.text()
        loss = 'UNMOUNT DATA LOSS' in log or any(int(x) > 0 for x in re.findall(r'force-discard REPORT pending=(\d+)', log))
        if m in c.mounts:
            c.mounts.remove(m)
        m2 = k.Mount(c, 1, f'n{r}')
        try:
            got = (m2.path / 'f').read_bytes()
        except OSError as e:
            got = f'read failed: {e}'.encode()
        gone = got != written
        rc = res['stop'][0]
        # the invariant: close() returns 0 or ENOTCONN; then the bytes are stored, or the stop said so (non-zero exit and a loss line)
        said = rc != 0 and loss
        red = ce not in (0, errno.ENOTCONN, errno.ECONNABORTED) or (gone and not said)
        rows.append((d, ce, rc, loss, gone))
        print(f'K441 stop-close D={d * 1000:.0f} ms: close() {errno.errorcode.get(ce, ce) if ce else 0} after {cl * 1000:.0f} ms, stop rc {rc} in {res["stop"][1]:.1f} s, '
              f'loss line {loss}, read-back {"IDENTICAL" if not gone else "SHORT/DIFFERENT (%d bytes)" % len(got)}'
              + ('  <- RED' if red else ''), flush=True)
        if red:
            bad.append(d)
    assert not bad, f'K441 stop-time close: RED at D={bad}'
    print(f'K441 stop-time close: PASS ({ROUNDS} rounds; nothing lost without a word)')
finally:
    c.stop_all()
    if sys.exc_info()[0] is not None:
        print('kept', work)
    else:
        import shutil
        shutil.rmtree(work, ignore_errors=True)
