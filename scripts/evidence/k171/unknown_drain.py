#!/usr/bin/env python3
"""K171 (commit 5, piece B), mounted: write() on file A while the cache is full of file B, whose REPORT has no known
outcome.

Three loopback members, a writing mount with a 32 MiB write cache (the smallest) and a reading mount. B is created
first, so a drain takes it first; every REPORT that carries it ends EFS_ERR_IO (report_lost_patch.py). Cases, each on
a fresh cluster, 1 MiB write()s on A:
  room    B holds 24 MiB. A writes 16 MiB: its drains meet B, then free A's own chunks. Required: every write() returns
          1 MiB, and after the fault ends fsync() of both returns 0 and the other mount reads both.
  stuck   B holds 28.75 MiB, so no room for A's write(). Required: -1 EIO after 29 to 32 s.
  freed   as stuck; after 5 s the fault ends and another thread fsync()s B. Required: A's write() returns 1 MiB after
          5 to 8 s.
  lifted  as stuck; after 5 s the fault ends and nobody calls anything. Recorded, not judged.
  once    as stuck, but the second REPORT of B that the waiting write() sends is not lost (every other one is): one lost
          reply with nothing else going on. Required: A's write() returns 1 MiB within 5 s.
B's own writes that return -1 EIO while it is being filled are made again and counted. Each line also gives the lost
REPORTs of B that a waiting write() of A sent (not the flush threads or the pressure worker): at most 2 per write().
Prints two lines per case with the measured seconds. Exit 0 PASS, 1 FAIL, 0 with NOTRUN without FUSE. From the root of a
tree patched by report_lost_patch.py:
    make -j16 efs-mgmt tests/faults/efsd tests/faults/fullwait-client
    python3 scripts/evidence/k171/unknown_drain.py [room stuck freed lifted once]"""
import errno, mmap, os, re, shutil, sys, tempfile, threading, time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'tests'))
import test_k171_idle_kick as t  # noqa: E402  (the harness and k.FUSE: the fault client)
from test_k171_idle_kick import MB, k  # noqa: E402

HARD, CHUNK = 32 * MB, MB // 8


def buf(data):
    page = mmap.mmap(-1, len(data))
    page.write(data)
    return page


