#!/usr/bin/env python3
"""K190 rule 1, live: a REPORT the server refuses in part raises no file size past the chunk it refused.

A three-member cluster; A writes, B and a third mount look. A write()s 24 chunks to a new file and fsync()s. A member
fault (EFS_FAULT_REPORT_REFUSE_FILE) refuses one chunk record, chunk 7, as a record whose base moved is refused: STALE,
before anything is proposed for it. Cases (arguments; default all):

  killed-units     three pwrite()s of 1 MiB, one unit of 8 chunks each, so chunk 7 loses chunks 0 to 7 and B's size must
                   be 0. The record is refused every time, so A's fsync() fails once the client gives up; every record has
                   been offered to the server by then, whatever its background flush did first. B then stat()s and
                   read()s: the size must not pass the first refused byte and read() must return A's bytes. Then A's
                   mount is killed (SIGKILL), nothing is ever resent, and B looks again.
  killed-single    24 pwrite()s of one chunk each, chunk 7 refused: B's size must be at most 7 chunks.
  killed-sparse    pwrite()s of [0, 6.5 chunks) and [8, 10 chunks), chunk 8 refused: B's size must be at most 6.5
                   chunks, the end of the bytes stored below it, not the refused chunk's start.
  inside-units     A first writes and fsyncs other bytes, then overwrites them, chunk 7 refused every time: the size
  inside-single    already covers the refused record, so nothing is cut. B reads the old bytes in the chunks of the
                   refused unit (or in chunk 7), A's new bytes everywhere else, the chunks above included; again after
                   A close()d and unmounted.
  dead-single      as inside-single, but A is killed while it holds the file's cache rights (it took them back after the
                   refusal). D78: B's stat() returns -1 EIO after 30 s without progress, until the operator fences A's
                   session and attests that it ended; then B reads what inside-single reads.
  extend-units     as inside, but the old file is 4 chunks: the refused unit reaches past the size although its first
                   chunk does not, so B keeps the old file.
  shrunk-single    as inside, and the REPORT that lost chunk 7 is held after the pack and before it proposes
                   (EFS_FAULT_REPORT_PAUSE_FILE): A's mount is killed, fenced and attested (D78: B cannot truncate before
                   that) and B truncates to 2 chunks, then the REPORT goes on and meets the truncate at apply. B sees 2 chunks, and after an extend zeros from there on.
  resend-units     refused once: fsync() and close() return 0, a third mount's first stat() and read() after that give all
  resend-single    3 MiB, and the second mount sees them too.
  over-units       as resend, but A first writes and fsyncs other bytes, then overwrites them; the last chunk is written
  over-single      in part, so its record merges into the old chunk. The record the server holds back is refused although
                   its base is right: the third mount must read the new bytes (nothing dropped as lost to a peer).
  shared           12 writers on three mounts write one file in the ior hard layout (47008-byte records, most chunks
                   shared) while a member refuses every 5th record of the file it packs for the first time, up to 100
                   times. Every write(), fsync() and close() succeeds, no report-stuck or report-no-progress, a fresh
                   read is exact. Prints the refusals, the cuts and the stale rounds; K190_SHARED_EVERY changes the 5,
                   K190_SHARED_REFUSALS=0 gives the run without the fault.

SETUP (a failure that says nothing about the product): the members must log the refusal, and in `killed` A's fsync()
must answer. Skipped (NOTRUN, exit 0) without /dev/fuse, fusermount3 or efs-fuse.
"""
import errno, hashlib, os, re, shutil, subprocess, sys, tempfile, threading, time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from k33_daemons import Cluster, Mount, EFSD, MGMT, FUSE, SLOW, fuse_ok  # noqa: E402

CHUNK, CHUNKS, REFUSED, UNIT = 128 * 1024, 24, 7, 8
ALL = ['killed-units', 'killed-single', 'killed-sparse', 'inside-units', 'inside-single', 'dead-single', 'extend-units',
       'shrunk-single',
       'resend-units', 'resend-single', 'over-units', 'over-single', 'shared']
