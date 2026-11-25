#!/usr/bin/env python3
"""K167 live case: a rename parked after its capture (and after it read the victim's lease set: none) while another mount opens the victim.

Fault build (`make tests/faults/symlink-replay-client tests/faults/efsd`), FUSE, TMPDIR on the test host. 3 loopback members (tcp),
leaders on node 3, two mounts. The rename is parked by EFS_FAULT_RENAME_HOLD_CAPTURED_FILE; during the park mount 2 opens the victim for
writing (its first open of the inode takes the lease edge). After the release the rename must complete through the retry's xput branch:
the descriptor stays writable and its close does not fail, the destination is the source's content, and the unfixed handler (DEL of a
row with an open lease) is the failure this case exists for. Prints `K167H {json}` and `K167H PASS` or `K167H FAIL`.
Exit 0 pass, 1 violation, 2 setup failure (the park never held)."""
import errno, json, os, subprocess, sys, tempfile, threading, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'tests'))
import k33_daemons as k  # noqa: E402
import test_k121_late_entry as le  # noqa: E402

HOOK = 'EFS_FAULT_RENAME_HOLD_CAPTURED_FILE'


def main():
    k.FUSE = k.root / 'tests/faults/symlink-replay-client'
    if not k.fuse_ok():
        print('NOTRUN: needs FUSE and tests/faults/symlink-replay-client'); return 0
    work = Path(tempfile.mkdtemp(prefix='efs-k167h-', dir=os.environ.get('TMPDIR')))
    gate = work / 'captured.fifo'
    env = {x: v for x, v in os.environ.items() if not x.startswith(('EFS_FAULT_', 'EFS_TEST_'))}
    env.update(EFS_TRANSPORT='tcp', EFS_RAFT_DBG='1')
    c = k.Cluster(work, 'c', (1, 2, 3), env)
    out, rc = {}, 2
    try:
        for n in (1, 2, 3):
            c.start(n, join=None if n == 1 else 1, extra_env={HOOK: str(gate)})
        c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
        k.place_leaders(c, 3, groups=(0, 2), timeout=15)
        m, w = k.Mount(c, 1, 'renamer'), k.Mount(c, 2, 'opener')
        (m.path / 'sd').mkdir(); (m.path / 'dd').mkdir()
        (m.path / 'sd/source').write_bytes(b'S' * 4096)
        with open(m.path / 'dd/target', 'wb') as f:
            f.write(b'A' * 4096); f.flush(); os.fsync(f.fileno())
        held0 = le.count(c, HOOK + ' held')
        os.mkfifo(gate)
        def ren():
            try: os.rename(m.path / 'sd/source', m.path / 'dd/target'); out['rename'] = 0
            except OSError as e: out['rename'] = errno.errorcode.get(e.errno, e.errno)
        tr = threading.Thread(target=ren, daemon=True); tr.start()
        le.wait_until('the rename parked after its capture', lambda: le.count(c, HOOK + ' held') > held0)
        fd = os.open(w.path / 'dd/target', os.O_WRONLY)       # the lease edge lands in the window
        le.release(c, gate)
        tr.join(60)
        out['rename_done'] = not tr.is_alive()
        try:
            os.pwrite(fd, b'W' * 100, 0); os.fsync(fd); out['write'] = 0
        except OSError as e: out['write'] = errno.errorcode.get(e.errno, e.errno)
        try: os.close(fd); out['close'] = 0
        except OSError as e: out['close'] = errno.errorcode.get(e.errno, e.errno)
        try: out['dest_first_byte'] = (m.path / 'dd/target').read_bytes()[:1].decode()
        except OSError as e: out['dest_first_byte'] = errno.errorcode.get(e.errno, e.errno)
        print('K167H ' + json.dumps(out), flush=True)
        ok = out.get('rename') == 0 and out['rename_done'] and out['write'] == 0 and out['close'] == 0 and out['dest_first_byte'] == 'S'
        print('K167H ' + ('PASS' if ok else 'FAIL'), flush=True)
        rc = 0 if ok else 1
        m.close(); w.close()
    except AssertionError as e:
        print('K167H SETUP: %s; out=%s' % (e, out))
    finally:
        if gate.exists():
            fd2 = os.open(gate, os.O_RDWR | os.O_NONBLOCK); gate.unlink(); os.close(fd2)
        c.stop_all()
        subprocess.run([os.path.expanduser('~/bin/edelete'), '--force', '--delete', str(work)])
    return rc


if __name__ == '__main__':
    sys.exit(main())
