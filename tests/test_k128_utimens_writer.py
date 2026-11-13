#!/usr/bin/env python3
"""K128: a utimens on a file that another mount is rewriting does not fail, and the writer neither errors nor dies.

Three loopback daemons (tests/k33_daemons.py), two mounts (node 1 calls utimensat, node 2 writes). A file with
8 active lanes (4096 bytes into each of chunks 0..7, fsync) is rewritten by the writer mount (pwrite 128 KiB +
fsync in a loop). The writer alone runs ALONE_S seconds (its rate); then utimensat is called (at least CALLS times and BESIDE_S seconds) on the
same file through the other mount while the writer keeps running.
Before the fix a utimens was a transaction of N + 6 Raft entries whose lane PREPARE returned STALE when the
writer's publication moved the lane after the capture, and that STALE left as EIO (up to 26 of 200 calls); its
intents stood for N + 1 waits, so the writer's REPORTs were answered BUSY and the writer fell to about 10 % of its
rate. Expected now (gate, no argument; what K128 fixes):
  - every utimens returns 0 (exit 1 otherwise);
  - every write and fsync of the writer returns 0, and its close;
  - the writer completes at least one operation after the utimens loop has ended (a dead writer is caught).
After the writer has stopped, one more utimensat sets an exact atime and mtime (must return 0) and both are read back
through both mounts (they must equal what was set). The whole run has a wall deadline (WALL_S); the utimens loop runs
in a thread so that a call that never returns fails the test instead of hanging it.
The writer's fraction of its alone rate is printed, not asserted: the writer can still lose rate to the client's pause
per BUSY answer of a REPORT while an intent stands (see the K128 page, "Writer stall, fix").
Argument `stall` (not wired, tests/test_k128_writer_stall.py): the same run, and the fraction must be at least
MIN_FRACTION; it is the reproducer of the open writer stall.
Exit 0 on pass, 1 on a failed check. NOTRUN (exit 0) without FUSE."""
import os, subprocess, sys, tempfile, threading, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import k33_daemons as k  # noqa: E402

CS = 131072
LANES = 8
CALLS = 200
ALONE_S = 2.0
WALL_S = 150.0         # deadline for the loop plus the writer's last operation; a hung utimens fails the test (a mutant hung for over 8 minutes)
BESIDE_S = 8.0         # the loop runs at least CALLS calls and this long, so that a utimens meets the writer's publications often (devel: 0 to 53 EIO per 200 calls)
MIN_FRACTION = 0.02    # `stall` mode only (open K128 stall; not a gate): liveness, not rate: over an 8 s window beside a continuous loop the fixed tree kept 0.08 to 0.14 (3 s windows: 0.04 to 0.48, decided by one 1.5 to 2.3 s client pause), devel 0.00 to 0.12


def writer(path, stop, res):
    res.update(ops=0, errors=0, first_error='', longest_ms=0.0)
    fd = os.open(path, os.O_RDWR)
    data, i = b'W' * CS, 0
    try:
        while not stop.is_set() and res['errors'] < 20:
            t0 = time.perf_counter()
            try:
                os.pwrite(fd, data, (i % LANES) * CS)
                os.fsync(fd)
            except OSError as e:
                res['errors'] += 1
                res['first_error'] = res['first_error'] or repr(e)
            res['longest_ms'] = max(res['longest_ms'], (time.perf_counter() - t0) * 1000)
            res['ops'] += 1
            i += 1
    finally:
        try:
            os.close(fd)
        except OSError as e:
            res['errors'] += 1
            res['first_error'] = res['first_error'] or repr(e)


