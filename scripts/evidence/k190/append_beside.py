#!/usr/bin/env python3
"""K190: can a committed publication stage be left unable to apply with nothing injected? An O_APPEND writer beside.

append_beside.py [SECONDS, 100] [SHAPE, beside]: run from the root of a built, unpatched tree (make efsd efs-fuse efs-mgmt); the release
efsd is used. Three members, one new file after another: mount A pwrite()s 1 MiB at the size fstat() returns and
fsync()s, eight times; mount B write()s 4 KiB through an O_APPEND descriptor of the same file and fsync()s, until A is
done. A file on which a call of either takes 15 s or returns an errno ends the run: mount C then read()s that file
for 45 s, and the members' refused RESOLVE lines are counted. Prints the counts, the slow and failed calls (with the
wall time each ended), what C got. In `below` and `past`, whose ranges cannot overlap, mount C also read()s each
finished file: A's last bytes exact, 4096 'b' bytes per B write(), zeros elsewhere (K211). The last line counts the
members' "aborted" REPORT answers per inode. K190_TRACE=DIR: keep the members' and mounts' logs of a run with such a call in DIR (K190_KEEP=1: of any run).
K211_B_WRITES=N: B write()s N times before each fsync() (its reservations stay open between its calls).
K204_LEADERS=M0,M2 places the leaders of metadata groups 0 and 2 before the mounts.
SHAPE (K211), what differs from the above:
  one     each of A's pwrite()s ends at the end of the chunk the size lies in (one chunk, at most 128 KiB)
  below   A first writes and fsync()s 8 MiB; its pwrite()s then overwrite those MiB (nothing extends the file for A)
  past    A pwrite()s 4 MiB past the size fstat() returns
  idle    B write()s once, fsync()s and keeps its descriptor open, idle; then A writes
  closed  B write()s once, fsync()s and close()s; then A writes
  below-idle  control: as below, with B as in idle
  alone   K211: no writer A; B appends alone for 3 s a file (the appender's rate with nobody to yield to)
K211_HOLD=S (K211, what ends the state): C does not read. With S above 0 it holds a read descriptor of the file for S
seconds from the writers' return, then close()s it; either way nothing is torn down for 20 s after that. Prints when.
"""
import collections, datetime, errno, faulthandler, hashlib, os, re, shutil, sys, tempfile, threading, time
from pathlib import Path

sys.path.insert(0, str(Path.cwd() / 'tests'))
import k33_daemons  # noqa: E402
from k33_daemons import Cluster, Mount, SLOW, fuse_ok, place_leaders  # noqa: E402

k33_daemons.EFSD = k33_daemons.root / 'efsd'
MIB = 1024 * 1024
CHUNK = 128 * 1024


