#!/usr/bin/env python3
"""K167: truncate_estale_live.py's own sequence, printing per round the old target's inode, the source's inode and what BOTH mounts
read after the operation, at once and 2 s later, then each mount log's "failed" lines. A measurement, no verdict: it prints
`K167D {json}` per round. Built like truncate_estale_live.py; TMPDIR on the test host; KEEP=<dir> receives the two mount logs."""
import errno, json, os, shutil, subprocess, sys, tempfile, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'tests'))
import k33_daemons as k  # noqa: E402

ROUNDS = 5
def err(e): return errno.errorcode.get(e.errno, e.errno)


def view(p):
    try: st = os.stat(p)
    except OSError as e: return err(e)
    return {'ino': st.st_ino, 'size': st.st_size, 'mtime': int(st.st_mtime), 'mode': oct(st.st_mode & 0o777)}


def main():
    k.FUSE = k.root / 'tests/faults/symlink-replay-client'
    assert k.fuse_ok()
    keep = Path(os.environ['KEEP']); keep.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix='efs-k167d-', dir=os.environ.get('TMPDIR')))
    env = {x: v for x, v in os.environ.items() if not x.startswith(('EFS_FAULT_', 'EFS_TEST_'))}
    env.update(EFS_TRANSPORT='tcp', EFS_RAFT_DBG='1')
    c = k.Cluster(work, 'c', (1, 2, 3), env)
    ops = {'truncate': lambda p: os.truncate(p, 5000), 'chmod': lambda p: os.chmod(p, 0o600),
           'utimens': lambda p: os.utime(p, (1000000000, 1000000000))}
    try:
        for n in (1, 2, 3):
            c.start(n, join=None if n == 1 else 1)
        c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
        k.place_leaders(c, 3, groups=(0, 2), timeout=15)
        a, b = k.Mount(c, 1, 'renamer'), k.Mount(c, 2, 'caller')
        (a.path / 'sd').mkdir(); (a.path / 'dd').mkdir()
        for name, op in ops.items():
            for i in range(ROUNDS):
                (a.path / 'sd/source').write_bytes(b'S' * 8192)
                (a.path / 'dd/target').write_bytes(b'A' * 100)
                old = view(b.path / 'dd/target'); src = view(a.path / 'sd/source')
                os.rename(a.path / 'sd/source', a.path / 'dd/target')
                try: op(b.path / 'dd/target'); rc = 0
                except OSError as e: rc = err(e)
                vb = view(b.path / 'dd/target'); va = view(a.path / 'dd/target')
                time.sleep(2)
                print('K167D ' + json.dumps({'op': name, 'round': i, 'rc': rc, 'old_ino': old['ino'], 'source': src, 'B': vb,
                                             'A': va, 'A_2s': view(a.path / 'dd/target'), 'B_2s': view(b.path / 'dd/target')}),
                      flush=True)
                os.unlink(a.path / 'dd/target')
        for m in (a, b):
            m.log.flush()
            lines = [x for x in m.text().splitlines() if 'failed' in x]
            print('K167D %s log: %d lines with "failed", %d "chmod ino=...failed"' %
                  (m.path.name, len(lines), sum('chmod ino=' in x for x in lines)))
            for x in lines[:12]: print('   ' + x[:220])
            shutil.copy(m.logp, keep / m.logp.name)
    finally:
        c.stop_all()
        subprocess.run([os.path.expanduser('~/bin/edelete'), '--force', '--delete', str(work)], stdout=subprocess.DEVNULL)


if __name__ == '__main__':
    main()
