#!/usr/bin/env python3
"""K190: what an application sees of a chunk whose transaction is decided COMMIT and not resolved.

stuck_stage.py CASE: {parked,crash,stuck}-{extend,overwrite}, one a call (each its own cluster). Run from the root of a
built tree (make efsd efs-fuse efs-mgmt tests/faults/efsd); the stuck cases need a tree (devel or the ordered branch)
patched by late_loss_hooks.py (K190EV_RESOLVE; K190EV_RESOLVE_ODD picks an odd chunk). Three members, mounts A, B and C on one each. A writes and fsync()s 1 MiB (extend)
or 2 MiB (overwrite) and B reads the whole file once; A then writes 1 MiB behind it (extend) or over the first (overwrite) and fsync()s again.

parked  EFS_FAULT_PUB_BARRIER "commit": the coordinating member waits between the DECIDE and the RESOLVE until the
        file is removed, 12 s here (at most 15 s by the hook).
crash   parked, then the coordinating member is killed (SIGKILL) and the file removed: the time until recovery makes
        the bytes readable. B watches for 90 s.
stuck   every member refuses one record's stage at RESOLVE: it never applies. Observed for 75 s.

B read()s the chunk again and again; every attempt prints when it started (s after the state was made), how long it
took and what it got (old, new, zeros, other bytes, a short count, or the errno). In the stuck cases a fourth mount D,
which has not touched the file, reads the chunk once at the end of the 75 s; C then tries ftruncate() to 4096 and one
pwrite() + fsync() into the chunk; last the refusal is removed and B reads until it gets bytes (30 s at most). A's fsync() is printed when it returns (waited for up
to 90 s). Member lines naming the state are counted.
"""
import errno, faulthandler, hashlib, os, re, shutil, sys, tempfile, threading, time
from pathlib import Path

sys.path.insert(0, str(Path.cwd() / 'tests'))
from k33_daemons import Cluster, Mount, fuse_ok  # noqa: E402

CHUNK = 128 * 1024
MIB = 1024 * 1024
PARK_S, CRASH_S, STUCK_S = 12.0, 90.0, 75.0


def call(fn):
    """(seconds, result or errno name) of fn()."""
    t = time.monotonic()
    try:
        out = fn()
    except OSError as e:
        out = errno.errorcode[e.errno]
    return time.monotonic() - t, out


def write_sync(path, data, at):
    fd = os.open(path, os.O_WRONLY)
    try:
        assert os.pwrite(fd, data, at) == len(data), 'short write'
        os.fsync(fd)
    finally:
        os.close(fd)
    return 'ok'


