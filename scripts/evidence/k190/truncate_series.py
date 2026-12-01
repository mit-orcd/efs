#!/usr/bin/env python3
"""K190: two writers rewrite one file while a third mount shrinks and re-extends it and a fourth reads it.

truncate_series.py SECONDS OUT.json [--forced] [--otrunc] | [--rename]    run from a built tree (its binaries and harness)
truncate_series.py --self-check        the rules below on hand-made histories, no cluster

Three members on one host. 16 chunks of 128 KiB; writer 0 owns the lower half of every chunk, writer 1 the upper
half. A writer writes its halves in ascending chunk order, pass after pass, fsync() after every 8; every 4 KiB block
says writer, pass and chunk and is never zero. The truncator: ftruncate(S), S a random 4 KiB multiple, a short hold in
which only the writers extend the file, ftruncate(2 MiB). After a shrink returns, each writer starts a new pass at the
chunk S lies in, so both extend the file over the same chunks at once (a record refused past the size needs that). The
reader opens, reads the whole file and closes, in a loop. The exposure counts apply_row_epoch, apply_lane_epoch and
prepare_stale need epoch_refusal_log.py applied to the tree before its build.

--forced (this branch's daemon, or one given the pause by stall_probe.py): around each shrink the pause file of EFS_FAULT_REPORT_PAUSE_FILE names the file,
so a REPORT that lost a record waits between its pack, cut included, and its proposal while the ftruncate(S) runs. The
file goes away when the call returns, or after 1 s (held_truncates counts those).

--otrunc: the shrink is open(O_WRONLY|O_TRUNC) and close() by the third mount (S = 0); the rest is unchanged. With
--forced too, the pause lasts until both calls returned.

--rename: no truncate. The third mount creates a file with a full first image, fsync()s it and rename()s it over the
name while both writers write and fsync() on their descriptors; they go on doing so on the replaced file for up to
0.3 s after the call returned, then close and open the name again. The reader opens each file before it is replaced and
reads it through that descriptor until FRESH_S after both writers left it. Each file is judged by itself, with no
truncate: lost (a short read counts) and wrong_place (bytes of a pass another file got). victim_writes_after and
victim_reads_after count the calls on a replaced file that started after its rename() returned; apply_busy_victim the
publications of a replaced file an apply refused as busy (the rename's pin among the causes; 0: not seen to meet it).

Judged (everything else a read shows is allowed):
  stale        bytes at or past S, from a pass whose fsync() returned before that ftruncate(S) was called, in a read
               that started over FRESH_S after it returned (within it: stale_fresh, the reader's mapping freshness).
  lost         a block that does not show its owner's latest pass fsync()ed over FRESH_S before the read (zeros, an
               older pass or past the end), although no ftruncate() reaching it ran since that pwrite() started (D70).
  own_zeros    in a read taken wholly between an ftruncate(S) and the call of its re-extension: a writer's pass p in a
               higher chunk, and zeros at or past S in its own half of a lower chunk that pass p had written after the
               ftruncate(S) returned: the writer's size claim over its own bytes that are not there (D70, D72).
               own_zeros_synced: that pwrite()'s fsync() had returned over FRESH_S before the read.
               Not judged where the read shows the other writer's bytes higher up: a hole below them (D72).
  wrong_place  a block that holds another writer's or another chunk's bytes.
Allowed and only counted: unsynced_over_shrink (a pass not yet fsync()ed when ftruncate(S) was called, seen past S:
K188, as on NFS). Not judged: zeros after a re-extension (D71), zeros below the other writer's bytes (D72).

At the end the truncator leaves the file at 2 MiB, the writers fsync(), the reader stops, a fresh mount reads once
(judged as above), each writer writes one last pass with fsync() and that mount must read exactly it. With a judged
finding, an errno or a wrong end the mounts' and members' logs stay beside OUT.json. Exit 1 on an errno, a hung thread
or a wrong end; findings do not change the exit status.
"""
import bisect, collections, json, os, random, shutil, struct, sys, tempfile, threading, time
from pathlib import Path

