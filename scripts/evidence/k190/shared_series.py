#!/usr/bin/env python3
"""K190 piece 1: six mounts rewrite one file under real contention, so a record and its resend can both lose.

shared_series.py VARIANT SECONDS OUT.json    run from a built tree (it uses that tree's binaries and test harness)

  slices   every writer owns an unaligned sixth of each of 16 chunks; fsync() after every 8 pwrite()s.
  overlap  every writer rewrites [w*1000, chunk - 4096) of each of the 16 chunks; fsync() after every 8.
  hot      writer 0 owns the lower half of each of the 16 chunks; five others rewrite their own parts of chunk 0's
           upper half, fsync() after every write: writer 0's flushes lose chunk 0 and hold 7 chunks above it.

OUT.json holds every fsync()/close() as [writer, errno, seconds, what, start in Unix time]; with K190_SERIES_SLOW=S a
run whose longest call took over S seconds also leaves each mount's and each member's log beside it (their lines carry
UTC times). One summary line on stdout. The read-back is a fresh
mount: each region holds its owner's last write (overlap: the common region of a chunk holds one writer's last write).
No fault is injected. Exit 1 on any errno, a writer that did not finish or a wrong read-back.
"""
import hashlib, json, os, re, shutil, sys, tempfile, threading, time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'tests'))
from k33_daemons import Cluster, Mount, fuse_ok  # noqa: E402

CS, CHUNKS, MOUNTS, SYNC_EVERY = 128 * 1024, 16, 6, 8
COMMON = (5000, CS - 4096)  # overlap: written by every writer


