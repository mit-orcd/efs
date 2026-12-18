#!/usr/bin/env python3
"""K338 mounted cell, strict: a pwrite() past another mount's open append reservation never returns success for bytes
that are not readable.

POSIX terms. Mount A (faults client) appends 4096 bytes to a file and is stopped (SIGSTOP) with its reservation OPEN and
unpublished; mount B has the file open and calls pwrite(128 KiB at block 3, past the reserved end, metadata in the OTHER
Raft group) then fsync(); mount C is a fresh observer. Linux on xfs would store B's bytes at once. Here the contract is:
  resume arm: A is released while B's call is pending (or B's call has already returned): pwrite returns 131072, fsync 0,
    B's own descriptor reads exactly B's bytes, C reads exactly B's bytes and, at block 1, A's 4096-byte record.
  expiry arm: A is NEVER released until B's call has returned. The reservation persists through the client's own no-progress
    bound, so pwrite must fail with EIO (nothing else: not a count, not another errno); fsync of the unchanged file may
    return 0; C reads nothing of B at block 3 before A resumes, and still nothing after A resumes and its write returns
    4096 (its record stays, the file size stays below block 3). The harness timeout (150 s) only fails a hang: it never
    resumes A. Elapsed time is printed for context, never judged.
Each syscall of B is its own step with its own result. Exits strict; no FUSE is NOTRUN (77), never a pass.
Limit: B's log has no line for the wait it entered, so the arms assert outcomes (count, errno, bytes), not that B waited
in the targeted path; a narrow test-only witness would be needed for that.
Needs: make EFS_FAULTS=1 all tests/faults/efsd tests/faults/fullwait-client (the A client).
"""
import errno, os, signal, shutil, sys, tempfile, threading, time
from pathlib import Path
root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / 'tests'))
import k33_daemons  # noqa: E402
from k33_daemons import Cluster, Mount, fuse_ok  # noqa: E402

CS, REC, HANG_S = 128 * 1024, 4096, 150


def arm(name):
    work = Path(tempfile.mkdtemp(prefix=f'efs-k338-{name}-', dir=os.environ.get('TMPDIR')))
    env = {k: v for k, v in os.environ.items() if not k.startswith('EFS_FAULT_')}
    env['EFS_TRANSPORT'] = 'tcp'
    c = Cluster(work, 'c', [1, 2, 3], env)
    A = None
    out = {}
    fds = []
    try:
        for i in (1, 2, 3):
            c.start(i, join=None if i == 1 else 1)
        c.wait_members([1, 2, 3], 3)
        marker = work / 'stop-after-reserve'
        binary = k33_daemons.FUSE
        try:
            k33_daemons.FUSE = root / 'tests/faults/fullwait-client'
            A = Mount(c, 2, 'A', env=dict(env, EFS_FAULT_APPEND_RESERVED_STOP=str(marker)))
        finally:
            k33_daemons.FUSE = binary
        B, C = Mount(c, 1, 'B'), Mount(c, 3, 'C')
        fa = os.open(A.path / 'f', os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o644)
        fb = os.open(B.path / 'f', os.O_RDWR)
        fds += [fa, fb]
        assert os.write(fa, b'z' * CS) == CS
        os.fsync(fa)
        marker.touch()
        owner = {}
        threading.Thread(target=lambda: owner.update(n=os.write(fa, b'a' * REC)), daemon=True).start()
        A.wait_log(r'append-reserved-stop ino=')
        assert A.p.poll() is None
        mine = b'b' * CS
        res, began = {}, time.monotonic()

        def b_calls():
            try:
                res['pwrite'] = os.pwrite(fb, mine, 3 * CS)
            except OSError as e:
                res['pwrite'] = -e.errno
            try:
                os.fsync(fb)
                res['fsync'] = 0
            except OSError as e:
                res['fsync'] = -e.errno
            res['took'] = time.monotonic() - began
        job = threading.Thread(target=b_calls, daemon=True)
        job.start()

        def observer():
            fd = os.open(C.path / 'f', os.O_RDONLY)
            try:
                return os.pread(fd, CS, 3 * CS)
            finally:
                os.close(fd)
        if name == 'resume':
            job.join(3)                         # not an oracle: it only picks which of the two allowed paths is taken
            out['path'] = 'returned before the resume' if not job.is_alive() else 'waited, then resumed'
            os.kill(A.p.pid, signal.SIGCONT)
            job.join(HANG_S)
            assert not job.is_alive(), 'B did not return after A was resumed'
            assert res['pwrite'] == CS, f'resume arm: pwrite returned {res["pwrite"]}, wanted {CS}'
            assert res['fsync'] == 0, f'resume arm: fsync returned {res["fsync"]}'
            assert os.pread(fb, CS, 3 * CS) == mine, 'resume arm: B does not read its own bytes back'
            assert observer() == mine, 'resume arm: C does not read B\'s bytes'
            assert (C.path / 'f').read_bytes()[CS:CS + REC] == b'a' * REC, 'resume arm: A\'s record is not on C'
            deadline = time.time() + 60
            while 'n' not in owner and time.time() < deadline:
                time.sleep(0.2)
            assert owner.get('n') == REC, f'A write returned {owner.get("n")}'
        else:
            job.join(HANG_S)                    # A stays stopped: only B's own bound may end the call
            assert not job.is_alive(), f'expiry arm: B still pending after {HANG_S} s with A stopped (a hang, A was not resumed)'
            assert res['pwrite'] == -errno.EIO, \
                f'expiry arm: pwrite returned {res["pwrite"]}, wanted -EIO ({errno.EIO}); hidden-write defect if it is {CS}'
            assert res['fsync'] == 0, f'expiry arm: fsync of the unchanged file returned {res["fsync"]}'
            before = observer()
            assert before == b'', f'expiry arm: C reads {len(before)} bytes at block 3 before A resumes'
            os.kill(A.p.pid, signal.SIGCONT)
            deadline = time.time() + 60
            while 'n' not in owner and time.time() < deadline:
                time.sleep(0.2)
            assert owner.get('n') == REC, f'expiry arm: A write returned {owner.get("n")}'
            after = observer()
            assert after == b'', f'expiry arm: C reads {len(after)} bytes at block 3 after A resumes'
            assert os.stat(C.path / 'f').st_size == CS + REC, f'expiry arm: size {os.stat(C.path / "f").st_size}'
            assert (C.path / 'f').read_bytes()[CS:] == b'a' * REC, 'expiry arm: A\'s record is not the committed tail'
            out['took_s'] = round(res['took'], 1)
        print(f'k338 {name} arm: PASS {out} pwrite={res.get("pwrite")} fsync={res.get("fsync")}', flush=True)
    finally:
        if A is not None and A.p.poll() is None:
            os.kill(A.p.pid, signal.SIGCONT)
        for fd in fds:   # the test's own descriptors outside the mounts before the unmount (no lazy unmount)
            try:
                os.close(fd)
            except OSError:
                pass
        c.stop_all()
        shutil.rmtree(work, ignore_errors=True)


def main():
    if not fuse_ok() or not (root / 'tests/faults/fullwait-client').exists():
        print('NOTRUN: needs FUSE and tests/faults/fullwait-client')
        return 77
    for name in sys.argv[1:] or ('resume', 'expiry'):
        arm(name)
    print('test_k338_strict: OK')
    return 0


if __name__ == '__main__':
    sys.exit(main())