CS, CHUNKS, HALF, BLOCK, SYNC_EVERY = 128 * 1024, 16, 64 * 1024, 4096, 8
SIZE = CS * CHUNKS
FRESH_S = 0.5  # as test_k185_read_truncate.py: past a mount's 200 ms mapping freshness
JUDGED = ('stale', 'lost', 'own_zeros', 'own_zeros_synced', 'wrong_place')
INF = float('inf')


def word(w, p, c):
    return (w + 1) << 56 | p << 16 | c


def check(shrinks, writes, reads):
    """shrinks: [{a, b, s, g, ok}] in call order, never overlapping (a call, b return, s new size, g the call of the
    re-extension). writes[(w, c)]: [[pass, start, returned, synced]] in pass order. reads: [(start, end, [first word
    of every block, 0 past the end])]. Returns (counts of blocks, examples, reads taken inside a shrunk window)."""
    count = {k: 0 for k in JUDGED + ('stale_fresh', 'unsynced_over_shrink')}
    examples, inside = [], 0
    called = [k['a'] for k in shrinks]
    returned = [k['b'] for k in shrinks]
    passes = {key: {r[0]: r for r in v} for key, v in writes.items()}
    synced = {key: [r[3] for r in v] for key, v in writes.items()}  # not decreasing: one fsync() covers all before

    def found(kind, r0, x, **more):
        count[kind] += 1
        if kind in JUDGED and sum(e['kind'] == kind for e in examples) < 20:
            examples.append(dict(kind=kind, read=r0, offset=x, **more))

    for r0, r1, words in reads:
        i = bisect.bisect_right(returned, r0) - 1
        window = shrinks[i] if i >= 0 and shrinks[i]['ok'] and r1 <= shrinks[i]['g'] else None
        inside += window is not None
        top, high_of = {}, [-1, -1]  # (writer, pass) -> highest chunk shown; per writer the highest block shown
        for n, v in enumerate(words):
            if v:
                key = ((v >> 56) - 1, v >> 16 & 0xffffffffff)
                top[key] = max(top.get(key, 0), v & 0xffff)
                if key[0] in (0, 1):
                    high_of[key[0]] = n
        for n, v in enumerate(words):
            x = n * BLOCK
            c, w = x // CS, x % CS // HALF
            p = -1
            if v:
                vw, p, vc = (v >> 56) - 1, v >> 16 & 0xffffffffff, v & 0xffff
                rec = passes.get((w, c), {}).get(p)
                if vw != w or vc != c or rec is None:
                    found('wrong_place', r0, x, word=v)
                    continue
                _, _, ret, ack = rec
                j, unsynced = bisect.bisect_left(called, ret), False
                while j < len(shrinks) and shrinks[j]['b'] <= r0:
                    k = shrinks[j]
                    if k['ok'] and k['s'] <= x:
                        if k['a'] >= ack:  # the first such call: the oldest this data has been owed to be gone
                            found('stale' if r0 - k['b'] > FRESH_S else 'stale_fresh', r0, x, writer=w, pas=p,
                                  synced=ack, shrink=k)
                            unsynced = False
                            break
                        unsynced = True
                    j += 1
                if unsynced:
                    found('unsynced_over_shrink', r0, x)
            have = writes.get((w, c), [])
            e = bisect.bisect_right(synced.get((w, c), []), r0 - FRESH_S) - 1
            if e >= 0 and p < have[e][0]:
                ep, start = have[e][0], have[e][1]
                j = bisect.bisect_left(returned, start)
                while j < len(shrinks) and shrinks[j]['a'] <= r1 and shrinks[j]['s'] > x:
                    j += 1
                if not (j < len(shrinks) and shrinks[j]['a'] <= r1):
                    found('lost', r0, x, writer=w, pas=ep, shows=p, synced=have[e][3])
            if v == 0 and window and x >= window['s'] and high_of[1 - w] < n:
                for (tw, tp), high in top.items():
                    rec = passes.get((w, c), {}).get(tp)
                    if tw == w and high > c and rec and rec[1] >= window['b']:
                        found('own_zeros_synced' if rec[3] <= r0 - FRESH_S else 'own_zeros', r0, x, writer=w,
                              pas=tp, higher_chunk=high, wrote=rec[1], synced=rec[3], shrink=window)
                        break
    return count, examples, inside


