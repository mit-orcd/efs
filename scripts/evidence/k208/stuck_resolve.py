#!/usr/bin/env python3
"""K208: can a publication committed beside another mount's shrinks stay refused by one shard for good?

Run from the root of the built tree to measure: python3 <this file> [seconds] [files]   (K208_GAP_S, default 0.02;
K204_LEADERS=M0,M2: member M0 leads metadata group 0 and M2 group 2, placed by leadership transfer before the mounts,
and the leaders at the end and the changes during the load are printed)
Three members on loopback. Mount A runs one thread per file: pwrite() 1 MiB at one of 8 places, fsync(). Mount B
ftruncate()s 4 KiB off the far end of one file after the other, cutting none of A's bytes. The run ends early at the
first server log line "resolve sh=N dec=1 rc=-14" (a decided commit that a shard answers STALE); B then reads every
file, waits 40 s with no load and reads that chunk again. Exit 1 when that line appeared, else 0. Always prints the counts both builds are compared by. A writer goes on
after a failed call (counted), so both builds stay loaded; the logs are kept after a failure or the line.
"""
import collections, errno, glob, os, re, shutil, sys, tempfile, threading, time
from pathlib import Path

sys.path.insert(0, str(Path.cwd() / 'tests'))
from k33_daemons import Cluster, Mount, mgmt  # noqa: E402

SECONDS = float(sys.argv[1]) if len(sys.argv) > 1 else 200
FILES = int(sys.argv[2]) if len(sys.argv) > 2 else 8
GAP_S = float(os.environ.get('K208_GAP_S', 0.02))
CHUNK, MIB, TOP, CUT, SPOTS = 128 * 1024, 1 << 20, 1 << 30, 4096, 8
STUCK = re.compile(rb'txn-(?:finish|recover)[^\n]*resolve sh=\d+ dec=1 rc=-14')


def leaders(c):
    """{group: member of the highest term that logged it became leader}, and how many such lines there are."""
    out, lines = {}, 0
    for g in (0, 2):
        seen = [(int(t), i) for i in (1, 2, 3)
                for t in re.findall(rf'raft: group={g} became leader term=(\d+)', c.log(i))]
        out[g], lines = max(seen)[1], lines + len(seen)
    return out, lines


def place(c, want):
    end = time.monotonic() + 60
    for g, to in want.items():
        while leaders(c)[0][g] != to:
            assert time.monotonic() < end, f'group {g} would not move to member {to}'
            mgmt(c.env, 'raft-step-down', c.addr(leaders(c)[0][g]), str(g), str(to))  # BUSY: asked again
            time.sleep(0.5)  # the new leader's log line is the only sign


