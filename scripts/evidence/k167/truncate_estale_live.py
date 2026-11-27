#!/usr/bin/env python3
"""K167 follow-up live case: a by-path truncate, chmod, chown and utimens through a mount whose cached entry names an inode that a
rename on the other mount has since removed. The kernel's one retry (LOOKUP_REVAL) must land on the new file.

Fault build (`make tests/faults/symlink-replay-client tests/faults/efsd`), FUSE, TMPDIR on the test host, 3 loopback members (tcp), two
mounts. Per round: mount B stats `dd/target` (its kernel entry now names inode X), mount A renames `sd/source` over it (X is removed,
no open lease), mount B then runs the operation by path. PASS when truncate, chmod and utimens return 0 and act on the NEW file
(size 5000, mode 0600, mtime 1_000_000_000); on an unfixed client the by-path call answers ENOENT. chown sets the caller's own ids,
which changes nothing visible: its return codes are printed and not counted.
NOT A PROOF of the ESTALE mapping (run Nov 26): entry_timeout is 0, so the call after the rename looks the name up again and meets
no NOT_FOUND; and the check reads through the writing mount, which can show its old size and mtime. See the K167 page.
Prints `K167E {json}` and `K167E PASS|FAIL`. Exit 0 pass, 1 violation, 2 setup failure."""
import errno, json, os, subprocess, sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'tests'))
import k33_daemons as k  # noqa: E402

ROUNDS = int(os.environ.get('ROUNDS', '5'))


def err(e): return errno.errorcode.get(e.errno, e.errno)


def main():
    k.FUSE = k.root / 'tests/faults/symlink-replay-client'
    if not k.fuse_ok():
        print('NOTRUN: needs FUSE and tests/faults/symlink-replay-client'); return 0
    work = Path(tempfile.mkdtemp(prefix='efs-k167e-', dir=os.environ.get('TMPDIR')))
    env = {x: v for x, v in os.environ.items() if not x.startswith(('EFS_FAULT_', 'EFS_TEST_'))}
    env.update(EFS_TRANSPORT='tcp', EFS_RAFT_DBG='1')
    c = k.Cluster(work, 'c', (1, 2, 3), env)
    res = {'rounds': ROUNDS}; rc = 2
    ops = {
        'truncate': lambda p: os.truncate(p, 5000),
        'chmod': lambda p: os.chmod(p, 0o600),
        'chown': lambda p: os.chown(p, os.getuid(), os.getgid()),
        'utimens': lambda p: os.utime(p, (1000000000, 1000000000)),
    }
    try:
        for n in (1, 2, 3):
            c.start(n, join=None if n == 1 else 1)
        c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
        k.place_leaders(c, 3, groups=(0, 2), timeout=15)
        a, b = k.Mount(c, 1, 'renamer'), k.Mount(c, 2, 'caller')
        (a.path / 'sd').mkdir(); (a.path / 'dd').mkdir()
        for name, op in ops.items():
            codes = []
            for i in range(ROUNDS):
                (a.path / 'sd/source').write_bytes(b'S' * 8192)
                (a.path / 'dd/target').write_bytes(b'A' * 100)
                os.stat(b.path / 'dd/target')                        # mount B's kernel entry names the old inode
                os.rename(a.path / 'sd/source', a.path / 'dd/target')   # the old inode is removed
                try: op(b.path / 'dd/target'); codes.append(0)
                except OSError as e: codes.append(err(e))
                st = os.stat(a.path / 'dd/target')
                if name == 'truncate' and codes[-1] == 0 and st.st_size != 5000: codes[-1] = 'WRONG_FILE'
                if name == 'chmod' and codes[-1] == 0 and (st.st_mode & 0o777) != 0o600: codes[-1] = 'WRONG_FILE'
                if name == 'utimens' and codes[-1] == 0 and int(st.st_mtime) != 1000000000: codes[-1] = 'WRONG_FILE'
                os.unlink(a.path / 'dd/target')
            res[name] = {'ok': codes.count(0), 'other': sorted({x for x in codes if x != 0}, key=str)}
        print('K167E ' + json.dumps(res), flush=True)
        ok = all(res[n]['ok'] == ROUNDS for n in ops if n != 'chown')
        print('K167E %s (truncate, chmod, utimens; chown not counted)' % ('PASS' if ok else 'FAIL'), flush=True)
        rc = 0 if ok else 1
    except AssertionError as e:
        print('K167E SETUP: %s; res=%s' % (e, res))
    finally:
        c.stop_all()   # unmounts every mount first
        subprocess.run([os.path.expanduser('~/bin/edelete'), '--force', '--delete', str(work)])
    return rc


if __name__ == '__main__':
    sys.exit(main())