def main(stall=False):
    if not k.fuse_ok():
        print('NOTRUN: needs FUSE (fusermount3 and /dev/fuse)')
        return 0
    work = Path(tempfile.mkdtemp(prefix='efs-k128-', dir=os.environ.get('TMPDIR')))
    env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
    env['EFS_TRANSPORT'] = 'tcp'
    c = k.Cluster(work, 'c', (1, 2, 3), env)
    failed = []
    try:
        for i in (1, 2, 3):
            c.start(i, join=None if i == 1 else 1)
        c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
        k.place_leaders(c, 3, groups=(0, 2), timeout=15)
        m1 = k.Mount(c, 1, 'mnt1')
        m2 = k.Mount(c, 2, 'mnt2')
        (m2.path / 'd').mkdir()
        wf = m2.path / 'd' / 'f'
        fd = os.open(wf, os.O_CREAT | os.O_RDWR, 0o644)
        for i in range(LANES):   # the writer's own mount creates the lanes
            os.pwrite(fd, bytes([65 + i]) * 4096, i * CS)
        os.fsync(fd)
        os.close(fd)
        uf = m1.path / 'd' / 'f'
        os.utime(uf, ns=(1, 1))   # warm
        stop, alone = threading.Event(), {}
        th = threading.Thread(target=writer, args=(wf, stop, alone), daemon=True)
        t0 = time.monotonic()
        th.start()
        stop.wait(ALONE_S)
        stop.set()
        th.join(timeout=60)
        alone_rate = alone['ops'] / (time.monotonic() - t0)
        stop, beside = threading.Event(), {}
        th = threading.Thread(target=writer, args=(wf, stop, beside), daemon=True)
        errs, base, cnt = [], time.time_ns(), {'i': 0, 'wall': None}
        t0 = time.monotonic()
        deadline = t0 + WALL_S

        def loop():
            while cnt['i'] < CALLS or time.monotonic() - t0 < BESIDE_S:
                if time.monotonic() > deadline:
                    return
                cnt['i'] += 1
                try:
                    os.utime(uf, ns=(base + cnt['i'], base + 2 * cnt['i']))
                except OSError as e:
                    errs.append(repr(e))
            cnt['wall'] = time.monotonic() - t0

        lt = threading.Thread(target=loop, daemon=True)
        th.start()
        lt.start()
        lt.join(timeout=WALL_S)
        i = cnt['i']
        hung = lt.is_alive() or cnt['wall'] is None
        wall = cnt['wall'] or (time.monotonic() - t0)
        n_loop = beside['ops']
        after_loop = 0
        if hung:
            failed.append(f'the utimens loop did not finish within {WALL_S:.0f} s (call {i})')
        else:
            # the writer must still complete an operation now that the loop is over (bounded by the deadline)
            end = min(deadline, time.monotonic() + 60)
            while beside['ops'] == n_loop and th.is_alive() and time.monotonic() < end:
                stop.wait(0.05)
            after_loop = beside['ops'] - n_loop
        stop.set()
        th.join(timeout=60)
        if th.is_alive():
            failed.append('the writer did not stop within 60 s')
        elif not hung:
            # readback: an exact set after the writer has stopped, seen through both mounts
            a_ns, m_ns = base + 10**9 + 7, base + 10**9 + 13
            try:
                os.utime(uf, ns=(a_ns, m_ns))
                for name, pth in (('utimens mount', uf), ('writer mount', wf)):
                    st = os.stat(pth)
                    if (st.st_atime_ns, st.st_mtime_ns) != (a_ns, m_ns):
                        failed.append(f'readback on the {name}: atime/mtime {st.st_atime_ns}/{st.st_mtime_ns}, set {a_ns}/{m_ns}')
                    else:
                        print(f'readback on the {name}: exact', flush=True)
            except OSError as e:
                failed.append(f'the final utimens after the writer stopped failed: {e!r}')
        beside_rate = n_loop / wall
        frac = beside_rate / alone_rate if alone_rate else 0.0
        print(f'writer alone: {alone["ops"]} ops in {ALONE_S:.0f} s ({alone_rate:.0f}/s, errors {alone["errors"]}, longest {alone["longest_ms"]:.0f} ms)')
        print(f'utimens x{i}: {len(errs)} failed {errs[:2]}; wall {wall:.1f} s')
        print(f'writer beside: {n_loop} ops during the loop, {after_loop} after it ({beside_rate:.0f}/s, errors {beside["errors"]} {beside["first_error"]}, '
              f'longest {beside["longest_ms"]:.0f} ms); fraction of alone {frac:.2f}' + (f' (need >= {MIN_FRACTION})' if stall else ' (printed, not asserted)'), flush=True)
        if errs:
            failed.append(f'{len(errs)} of {i} utimens calls failed')
        if alone['errors'] or beside['errors']:
            failed.append(f'writer errors alone={alone["errors"]} beside={beside["errors"]}')
        if not after_loop:
            failed.append('the writer completed no operation after the utimens loop ended')
        if stall and frac < MIN_FRACTION:
            failed.append(f'writer beside the loop at {frac:.2f} of its alone rate')
    finally:
        c.stop_all()
        if not failed and not os.environ.get('K128_KEEP'):
            subprocess.run(['rm', '-rf', str(work)])
        else:
            print(f'kept {work}', flush=True)
    if failed:
        print('K128 FAIL: ' + '; '.join(failed))
        return 1
    print('K128 PASS: every utimens returned 0, the writer had no error and completed operations after the loop' + (f' (liveness only: it ran at {frac:.2f} of its alone rate, at least {MIN_FRACTION})' if stall else '') + ', both mounts read back the set times')
    return 0


if __name__ == '__main__':
    sys.exit(main(stall=sys.argv[1:] == ['stall']))