def case(name):
    work = Path(tempfile.mkdtemp(prefix=f'efs-k171-drain-{name}-', dir=os.environ.get('TMPDIR')))
    env = {n: v for n, v in os.environ.items() if not n.startswith('EFS_FAULT_')}
    env['EFS_TRANSPORT'] = 'tcp'
    c = k.Cluster(work, name, [1, 2, 3], env)
    fault = work / 'lost'
    fault.write_text('0\n')
    try:
        for i in (1, 2, 3):
            c.start(i, join=None if i == 1 else 1)
        for i in (1, 2, 3):
            c.wait_log(i, r'raft-host: formed: 3 members')
        writer = k.Mount(c, 1, 'writer', env={**env, 'EFS_FAULT_REPORT_LOST_FILE': str(fault),
                                              'EFS_DCACHE_HARD_BYTES': str(HARD)})
        reader = k.Mount(c, 2, 'reader', env=env)
        b = os.open(writer.path / 'b', os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
        a = os.open(writer.path / 'a', os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
        assert os.fstat(b).st_ino < os.fstat(a).st_ino, 'setup: a drain would not take B first'
        fault.write_text(f'{os.fstat(b).st_ino}\n')
        held = 192 if name == 'room' else 230
        b_body = os.urandom(held * CHUNK)
        began, refused, slowest = time.monotonic(), 0, 0.0
        for i in range(held):
            while True:
                start = time.monotonic()
                try:
                    assert os.pwrite(b, buf(b_body[i * CHUNK:(i + 1) * CHUNK]), i * CHUNK) == CHUNK
                    break
                except OSError as e:
                    # A drain beside B's own uploads: devel answers this write() with B's lost REPORT.
                    assert e.errno == errno.EIO and time.monotonic() - began < 10, f'setup: B: {e}'
                    refused += 1
                    time.sleep(0.05)  # the scenario writes again, as an application would
                finally:
                    slowest = max(slowest, time.monotonic() - start)
        assert time.monotonic() - began < 10, 'setup: B itself had to wait for room'
        print(f'K171 unknown drain [{name}] setup: B wrote {held} chunks, {refused} write()s of B returned -1 EIO '
              f'first, slowest {slowest:.3f} s', flush=True)
        mark = len(writer.text())

        def write_a(i, data):
            start = time.monotonic()
            try:
                got = f'{os.pwrite(a, buf(data), i * MB)} bytes'
            except OSError as e:
                got = f'-1 {errno.errorcode[e.errno]}'
            return got, time.monotonic() - start

        def end_fault():
            fault.write_text('0\n')

        def publish():
            end_fault()
            os.fsync(a)
            os.fsync(b)

        def readback(pairs):
            end = time.monotonic() + t.BOUND_S * k.SLOW
            while time.monotonic() < end:
                try:
                    if all((reader.path / n).read_bytes() == d for n, d in pairs):
                        return True
                except OSError:
                    pass
                time.sleep(0.05)  # observation only
            return False

        if name == 'room':
            a_body = os.urandom(16 * MB)
            results = [write_a(i, a_body[i * MB:(i + 1) * MB]) for i in range(16)]
            met = writer.text()[mark:].count('report-lost-fault')
            waiting = len(re.findall(r'report-lost-fault.*waiter=1', writer.text()[mark:]))
            bad = [r for r in results if r[0] != f'{MB} bytes']
            line = (f'{len(results) - len(bad)} of {len(results)} write()s returned 1 MiB, slowest '
                    f'{max(r[1] for r in results):.3f} s, REPORTs of B lost meanwhile {met} ({waiting} sent by a waiting '
                    f'write()), other results {bad[:3]}')
            if bad:
                ok = False
            else:
                publish()
                back = readback((('a', a_body), ('b', b_body)))
                line += f', after the fault: fsync 0 on both, other mount reads both {back}'
                ok = met > 0 and back and waiting <= 2 * len(results)
        else:
            a_body = os.urandom(MB)
            helper = None
            if name == 'once':
                fault.write_text(f'{os.fstat(b).st_ino} once\n')
            if name in ('freed', 'lifted'):
                def later():
                    time.sleep(5)  # the scenario's own time, not a wait for an event
                    end_fault()
                    if name == 'freed':
                        os.fsync(b)
                helper = threading.Thread(target=later)
                helper.start()
            got, secs = write_a(0, a_body)
            if helper:
                helper.join()
            text = writer.text()[mark:]
            assert f'request={5 * MB} ' in text, 'setup: the write() never lacked room'
            met = text.count('report-lost-fault')
            waiting = len(re.findall(r'report-lost-fault.*waiter=1', text))
            line = (f"A's write(): {got} after {secs:.3f} s, REPORTs of B lost meanwhile {met} ({waiting} sent by the "
                    f"waiting write())")
            ok = {'stuck': got == '-1 EIO' and 29 <= secs <= 32 * k.SLOW,
                  'freed': got == f'{MB} bytes' and 5 <= secs <= 8 * k.SLOW,
                  'lifted': True,
                  'once': got == f'{MB} bytes' and secs <= 5 * k.SLOW and waiting == 1}[name] and waiting <= 2
            publish()
            back = readback((('b', b_body),) + ((('a', a_body),) if got.endswith('bytes') else ()))
            line += f', after the fault: fsync 0 on both, other mount reads B (and A if written) {back}'
            ok = ok and back
        verdict = 'RECORDED' if name == 'lifted' and ok else 'PASS' if ok else 'FAIL'
        print(f'K171 unknown drain [{name}]: {line}: {verdict}', flush=True)
        os.close(a)
        os.close(b)
        reader.close()
        writer.close()
    except BaseException:
        print(f'kept {work}', file=sys.stderr)
        c.stop_all()
        raise
    c.stop_all()
    shutil.rmtree(work, ignore_errors=True)
    return ok


def main():
    if not sys.platform.startswith('linux') or not k.fuse_ok():
        print('K171 unknown drain: NOTRUN (FUSE unavailable)')
        return 0
    failed = 0
    for name in sys.argv[1:] or ['room', 'stuck', 'freed', 'lifted', 'once']:
        try:
            failed += not case(name)
        except Exception as e:
            failed += 1
            print(f'K171 unknown drain [{name}]: {type(e).__name__}: {e}: FAIL', flush=True)
    return 1 if failed else 0


if __name__ == '__main__':
    raise SystemExit(main())
