#!/usr/bin/env python3
"""K164, the window inside the rmdir handler: a create that applies AFTER the handler's emptiness check and BEFORE the witnesses it is validated against.

server_raft_host_rmdir checks emptiness (efs_meta_apply_readdir), then takes the dseq witnesses and the lane before-images; the GUARDs compare values,
so a create applied between the two is part of the witnesses and the rmdir commits over a live child. Fault build
(`make tests/faults/symlink-replay-client tests/faults/efsd`), FUSE, TMPDIR on the test host, 3 loopback members, two mounts.
  1. the rmdir (second mount) is parked right after its emptiness check (EFS_FAULT_RMDIR_HOLD_EMPTY_FILE);
  2. `parent/<name>` is created on the first mount while it is parked (K164_LAYOUT=hashed: a name on an established foreign lane, the one-group
     captured create; K164_LAYOUT=local: a LOCAL directory, name `new`);
  3. the hold is released (it stays under 5 s).
Prints `K164W {json}` (create result, rmdir rc, stat(parent), fstat nlink, `unreachable_child` log lines, the fault-build `k164:` trace) and a verdict.
DEFECT (exit 1): the create returned a descriptor while the rmdir returned 0 (and stat(parent) is ENOENT), or a log line says a create committed an
unreachable child. Exit 0: no defect (the rmdir was refused, or the create was). Exit 2: setup failure (the hold never held, or the create did not return).

Strict exit (Codex 501), POSIX terms. Calls: rmdir(parent) on mount 2 parked in the server after its emptiness check;
open(parent/name, O_CREAT|O_EXCL) on mount 1 meanwhile. POSIX and Linux on xfs serialise them: either the create wins and
rmdir() returns ENOTEMPTY (stat(parent) 0, the new name is visible on both mounts, fstat nlink 1), or the rmdir wins and
the create returns ENOENT (rmdir() 0, stat(parent) ENOENT). Exit 0 ONLY for one of those two outcomes; any other pair or
errno (EIO, EBUSY, ESTALE, EEXIST, a hung call), a child that is not visible after the win, or a missing FUSE exits 1 (2
for a setup that never got its order); NOTRUN is never a pass."""
import errno, json, os, subprocess, sys, tempfile, threading, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'tests'))
import k33_daemons as k  # noqa: E402

RH = 'EFS_FAULT_RMDIR_HOLD_EMPTY_FILE'
CH = 'EFS_FAULT_CREATE_HOLD_PROPOSE_FILE'  # armed only so the fault build logs the create's path (`k164: create ... path=`); the FIFO is never made
LAYOUT = os.environ.get('K164_LAYOUT', 'hashed')


def lane(name):
    h = 2166136261
    for b in name.encode():
        h = ((h ^ b) * 16777619) & 0xffffffff
    return h % 64


def release(gate):
    if gate.exists():  # a non-blocking read-write open frees the parked holder, then the unlink ends the gate
        fd = os.open(gate, os.O_RDWR | os.O_NONBLOCK); gate.unlink(); os.close(fd)


def main():
    k.FUSE = k.root / 'tests/faults/symlink-replay-client'
    if not k.fuse_ok():
        print('NOTRUN: needs FUSE and tests/faults/symlink-replay-client: not a pass'); return 2
    work = Path(tempfile.mkdtemp(prefix='efs-k164w-', dir=os.environ.get('TMPDIR')))
    rg = work / 'empty.fifo'
    env = {x: v for x, v in os.environ.items() if not x.startswith(('EFS_FAULT_', 'EFS_TEST_'))}
    env.update(EFS_TRANSPORT='tcp', **{RH: str(rg), CH: str(work / 'create.never')})
    if LAYOUT == 'hashed':
        env['EFS_FAULT_DIR_SPREAD_MIN'] = '4'
    out, rc = {'layout': LAYOUT}, 2
    c = k.Cluster(work, 'c', (1, 2, 3), env)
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
        name = 'new'
        if LAYOUT == 'hashed':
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
            name = next(n for n in (f'again{j}' for j in range(1 << 14)) if lane(n) == want)
            for ch in d.iterdir():
                ch.unlink()
        out['name'] = name
        os.mkfifo(rg)
        def rmd():
            try: os.rmdir(rm.path / 'parent'); out['rmdir'] = 0
            except OSError as e: out['rmdir'] = errno.errorcode.get(e.errno, e.errno)
        tr = threading.Thread(target=rmd, daemon=True); tr.start()
        until('the rmdir parked after its emptiness check', lambda: f'host-fault: {RH} held' in logs())
        res = {}
        def create():
            try: res['fd'] = os.open(d / name, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            except OSError as e: res['err'] = errno.errorcode.get(e.errno, e.errno)
        tc = threading.Thread(target=create, daemon=True); tc.start(); tc.join(timeout=4)
        out['create_returned_while_parked'] = not tc.is_alive()
        out['create'] = 'fd' if 'fd' in res else res.get('err', 'blocked')
        release(rg)
        tr.join(30); tc.join(30)
        out['create'] = 'fd' if 'fd' in res else res.get('err', 'blocked')
        out['threads_done'] = not tr.is_alive() and not tc.is_alive()
        try: os.stat(d); out['stat_parent'] = 'ok'
        except OSError as e: out['stat_parent'] = errno.errorcode.get(e.errno, e.errno)
        if 'fd' in res:
            try: out['fstat_nlink'] = os.fstat(res['fd']).st_nlink
            except OSError as e: out['fstat_nlink'] = errno.errorcode.get(e.errno, e.errno)
            os.close(res['fd'])
        lg = logs()
        out['unreachable_child'] = lg.count('create committed but lookup missed parent')
        out['trace'] = [l.strip() for l in lg.splitlines() if 'k164:' in l and ('name=' + name) in l][-4:]
        out['load'] = os.getloadavg()[0]
        defect = (out['create'] == 'fd' and out.get('rmdir') == 0) or out['unreachable_child']
        create_won = out['create'] == 'fd' and out.get('rmdir') == 'ENOTEMPTY' and out['stat_parent'] == 'ok' \
            and out.get('fstat_nlink') == 1 and (rm.path / 'parent' / name).exists() and (d / name).exists()
        rmdir_won = out['create'] == 'ENOENT' and out.get('rmdir') == 0 and out['stat_parent'] == 'ENOENT'
        out['serialised'] = 'create-first' if create_won else 'rmdir-first' if rmdir_won else 'NEITHER'
        defect = defect or (out['threads_done'] and not (create_won or rmdir_won))
        print('K164W ' + json.dumps(out), flush=True)
        print('K164W ' + ('DEFECT' if defect else 'no defect in this run'), flush=True)
        rc = 1 if defect else (0 if out['create_returned_while_parked'] and out['threads_done'] else 2)
        m.close(); rm.close()
    except AssertionError as e:
        print('K164W SETUP: %s; out=%s' % (e, out))
    finally:
        release(rg)  # never blocks: frees a still-parked handler so the daemons can stop
        c.stop_all()
        if os.environ.get('K164_KEEP'): print('K164W kept', work)
        else: subprocess.run([os.path.expanduser('~/bin/edelete'), '--force', '--delete', str(work)])
    return rc


if __name__ == '__main__':
    sys.exit(main())
