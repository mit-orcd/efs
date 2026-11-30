#!/usr/bin/env python3
"""late_put.py [--cells NAME,...] [--rounds N] [--no-delay] [--hold-trunc-fd]

A chunk PUT in flight (or still to come) when the file is truncated: can the cut bytes come back? (D71) 3 members,
mounts a (writer, member 1), b (member 2), c (member 3, reader). PUTs are slowed by the members' EFS_FAULT_DEST_FILE
hook ("slow:<ms> put"). Each round, one new file: 256 KiB base, fsync(); then write()s of 4 KiB, each into a chunk of
its own above the base (`partial`: offset 4096 into the chunk), content unique and without zero bytes; one truncating
call to T = 4096 (O_TRUNC: 0); then the fault off, fsync() and close() on a, stat and read on c (size N), ftruncate()
upward on b past every write, and a second read on c.
Per write: `before` (it returned before the truncating call began), `after` (it began after that call returned), else
`during`. Counted per cell:
  before_visible   a `before` write at or above T read back at once (its bytes under the size N): the truncate undone
  appears          bytes not under N that read back after the extend (D71: must be zeros), per class
  lost_after       an `after` write (fsync() returned 0) that is not under N: acknowledged bytes outside the file
  base_back        a non-zero byte in [T, 256 KiB), where only the cut base was
Cells (writes per round; who truncates; what starts the PUT):
  other-held   1; ftruncate() on b while a's fsync() waits in its PUT (3 s)
  other-dirty  1; ftruncate() on b, a has not flushed; no delay
  same-held    1; ftruncate() on a while close() of a second descriptor waits in its PUT (3 s)
  same-long    1; as same-held with 12 s, past the truncate flush's 8 s
  same-bg      up to 96; small cache on a so that the background flusher stores; PUT 200 ms; ftruncate() on a beside
  other-bg     as same-bg, ftruncate() on b
  otrunc-bg    as same-bg, open(O_TRUNC) on a beside the writer (T = 0)
  otrunc-close as otrunc-bg, with a thread that close()s a second descriptor in a loop instead of the small cache
  otrunc-plain as otrunc-bg with the writer's default cache and no closing thread
--no-delay: no PUT delay and no fault variable at all, members run ./efsd (not the fault build).
--hold-trunc-fd: the descriptor open(O_TRUNC) returned is closed only after the final fsync() of the writer's.
Prints one `FACTS lateput {json}` line per round with a finding and one `FACTS lateput-cell {json}` per cell.
"""
import argparse, collections, hashlib, json, os, random, threading, time

import lib
import k33_daemons  # noqa: E402  (lib puts tests/ on the path)

ap = argparse.ArgumentParser()
ap.add_argument('--cells', default='other-held,other-dirty,same-held,same-long,same-bg,other-bg,otrunc-bg,otrunc-close')
ap.add_argument('--rounds', type=int, default=0, help='rounds per cell (default: 20; same-long 5; -bg and -close 40)')
ap.add_argument('--no-delay', action='store_true')
ap.add_argument('--hold-trunc-fd', action='store_true')
a = ap.parse_args()
if a.no_delay:
    k33_daemons.EFSD = k33_daemons.root / 'efsd'
CS, N4 = lib.CHUNK, 4096
NZ = bytes([1] + list(range(1, 256)))


def blob(seed, n):
    return hashlib.shake_256(seed.encode()).digest(n).translate(NZ)


def read_file(path):
    fd = os.open(path, os.O_RDONLY)
    try:
        size, parts, at = os.fstat(fd).st_size, [], 0
        while True:
            b = os.pread(fd, lib.MIB, at)
            if not b:
                return size, b''.join(parts)
            parts.append(b)
            at += len(b)
    finally:
        os.close(fd)


work_env = os.environ.get('TMPDIR', '/tmp')
fault = os.path.join(work_env, 'facts-slow-put-%d' % os.getpid())
SMALL = dict(EFS_DCACHE_HARD_BYTES=str(8 * lib.MIB), EFS_DCACHE_DRAIN_BYTES=str(8 * lib.MIB),
             EFS_DCACHE_BYTES=str(1 * lib.MIB))
