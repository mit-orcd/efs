#!/usr/bin/env python3
"""K121 guard (review of d979b3e5f, B1): a hard link that lands between the unlink handler's capture and the apply is a
retry, not an error.

Three loopback daemons (tests/k33_daemons.py, the EFS_FAULTS efsd), one efs-fuse mount on node 1 (the caller) and a second
mount on node 2 (it makes the link: a mount has its own kernel locks, so the link is not blocked by the held unlink).
The unlink of file `one` (100000 bytes, no pin) and of file `pin` (200000 bytes, lanes in both groups, so a pin) is held
by EFS_FAULT_UNLINK_HOLD_PROPOSE_FILE after its capture (nlink 1); a link to each is made on the second mount; the hold is
released. The entry compares a capture that no longer matches (nlink 2). The apply used to answer INVAL for `nlink != 1`
before it compared anything, and the handler passed INVAL to the caller: `unlink` failed with EINVAL (3 of 3 runs, reviewer),
both names remained. Now the apply refuses with STALE like every other mismatch; the client retries and captures again (now a file
with two links) and the unlink succeeds.
A second pass forces EFS_FAULT_UNLINK_TXN_FILE and holds at CAPTURED, before PREPARE reads the fresh row.
Its daemon state assertions kill a guarded DECIDE sent as plain DECIDE: EXCL intents do not compare the captured row.
RESULT B: both unlinks return 0, the unlinked names are gone, the link names remain with their bytes and nlink 1.
RESULT A: an unlink fails (EINVAL on d979b3e5f). Exit 1 on A."""
import os, sys, tempfile, threading
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import k33_daemons as k  # noqa: E402
import test_k121_late_entry as le  # noqa: E402




def main():
    if not k.fuse_ok():
        print('NOTRUN: needs FUSE (fusermount3 and /dev/fuse)')
        return 0
    work = Path(tempfile.mkdtemp(prefix='efs-k121-link-', dir=os.environ.get('TMPDIR')))
    env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
    env['EFS_TRANSPORT'] = 'tcp'
    env['EFS_RAFT_DBG'] = '1'
    extra = {v: str(work / ('hold-%s-%s' % key)) for key, v in le.HOOKS.items()}
    extra['EFS_FAULT_UNLINK_TXN_FILE'] = str(work / 'force-txn')
    c = k.Cluster(work, 'c', (1, 2, 3), env)
    try:
        for i in (1, 2, 3):
            c.start(i, join=None if i == 1 else 1, extra_env=extra)
        c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
        k.place_leaders(c, 3, groups=(0, 2), timeout=15)
        m = k.Mount(c, 1, 'mnt')
        chk = k.Mount(c, 2, 'chk')
        good = True
        for point, mode in (('propose', 'single'), ('captured', 'txn')):
            hook = le.HOOKS[('unlink', point)]
            gate = work / ('hold-unlink-' + point)
            names = {}
            for var in le.SIZES:   # one directory per file; the inode in its directory's group, so the unlink takes the single entry
                d = m.path / ('d-' + mode + '-' + var)
                d.mkdir()
                for i in range(64):
                    f = d / f'f{i}'
                    f.write_bytes(b'A' * le.SIZES[var])
                    if f.stat().st_ino & 1 == d.stat().st_ino & 1:
                        names[var] = f'd-{mode}-{var}/f{i}'
                        break
                else:
                    raise AssertionError('no file in the directory\'s group')
            if mode == 'txn':
                (work / 'force-txn').write_text('1')
            print(f'RUN {mode}/{point}', flush=True)
            held0 = le.count(c, hook + ' held')
            os.mkfifo(gate)
            res = {}

            def unlink(var):
                try:
                    os.unlink(m.path / names[var])
                    res[var] = None
                except OSError as e:
                    res[var] = repr(e)
            ts = [threading.Thread(target=unlink, args=(var,)) for var in names]
            for t in ts:
                t.start()
            le.wait_until('both unlinks held after their capture', lambda: le.count(c, hook + ' held') - held0 >= len(names))
            for var in names:
                os.link(chk.path / names[var], chk.path / (names[var] + '.lnk'))
            print('both files linked while their unlink is held after the capture', flush=True)
            le.release(c, gate)
            for t in ts:
                t.join(timeout=120)
            assert all(not t.is_alive() for t in ts), 'an unlink never returned'
            pass_good = True
            for var in names:
                p = chk.path / (names[var] + '.lnk')
                ok = res[var] is None and not (chk.path / names[var]).exists() and p.exists() and \
                    p.stat().st_nlink == 1 and p.read_bytes() == b'A' * le.SIZES[var]
                pass_good = pass_good and ok
                print(f'{var}: unlink returned {res[var]}; old name gone {not (chk.path / names[var]).exists()}; '
                      f'link name present {p.exists()}: {"RESULT B" if ok else "RESULT A: the caller got an error for a retryable race"}', flush=True)
            good = good and pass_good
        k.assert_replicas_identical(c)
        return 0 if good else 1
    finally:
        c.stop_all()


if __name__ == '__main__':
    sys.exit(main())
