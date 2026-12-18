#!/usr/bin/env python3
"""K382 cell: a stranded publication stage whose owner mount's clock is SKEW seconds ahead must not make another mount's fsync() fail.

From the root of a built tree (tests/faults/efsd, efs-fuse, make libfuse; cc for the clock shim):
    python3 scripts/evidence/k382/skewed_stage.py [SKEW_S, default 25] [control]
The stranded stage: mount A (its process clock + SKEW, LD_PRELOAD shim as scripts/evidence/mt/times_cells.py) pwrite()s 16 MiB and
fsync()s; member 1's publication parks after its PREPAREs (EFS_FAULT_TXN_BARRIER, the K219 plain shape). A's efs-fuse is killed
(the owner dies mid-publication), member 1 is SIGKILLed while parked and restarted without the hook, so the stage is left with its
PREPAREs and no DECIDE. Mount B (clock true) then pwrite()s 4 KiB at 40 MiB and fsync()s.
POSIX terms: pwrite() returns 4096; fsync() returns 0 (the call may take the recovery wait, but it must not return EIO). The recovery
ages the stage by the publication id's time (the publishing mount's clock, K382 row): with SKEW ahead the stage looks younger than it is.
Pass: both calls return with no errno inside the I/O bound (30 s, D64) and B reads its bytes back. Exit 0 pass, 1 a call returned an
errno or ran past the bound, 2 setup (the park or the death did not happen: not a pass), 77 without FUSE.
control: SKEW 0 (the same shape with a true clock), for comparison: its duration is printed."""
import errno, importlib.util, os, re, signal, subprocess, sys, tempfile, threading, time
from pathlib import Path
ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / 'tests'))
import k33_daemons as k  # noqa: E402
spec = importlib.util.spec_from_file_location('times_cells', ROOT / 'scripts/evidence/mt/times_cells.py')
tc = importlib.util.module_from_spec(spec); spec.loader.exec_module(tc)

SKEW = 0
LAST = {}   # the open() duration of the last arm, for the comparison
SKEW_ADD_MAX_S = 5.0   # the skewed arm may not wait this much longer than the true-clock arm
BOUND = 30 * k.SLOW
BODY = bytes(range(256)) * 4096 * 16
FAR = 40 << 20


