#!/usr/bin/env python3
"""K165, K126 fault case: a rename parked after its victim pin while a truncate of that victim runs.

Fault build (`make tests/faults/symlink-replay-client tests/faults/efsd`), FUSE, TMPDIR on the test host.
3 loopback members (tcp), leaders on node 3, two mounts. The rename is parked by EFS_FAULT_RENAME_HOLD_PINNED_FILE
(after the pin's apply, before the first PREPARE) for HOLD_S seconds (default 2.5; the server aborts an undecided PREPARE after about 6 s).
During the park the victim is truncated through the other mount (os.truncate to 5000 bytes). Prints `K165T {json}`:
the truncate's result and wall time, the rename's result, the busy lines in the truncating mount's log, the content afterwards.
Question answered: does a truncate beside a handler stuck for more than 1 s fail with EBUSY after its client ladder, or wait?
MODE=fail instead arms EFS_FAULT_RENAME_PIN_WAIT_FAIL_FILE: the pin's wait fails once (an ambiguous wait), the rename is refused, and the run
checks that the failure was injected and logged, that the rename still completes (the client retries the NOT_PRIMARY as a new transaction, so the failed one's pins must be gone) and that no pin stands (a truncate returns at once).
Asserts (exit 1 on a violation, printed as `K165T FAIL`): hold mode: the truncate never returns EBUSY and does not finish during the park;
fail mode: the fault is logged, the rename completes, the truncate returns 0 in under 3 s.
Exit 0 when the run was valid and held; 2 on a setup failure (the park never held)."""
import errno, json, os, subprocess, sys, tempfile, threading, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'tests'))
import k33_daemons as k  # noqa: E402
import test_k121_late_entry as le  # noqa: E402

HOOK = 'EFS_FAULT_RENAME_HOLD_PINNED_FILE'
HOLD_S = float(os.environ.get('HOLD_S', '2.5'))
MODE = os.environ.get('MODE', 'hold')
FAILHOOK = 'EFS_FAULT_RENAME_PIN_WAIT_FAIL_FILE'


def main():
    k.FUSE = k.root / 'tests/faults/symlink-replay-client'
    if not k.fuse_ok():
        print('NOTRUN: needs FUSE and tests/faults/symlink-replay-client'); return 0
    work = Path(tempfile.mkdtemp(prefix='efs-k165t-', dir=os.environ.get('TMPDIR')))
    gate = work / 'pinned.fifo'
    env = {x: v for x, v in os.environ.items() if not x.startswith(('EFS_FAULT_', 'EFS_TEST_'))}
    env.update(EFS_TRANSPORT='tcp', EFS_RAFT_DBG='1')
    c = k.Cluster(work, 'c', (1, 2, 3), env)
    out, rc = {'hold_s': HOLD_S}, 2
    try:
        for n in (1, 2, 3):
            c.start(n, join=None if n == 1 else 1, extra_env={HOOK: str(gate), FAILHOOK: str(work / 'failpin')})
        c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
        k.place_leaders(c, 3, groups=(0, 2), timeout=15)
        m, w = k.Mount(c, 1, 'renamer'), k.Mount(c, 2, 'truncator')
        (m.path / 'sd').mkdir(); (m.path / 'dd').mkdir()
        (m.path / 'sd/source').write_bytes(b'S')
        with open(m.path / 'dd/target', 'wb') as f:
            f.write(b'A' * 100000); f.flush(); os.fsync(f.fileno())
        if MODE == 'fail':
            (work / 'failpin').write_text('x')
            def one():
                try: os.rename(m.path / 'sd/source', m.path / 'dd/target'); return 0
                except OSError as e: return errno.errorcode.get(e.errno, e.errno)
            out['rename_first'] = one()
            t0 = time.monotonic()
            try: os.truncate(w.path / 'dd/target', 5000); out['truncate'] = 0
            except OSError as e: out['truncate'] = errno.errorcode.get(e.errno, e.errno)
            out['truncate_s'] = round(time.monotonic() - t0, 2)
            out['source_gone'] = not (m.path / 'sd/source').exists()
            out['size_after'] = (w.path / 'dd/target').stat().st_size if (w.path / 'dd/target').exists() else None
            out['fault_logged'] = le.count(c, 'fault pin wait failed once')
            bad = out['rename_first'] != 0 or out['truncate'] != 0 or out['truncate_s'] >= 3 or not out['source_gone'] or not out['fault_logged']
            print('K165T ' + json.dumps(out), flush=True)
            print('K165T ' + ('FAIL' if bad else 'PASS fail-mode'), flush=True)
            m.close(); w.close()
            return 1 if bad else 0
        held0 = le.count(c, HOOK + ' held')
        os.mkfifo(gate)
        def ren():
            try: os.rename(m.path / 'sd/source', m.path / 'dd/target'); out['rename'] = 0
            except OSError as e: out['rename'] = errno.errorcode.get(e.errno, e.errno)
        tr = threading.Thread(target=ren, daemon=True); tr.start()
        le.wait_until('the rename parked after the pin', lambda: le.count(c, HOOK + ' held') > held0)
        t0 = time.monotonic()
        def trunc():
            try: os.truncate(w.path / 'dd/target', 5000); out['truncate'] = 0
            except OSError as e: out['truncate'] = errno.errorcode.get(e.errno, e.errno)
            out['truncate_s'] = round(time.monotonic() - t0, 2)
        tt = threading.Thread(target=trunc, daemon=True); tt.start()
        time.sleep(HOLD_S)
        out['truncate_done_during_park'] = not tt.is_alive()
        le.release(c, gate)
        tr.join(60); tt.join(60)
        out['threads_done'] = not tr.is_alive() and not tt.is_alive()
        try: out['size_after'] = (w.path / 'dd/target').stat().st_size
        except OSError as e: out['size_after'] = errno.errorcode.get(e.errno, e.errno)
        out['busy_lines_truncator'] = sum('busy' in l.lower() for l in w.logp.read_text().splitlines())
        out['load'] = os.getloadavg()[0]
        print('K165T ' + json.dumps(out), flush=True)
        rc = 0
        if out['truncate'] == 'EBUSY' or out['truncate_done_during_park'] or not out['threads_done']:
            print('K165T FAIL', flush=True); rc = 1
        else:
            print('K165T PASS hold-mode', flush=True)
        m.close(); w.close()
    except AssertionError as e:
        print('K165T SETUP: %s; out=%s' % (e, out))
    finally:
        if gate.exists():
            fd = os.open(gate, os.O_RDWR | os.O_NONBLOCK); gate.unlink(); os.close(fd)
        c.stop_all()
        if os.environ.get('K165_KEEP'): print('K165T kept', work)
        else: subprocess.run([os.path.expanduser('~/bin/edelete'), '--force', '--delete', str(work)])
    return rc


if __name__ == '__main__':
    sys.exit(main())
