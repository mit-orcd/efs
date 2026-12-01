#!/usr/bin/env python3
"""K190 rule 3: does one mount's O_APPEND writing survive when its own file's flushes go the ordered way?

append_self.py [SECONDS, 60] [THREADS, 2]: run from the root of a built tree (make efsd efs-fuse efs-mgmt). Three
members, one mount, one new file after another: THREADS threads each write() 25 records of 100 KiB through their own
O_APPEND descriptor (a record spans two chunks, so a flush carries several records of the file), fsync() after every
fourth and close(). Then the file is read back: every record present once, whole. A file with a failed call, a call of
15 s or more, or wrong content ends the run. Prints the counts, the failures and the mount's report-no-progress lines.
K190_TRACE=DIR keeps the logs of a failed run."""
import collections, errno, faulthandler, hashlib, os, shutil, sys, tempfile, threading, time
from pathlib import Path

sys.path.insert(0, str(Path.cwd() / 'tests'))
import k33_daemons  # noqa: E402
from k33_daemons import Cluster, Mount, SLOW, fuse_ok  # noqa: E402

k33_daemons.EFSD = k33_daemons.root / 'efsd'
REC, PER = 100 * 1024, 25


def main():
    seconds = float(sys.argv[1]) if len(sys.argv) > 1 else 60.0
    threads = int(sys.argv[2]) if len(sys.argv) > 2 else 2
    assert fuse_ok(), 'NOTRUN: FUSE unavailable'
    faulthandler.dump_traceback_later(int(seconds) + 150)
    work = Path(tempfile.mkdtemp(prefix='efs-k190s-', dir=os.environ.get('TMPDIR'))).resolve()
    env = {k: v for k, v in os.environ.items() if not k.startswith(('EFS_FAULT_', 'EFS_TEST_'))}
    env['EFS_TRANSPORT'] = 'tcp'
    c = Cluster(work, 'k190s', [1, 2, 3], env)
    m = None
    n, bad = collections.Counter(), []
    try:
        for i in (1, 2, 3):
            c.start(i, join=None if i == 1 else 1, quota='8G')
        for i in (1, 2, 3):
            c.wait_log(i, r'raft-host: formed: 3 members')
        m = Mount(c, 1, 'a-1', env=env)
        want = (k33_daemons.EFSD, k33_daemons.FUSE)
        ran = [{os.readlink(f'/proc/{p.pid}/exe') for p in ps} for ps in (c.procs.values(), [m.p])]
        assert ran == [{str(x.resolve())} for x in want], ran
        print('append_self: efsd %s efs-fuse %s' % tuple(hashlib.sha256(x.read_bytes()).hexdigest()[:16] for x in want))
        end = time.monotonic() + seconds
        while time.monotonic() < end and not bad:
            name = f'f{n["files"]}'
            (m.path / name).write_bytes(b'')

            def call(what, fn):
                t = time.monotonic()
                try:
                    return fn()
                except OSError as e:
                    bad.append(f'{what}() {errno.errorcode[e.errno]} after {time.monotonic() - t:.1f} s on {name}')
                    raise
                finally:
                    took = time.monotonic() - t
                    n[what] += 1
                    if took >= 15:
                        bad.append(f'{what}() took {took:.1f} s on {name}')

            def writer(w):
                try:
                    fd = os.open(m.path / name, os.O_WRONLY | os.O_APPEND)
                    try:
                        for k in range(PER):
                            data = bytes([w * PER + k + 1]) * REC
                            got = call('write', lambda: os.write(fd, data))
                            if got != REC:
                                bad.append(f'write() returned {got} on {name}')
                                break
                            if k % 4 == 3:
                                call('fsync', lambda: os.fsync(fd))
                    finally:
                        call('close', lambda: os.close(fd))
                except OSError:
                    pass

            ts = [threading.Thread(target=writer, args=(w,), daemon=True) for w in range(threads)]
            for t in ts:
                t.start()
            for t in ts:
                t.join(100 * SLOW)
            if any(t.is_alive() for t in ts):
                bad.append(f'a writer had not returned after 100 s on {name}')
            if not bad:
                try:
                    data = (m.path / name).read_bytes()
                    blocks = [data[i:i + REC] for i in range(0, len(data), REC)]
                    tags = sorted(b[0] for b in blocks if b == b[:1] * REC)
                    if len(data) != threads * PER * REC or tags != list(range(1, threads * PER + 1)):
                        bad.append(f'content of {name}: {len(data)} bytes, {len(tags)} whole records')
                except OSError as e:
                    bad.append(f'read() {errno.errorcode[e.errno]} on {name}')
            n['files'] += 1
    finally:
        said = m.text().splitlines() if m else []
        np = [x for x in said if 'report-no-progress' in x]
        print(f'append_self: threads {threads} {dict(n)} no-progress {len(np)} first bad: {bad[:8]}', flush=True)
        for x in (np[:3] + [x for x in said if 'report-loop' in x or 'report-sync-fail' in x][:5]):
            print('  client: ' + x[:220])
        logs = ''.join(c.log(i) for i in (1, 2, 3))
        print('append_self: ordered-open lines %d' % logs.count('k190 self-ordered'))
        if m:
            m.closing = True
            m.close()
        trace = os.environ.get('K190_TRACE')
        if trace and bad:
            os.makedirs(trace, exist_ok=True)
            for i in (1, 2, 3):
                Path(trace, f'member{i}.log').write_text(c.log(i))
            Path(trace, 'mount.log').write_text('\n'.join(said))
        c.stop_all()
        shutil.rmtree(work, ignore_errors=True)
    print('append_self: ' + ('FAIL' if bad else 'PASS'))
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main())