def main(c, work):
    want = os.environ.get('K204_LEADERS')
    if want:
        place(c, dict(zip((0, 2), map(int, want.split(',')))))
    start, lines = leaders(c)
    A = Mount(c, 1, 'a', env=dict(c.env, EFS_REPORT_DBG='1'))
    B = Mount(c, 2, 'b')
    stop, seen = threading.Event(), []
    done, shrinks, errors, synced = [0] * FILES, [0], [], []
    fds, cuts = [], []
    for i in range(FILES):
        (A.path / f'f{i}').touch()
        fds.append(os.open(A.path / f'f{i}', os.O_WRONLY))
        os.ftruncate(fds[i], TOP)
        cuts.append(os.open(B.path / f'f{i}', os.O_WRONLY))
    t0 = time.monotonic()

    def writer(i):
        k = 0
        while not stop.is_set():
            t, call = time.monotonic(), 'pwrite'
            try:
                os.pwrite(fds[i], bytes([k % 251]) * MIB, k % SPOTS * MIB)
                call, s = 'fsync', time.monotonic()
                os.fsync(fds[i])
                synced.append(time.monotonic() - s)
                done[i] += 1
            except OSError as e:
                errors.append(f'{call}() on f{i}: {errno.errorcode[e.errno]} after {time.monotonic() - t:.1f} s, '
                              f'at {t - t0:.1f} s')
            k += 1

    def shrinker():
        k = 0
        while not stop.wait(GAP_S):
            i = k % FILES
            try:
                os.ftruncate(cuts[i], TOP - (k // FILES + 1) * CUT)
                shrinks[0] += 1
            except OSError as e:
                errors.append(f'ftruncate() on f{i}: {errno.errorcode[e.errno]} at {time.monotonic() - t0:.1f} s')
            k += 1

    threads = [threading.Thread(target=writer, args=(i,), daemon=True) for i in range(FILES)]
    threads.append(threading.Thread(target=shrinker, daemon=True))
    for th in threads:
        th.start()
    logs, at = sorted(glob.glob(f'{work}/**/n[0-9].log', recursive=True)), {}
    assert len(logs) == 3, logs
    while time.monotonic() - t0 < SECONDS and not seen:
        time.sleep(1)  # the servers write files; there is no event to wait on
        for path in logs:
            with open(path, 'rb') as f:
                f.seek(at.get(path, 0))
                new = f.read()
            at[path] = at.get(path, 0) + new.rfind(b'\n') + 1
            seen += [(round(time.monotonic() - t0, 1), m.group().decode()) for m in STUCK.finditer(new)]
        if shutil.disk_usage(work).free < 3 << 30:
            errors.append('harness: under 3 GiB free, stopping')
            break
    ran = time.monotonic() - t0
    stop.set()
    end = time.monotonic() + 45
    for th in threads:
        th.join(max(0.0, end - time.monotonic()))
    text = A.text()
    rounds = len(re.findall(r'report-stale: ', text))
    redone = sum(int(x) for x in re.findall(r'report-stale: [^\n]*?replayed=(\d+)', text))
    busy = sum(len(re.findall(rb'report-receipt [^\n]*rc=-13 [^\n]*phase=unit', Path(p).read_bytes())) for p in logs)
    print(f'ran {ran:.1f} s; {sum(done)} fsync() 0, {shrinks[0]} shrinks, {rounds} stale rounds, {redone} chunks '
          f'replayed, {busy} unit-BUSY receipts; stuck lines {len(seen)}')
    end_at, now = leaders(c)
    print(f'leaders g0=n{start[0]} g2=n{start[2]} at the start, g0=n{end_at[0]} g2=n{end_at[2]} at the end, '
          f'{now - lines} changes during the load')
    synced.sort()
    if synced:
        at_ms = lambda p: synced[min(len(synced) - 1, int(p * len(synced)))] * 1000
        print(f'fsync() ms p50 {at_ms(.5):.0f}, p90 {at_ms(.9):.0f}, p99 {at_ms(.99):.0f}, max {synced[-1] * 1000:.0f}')
    kinds = collections.Counter(re.sub(r' on f\d+| after [0-9.]+ s|,? at [0-9.]+ s', '', e) for e in errors)
    for kind, n in sorted(kinds.items()):
        print(f'  {n} x {kind}')
    for e in errors[:4]:
        print('    ' + e)
    if seen:
        print(f'  STUCK first at {seen[0][0]} s: {seen[0][1]}')
        for i in range(FILES):
            fd = os.open(B.path / f'f{i}', os.O_RDONLY)
            bad = []
            for n in range(SPOTS * MIB // CHUNK):
                t = time.monotonic()
                try:
                    os.pread(fd, CHUNK, n * CHUNK)
                except OSError as e:
                    bad.append(f'chunk {n} {errno.errorcode[e.errno]} after {time.monotonic() - t:.1f} s')
                    break
            if bad:
                print(f'  read() on B of f{i}: {bad[0]}')
                time.sleep(40)  # nothing writes or shrinks now: is the chunk still refused?
                t = time.monotonic()
                try:
                    os.pread(fd, CHUNK, n * CHUNK)
                    again = 'returned bytes'
                except OSError as e:
                    again = errno.errorcode[e.errno]
                print(f'  the same read() 40 s later, no load: {again} after {time.monotonic() - t:.1f} s')
                lines = sum(len(STUCK.findall(Path(p).read_bytes())) for p in logs)
                print(f'  refusal lines in the member logs by then: {lines}, {time.monotonic() - t0 - seen[0][0]:.0f} s '
                      'after the first')
                os.close(fd)
                break
            os.close(fd)
        else:
            print('  read() on B: every chunk returned')
    return bool(seen), bool(errors)


work = Path(tempfile.mkdtemp(prefix='efs-k208s-', dir=os.environ.get('TMPDIR')))
env = {k: v for k, v in os.environ.items() if not k.startswith('EFS_FAULT_')}
env['EFS_TRANSPORT'] = 'tcp'
c = Cluster(work, 'k208s', [1, 2, 3], env)
stuck = keep = True
try:
    for i in (1, 2, 3):
        c.start(i, join=None if i == 1 else 1)
    c.wait_members([1, 2, 3], 3)
    for i in (1, 2, 3):
        c.wait_log(i, r'raft-host: formed: 3 members')
    stuck, failed = main(c, work)
    keep = stuck or failed
finally:
    c.stop_all()
    if keep:
        if not stuck:  # a failed call alone: the logs say why, the three stores are bulk
            for i in (1, 2, 3):
                shutil.rmtree(c.dir / f'n{i}', ignore_errors=True)
        print(f'logs kept in {work}', flush=True)
    else:
        shutil.rmtree(work, ignore_errors=True)
sys.stdout.flush()
os._exit(1 if stuck else 0)  # a writer may still sit in fsync() on a mount that is gone