KEPT = 4                       # the old file's chunks in the extend case
WRITERS, XFER, RECORDS, SYNC_EVERY = 12, 47008, 40, 5
LAST = 4096                    # the tail of the last chunk an over case leaves alone
BOUND = 20.0 * SLOW


def wait_for(what, seen):
    end = time.monotonic() + BOUND
    while not seen():
        assert time.monotonic() < end, what
        time.sleep(0.02)


def observe(path):
    """B's stat() size and the bytes read() returns."""
    size = os.stat(path).st_size
    with open(path, 'rb') as f:
        return [size, f.read()]


def zero_chunks(data):
    return [i // CHUNK for i in range(0, len(data), CHUNK) if not any(data[i:i + CHUNK])]


def shared(c, env, refuse):
    """Progress under repeated refusals of a file many writers share."""
    refusals = int(os.environ.get('K190_SHARED_REFUSALS', '100'))
    every = int(os.environ.get('K190_SHARED_EVERY', '5'))
    mounts = [Mount(c, n, f'shared-{n}', env=env) for n in (1, 2, 3)]
    errors = []

    def record(w, k):
        return hashlib.shake_256(f'shared-{w}-{k}'.encode()).digest(XFER)

    def writer(w):
        try:
            fd = os.open(mounts[w % 3].path / 'shared', os.O_WRONLY)
            try:
                for k in range(RECORDS):
                    assert os.pwrite(fd, record(w, k), (k * WRITERS + w) * XFER) == XFER
                    if (k + 1) % SYNC_EVERY == 0:
                        os.fsync(fd)
            finally:
                os.close(fd)
        except Exception as e:  # noqa: BLE001 - every writer's failure is reported
            errors.append(f'writer {w}: {e!r}')
    try:
        path = mounts[0].path / 'shared'
        path.write_bytes(b'')
        if refusals:
            refuse.write_text(f'{os.stat(path).st_ino} every {every} {refusals}\n')
        # the members' logs hold earlier cases' lines too
        before = ''.join(c.log(i) for i in (1, 2, 3))
        began = time.monotonic()
        threads = [threading.Thread(target=writer, args=(w,), daemon=True) for w in range(WRITERS)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(BOUND * 5)
        took = time.monotonic() - began
        assert not any(t.is_alive() for t in threads), 'shared: a writer did not finish'
        text = ''.join(m.text() for m in mounts)
        logs = ''.join(c.log(i) for i in (1, 2, 3))

        def new(line):
            return logs.count(line) - before.count(line)
        counts = {'refusals': new('host-fault: report record'), 'pub-cut': new('raft-host: pub-cut '),
                  'stale rounds': len(re.findall(r'report-stale: chunks=', text)),
                  'report-stuck': text.count('report-stuck '), 'no-progress': text.count('report-no-progress')}
        print(f'shared: write+fsync+close {took:.2f} s, ' + ', '.join(f'{k} {v}' for k, v in counts.items()),
              flush=True)
        want = b''.join(record(w, k) for k in range(RECORDS) for w in range(WRITERS))
        fresh = Mount(c, 3, 'shared-fresh')
        try:
            size, data = observe(fresh.path / 'shared')
        finally:
            fresh.close()
        if errors or counts['report-stuck'] or counts['no-progress'] or size != len(want) or data != want:
            return (f'shared: errors {errors[:3]}, {counts}, size {size} of {len(want)}, exact {data == want}\n'
                    f'{text[-3000:]}')
        assert counts['refusals'] or not refusals, 'SETUP: shared: no record was refused'
        return None
    finally:
        refuse.unlink(missing_ok=True)
        for m in mounts:
            m.close()


def covered(c, case, A, B, ino, how, want, old, thread, answer, pause, leave):
    """The cases about a refusal the file's size already covers."""
    path = B.path / case
    full = CHUNKS * CHUNK

    def mixed(data, new_at):
        """Chunk i must be A's new bytes where new_at(i) is True, the old ones where False, either where None."""
        return [i for i in range(len(data) // CHUNK)
                if data[i * CHUNK:(i + 1) * CHUNK] not in
                [b[i * CHUNK:(i + 1) * CHUNK] for b, ok in ((want, new_at(i) is not False),
                                                            (old, new_at(i) is not True)) if ok]]

    def kill():
        A.closing = True   # the harness: this death is the test's doing
        A.p.kill()
        A.p.wait()

    def fence():
        """The operator's recovery of a dead mount (D78): fence its session, then attest that it ended."""
        uuid, epoch = re.search(r'session uuid=([0-9a-f]{32}) epoch=(\d+)', A.text()).groups()
        for cmd in (['fence', uuid], ['attest-terminated', uuid, epoch]):
            q = subprocess.run([str(MGMT), 'raft-session', c.ep(1), *cmd], env=c.env, capture_output=True, text=True,
                               timeout=120)
            assert q.returncode == 0, f'SETUP: {case}: {cmd[0]}: {q.stdout}{q.stderr}'

    def logged(line):
        return any(re.search(rf'{line} ino={ino}\b', c.log(i)) for i in (1, 2, 3))

    if how == 'shrunk':
        wait_for(f'SETUP: {case}: no REPORT was held', lambda: logged('host-fault: report paused'))
        kill()
        fence()
        os.truncate(path, 2 * CHUNK)
        assert os.stat(path).st_size == 2 * CHUNK, f'SETUP: {case}: truncate did not take'
        pause.unlink()
        wait_for(f'SETUP: {case}: the held REPORT did not end', lambda: logged('host-fault: report done'))
        assert logged('raft-host: pub-excused'), f'SETUP: {case}: the held REPORT excused nothing'
        # without the truncate the kept records apply (rc 0): another answer shows they met it
        assert not any(re.search(rf'report done ino={ino} applied rc=0\b', c.log(i)) for i in (1, 2, 3)), (
            f'SETUP: {case}: the kept records applied as if nothing had been truncated')
        bad = []
        for size in (2 * CHUNK, full):
            if size == full:
                os.truncate(path, full)
            got, data = observe(path)
            wrong = mixed(data[:2 * CHUNK], lambda i: None)
            tail = [i // CHUNK for i in range(2 * CHUNK, len(data), CHUNK) if any(data[i:i + CHUNK])]
            print(f'{case}: B stat size={got} (want {size}), chunks neither old nor new {wrong}, nonzero chunks past '
                  f'the truncated size {tail}', flush=True)
            if got != size or len(data) != size or wrong or tail:
                bad.append(f'{case}: size {got} of {size}, wrong chunks {wrong}, nonzero past 2 chunks {tail}')
        return '\n'.join(bad) or None

    thread.join(BOUND)
    assert answer, f'SETUP: {case}: write() or fsync() did not answer in {BOUND:.0f} s\n{A.text()[-3000:]}'
    if how == 'extend':
        size, expect = KEPT * CHUNK, lambda i: False
    else:
        lost = range(0, UNIT) if case.endswith('units') else range(REFUSED, REFUSED + 1)
        size, expect = full, lambda i: i not in lost
    bad = []
    # dead: B does not look before the kill, so its first stat() afterwards is what a mount new to the file gets
    for when in ('after the writer is gone',) if how == 'dead' else ('after fsync()', 'after the writer is gone'):
        if when != 'after fsync()' and how == 'inside':
            leave()
        elif when != 'after fsync()':
            kill()
        if how == 'dead':
            began, got = time.monotonic(), 0
            try:
                os.stat(path)
            except OSError as e:
                got = e.errno
            took = time.monotonic() - began
            print(f'{case}: A killed, B stat() errno {got} after {took:.2f} s', flush=True)
            assert got == errno.EIO and 25 <= took < 40 * SLOW, (
                f'{case}: a killed holder of the rights: B\'s stat() gave errno {got} after {took:.2f} s, want EIO at 30 s')
            fence()
        got, data = observe(path)
        wrong = mixed(data, expect)
        print(f'{case}: fsync() answered {answer[0]}; {when} B stat size={got} (want {size}), chunks with other bytes '
              f'than expected {wrong}', flush=True)
        if got != size or len(data) != size or wrong:
            bad.append(f'{case}: {when}, size {got} of {size}, chunks with other bytes than expected {wrong}')
    if how in ('inside', 'dead'):
        assert logged('raft-host: pub-excused') or bad, f'SETUP: {case}: no member logged an excused refusal'
    assert answer != [0], f'{case}: fsync() returned 0 with a record refused every time'
    return '\n'.join(bad) or None


def run(c, env, refuse, case):
    if case == 'shared':
        return shared(c, env, refuse)
    how, shape = case.split('-')
    pause = refuse.with_name('pause')
    units, sparse = shape == 'units', shape == 'sparse'
    # chunk 7 closes the first unit, so its unit is lost whole
    refused, hole = (8, 6 * CHUNK + CHUNK // 2) if sparse else (REFUSED, 0)
    limit = hole if sparse else 0 if units else REFUSED * CHUNK
    want = hashlib.shake_256(case.encode()).digest(CHUNKS * CHUNK)
    if sparse:
        want = want[:hole] + bytes(refused * CHUNK - hole) + want[refused * CHUNK:10 * CHUNK]
    old = hashlib.shake_256(f'old-{case}'.encode()).digest(CHUNKS * CHUNK)
    if how == 'over':
        want = want[:-LAST] + old[-LAST:]
    if how == 'extend':
        old = old[:KEPT * CHUNK] + bytes((CHUNKS - KEPT) * CHUNK)
    A = Mount(c, 1, f'a-{case}', env=env)
    B = Mount(c, 2, f'b-{case}')
    thread, fd = None, None
    try:
        fd = os.open(A.path / case, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
        ino = os.fstat(fd).st_ino
        if how in ('over', 'inside', 'dead', 'extend', 'shrunk'):
            first = old[:KEPT * CHUNK] if how == 'extend' else old
            assert os.pwrite(fd, first, 0) == len(first), 'short write'
            os.fsync(fd)
        if how == 'shrunk':
            pause.write_text(f'{ino}\n')
        refuse.write_text(f'{ino} {refused}{" once" if how in ("resend", "over") else ""}\n')

        def refusals():
            line = f'host-fault: report record ino={ino} ci={refused} refused'
            return sum(c.log(i).count(line) for i in (1, 2, 3))
        step = UNIT * CHUNK if units else CHUNK
        end = len(want) - (LAST if how == 'over' else 0)
        answer = []

        def write():
            try:
                spans = ([(0, hole), (refused * CHUNK, end)] if sparse else
                         [(at, min(at + step, end)) for at in range(0, end, step)])
                for at, to in spans:
                    piece = want[at:to]
                    assert os.pwrite(fd, piece, at) == len(piece), 'short write'
                os.fsync(fd)
                answer.append(0)
            except OSError as e:
                answer.append(e.errno)
        thread = threading.Thread(target=write, daemon=True)
        thread.start()
        def leave():
            nonlocal fd
            os.close(fd)   # D86: the failed fsync() left nothing that close() has to report
            fd = None
            A.close()
        if how in ('inside', 'dead', 'extend', 'shrunk'):
            return covered(c, case, A, B, ino, how, want, old, thread, answer, pause, leave)
        thread.join(BOUND)
        assert answer, f'SETUP: {case}: write() or fsync() did not answer in {BOUND:.0f} s\n{A.text()[-3000:]}'
        assert refusals(), f'SETUP: {case}: no member logged the refusal (answered {answer})'
        if how == 'killed':
            looks = []
            # D86: before any other mount looks (that takes A's rights, and A's own answer with them)
            held_size = os.fstat(fd).st_size
            for when in ('after fsync()', 'after the writer is killed'):
                if when != 'after fsync()':
                    A.closing = True   # the harness: this death is the test's doing
                    A.p.kill()
                    A.p.wait()
                size, data = observe(B.path / case)
                zeros = zero_chunks(data)
                print(f'{case}: fsync() answered {answer[0]}; {when} B stat size={size} (at most {limit}), read '
                      f'{len(data)} bytes, zero chunks {zeros}', flush=True)
                if size > limit or len(data) > limit or data != want[:len(data)]:
                    looks.append(f'{case}: {when}, size {size}, read {len(data)} bytes, zero chunks {zeros}; at most '
                                 f'{limit} bytes of A\'s data')
                if when == 'after fsync()':
                    # D86: A's failed fsync() discarded what the members refuse for good. A reads what is stored, a
                    # second fsync() without a new write() returns 0, and nothing of the refused bytes is stored by it.
                    mine = observe(A.path / case)   # the writing descriptor is write-only
                    if held_size != size:
                        looks.append(f'{case}: after its failed fsync() A\'s fstat() of the writing descriptor gives size '
                                     f'{held_size}; B sees {size}')
                    if mine != [size, data]:
                        looks.append(f'{case}: after its failed fsync() A sees size {mine[0]}, reads {len(mine[1])} '
                                     f'bytes; B sees size {size}, reads {len(data)}')
                    try:
                        os.fsync(fd)
                    except OSError as e:
                        looks.append(f'{case}: A\'s second fsync(), with nothing written since, returned -1 errno {e.errno}')
                    if observe(B.path / case) != [size, data]:
                        looks.append(f'{case}: B\'s size or bytes changed after A\'s second fsync()')
            assert answer != [0], f'{case}: fsync() returned 0 with a record refused every time'
            return '\n'.join(looks) or None
        if answer != [0]:
            return f'{case}: A\'s write() or fsync() answered {answer} after one refusal'
        os.close(fd)   # raises when close() fails
        fd = None
        third = Mount(c, 3, f'c-{case}')
        try:
            size, data = observe(third.path / case)   # one look, right after close() returned 0
        finally:
            third.close()
        if size != len(want) or data != want:
            wrong = [i // CHUNK for i in range(0, len(want), CHUNK) if data[i:i + CHUNK] != want[i:i + CHUNK]]
            return (f'{case}: after A\'s close() a third mount sees size {size}, read {len(data)} bytes, want '
                    f'{len(want)}; wrong chunks {wrong}')
        try:
            wait_for('', lambda: observe(B.path / case) == [len(want), want])
        except AssertionError:
            return f'{case}: the second mount never saw the final file'
        print(f'{case}: refusals {refusals()}; after close() a third mount reads all {len(want)} bytes', flush=True)
        return None
    finally:
        refuse.unlink(missing_ok=True)
        pause.unlink(missing_ok=True)
        if thread:
            thread.join(BOUND)
        if fd is not None:
            try:
                os.close(fd)
            except OSError:
                pass  # a killed mount answers ENOTCONN, a refused one EIO
        A.close()
        B.close()


def main():
    for binary in (EFSD, MGMT, FUSE):
        if not binary.exists():
            sys.exit(f'{binary} missing: build it with make')
    if not fuse_ok():
        print('K190 size past a refused record: NOTRUN (no /dev/fuse, fusermount3 or efs-fuse)')
        return
    cases = sys.argv[1:] or ALL
    assert set(cases) <= set(ALL), cases
    work = Path(tempfile.mkdtemp(prefix='efs-k190-', dir=os.environ.get('TMPDIR'))).resolve()
    refuse = work / 'refuse'
    env = {k: v for k, v in os.environ.items() if not k.startswith('EFS_FAULT_')}
    env.update(EFS_TRANSPORT='tcp', EFS_FAULT_REPORT_REFUSE_FILE=str(refuse),
               EFS_FAULT_REPORT_PAUSE_FILE=str(work / 'pause'))
    c = Cluster(work, 'k190', [1, 2, 3], env)
    bad = []
    try:
        c.start(1)
        for i in (2, 3):
            c.start(i, join=1)
        for i in (1, 2, 3):
            c.wait_log(i, r'raft-host: formed: 3 members')
        for case in cases:
            b = run(c, env, refuse, case)
            if b:
                bad.append(b)
    finally:
        c.stop_all()
        if os.environ.get('K190_KEEP'):
            print('kept', work)
        else:
            shutil.rmtree(work, ignore_errors=True)
    assert not bad, 'K190 size past a refused record FAIL:\n' + '\n'.join(bad)
    print(f'K190 size past a refused record: PASS ({" ".join(cases)})')


if __name__ == '__main__':
    main()
