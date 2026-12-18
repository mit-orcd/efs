#!/usr/bin/env python3
"""K122 rounds 3 and 4: writers rewriting one chunk (or one multi-chunk extent) of one shared file, each write followed by fsync.

usage: same_chunk_writers.py WRITERS MODE SECONDS [--count N] [--chunks C] [--max-call S] [--check]
  MODE  whole        pwrite 128 KiB at offset 0 (a whole-chunk overwrite, UNCOND image)
        4k-same      pwrite 4 KiB at offset 0 (a span of the same range, every writer)
        4k-disjoint  pwrite 4 KiB at offset 4096 * writer (disjoint spans of one chunk)
        own          pwrite 128 KiB at offset 0 of a file of its own (no sharing: the guard's cost without contention)
        multi        pwrite C chunks (--chunks C, default 8) at offset 0: one write that spans C chunks, one REPORT unit
  Every image is tagged: 8-byte words (writer, iteration), repeated over the whole write, so a final content check
  names the writer and the rewrite it came from.
  SECONDS  how long each writer loops; --count N instead makes each writer do exactly N rewrites.
  --check  after the run read the file through a fresh mount and assert it is one writer's whole image ('whole', 'multi':
           every word of the file carries one tag), one writer's block ('4k-same') or every writer's block ('4k-disjoint');
           exit 1 on a fsync error too.
  --max-call S  exit 1 when any tag+pwrite+fsync attempt or individual writer close took longer than S seconds (a client that backs off or waits
           where it should replay).

Three loopback daemons (tests/k33_daemons.py, tests/faults/efsd), two mounts (nodes 1 and 2), the writers alternate
over the mounts. Prints: ops/s, EIO count, longest tag+pwrite+fsync attempt, minimum acknowledged writes of any writer.
Run it from a source tree after `make tests/faults/efsd efs-fuse efs-mgmt` (the script uses the tree it lives in).
Needs FUSE; prints NOTRUN without it. K122_KEEP=1 keeps the run dir."""
import os, struct, subprocess, sys, tempfile, threading, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'tests'))
import k33_daemons as k  # noqa: E402

CS, SP = 128 * 1024, 4096