def self_check():
    blocks = SIZE // BLOCK
    first = {(w, c): [[0, 0.0, 0.0, 0.0]] for w in (0, 1) for c in range(CHUNKS)}

    def image(**at):
        words = [word(n * BLOCK % CS // HALF, 0, n * BLOCK // CS) for n in range(blocks)]
        for n, v in at.items():
            words[int(n[1:])] = v
        return words

    def writes(*extra):
        w = {k: list(v) for k, v in first.items()}
        for key, rec in extra:
            w[key].append(rec)
        return w

    def cut(words, s):
        return [0 if n * BLOCK >= s else v for n, v in enumerate(words)]

    shrink = dict(a=10.0, b=11.0, s=0, g=20.0, ok=True)
    nothing = lambda got: not any(got[k] for k in JUDGED)  # noqa: E731
    # untouched file; a shrunk one read after the return; zeros after the re-extension
    assert nothing(check([], writes(), [(1.0, 1.1, image())])[0])
    assert nothing(check([shrink], writes(), [(12.0, 12.1, cut(image(), 0))])[0])
    assert nothing(check([shrink], writes(), [(30.0, 30.1, cut(image(), 0))])[0])
    # synced before the shrink and back afterwards: stale; at once: only the freshness window
    assert check([shrink], writes(), [(12.0, 12.1, image())])[0]['stale'] == blocks
    got = check([shrink], writes(), [(11.2, 11.3, image())])[0]
    assert got['stale_fresh'] == blocks and nothing(got)
    # not synced when the shrink was called: allowed
    w = writes(((0, 0), [1, 5.0, 6.0, 15.0]))
    got = check([shrink], w, [(16.0, 16.1, cut(image(), 0)[:0] + [word(0, 1, 0)] + [0] * (blocks - 1))])[0]
    assert got['unsynced_over_shrink'] == 1 and nothing(got)
    # synced pass not shown, no truncate: lost (zeros, older); a truncate since the pwrite: allowed
    w = writes(((0, 0), [1, 2.0, 2.1, 2.2]))
    half = HALF // BLOCK
    assert check([], w, [(5.0, 5.1, image())])[0]['lost'] == half
    assert check([], w, [(5.0, 5.1, image(b0=0))])[0]['lost'] == half
    assert nothing(check([], w, [(2.3, 2.4, image())])[0])
    assert nothing(check([shrink], w, [(12.0, 12.1, cut(image(), 0))])[0])
    # unsynced at the first shrink, synced before a second one: stale after the second
    later = dict(a=17.0, b=18.0, s=0, g=19.0, ok=True)
    w = writes(((0, 0), [1, 5.0, 6.0, 15.0]))
    assert check([shrink, later], w, [(30.0, 30.1, [word(0, 1, 0)] + [0] * (blocks - 1))])[0]['stale'] == 1
    # pass 1 of writer 0 after the shrink: chunk 1 shown, chunk 0 zeros
    w = writes(((0, 0), [1, 12.0, 12.1, INF]), ((0, 1), [1, 12.2, 12.3, INF]))
    seen = cut(image(), 0)
    seen[CS // BLOCK] = word(0, 1, 1)
    got = check([shrink], w, [(13.0, 13.1, seen)])[0]
    assert got['own_zeros'] == HALF // BLOCK and got['own_zeros_synced'] == 0, got
    assert nothing(check([shrink], w, [(19.9, 20.1, seen)])[0]), 'a read that reaches the re-extension'
    early = writes(((0, 0), [1, 9.0, 9.1, INF]), ((0, 1), [1, 12.2, 12.3, INF]))
    assert nothing(check([shrink], early, [(13.0, 13.1, seen)])[0]), 'the lower chunk was written before the shrink'
    w = writes(((0, 0), [1, 12.0, 12.1, 12.4]), ((0, 1), [1, 12.2, 12.3, 12.4]))
    assert check([shrink], w, [(13.0, 13.1, seen)])[0]['own_zeros_synced'] == HALF // BLOCK
    # the other writer's half as zeros below writer 0's bytes is a hole (D72)
    other = [0] * blocks
    other[CS // BLOCK:(CS + HALF) // BLOCK] = [word(0, 1, 1)] * (HALF // BLOCK)
    other[:HALF // BLOCK] = [word(0, 1, 0)] * (HALF // BLOCK)
    assert nothing(check([shrink], w, [(13.0, 13.1, other)])[0])
    both = list(seen)
    both[(CS + HALF) // BLOCK] = word(1, 0, 1)  # the other writer's bytes higher up
    assert check([shrink], w, [(13.0, 13.1, both)])[0]['own_zeros'] == 0
    assert check([], writes(), [(1.0, 1.1, image(b0=word(1, 0, 0)))])[0]['wrong_place'] == 1
    # --rename: a pass this file never got; a replaced file read short after its fsync()
    assert check([], writes(), [(1.0, 1.1, image(b0=word(0, 7, 0)))])[0]['wrong_place'] == 1
    assert check([], writes(), [(5.0, 5.1, cut(image(), 0))])[0]['lost'] == blocks
    print('self-check PASS')


def main():
    sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'tests'))
    from k33_daemons import Cluster, Mount, fuse_ok
    seconds, out, mode = float(sys.argv[1]), Path(sys.argv[2]), sys.argv[3:]
    assert fuse_ok() and mode in ([], ['--forced'], ['--otrunc'], ['--forced', '--otrunc'], ['--rename'])
    forced, otrunc, rename = (f'--{m}' in mode for m in ('forced', 'otrunc', 'rename'))
    work = Path(tempfile.mkdtemp(prefix='efs-k190-trunc-', dir=os.environ.get('TMPDIR'))).resolve()
    env = {k: v for k, v in os.environ.items() if not k.startswith('EFS_FAULT_')}
    env['EFS_TRANSPORT'] = 'tcp'
    pause = work / 'pause'
    if forced:
        env['EFS_FAULT_REPORT_PAUSE_FILE'] = str(pause)
    held = []

    def unpause():
        try:
            pause.unlink()
        except FileNotFoundError:
            pass
    c = Cluster(work, 'k190t', [1, 2, 3], env)
    mounts, shrinks, writes, reads, errors, syncs = {}, [], {}, [], [], []
    frontier = [(0, 0)]  # (shrinks returned, the chunk the last one cut in)
    mono = time.monotonic

    def block(w, p, ch):
        return struct.pack('<Q', word(w, p, ch)) * (HALF // 8)

    def attempt(what, f):
        t = mono()
        try:
            f()
            return True
        except OSError as e:
            errors.append(f'{what}: errno {e.errno} after {mono() - t:.3f} s at {time.time():.3f}')
            return False

    def sync(w, fd, pending):
        t = mono()
        ok = attempt(f'writer {w}: fsync', lambda: os.fsync(fd))
        if ok:
            for rec in pending:
                rec[3] = mono()
        syncs.append(round(mono() - t, 4))
        pending.clear()
        return ok

    def writer(w, stop):
        try:
            fd = os.open(mounts[f'w{w}'].path / 'shared', os.O_WRONLY)
            p, pending = 0, []
            seen = 0
            while not stop.is_set():
                p += 1
                turn, first = frontier[0]
                if turn == seen:
                    first = 0
                seen = turn
                for ch in range(first, CHUNKS):
                    if frontier[0][0] != seen:
                        break
                    rec = [p, mono(), INF, INF]
                    writes[(w, ch)].append(rec)
                    if os.pwrite(fd, block(w, p, ch), ch * CS + w * HALF) != HALF:
                        errors.append(f'writer {w}: short write')
                    rec[2] = mono()
                    pending.append(rec)
                    if len(pending) == SYNC_EVERY:
                        sync(w, fd, pending)
                    if stop.is_set():
                        break
            sync(w, fd, pending)
            attempt(f'writer {w}: close', lambda: os.close(fd))
        except Exception as e:  # noqa: BLE001 - every thread's failure is reported
            errors.append(f'writer {w}: {e!r}')

    def truncator(stop):
        rng = random.Random(os.urandom(8))
        try:
            fd = os.open(mounts['t'].path / 'shared', os.O_WRONLY)
            ino = os.fstat(fd).st_ino
            while not stop.is_set():
                time.sleep(rng.uniform(0.05, 0.2))
                s = 0 if otrunc else rng.randrange(0, (SIZE - CS) // BLOCK) * BLOCK
                if forced:
                    pause.with_suffix('.new').write_text(str(ino))
                    pause.with_suffix('.new').rename(pause)
                    release = threading.Timer(1.0, unpause)
                    release.start()
                    time.sleep(0.03)  # REPORTs that lost a record arrive at the gate
                k = dict(s=s, a=mono(), b=INF, g=INF, ok=False)
                if otrunc:
                    k['ok'] = attempt('open(O_TRUNC)', lambda: os.close(
                        os.open(mounts['t'].path / 'shared', os.O_WRONLY | os.O_TRUNC)))
                else:
                    k['ok'] = attempt(f'ftruncate({s})', lambda: os.ftruncate(fd, s))
                k['b'] = mono()
                if forced:
                    release.cancel()
                    if not pause.exists():
                        held.append(s)
                    unpause()
                shrinks.append(k)
                frontier[0] = (len(shrinks), s // CS)
                time.sleep(rng.uniform(0.05, 0.3))
                k['g'] = mono()
                attempt(f'ftruncate({SIZE})', lambda: os.ftruncate(fd, SIZE))
            os.close(fd)
        except Exception as e:  # noqa: BLE001
            errors.append(f'truncator: {e!r}')

    def read_fd(fd, r0):
        data = b''
        while len(data) < SIZE:
            part = os.pread(fd, SIZE - len(data), len(data))
            if not part:
                break
            data += part
        r1 = mono()
        words = [struct.unpack_from('<Q', data, x)[0] for x in range(0, len(data) // 8 * 8, BLOCK)]
        return (r0, r1, words + [0] * (SIZE // BLOCK - len(words))), data

    def read(path):
        r0 = mono()
        fd = os.open(path, os.O_RDONLY)
        try:
            return read_fd(fd, r0)
        finally:
            os.close(fd)

    def reader(stop):
        try:
            while not stop.is_set():
                reads.append(read(mounts['r'].path / 'shared')[0])
        except Exception as e:  # noqa: BLE001
            errors.append(f'reader: {e!r}')

    # --rename: the file the name stands for, the one the reader holds, per writer the one it holds; per file its
    # writes and the reads of it
    current, reader_on, writer_on, turn, renames = [0], [None], [None, None], [0], []
    files, seen_in = {}, collections.defaultdict(list)

    def first_image(path):
        with open(path, 'wb') as f:
            f.write(b''.join(block(w, 0, ch) for ch in range(CHUNKS) for w in (0, 1)))
            f.flush()
            os.fsync(f.fileno())
            ino = os.fstat(f.fileno()).st_ino
        t = mono()
        files[ino] = {(w, ch): [[0, t, t, t]] for w in (0, 1) for ch in range(CHUNKS)}
        return ino

    def renamer(stop):
        rng = random.Random(os.urandom(8))
        try:
            while not stop.is_set():
                if reader_on[0] != current[0]:
                    time.sleep(0.01)  # every file is open at the reader before it is replaced
                    continue
                time.sleep(rng.uniform(0.05, 0.2))
                new = mounts['t'].path / f'next{len(renames)}'
                ino = first_image(new)
                k = dict(victim=current[0], ino=ino, a=mono(), b=INF, ok=False)
                k['ok'] = attempt('rename', lambda: os.rename(new, mounts['t'].path / 'shared'))
                k['b'] = mono()
                renames.append(k)
                if k['ok']:
                    current[0] = ino
                time.sleep(rng.uniform(0.05, 0.3))  # the writers still on the replaced file
                turn[0] += 1
        except Exception as e:  # noqa: BLE001
            errors.append(f'renamer: {e!r}')

    def writer_renamed(w, stop):
        try:
            p = 0
            while not stop.is_set():
                seen = turn[0]
                fd = os.open(mounts[f'w{w}'].path / 'shared', os.O_WRONLY)
                writer_on[w] = ino = os.fstat(fd).st_ino
                pending, ok = [], True
                while ok and turn[0] == seen and not stop.is_set():
                    p += 1
                    for ch in range(CHUNKS):
                        if not ok or turn[0] != seen or stop.is_set():
                            break
                        rec = [p, mono(), INF, INF]
                        files[ino][(w, ch)].append(rec)
                        ok = attempt(f'writer {w}: pwrite ino {ino}', lambda: os.pwrite(
                            fd, block(w, p, ch), ch * CS + w * HALF) == HALF or errors.append(f'writer {w}: short write'))
                        rec[2] = mono()
                        pending.append(rec)
                        if ok and len(pending) == SYNC_EVERY:
                            ok = sync(w, fd, pending)
                if ok:
                    sync(w, fd, pending)
                attempt(f'writer {w}: close ino {ino}', lambda: os.close(fd))
                writer_on[w] = None
        except Exception as e:  # noqa: BLE001
            errors.append(f'writer {w}: {e!r}')

    def reader_renamed(stop):
        try:
            while not stop.is_set():
                fd = os.open(mounts['r'].path / 'shared', os.O_RDONLY)
                try:
                    reader_on[0] = ino = os.fstat(fd).st_ino
                    quiet = None
                    while not stop.is_set():
                        last = quiet is not None and mono() - quiet > FRESH_S + 0.1
                        seen_in[ino].append(read_fd(fd, mono())[0])
                        if last:
                            break
                        left = ino != current[0] and ino not in writer_on
                        quiet = (quiet or mono()) if left else None
                finally:
                    os.close(fd)
        except Exception as e:  # noqa: BLE001
            errors.append(f'reader: {e!r}')

    try:
        c.start(1)
        for i in (2, 3):
            c.start(i, join=1)
        for i in (1, 2, 3):
            c.wait_log(i, r'raft-host: formed: 3 members')
        # every mount is up before any thread reads one: a process start beside a read can corrupt its buffer
        for name, node in (('w0', 1), ('w1', 2), ('t', 3), ('r', 1)):
            mounts[name] = Mount(c, node, name, env=env)
        current[0] = first_image(mounts['t'].path / 'shared')
        writes.update(files[current[0]])  # one file unless --rename: the same lists
        quit_t, quit_w, quit_r = threading.Event(), threading.Event(), threading.Event()
        third, write, look = (renamer, writer_renamed, reader_renamed) if rename else (truncator, writer, reader)
        threads = [threading.Thread(target=f, args=a, daemon=True) for f, a in
                   ((third, (quit_t,)), (write, (0, quit_w)), (write, (1, quit_w)), (look, (quit_r,)))]
        for t in threads:
            t.start()
        time.sleep(seconds)
        hung = 0
        for event, group in ((quit_t, threads[:1]), (quit_w, threads[1:3]), (quit_r, threads[3:])):
            event.set()
            for t in group:
                t.join(120)
                hung += t.is_alive()
        wrong_end = []
        if not hung:
            mounts['fresh'] = Mount(c, 2, 'fresh', env=env)
            path = mounts['fresh'].path / 'shared'
            time.sleep(FRESH_S * 2)  # the writers' last fsync() is then past the freshness window
            (seen_in[current[0]] if rename else reads).append(read(path)[0])
            for w in (0, 1):
                fd = os.open(mounts[f'w{w}'].path / 'shared', os.O_WRONLY)
                for ch in range(CHUNKS):
                    os.pwrite(fd, block(w, 1 << 32, ch), ch * CS + w * HALF)
                attempt(f'writer {w}: last fsync', lambda: os.fsync(fd))
                os.close(fd)
            time.sleep(FRESH_S * 2)
            _, data = read(path)
            want = b''.join(block(w, 1 << 32, ch) for ch in range(CHUNKS) for w in (0, 1))
            if data != want or os.stat(path).st_size != SIZE:
                wrong_end = [len(data), os.stat(path).st_size]
        if rename:
            count, examples, inside = collections.Counter(), [], 0
            for ino, per_file in files.items():
                got, ex, _ = check([], per_file, seen_in[ino])
                count.update(got)
                count.update({k: 0 for k in got})  # keep the zero counts
                examples += [dict(e, ino=ino) for e in ex][:20 - len(examples)]
            count = {k: count[k] for k in got}
            reads = [r for v in seen_in.values() for r in v]
        else:
            count, examples, inside = check(shrinks, writes, reads)
        replaced = [k for k in renames if k['ok']]
        text = ''.join(m.text() for m in mounts.values())
        logs = ''.join(c.log(i) for i in (1, 2, 3))
        one = c.log(1).splitlines()  # every member applies every entry: one member's lines count each refusal once

        def refused(why):
            return sum(f' why={why} ' in x for x in one
                       if 'evidence: report-apply refused' in x or 'raft-host: apply publish rc=-14' in x)
        syncs.sort()
        summary = dict(
            count, truncates=sum(k['ok'] for k in shrinks), reads=len(reads), reads_shrunk=inside,
            writes=sum(len(v) - 1 for f in (files.values() if rename else [writes]) for v in f.values()),
            renames=len(replaced),
            victim_writes_after=sum(r[1] > k['b'] for k in replaced for v in files[k['victim']].values() for r in v),
            victim_reads_after=sum(r[0] > k['b'] for k in replaced for r in seen_in[k['victim']]),
            apply_busy_victim=sum('raft-host: apply publish rc=-13 ' in x and
                                  any(f' ino={k["victim"]} ' in x for k in replaced) for x in one),
            fsyncs=len(syncs),
            fsync_p99=syncs[int(.99 * len(syncs))] if syncs else -1, fsync_max=syncs[-1] if syncs else -1,
            errors=len(errors), hung=hung, wrong_end=len(wrong_end),
            pub_cut=logs.count('raft-host: pub-cut '), pub_excused=logs.count('raft-host: pub-excused '),
            apply_row_epoch=refused(1), apply_lane_epoch=refused(3), apply_other=refused(2),
            prepare_stale=sum('evidence: prepare refused' in x for x in one),
            paused=logs.count('host-fault: report paused'),
            paused_refused=sum('host-fault: report done' in x and not x.endswith('rc=0') for x in logs.splitlines()),
            held_truncates=len(held),
            report_stale=text.count('report-stale: chunks='), report_stuck=text.count('report-stuck '),
            no_progress=text.count('report-no-progress'))
        out.write_text(json.dumps({'summary': summary, 'errors': errors[:200], 'wrong_end': wrong_end,
                                   'examples': examples, 'shrinks': shrinks, 'renames': renames,
                                   'wall_minus_monotonic': time.time() - mono()},
                                  default=str))
        print('SERIES ' + json.dumps(summary), flush=True)
        for e in errors[:5]:
            print(e)
        bad = errors or hung or wrong_end
        if bad or any(count[k] for k in JUDGED):
            for i in (1, 2, 3):
                shutil.copy(c.dir / f'n{i}.log', out.with_suffix(f'.n{i}.log'))
            for name, m in mounts.items():
                shutil.copy(m.logp, out.with_suffix(f'.{name}.log'))
        return 1 if bad else 0
    finally:
        for m in mounts.values():
            m.close()
        c.stop_all()
        shutil.rmtree(work, ignore_errors=True)


if __name__ == '__main__':
    if sys.argv[1:] == ['--self-check']:
        self_check()
    else:
        sys.exit(main())