cells = a.cells.split(',')
# two clusters: one with a small writer cache for the -bg cells
for small in (False, True):
    todo = [x for x in cells if x.endswith('-bg') == small]
    if not todo:
        continue
    with lib.cluster('lateput', member_env=None if a.no_delay else {'EFS_FAULT_DEST_FILE': fault},
                     mount_env={'a': SMALL} if small else None) as (work, c, m):
        for cell in todo:
            bg = cell.endswith(('-bg', '-close', '-plain'))
            rounds = a.rounds or (40 if bg else 5 if cell == 'same-long' else 20)
            total = collections.Counter()
            for r in range(rounds):
                name = '%s-%d' % (cell, r)
                pa, pb, pc = (m[x].path / name for x in 'abc')
                fd = os.open(pa, os.O_RDWR | os.O_CREAT | os.O_EXCL, 0o644)
                base = blob(name + 'base', 2 * CS)
                os.pwrite(fd, base, 0)
                ino = os.fstat(fd).st_ino
                os.fsync(fd)
                bfd = os.open(pb, os.O_WRONLY)
                T = 0 if cell.startswith('otrunc') else N4
                delay = {'same-long': 12000, 'other-dirty': 0}.get(cell, 200 if bg else 3000)
                if a.no_delay:
                    delay = 0
                if delay:
                    with open(fault, 'w') as f:
                        f.write('slow:%d put\n' % delay)
                writes, trunc, extra = [], {}, {}
                stop = threading.Event()

                def do_write(i):
                    off, data = (2 + i) * CS + N4, blob('%s-%d' % (name, i), N4)
                    t = time.monotonic()
                    _, rc, _ = lib.call(os.pwrite, fd, data, off)
                    writes.append(dict(off=off, data=data, began=t, ended=time.monotonic(), rc=rc))

                def do_trunc():
                    trunc['began'] = time.monotonic()
                    if cell.startswith('otrunc'):
                        got, rc, s = lib.call(os.open, pa, os.O_WRONLY | os.O_TRUNC)
                        if got is not None:
                            if a.hold_trunc_fd:
                                extra['held'] = got
                            else:
                                os.close(got)
                    else:
                        _, rc, s = lib.call(os.ftruncate, bfd if cell.startswith('other') else fd, T)
                    trunc.update(rc=rc, s=s, ended=time.monotonic())

                if not bg:
                    do_write(0)
                    side = None
                    if cell != 'other-dirty':
                        if cell.startswith('other'):
                            side = threading.Thread(target=lambda: extra.update(flush=lib.call(os.fsync, fd)[1:]))
                        else:
                            d = os.dup(fd)
                            side = threading.Thread(target=lambda: extra.update(flush=lib.call(os.close, d)[1:]))
                        side.start()
                        side.join(0.7)
                        extra['in_flight_at_truncate'] = side.is_alive()
                    do_trunc()
                    if side:
                        side.join()
                else:
                    def writer():
                        for i in range(96):
                            if stop.is_set():
                                break
                            do_write(i)
                            time.sleep(0.005)

                    def closer():
                        while not stop.is_set():
                            os.close(os.dup(fd))

                    ts = [threading.Thread(target=writer)]
                    if cell.endswith('-close'):
                        ts.append(threading.Thread(target=closer))
                    for t in ts:
                        t.start()
                    time.sleep(random.uniform(0.02, 0.6))
                    do_trunc()
                    time.sleep(random.uniform(0, 0.1))
                    stop.set()
                    for t in ts:
                        t.join()
                try:
                    os.unlink(fault)
                except FileNotFoundError:
                    pass
                _, fsync_rc, _ = lib.call(os.fsync, fd)
                _, close_rc, _ = lib.call(os.close, fd)
                if 'held' in extra:
                    os.close(extra.pop('held'))
                size, first = read_file(pc)
                top = max(w['off'] for w in writes) + CS
                _, ext_rc, _ = lib.call(os.ftruncate, bfd, top)
                os.close(bfd)
                size2, second = read_file(pc)
                found = collections.defaultdict(list)
                for w in writes:
                    if w['rc'] != 'OK':
                        found['write_' + w['rc']].append(w['off'])
                        continue
                    cls = ('before' if w['ended'] < trunc['began'] else
                           'after' if w['began'] > trunc['ended'] else 'during')
                    off = w['off']
                    seen1 = first[off:off + N4] == w['data']
                    seen2 = second[off:off + N4] == w['data']
                    if cls == 'before' and trunc['rc'] == 'OK' and off >= T and seen1:
                        found['before_visible'].append(off)
                    if off >= size and seen2:
                        found['appears_' + cls].append(off)
                    if cls == 'after' and trunc['rc'] == 'OK' and fsync_rc == 'OK' and off + N4 > size:
                        found['lost_after'].append(off)
                    total['writes_' + cls] += 1
                if trunc['rc'] == 'OK':
                    for got in (first, second):
                        part = got[T:2 * CS]
                        if part.count(0) != len(part):
                            found['base_back'] = [T + len(part) - len(part.lstrip(b'\0'))]
                # anything else that is not zero above the size, of whatever origin
                tail = second[size:]
                if tail.count(0) != len(tail):
                    found['nonzero_above_size'] = [size + len(tail) - len(tail.lstrip(b'\0'))]
                total['rounds'] += 1
                total['truncate_%s' % trunc['rc']] += 1
                total['fsync_%s' % fsync_rc] += 1
                total['close_%s' % close_rc] += 1
                total['size_eq_T'] += size == T
                for k, v in found.items():
                    total['rounds_' + k] += 1
                    total['writes_' + k] += len(v)
                if found or r == 0 or not bg:
                    print('FACTS lateput ' + json.dumps(dict(
                        cell=cell, round=r, T=T, truncate=[trunc['rc'], trunc['s']], fsync=fsync_rc, close=close_rc,
                        size=size, extend=ext_rc, size_after_extend=size2, write_offsets=[w['off'] for w in writes][:3],
                        ino=ino, trunc_times=[trunc['began'], trunc['ended']],
                        came=[[w['off'], w['began'], w['ended']] for w in writes
                              if w['off'] >= size and second[w['off']:w['off'] + N4] == w['data']],
                        found={k: v[:4] for k, v in found.items()}, **extra)), flush=True)
            print('FACTS lateput-cell ' + json.dumps(dict(cell=cell, **total)), flush=True)