def tag(w, it, n):
    """n bytes of 8-byte (writer, iteration) words."""
    return struct.pack('>HxxI', w, it) * (n // 8)


def tags(data):
    """The distinct (writer, iteration) words of data."""
    return {struct.unpack('>HxxI', data[i:i + 8]) for i in range(0, len(data), 8)}


def parse(argv):
    count, chunks, max_call, a, i = None, 8, None, [], 0
    while i < len(argv):
        if argv[i] == '--count':
            count, i = int(argv[i + 1]), i + 2
        elif argv[i] == '--chunks':
            chunks, i = int(argv[i + 1]), i + 2
        elif argv[i] == '--max-call':
            max_call, i = float(argv[i + 1]), i + 2
        elif argv[i].startswith('--'):
            i += 1
        else:
            a.append(argv[i])
            i += 1
    assert len(a) == 3 and a[1] in ('whole', '4k-same', '4k-disjoint', 'multi', 'own'), __doc__
    return int(a[0]), a[1], float(a[2]), count, chunks, max_call, '--check' in argv


def main(argv):
    writers, mode, seconds, count, chunks, max_call, check = parse(argv)
    if not k.fuse_ok():
        print('NOTRUN: needs FUSE')
        return 0
    work = Path(tempfile.mkdtemp(prefix='efs-k122w-', dir=os.environ.get('TMPDIR')))
    env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
    env['EFS_TRANSPORT'] = 'tcp'
    c = k.Cluster(work, 'c', (1, 2, 3), env)
    ok = False
    try:
        for i in (1, 2, 3):
            c.start(i, join=None if i == 1 else 1)
        c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
        k.place_leaders(c, 3, groups=(0, 2), timeout=15)
        mounts = [k.Mount(c, 1, 'ma'), k.Mount(c, 2, 'mb')]
        paths = [m.path / 'f' for m in mounts]
        if mode not in ('whole', 'multi', 'own'):  # spans need an existing base chunk
            fd = os.open(paths[0], os.O_WRONLY | os.O_CREAT, 0o644)
            seeded = os.pwrite(fd, b'0' * CS, 0)  # zero-tag base
            os.fsync(fd)
            os.close(fd)
            if seeded != CS:
                raise RuntimeError(f'short base write: {seeded} of {CS}')
        fds = [os.open(paths[w % 2].with_name(f'o{w}') if mode == 'own' else paths[w % 2], os.O_WRONLY | os.O_CREAT, 0o644) for w in range(writers)]
        res = [dict(ok=0, eio=0, other=0, longest=0.0) for _ in range(writers)]
        stop = time.monotonic() + seconds

        def loop(w):
            size = {'whole': CS, 'own': CS, 'multi': CS * chunks}.get(mode, SP)
            off = SP * w if mode == '4k-disjoint' else 0
            r = res[w]
            while (r['ok'] + r['eio'] + r['other'] < count) if count else time.monotonic() < stop:
                t0 = time.monotonic()
                try:
                    written = os.pwrite(fds[w], tag(w, r['ok'] + r['eio'] + r['other'] + 1, size), off)
                    os.fsync(fds[w])
                    if written != size:
                        raise RuntimeError(f'short pwrite: {written} of {size}')
                    r['ok'] += 1
                except OSError as e:
                    r['eio' if e.errno == 5 else 'other'] += 1
                finally:
                    r['longest'] = max(r['longest'], time.monotonic() - t0)

        failures = [None] * writers

        def worker(w):
            try:
                loop(w)
            except BaseException as exc:
                failures[w] = exc

        t0 = time.monotonic()
        th = [threading.Thread(target=worker, args=(w,)) for w in range(writers)]
        [t.start() for t in th]
        [t.join() for t in th]
        el = time.monotonic() - t0
        # Attempt each descriptor once. Retrying a failed close risks
        # closing a descriptor that has already been reused.
        close_ok = True
        for w, fd in enumerate(fds):
            error = None
            start = time.monotonic()
            try:
                os.close(fd)
            except OSError as exc:
                error = exc
            res[w]['close_s'] = time.monotonic() - start
            if error is not None:
                close_ok = False
                print(f"close writer={w} mount={mounts[w % 2].path} seconds={res[w]['close_s']!r} failed: {error}", flush=True)
        oks = sum(r['ok'] for r in res)
        eio = sum(r['eio'] for r in res)
        other = sum(r['other'] for r in res)
        print(f"writers={writers} mode={mode} elapsed={el:.1f}s ops/s={oks / el:.1f} EIO={eio} other_errors={other} "
              f"longest={max(r['longest'] for r in res):.2f}s min_acked={min(r['ok'] for r in res)}", flush=True)
        ok = close_ok and eio == 0 and other == 0
        for w, r in enumerate(res):
            if failures[w] is not None:
                print(f'worker {w} failed: {failures[w]!r}', flush=True)
                ok = False
            if count and r['ok'] != count:
                print(f"worker {w} acknowledged {r['ok']} of {count}", flush=True)
                ok = False
        if max_call is not None:
            slow = max(max(r['longest'], r['close_s']) for r in res)
            for w, r in enumerate(res):
                for op, duration in (('tag+pwrite+fsync', r['longest']), ('close', r['close_s'])):
                    if duration > max_call:
                        print(f'{op} writer={w} mount={mounts[w % 2].path} seconds={duration!r}', flush=True)
            print(f"longest call {slow:.2f}s, bound {max_call:.2f}s (tag+pwrite+fsync or close timing only): {'PASS' if slow <= max_call else 'FAIL'}", flush=True)
            ok = ok and slow <= max_call
        if check and mode != 'own':
            data = (k.Mount(c, 3, 'fresh').path / 'f').read_bytes()
            def issued(block, size, owner=None):
                if len(block) != size or size < 8:
                    return False
                w, it = struct.unpack('>HxxI', block[:8])
                return (w < writers and (owner is None or owner == w)
                        and 1 <= it <= res[w]['ok'] and block == tag(w, it, size))

            if mode in ('whole', 'multi'):
                good = issued(data, CS if mode == 'whole' else CS * chunks)
            elif mode == '4k-same':
                good = issued(data[:SP], SP) and data[SP:] == b'0' * (CS - SP)
            else:
                good = (len(data) == CS and data[SP * writers:] == b'0' * (CS - SP * writers)
                        and all(issued(data[SP * w:SP * (w + 1)], SP, w) for w in range(writers)))
            if count is not None and count > 0:
                good = good and all(r['ok'] == count for r in res)
            sample = sorted(tags(data))[:4] if len(data) % 8 == 0 else 'unaligned length'
            print(f"final content check: {'PASS' if good else 'FAIL'} (tags {sample}, {len(data)} bytes)", flush=True)
            ok = ok and good
        for m in list(c.mounts):
            m.close()
        try:
            k.assert_replicas_identical(c)   # K136
            print('replicas identical: PASS', flush=True)
        except AssertionError as e:
            print(f'replicas identical: FAIL {e}', flush=True)
            ok = False
    finally:
        c.stop_all()
        if ok and not os.environ.get('K122_KEEP'):
            subprocess.run(['rm', '-rf', str(work)])
        else:
            print(f'kept {work}', flush=True)
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
