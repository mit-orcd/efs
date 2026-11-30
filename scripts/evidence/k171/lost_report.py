#!/usr/bin/env python3
"""K171 (commit 5, piece A), mounted: a failed background REPORT is asked for again after one that works.

Three loopback members, a writing mount (tests/faults/fullwait-client) and a reading mount. While every REPORT of file
f's chunk 0 leaves that record out (EFS_FAULT_REPORT_FILE, "WITHHOLD ino:0"; the client answers STALE), the writer
makes one 128 KiB write() to f and waits until its log has been still for 3 s. The fault is then removed and one
128 KiB write() made to a second file g, nothing else. Required: the other mount reads both within 10 s. Exit 0 PASS,
1 FAIL, 0 with NOTRUN without FUSE. From a built tree's root:
    make -j16 efs-mgmt tests/faults/efsd tests/faults/fullwait-client && python3 scripts/evidence/k171/lost_report.py"""
import mmap, os, shutil, sys, tempfile, time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'tests'))
import test_k171_idle_kick as t  # noqa: E402  (the harness, the bound and k.FUSE)
from test_k171_idle_kick import MB, k  # noqa: E402

N = MB // 8


def main():
    if not sys.platform.startswith('linux') or not k.fuse_ok():
        print('K171 lost report: NOTRUN (FUSE unavailable)')
        return 0
    work = Path(tempfile.mkdtemp(prefix='efs-k171-rep-', dir=os.environ.get('TMPDIR')))
    env = {n: v for n, v in os.environ.items() if not n.startswith('EFS_FAULT_')}
    env['EFS_TRANSPORT'] = 'tcp'
    c = k.Cluster(work, 'rep', [1, 2, 3], env)
    fault = work / 'fault'
    fault.write_text('OFF\n')
    try:
        for i in (1, 2, 3):
            c.start(i, join=None if i == 1 else 1)
        for i in (1, 2, 3):
            c.wait_log(i, r'raft-host: formed: 3 members')
        writer = k.Mount(c, 1, 'writer', env={**env, 'EFS_FAULT_REPORT_FILE': str(fault)})
        reader = k.Mount(c, 2, 'reader', env=env)
        bodies = {'f': os.urandom(N), 'g': os.urandom(N)}
        fds = {n: os.open(writer.path / n, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644) for n in bodies}

        def put(name):
            page = mmap.mmap(-1, N)
            page.write(bodies[name])
            assert os.pwrite(fds[name], page, 0) == N

        def seen(name):
            try:
                return (reader.path / name).read_bytes() == bodies[name]
            except OSError:
                return False

        fault.write_text(f'WITHHOLD {os.fstat(fds["f"]).st_ino}:0\n')
        mark = len(writer.text())
        put('f')
        quiet, size, end = time.monotonic(), len(writer.text()), time.monotonic() + 120
        while time.monotonic() - quiet < 3:
            assert time.monotonic() < end, 'setup: the writer never became quiet'
            time.sleep(0.1)  # observation only
            if len(writer.text()) != size:
                quiet, size = time.monotonic(), len(writer.text())
        print('writer log while withheld:', *writer.text()[mark:].splitlines()[-4:], sep='\n  ')
        assert not seen('f'), 'setup: visible although its record was left out'
        fault.write_text('OFF\n')
        time.sleep(3)  # nothing asks on its own: observation of the same state without the fault
        assert not seen('f'), 'setup: published with no further call'
        put('g')
        end = time.monotonic() + t.BOUND_S * k.SLOW
        got = {}
        while got != {'f': True, 'g': True} and time.monotonic() < end:
            got = {n: seen(n) for n in bodies}
            time.sleep(0.05)  # observation only
        assert ' sync=1 rc=' not in writer.text()[mark:], 'setup: a flush may have published'
        ok = all(got.values())
        print(f'K171 lost report: read by the other mount: {got} {"PASS" if ok else "FAIL"}')
        for fd in fds.values():
            os.close(fd)
        reader.close()
        writer.close()
    except BaseException:
        print(f'kept {work}', file=sys.stderr)
        c.stop_all()
        raise
    c.stop_all()
    shutil.rmtree(work, ignore_errors=True)
    return 0 if ok else 1


if __name__ == '__main__':
    raise SystemExit(main())
