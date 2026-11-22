#!/usr/bin/env python3
"""K131: a name that is really gone must end as ENOENT for the application, never ESTALE.

Same cluster as scripts/evidence/k126/rename_open.py (3 loopback members, 2 mounts). Mount A creates `u<i>`; a thread on
mount B opens it in a loop; A unlinks it (no replacement, so the kernel's one re-walk after ESTALE finds nothing) and B
must end with ENOENT. Also: a file that never existed gives ENOENT for every open mode. Prints `UNLINK-OPEN {json}`;
exit 1 if any open returned ESTALE or another errno, or never reached ENOENT. TMPDIR on the test host."""
import errno, json, os, subprocess, sys, tempfile, threading, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'tests'))
import k33_daemons as k  # noqa: E402

ROUNDS = int(os.environ.get('K131_UNLINK_ROUNDS', '200'))
MODES = dict(rdonly=os.O_RDONLY, wronly=os.O_WRONLY, trunc=os.O_WRONLY | os.O_TRUNC)


def main():
    if not k.fuse_ok():
        print('NOTRUN: needs FUSE')
        return 0
    work = Path(tempfile.mkdtemp(prefix='efs-k131ul-', dir=os.environ.get('TMPDIR')))
    env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
    env.update(EFS_TRANSPORT='tcp', EFS_RAFT_DBG='1')
    c = k.Cluster(work, 'c', (1, 2, 3), env)
    bad = []
    try:
        for i in (1, 2, 3):
            c.start(i, join=None if i == 1 else 1)
        c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
        k.place_leaders(c, 3, groups=(0, 2), timeout=30)
        a = k.Mount(c, 1, 'mntA')
        b = k.Mount(c, 2, 'mntB')
        (a.path / 'd').mkdir()
        da, db = a.path / 'd', b.path / 'd'
        missing = {}
        for m, fl in MODES.items():  # a plainly missing name
            try:
                os.close(os.open(db / 'never', fl))
                missing[m] = 'opened'
            except OSError as e:
                missing[m] = e.errno
        for m, v in missing.items():
            if v != errno.ENOENT:
                bad.append(('missing', m, v))
        opens = errs = 0
        for i in range(ROUNDS):
            name = 'u%d' % i
            (da / name).write_bytes(b'x' * 4096)
            res = []
            stop = threading.Event()

            def opener():
                while not stop.is_set():
                    try:
                        os.close(os.open(db / name, os.O_RDONLY))
                        res.append(0)
                    except OSError as e:
                        res.append(e.errno)
                        if e.errno == errno.ENOENT:
                            return
            th = threading.Thread(target=opener)
            th.start()
            time.sleep(0.02)
            os.unlink(da / name)
            th.join(10)
            stop.set()
            th.join()
            opens += len(res)
            if not res or res[-1] != errno.ENOENT:
                bad.append(('no-enoent', name, res[-3:]))
            for e in res:
                if e not in (0, errno.ENOENT):
                    errs += 1
                    bad.append(('errno', name, e))
        r = dict(rounds=ROUNDS, opens=opens, missing=missing, bad=bad[:10])
        print('UNLINK-OPEN ' + json.dumps(r), flush=True)
    finally:
        c.stop_all()
    subprocess.run(['rm', '-rf', str(work)])
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main())
