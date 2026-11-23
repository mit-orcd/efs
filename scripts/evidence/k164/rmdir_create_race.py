#!/usr/bin/env python3
"""K164: can a create under a HASHED directory succeed while the directory's rmdir is PREPAREd, leaving a file under a removed directory?

Needs a fault build: `make tests/faults/symlink-replay-client tests/faults/efsd` (EFS_FAULTS=1 hooks), FUSE, TMPDIR on the test host.
Three loopback members on private TCP ports, one mount, EFS_FAULT_DIR_SPREAD_MIN=64. `d` is made HASHED (K164_FILES files created, then
unlinked), its rmdir is parked after PREPARE (EFS_FAULT_REMOVE_HOLD_PREPARED_FILE), `open(d/new, O_CREAT|O_EXCL)` runs in a second
thread, the hold is released after K164_PARK seconds (default 8; the create's own outcome while parked is recorded), then the four
observations are printed as `K164 {json}`: create result (fd or errno), rmdir rc, stat(d), fstat(fd).nlink.
DEFECT (exit 1): the create returned a valid fd, rmdir returned 0, stat(d) is ENOENT. Exit 0: no defect in this run. Exit 2: parked rmdir
never held (setup failure)."""
import errno, json, os, shutil, subprocess, sys, tempfile, threading, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'tests'))
import k33_daemons as k  # noqa: E402

HOLD = 'EFS_FAULT_REMOVE_HOLD_PREPARED_FILE'
HELD = 'host-fault: %s held' % HOLD
FILES = int(os.environ.get('K164_FILES', '100'))
PARK = float(os.environ.get('K164_PARK', '8'))


def main():
    k.FUSE = k.root / 'tests/faults/symlink-replay-client'
    if not k.fuse_ok():
        print('NOTRUN: needs FUSE and tests/faults/symlink-replay-client'); return 0
    work = Path(tempfile.mkdtemp(prefix='efs-k164-', dir=os.environ.get('TMPDIR')))
    gate = work / 'prepared.fifo'
    env = {x: v for x, v in os.environ.items() if not x.startswith(('EFS_FAULT_', 'EFS_TEST_'))}
    env.update(EFS_TRANSPORT='tcp', EFS_FAULT_DIR_SPREAD_MIN='64', **{HOLD: str(gate)})
    c = k.Cluster(work, 'c', (1, 2, 3), env)
    res = {}
    rc = 2
    try:
        for i in (1, 2, 3):
            c.start(i, join=None if i == 1 else 1, quota='8G')
        c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
        k.place_leaders(c, 1, groups=(0, 2), timeout=30)
        m = k.Mount(c, 1, 'mnt', env=env)
        d = m.path / 'd'
        d.mkdir()
        for j in range(FILES):
            (d / ('f%d' % j)).write_bytes(b'x')
        for j in range(FILES):
            (d / ('f%d' % j)).unlink()
        # HASHED proof: a real split creates DSEQ rows (kv kind 12) in both groups
        out0 = {'dseq_rows_g0_g2': [((k.kv_digest(c, 1, g) or {'kinds': {}})['kinds'].get(12, (0, 0))[0]) for g in (0, 2)]}
        os.mkfifo(gate)
        out = out0
        logs = lambda: ''.join(c.log(i) for i in (1, 2, 3))
        def rm():
            try: os.rmdir(d); out['rmdir'] = 0
            except OSError as e: out['rmdir'] = errno.errorcode.get(e.errno, e.errno)
        def cr():
            try: out['fd'] = os.open(d / 'new', os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644); out['create'] = 'fd'
            except OSError as e: out['create'] = errno.errorcode.get(e.errno, e.errno)
            out['create_at'] = round(time.monotonic() - t0, 2)
        t0 = time.monotonic()
        tr = threading.Thread(target=rm, daemon=True); tr.start()
        end = time.monotonic() + 30
        while HELD not in logs():
            c.check_alive()
            if time.monotonic() > end:
                print('K164 SETUP: the rmdir was never held; out=%s' % out); return 2
            time.sleep(0.05)
        out['held_at'] = round(time.monotonic() - t0, 2)
        tc = threading.Thread(target=cr, daemon=True); tc.start()
        tc.join(timeout=PARK)
        out['create_returned_while_parked'] = not tc.is_alive()
        fd_ = os.open(gate, os.O_WRONLY); os.write(fd_, b'1'); os.close(fd_)
        tr.join(timeout=60); tc.join(timeout=60)
        out['threads_done'] = not tr.is_alive() and not tc.is_alive()
        try: os.stat(d); out['stat_d'] = 'ok'
        except OSError as e: out['stat_d'] = errno.errorcode.get(e.errno, e.errno)
        if 'fd' in out:
            try: out['fstat_nlink'] = os.fstat(out['fd']).st_nlink
            except OSError as e: out['fstat_nlink'] = errno.errorcode.get(e.errno, e.errno)
            os.close(out.pop('fd'))
        out['load'] = os.getloadavg()[0]
        res = out
        defect = out.get('create') == 'fd' and out.get('rmdir') == 0 and out.get('stat_d') == 'ENOENT'
        print('K164 ' + json.dumps(out), flush=True)
        print('K164 ' + ('DEFECT' if defect else 'no defect in this run'), flush=True)
        rc = 1 if defect else 0
        m.close()
    finally:
        if gate.exists(): gate.unlink()
        c.stop_all()
        if os.environ.get('K164_KEEP'): print('K164 kept', work)
        else: subprocess.run([os.path.expanduser('~/bin/edelete'), '--force', '--delete', str(work)])
    return rc


if __name__ == '__main__':
    sys.exit(main())
