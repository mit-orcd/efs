#!/usr/bin/env python3
"""K164, the window the reading names: a create ADMITTED before the rmdir's PREPARE whose apply lands AFTER it.

Fault build (`make tests/faults/symlink-replay-client tests/faults/efsd`), FUSE, TMPDIR on the test host. Fixture as tests/test_k136_removed_parent.py:
3 loopback members, EFS_FAULT_DIR_SPREAD_MIN=4, HASHED `parent` (16 seeds), a name on an established foreign lane, two mounts.
  1. the create is parked after its handler-side admission, before it is proposed (EFS_FAULT_CREATE_HOLD_PROPOSE_FILE);
  2. the rmdir (second mount) runs through PREPARE and is parked there (EFS_FAULT_REMOVE_HOLD_PREPARED_FILE);
  3. the create is released: its apply meets the PREPAREd rmdir (K164_WAIT seconds, default 2.5, for its outcome);
  4. the rmdir is released and COMMITs. Both parks together stay under 6 s (the server aborts an undecided PREPARE after about 6 s).
K164_ORDER=after runs the K136 order instead (rmdir completes first, then the create is released): the control.
Prints `K164H {json}` (create result, rmdir rc, stat(parent), fstat nlink, `unreachable_child` log lines) and a verdict line.
DEFECT (exit 1): the create returned a descriptor, rmdir returned 0 and stat(parent) is ENOENT, or a log line says the create committed
an unreachable child. Exit 0: no defect. Exit 2: setup failure (a park never held, or the create did not take the captured one-group path: the fault build logs `k164: create ... path=` and `k164: captured create apply refused rc=`, which the run prints under `trace`)."""
import errno, json, os, subprocess, sys, tempfile, threading, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'tests'))
import k33_daemons as k  # noqa: E402

CH, RH = 'EFS_FAULT_CREATE_HOLD_PROPOSE_FILE', 'EFS_FAULT_REMOVE_HOLD_PREPARED_FILE'
WAIT = float(os.environ.get('K164_WAIT', '2.5'))
ORDER = os.environ.get('K164_ORDER', 'before')


def lane(name):
    h = 2166136261
    for b in name.encode():
        h = ((h ^ b) * 16777619) & 0xffffffff
    return h % 64


def release(gate, how):
    if how == 'create':  # a FIFO held by a blocking open: a non-blocking read-write open lets the holder pass, as K136 does
        if gate.exists():
            fd = os.open(gate, os.O_RDWR | os.O_NONBLOCK); gate.unlink(); os.close(fd)
    elif gate.exists():
        fd = os.open(gate, os.O_WRONLY); os.write(fd, b'1'); os.close(fd)