def main():
    if not k.fuse_ok():
        print('K382 skewed stage: NOTRUN (no /dev/fuse, fusermount3 or efs-fuse): not a pass'); return 77
    work = Path(tempfile.mkdtemp(prefix='efs-k382-', dir=os.environ.get('TMPDIR')))
    park = work / 'park'
    shim = work / 'clock.so'
    (work / 'clock.c').write_text(tc.SHIM)
    subprocess.run(['cc', '-shared', '-fPIC', '-O1', '-o', str(shim), str(work / 'clock.c'), '-ldl'], check=True)
    env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_') and not x.startswith('EFS_TEST_')}
    env['EFS_TRANSPORT'] = 'tcp'
    c = k.Cluster(work, 'c', (1, 2, 3), env)
    res = {'skew': SKEW}
    mounts = []
    try:
        c.start(1, extra_env={'EFS_FAULT_TXN_BARRIER': str(park)})
        c.start(2, join=1)
        c.start(3, join=1)
        for i in (1, 2, 3):
            c.wait_log(i, r'raft-host: formed: 3 members')
        k.place_leaders(c, 1, groups=(0, 2), timeout=30)
        a = k.Mount(c, 2, 'owner', env=dict(c.env, LD_PRELOAD=str(shim), MT_CLOCK_OFFSET_S=str(SKEW)))
        mounts.append(a)
        b = k.Mount(c, 3, 'other')
        mounts.append(b)
        name = 'f.dat'
        (b.path / name).write_bytes(b'')
        fa = os.open(a.path / name, os.O_RDWR)
        park.write_text('prepare')
        out = {}

        def owner():
            try:
                os.pwrite(fa, BODY, 0)
                os.fsync(fa)
                out['owner'] = 'returned'
            except OSError as e:
                out['owner'] = errno.errorcode.get(e.errno, str(e.errno))
        ta = threading.Thread(target=owner, daemon=True)
        ta.start()
        ready = Path(str(park) + '.ready')
        end = time.monotonic() + 60
        while not ready.exists():
            if time.monotonic() > end:
                print('K382 SETUP: nothing parked (the owner write never reached the publication)'); return 2
            time.sleep(0.005)
        # the owner dies mid-publication; member 1 dies while parked and restarts without the hook
        a.closing = True
        a.p.kill(); a.p.wait()
        try:
            os.close(fa)   # the dead owner's descriptor would keep its mount busy (Mount.close() refuses it)
        except OSError as e:
            res['owner_close'] = errno.errorcode.get(e.errno, str(e.errno))
        mounts.remove(a)
        c.procs[1].send_signal(signal.SIGKILL); c.procs[1].wait()
        park.unlink(missing_ok=True)
        c.restart(1)
        c.wait_log(1, r'raft-host: up ', timeout=60)
        k.place_leaders(c, 1, groups=(0, 2), timeout=60)
        # the operator fence of the dead owner's session (the L30 limit: its reservation blocks other mounts until fenced)
        uuid = re.search(r'session uuid=([0-9a-f]+)', (c.dir / 'owner.log').read_text()).group(1)
        rc, text = k.mgmt(c.env, 'raft-session', c.ep(1), 'fence', uuid)
        res['fence_rc'] = rc
        print(f'K382 fence {uuid}: rc={rc} {text.strip()[-120:]}', flush=True)
        if rc != 0:
            print('K382 SETUP: the operator fence failed; not a pass', flush=True); return 2
        t0 = time.monotonic()
        try:
            fb = os.open(b.path / name, os.O_RDWR)
        except OSError as e:
            res['open'] = (errno.errorcode.get(e.errno, str(e.errno)), round(time.monotonic() - t0, 2))
            print(f'K382 skew {SKEW} s: B open() {res["open"]}', flush=True)
            return 1
        res['open'] = ('0', round(time.monotonic() - t0, 2))
        t0 = time.monotonic()
        try:
            n = os.pwrite(fb, b'B' * 4096, FAR)
            res['pwrite'] = (n, round(time.monotonic() - t0, 2))
            os.fsync(fb)
            res['fsync'] = ('0', round(time.monotonic() - t0, 2))
        except OSError as e:
            res['fsync'] = (errno.errorcode.get(e.errno, str(e.errno)), round(time.monotonic() - t0, 2))
        os.close(fb)
        print(f'K382 skew {SKEW} s: owner {out.get("owner", "still running")}, B {res}', flush=True)
        if res.get('fsync', ('?', 0))[0] != '0' or res.get('pwrite', (0,))[0] != 4096 or res['fsync'][1] >= BOUND:
            print(f'K382 FAIL: B\'s call failed or ran past the {BOUND:.0f} s bound: {res}', flush=True); return 1
        got = (b.path / name).read_bytes()
        assert len(got) >= FAR + 4096 and got[FAR:FAR + 4096] == b'B' * 4096, 'B did not read its bytes back'
        LAST['open'] = res['open'][1]
        LAST['fsync'] = res['fsync'][1]
        print(f'K382 skew {SKEW} s: PASS (no errno; open {res["open"][1]} s, fsync {res["fsync"][1]} s)', flush=True)
        return 0
    finally:
        for m in mounts:
            m.close()
        c.stop_all()
        print('kept', work, flush=True)


if __name__ == '__main__':
    # both arms in one run: the true-clock arm, then the arm with the owner's clock SKEW ahead; the skewed arm must not
    # wait more than SKEW_ADD_MAX_S longer than the control in B's open() (the stage's age must not come from a client clock)
    rcs, opens = {}, {}
    for SKEW in (0, 25):
        rcs[SKEW] = main()
        opens[SKEW] = LAST.get('open')
    if any(rc not in (0,) for rc in rcs.values()):
        print(f'K382: FAIL or NOTRUN per arm {rcs}', flush=True)
        sys.exit(1 if 1 in rcs.values() else 2)
    if opens[0] is None or opens[25] is None:
        print('K382: no open time recorded; not a pass', flush=True)
        sys.exit(2)
    delta = opens[25] - opens[0]
    print(f'K382 comparison: open() true clock {opens[0]} s, skew 25 s {opens[25]} s, added {delta:.2f} s', flush=True)
    if delta > SKEW_ADD_MAX_S:
        print(f'K382 FAIL: the owner clock 25 s ahead adds {delta:.2f} s to B\'s open() (bound {SKEW_ADD_MAX_S} s)', flush=True)
        sys.exit(1)
    print('K382: PASS', flush=True)
    sys.exit(0)