def spans(variant, w):
    """(chunk, offset in it, length) of one pass of writer w."""
    if variant == 'slices':
        n = CS // MOUNTS
        return [(c, w * n, n if w < MOUNTS - 1 else CS - w * n) for c in range(CHUNKS)]
    if variant == 'overlap':
        return [(c, w * 1000, COMMON[1] - w * 1000) for c in range(CHUNKS)]
    if w == 0:
        return [(c, 0, CS // 2) for c in range(CHUNKS)]
    n = CS // 2 // (MOUNTS - 1)
    return [(0, CS // 2 + (w - 1) * n, n)]


def main():
    variant, seconds, out = sys.argv[1], float(sys.argv[2]), Path(sys.argv[3])
    assert variant in ('slices', 'overlap', 'hot') and fuse_ok()
    work = Path(tempfile.mkdtemp(prefix='efs-k190-series-', dir=os.environ.get('TMPDIR'))).resolve()
    env = {k: v for k, v in os.environ.items() if not k.startswith('EFS_FAULT_')}
    env['EFS_TRANSPORT'] = 'tcp'
    c = Cluster(work, 'k190', [1, 2, 3], env)
    mounts, calls, errors, last, slowest_write = [], [], [], {}, [0.0]

    def writer(w, stop):
        def call(what, f):
            t, began = time.monotonic(), time.time()
            err = 0
            try:
                f()
            except OSError as e:
                err = e.errno
                errors.append(f'writer {w}: {what} errno {err} after {time.monotonic() - t:.3f} s')
            calls.append([w, err, round(time.monotonic() - t, 4), what, round(began, 4)])
        try:
            fd = os.open(mounts[w].path / 'shared', os.O_WRONLY)
            todo, p, k = spans(variant, w), 0, 0
            while time.monotonic() < stop:
                for chunk, off, n in todo:
                    data = hashlib.shake_256(f'{w} {chunk} {p}'.encode()).digest(n)
                    t = time.monotonic()
                    assert os.pwrite(fd, data, chunk * CS + off) == n, 'short write'
                    slowest_write[0] = max(slowest_write[0], time.monotonic() - t)
                    last[(w, chunk)] = (off, data)
                    k += 1
                    if k % min(SYNC_EVERY, len(todo)) == 0:
                        call('fsync', lambda: os.fsync(fd))
                        if time.monotonic() >= stop:
                            break
                p += 1
            call('fsync', lambda: os.fsync(fd))
            call('close', lambda: os.close(fd))
        except Exception as e:  # noqa: BLE001 - every writer's failure is reported
            errors.append(f'writer {w}: {e!r}')

    try:
        c.start(1)
        for i in (2, 3):
            c.start(i, join=1)
        for i in (1, 2, 3):
            c.wait_log(i, r'raft-host: formed: 3 members')
        for w in range(MOUNTS):
            mounts.append(Mount(c, w % 3 + 1, f'w{w}', env=env))
        (mounts[0].path / 'shared').write_bytes(b'')
        stop = time.monotonic() + seconds
        threads = [threading.Thread(target=writer, args=(w, stop), daemon=True) for w in range(MOUNTS)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(max(1.0, stop + 120 - time.monotonic()))
        hung = sum(t.is_alive() for t in threads)
        text = ''.join(m.text() for m in mounts)
        logs = ''.join(c.log(i) for i in (1, 2, 3))
        wrong, size, want = [], 0, 0
        if not hung:
            fresh = Mount(c, 1, 'fresh')
            try:
                path = fresh.path / 'shared'
                size = os.stat(path).st_size
                got = path.read_bytes()
            finally:
                fresh.close()
            want = max(chunk * CS + off + len(d) for (_, chunk), (off, d) in last.items())
            if variant == 'overlap':
                a, b = COMMON
                for chunk in range(CHUNKS):
                    ends = [d[a - off:b - off] for (_, ch), (off, d) in last.items() if ch == chunk]
                    if got[chunk * CS + a:chunk * CS + b] not in ends:
                        wrong.append(chunk)
            else:
                wrong = [(w, chunk) for (w, chunk), (off, d) in sorted(last.items())
                         if got[chunk * CS + off:chunk * CS + off + len(d)] != d]
        syncs = sorted(s for _, _, s, what, _ in calls if what == 'fsync')
        mine = sorted(s for w, _, s, what, _ in calls if what == 'fsync' and w == 0)

        def at(v, q):
            return v[min(len(v) - 1, int(q * len(v)))] if v else -1
        summary = {
            'variant': variant, 'fsyncs': len(syncs), 'errors': len(errors), 'hung': hung,
            'p50': at(syncs, .5), 'p99': at(syncs, .99), 'max': syncs[-1] if syncs else -1,
            'w0_fsyncs': len(mine), 'w0_p50': at(mine, .5), 'w0_max': mine[-1] if mine else -1,
            'longest_call': max([s for _, _, s, _, _ in calls] + [slowest_write[0]]),
            'write_max': round(slowest_write[0], 4),
            'stale_rounds': len(re.findall(r'report-stale: chunks=', text)),
            'pub_cut': logs.count('raft-host: pub-cut '), 'pub_excused': logs.count('raft-host: pub-excused '),
            'report_stuck': text.count('report-stuck '),
            'no_progress': text.count('report-no-progress'),
            'size': size, 'want': want, 'wrong': len(wrong)}
        out.write_text(json.dumps({'summary': summary, 'errors': errors, 'wrong': wrong[:50], 'calls': calls}))
        print('SERIES ' + json.dumps(summary), flush=True)
        slow = os.environ.get('K190_SERIES_SLOW')
        if slow and summary['longest_call'] > float(slow):  # keep what the run said
            for i in (1, 2, 3):
                shutil.copy(c.dir / f'n{i}.log', out.with_suffix(f'.n{i}.log'))
            for m in mounts:
                shutil.copy(m.logp, out.with_suffix(f'.{m.path.name}.log'))
        for e in errors[:5]:
            print(e)
        bad = errors or hung or wrong or size != want
        if bad:
            print(text[-4000:])
        return 1 if bad else 0
    finally:
        for m in mounts:
            m.close()
        c.stop_all()
        shutil.rmtree(work, ignore_errors=True)


if __name__ == '__main__':
    sys.exit(main())