def main():
    k.FUSE = k.root / 'tests/faults/symlink-replay-client'
    if not k.fuse_ok():
        print('NOTRUN: needs FUSE and tests/faults/symlink-replay-client'); return 0
    work = Path(tempfile.mkdtemp(prefix='efs-k164h-', dir=os.environ.get('TMPDIR')))
    cg, rg = work / 'create.fifo', work / 'prepared.fifo'
    env = {x: v for x, v in os.environ.items() if not x.startswith(('EFS_FAULT_', 'EFS_TEST_'))}
    env.update(EFS_TRANSPORT='tcp', EFS_FAULT_DIR_SPREAD_MIN='4', **{CH: str(cg), RH: str(rg)})
    c = k.Cluster(work, 'c', (1, 2, 3), env)
    out, rc = {'order': ORDER}, 2
    logs = lambda: ''.join(c.last_run(i) for i in (1, 2, 3))
    def until(what, fn, seconds=30):
        end = time.monotonic() + seconds
        while not fn():
            c.check_alive()
            if time.monotonic() > end:
                raise AssertionError('timed out: ' + what)
            time.sleep(0.05)  # the poll cadence of k33_daemons.wait_log
    try:
        for i in (1, 2, 3):
            c.start(i, join=None if i == 1 else 1, quota='8G')
        c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
        k.place_leaders(c, 1, groups=(0, 2), timeout=15)
        m, rm = k.Mount(c, 1, 'create'), k.Mount(c, 2, 'remove')
        d = m.path / 'parent'; d.mkdir()
        for i in range(16):
            (d / f'seed{i}').write_bytes(b'x')
        want = None
        for i in range(64):
            cand = d / f'lane{i}'; cand.write_bytes(b'x')
            foreign = (cand.stat().st_ino & 1) != (d.stat().st_ino & 1)
            cand.unlink()
            if foreign:
                want = lane(cand.name); break
        assert want is not None, 'no established foreign HASHED lane reached'
        names = [n for n in (f'again{j}' for j in range(1 << 14)) if lane(n) == want]
        for ch in d.iterdir():
            ch.unlink()
        out['dseq_rows_g0_g2'] = [((k.kv_digest(c, 1, g) or {'kinds': {}})['kinds'].get(12, (0, 0))[0]) for g in (0, 2)]
        os.mkfifo(cg)
        done, cur = threading.Event(), {}
        def create():
            for n in names:
                cur['p'] = p = d / n
                try:
                    fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                except OSError as e:
                    out['create'] = errno.errorcode.get(e.errno, e.errno); return
                if done.is_set():
                    out['create'] = 'fd'; out['fd'] = fd; return
                os.close(fd); p.unlink()
            out['create'] = 'never held'
        tc = threading.Thread(target=create, daemon=True); tc.start()
        until('the create parked before its proposal', lambda: f'host-fault: {CH} held' in logs())
        os.mkfifo(rg)
        def rmd():
            try: os.rmdir(rm.path / 'parent'); out['rmdir'] = 0
            except OSError as e: out['rmdir'] = errno.errorcode.get(e.errno, e.errno)
        tr = threading.Thread(target=rmd, daemon=True)
        t0 = time.monotonic()
        tr.start()
        if ORDER == 'after':  # control: rmdir parks, is released and completes, then the create goes
            until('rmdir parked after PREPARE', lambda: f'host-fault: {RH} held' in logs())
            release(rg, 'remove'); tr.join(30)
            done.set(); release(cg, 'create'); tc.join(30)
        else:
            until('rmdir parked after PREPARE', lambda: f'host-fault: {RH} held' in logs())
            done.set(); release(cg, 'create')
            tc.join(timeout=WAIT)
            out['create_returned_while_prepared'] = not tc.is_alive()
            release(rg, 'remove')
            tr.join(30); tc.join(30)
        out['park_seconds'] = round(time.monotonic() - t0, 2)
        out['threads_done'] = not tr.is_alive() and not tc.is_alive()
        try: os.stat(d); out['stat_parent'] = 'ok'
        except OSError as e: out['stat_parent'] = errno.errorcode.get(e.errno, e.errno)
        if 'fd' in out:
            try: out['fstat_nlink'] = os.fstat(out['fd']).st_nlink
            except OSError as e: out['fstat_nlink'] = errno.errorcode.get(e.errno, e.errno)
            os.close(out.pop('fd'))
        out['unreachable_child'] = sum(l.count('create committed but lookup missed parent') for l in [logs()])
        trace = [l.strip() for l in logs().splitlines() if 'k164:' in l or 'apply create rc=' in l or 'raft-host: create parent=' in l]
        out['trace'] = trace[:3] + trace[-3:]  # which path the create took and which check refused its apply (fault-build log lines)
        refused = {}
        for l in logs().splitlines():
            if 'k164: captured create apply refused rc=' in l:
                r = l.split('refused rc=')[1].split()[0]
                refused[r] = refused.get(r, 0) + 1
        out['captured_apply_refused_by_rc'] = refused  # -13 BUSY (an intent on a lane row) while the rmdir is prepared, -3 NOT_FOUND (the retired lane) after
        out['create_paths'] = sorted({l.split('path=')[1].split()[0] + ' lane_used=' + l.split('lane_used=')[1].split()[0] for l in logs().splitlines() if 'k164: create parent=' in l and 'path=' in l})
        out['path_captured'] = any('k164: create ' in l and ' name=again' in l and 'path=captured' in l and 'lane_used=1' in l for l in logs().splitlines())  # the raced names only (`again*`), every line of every member
        out['load'] = os.getloadavg()[0]
        defect = (out.get('create') == 'fd' and out.get('rmdir') == 0 and out.get('stat_parent') == 'ENOENT') or out['unreachable_child']
        print('K164H ' + json.dumps(out), flush=True)
        print('K164H ' + ('DEFECT' if defect else 'no defect in this run'), flush=True)
        rc = 1 if defect else (0 if out['path_captured'] else 2)
        if not out['path_captured']: print('K164H SETUP: the create did not take the captured one-group path (no `path=captured lane_used=1` line); not a test of K164')
        m.close(); rm.close()
    except AssertionError as e:
        print('K164H SETUP: %s; out=%s' % (e, out))
    finally:
        for g in (cg, rg):
            release(g, 'create')  # never blocks: frees a still-parked handler so the daemons can stop
        c.stop_all()
        if os.environ.get('K164_KEEP'): print('K164H kept', work)
        else: subprocess.run([os.path.expanduser('~/bin/edelete'), '--force', '--delete', str(work)])
    return rc


if __name__ == '__main__':
    sys.exit(main())