def one(c, env, files, case):
    kind, shape = case.split('-')
    first = MIB if shape == 'extend' else 2 * MIB
    at = MIB if shape == 'extend' else 0
    old = hashlib.shake_256(f'{case}-old'.encode()).digest(first)
    new = hashlib.shake_256(f'{case}-new'.encode()).digest(MIB)
    mounts = [Mount(c, n, f'{case}-{n}', env=env) for n in (1, 2, 3)]
    A, B, C = mounts
    if kind == 'stuck':   # mounted before A holds a descriptor: a child closing an inherited one would wait for A
        mounts.append(Mount(c, 3, f'{case}-fresh', env=env))
    marks = [len(c.log(i)) for i in (1, 2, 3)]
    try:
        (A.path / case).write_bytes(old)
        fd = os.open(A.path / case, os.O_WRONLY)
        os.fsync(fd)
        assert (B.path / case).read_bytes() == old, 'SETUP: B read before the state'   # B has seen the file's end
        if kind != 'stuck':
            files['barrier'].write_text('commit\n')
        else:
            files['resolve'].write_text('arm\n')
        assert os.pwrite(fd, new, at) == len(new), 'short write'
        synced = []

        def sync():
            began = time.monotonic()
            took, got = call(lambda: os.fsync(fd) or 'ok')
            synced.append((began, took, got))

        syncer = threading.Thread(target=sync, daemon=True)
        syncer.start()
        ready = Path(str(files['barrier']) + '.ready')
        end = time.monotonic() + 30
        while not (ready.exists() if kind != 'stuck' else files['resolve'].read_text().startswith('done ')):
            assert time.monotonic() < end, f'SETUP: {case}: the state was not made; fsync() {synced}'
            time.sleep(0.01)
        t0 = time.monotonic()
        ci = at // CHUNK if kind != 'stuck' else int(files['resolve'].read_text().split()[2])
        lo = ci * CHUNK
        print(f'{case}: state made, chunk {ci}', flush=True)

        def read(m=B):
            with open(m.path / case, 'rb', buffering=0) as f:
                got = os.pread(f.fileno(), CHUNK, lo)
            if len(got) != CHUNK:
                return f'{len(got)} bytes' + (' of zeros' if got and not any(got) else '')
            want = new[lo - at:lo - at + CHUNK]
            if got == want:
                return 'new'
            if got == b'C' * 4096 + want[4096:]:
                return "new under C's 4096 bytes"
            if lo + CHUNK <= len(old) and got == old[lo:lo + CHUNK]:
                return 'old'
            return 'zeros' if not any(got) else 'other bytes'

        window = {'parked': PARK_S + 3, 'crash': CRASH_S, 'stuck': STUCK_S}[kind]

        def reader():
            last = None
            while time.monotonic() - t0 < window:
                start = time.monotonic() - t0
                took, got = call(read)
                size = call(lambda: os.stat(B.path / case).st_size)[1]
                if (got, size) != last or took >= 0.5:
                    print(f'{case}: read at {start:.2f} s: {got} after {took:.2f} s, stat size {size}', flush=True)
                last = (got, size)
                if got == 'new' and kind == 'crash':
                    break
                time.sleep(0.25)
            print(f'{case}: last read started {start:.2f} s: {got} after {took:.2f} s, stat size {size}', flush=True)

        rt = threading.Thread(target=reader, daemon=True)
        if kind == 'crash':
            parked = [i for i in (1, 2, 3) if 'publication unit parked at commit' in c.log(i)[marks[i - 1]:]]
            assert len(parked) == 1, f'SETUP: {case}: parked members {parked}'
            c.expect_exit(parked[0])
            c.procs[parked[0]].kill()
            files['barrier'].unlink(missing_ok=True)
            print(f'{case}: member {parked[0]} killed at {time.monotonic() - t0:.2f} s (mounts: A 1, B 2, C 3)',
                  flush=True)
        rt.start()
        if kind == 'parked':
            time.sleep(PARK_S)
            files['barrier'].unlink(missing_ok=True)
            print(f'{case}: released at {time.monotonic() - t0:.2f} s', flush=True)
        rt.join(window + 60)
        assert not rt.is_alive(), f'{case}: a read() has not returned'
        if kind == 'stuck':
            took, got = call(lambda: read(mounts[3]))
            print(f'{case}: chunk {ci} ({"even" if ci % 2 == 0 else "odd"} lane): fresh mount D read: {got} after '
                  f'{took:.2f} s, stat size {call(lambda: os.stat(mounts[3].path / case).st_size)[1]}', flush=True)
            took, got = call(lambda: os.truncate(C.path / case, 4096) or 'ok')
            print(f'{case}: C ftruncate(4096): {got} after {took:.2f} s', flush=True)
            took, got = call(lambda: write_sync(C.path / case, b'C' * 4096, lo))
            print(f'{case}: C pwrite+fsync into the chunk: {got} after {took:.2f} s', flush=True)
        syncer.join(90)
        if synced:
            began, took, got = synced[0]
            print(f'{case}: A fsync(): {got} after {took:.2f} s', flush=True)
            took, got = call(lambda: os.close(fd) or 'ok')
            print(f'{case}: A close(): {got} after {took:.2f} s', flush=True)
        else:
            print(f'{case}: A fsync() has not returned', flush=True)
        logs = ''.join(c.log(i)[marks[i - 1]:] for i in (1, 2, 3))
        print(f'{case}: member lines: ' + ', '.join(
            f'{k} {logs.count(k)}' for k in ('k190ev stuck', 'txn-finish', 'txn-sweep', 'publication unit')), flush=True)
        for line in [l for l in logs.splitlines() if 'txn-finish' in l or 'txn-sweep' in l][:6]:
            print(f'{case}:   {line}', flush=True)
        if kind == 'stuck':
            files['resolve'].write_text('idle\n')
            freed = time.monotonic()
            while True:
                took, got = call(read)
                if got.startswith('new') or time.monotonic() - freed > 30:
                    break
                time.sleep(0.25)
            print(f'{case}: refusal removed: B read {got} at {time.monotonic() - freed:.2f} s, stat size '
                  f'{call(lambda: os.stat(B.path / case).st_size)[1]}; fresh mount D read '
                  f'{call(lambda: read(mounts[3]))[1]}', flush=True)
            A.closing = True   # the harness: a writer still blocked on the stuck stage is killed
            A.p.kill()
    finally:
        files['barrier'].unlink(missing_ok=True)
        for m in mounts:
            m.closing = True
            m.close()


def main():
    case = sys.argv[1]
    assert re.fullmatch(r'(parked|crash|stuck)-(extend|overwrite)', case), case
    assert fuse_ok(), 'NOTRUN: FUSE unavailable'
    faulthandler.dump_traceback_later(int(os.environ.get('K190_HANG', '280')))
    work = Path(tempfile.mkdtemp(prefix='efs-k190s-', dir=os.environ.get('TMPDIR'))).resolve()
    files = {k: work / k for k in ('barrier', 'resolve')}
    env = {k: v for k, v in os.environ.items() if not k.startswith('EFS_FAULT_')}
    env['EFS_TRANSPORT'] = 'tcp'
    c = Cluster(work, 'k190s', [1, 2, 3], dict(env, EFS_FAULT_PUB_BARRIER=str(files['barrier']),
                                               K190EV_RESOLVE=str(files['resolve'])))
    try:
        for i in (1, 2, 3):
            c.start(i, join=None if i == 1 else 1)
        for i in (1, 2, 3):
            c.wait_log(i, r'raft-host: formed: 3 members')
        files['resolve'].write_text('idle\n')
        one(c, env, files, case)
    finally:
        c.stop_all()
        shutil.rmtree(work, ignore_errors=True)


if __name__ == '__main__':
    main()