def main():
    seconds = float(sys.argv[1]) if len(sys.argv) > 1 else 100.0
    shape = sys.argv[2] if len(sys.argv) > 2 else 'beside'
    assert shape in ('beside', 'one', 'below', 'past', 'idle', 'closed', 'below-idle', 'alone'), shape
    assert fuse_ok(), 'NOTRUN: FUSE unavailable'
    faulthandler.dump_traceback_later(int(seconds) + 170)
    work = Path(tempfile.mkdtemp(prefix='efs-k190a-', dir=os.environ.get('TMPDIR'))).resolve()
    env = {k: v for k, v in os.environ.items() if not k.startswith(('EFS_FAULT_', 'EFS_TEST_'))}
    env['EFS_TRANSPORT'] = 'tcp'
    c = Cluster(work, 'k190a', [1, 2, 3], env)
    mounts = []
    n, bad, worst = collections.Counter(), [], {}
    try:
        for i in (1, 2, 3):
            c.start(i, join=None if i == 1 else 1, quota='8G')
        for i in (1, 2, 3):
            c.wait_log(i, r'raft-host: formed: 3 members')
        if os.environ.get('K204_LEADERS'):  # "M0,M2": member M0 leads metadata group 0, M2 group 2
            for g, to in zip((0, 2), map(int, os.environ['K204_LEADERS'].split(','))):
                place_leaders(c, to, groups=(g,))
        mounts = [Mount(c, i, f'a-{i}', env=env) for i in (1, 2, 3)]
        want = (k33_daemons.EFSD, k33_daemons.FUSE)  # the run names what it started
        ran = [{os.readlink(f'/proc/{p.pid}/exe') for p in ps} for ps in (c.procs.values(), [m.p for m in mounts])]
        assert ran == [{str(x.resolve())} for x in want], ran
        print('append_beside: efsd %s efs-fuse %s' % tuple(hashlib.sha256(x.read_bytes()).hexdigest()[:16] for x in want))
        A, B, C = mounts
        end = time.monotonic() + seconds
        name = ''
        while time.monotonic() < end and not bad:
            name = f'f{n["files"]}'
            (A.path / name).write_bytes(b'')
            done, turn = threading.Event(), threading.Event()  # turn: A may start
            if shape.startswith('below'):
                fd = os.open(A.path / name, os.O_WRONLY)
                os.pwrite(fd, b'p' * (8 * MIB), 0)
                os.fsync(fd)
                os.close(fd)
            if shape not in ('idle', 'closed', 'below-idle'):
                turn.set()
            began = time.monotonic()
            blocks, b_from = {}, n['B write']  # A's offsets -> bytes; B's calls of this file

            def call(who, what, fn):
                t = time.monotonic()
                try:
                    return fn()
                except OSError as e:
                    bad.append(f'{who} {what}() {errno.errorcode[e.errno]} after {time.monotonic() - t:.1f} s '
                               f'({t - began:.1f} s into {name}, ended {time.strftime("%H:%M:%SZ", time.gmtime())})')
                    raise
                finally:
                    took = time.monotonic() - t
                    n[f'{who} {what}'] += 1
                    worst[f'{who} {what}'] = max(worst.get(f'{who} {what}', 0), round(took, 3))
                    if took >= 15:
                        bad.append(f'{who} {what}() took {took:.1f} s ({t - began:.1f} s into {name})')

            def writer_a():
                try:
                    assert turn.wait(60), 'B has not finished its first append'
                    if shape == 'alone':  # K211: no competing writer; B appends alone for 3 s a file
                        time.sleep(3)
                        return
                    fd = os.open(A.path / name, os.O_WRONLY)
                    try:
                        for k in range(8):
                            data = hashlib.shake_256(f'{name}-{k}'.encode()).digest(MIB)
                            at = os.fstat(fd).st_size
                            if shape == 'one':
                                data = data[:CHUNK - at % CHUNK]
                            elif shape.startswith('below'):
                                at = k * MIB
                            elif shape == 'past':
                                at += 4 * MIB
                            call('A', 'pwrite', lambda: os.pwrite(fd, data, at))
                            blocks[at] = data
                            call('A', 'fsync', lambda: os.fsync(fd))
                    finally:
                        call('A', 'close', lambda: os.close(fd))
                except OSError:
                    pass
                finally:
                    done.set()

            def writer_b():
                try:
                    fd = os.open(B.path / name, os.O_WRONLY | os.O_APPEND)
                    try:
                        while not done.is_set() and not bad:
                            for _ in range(int(os.environ.get('K211_B_WRITES', 1))):
                                call('B', 'write', lambda: os.write(fd, b'b' * 4096))
                            call('B', 'fsync', lambda: os.fsync(fd))
                            if shape in ('idle', 'closed', 'below-idle'):
                                break
                        if shape in ('idle', 'below-idle'):
                            turn.set()
                            done.wait(120)
                    finally:
                        call('B', 'close', lambda: os.close(fd))
                        turn.set()
                except OSError:
                    turn.set()

            ts = [threading.Thread(target=f, daemon=True) for f in (writer_a, writer_b)]
            for t in ts:
                t.start()
            for t in ts:
                t.join(130 * SLOW)
            if any(t.is_alive() for t in ts):
                bad.append(f'a writer had not returned after 130 s on {name}')
            if shape in ('below', 'past') and not bad:
                got = (C.path / name).read_bytes()
                rest = bytearray(got)
                for at, data in blocks.items():
                    if got[at:at + len(data)] != data:
                        bad.append(f'{name}: A\'s bytes at {at} differ')
                    rest[at:at + len(data)] = bytes(len(data))
                want, seen = 4096 * (n['B write'] - b_from), rest.count(b'b')
                if seen != want or seen + rest.count(0) != len(rest):
                    bad.append(f'{name}: {seen} bytes of B for {want}, {len(rest) - seen - rest.count(0)} unknown')
                n['compared'] += 1
            n['files'] += 1
        if bad:
            got = []
            hold = os.environ.get('K211_HOLD')

            def now():
                return datetime.datetime.now(datetime.timezone.utc).strftime('%H:%M:%S.%f')[:-3] + 'Z'

            if hold is not None:
                print(f'append_beside: writers returned {now()}')
                if float(hold) > 0:
                    fd = os.open(C.path / name, os.O_RDONLY)
                    print(f'append_beside: C opened {now()}')
                    time.sleep(float(hold))
                    os.close(fd)
                    print(f'append_beside: C closed {now()}')
                time.sleep(20)
                print(f'append_beside: teardown begins {now()}')
                got.append('not read')
            probe = time.monotonic()
            while hold is None and time.monotonic() - probe < 45:
                t = time.monotonic()
                try:
                    data = (C.path / name).read_bytes()
                    got.append(f'read {len(data)} bytes after {time.monotonic() - t:.1f} s')
                except OSError as e:
                    got.append(f'read() {errno.errorcode[e.errno]} after {time.monotonic() - t:.1f} s')
                time.sleep(1)
            logs = ''.join(c.log(i) for i in (1, 2, 3))
            # both the txn-finish and the txn-recover lines
            refused = collections.Counter(re.findall(r' resolve sh=\d+ dec=1 rc=(-\d+)', logs))
            print(f'append_beside: C first: {got[:2]} last: {got[-1]} ({len(got)} reads)')
            print(f'append_beside: refused RESOLVE COMMIT lines by rc: {dict(refused)}')
            for line in sorted(x for x in logs.splitlines() if re.search(r'-> COMMIT|k211 (rsv|bar-retire)', x))[-8:]:
                print('  end: ' + line[:220])
            for line in sorted(x for x in logs.splitlines() if re.search(r' resolve sh=', x))[-2:]:
                print('  member: ' + line[:220])
            said = [x for m in (A, B) for x in m.text().splitlines()
                    if re.search(r'report-sync-fail|append.*(fail|stuck|busy)|EIO|lost', x)]
            for line in said[:8]:
                print('  client: ' + line[:220])
    finally:
        print(f'append_beside: shape {shape} {dict(n)} first bad: {bad[:8]}', flush=True)
        for m in mounts:
            m.closing = True
            m.close()
        aborted = collections.Counter(x for i in (1, 2, 3)
                                      for x in re.findall(r'report-receipt \S+ ino=(\d+) .* rc=-35 ', c.log(i)))
        print(f'append_beside: aborted answers {sum(aborted.values())} on {len(aborted)} files, most on one: '
              f'{max(aborted.values(), default=0)}', flush=True)
        # one mount's sends in counter order: a run is consecutive counters, one file, all answered "aborted"
        ids = sorted({(m, int(s), ino) for i in (1, 2, 3) for m, s, ino in
                      re.findall(r'report-receipt id=(\w+)/\S+?:(\d+) ino=(\d+) .* rc=-35 ', c.log(i))})
        run = streak = 0
        for k, (m, s, ino) in enumerate(ids):
            run = run + 1 if k and ids[k - 1] == (m, s - 1, ino) else 1
            streak = max(streak, run)
        print(f'append_beside: longest call s {dict(sorted(worst.items()))} longest run of aborted ids {streak}', flush=True)
        trace = os.environ.get('K190_TRACE')
        if trace and (bad or os.environ.get('K190_KEEP')):
            os.makedirs(trace, exist_ok=True)
            for i in (1, 2, 3):
                Path(trace, f'member{i}.log').write_text(c.log(i))
            for k, m in enumerate(mounts):
                Path(trace, f'mount{"ABC"[k]}.log').write_text(m.text())
        c.stop_all()
        shutil.rmtree(work, ignore_errors=True)


if __name__ == '__main__':
    main()
