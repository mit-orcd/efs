#!/usr/bin/env python3
"""K122 round 3: writers rewriting one chunk of one shared file, each write followed by fsync.

usage: same_chunk_writers.py WRITERS MODE SECONDS [--count N] [--check]
  MODE  whole        pwrite 128 KiB at offset 0 (a whole-chunk overwrite, UNCOND image)
        4k-same      pwrite 4 KiB at offset 0 (a span of the same range, every writer)
        4k-disjoint  pwrite 4 KiB at offset 4096 * writer (disjoint spans of one chunk)
  SECONDS  how long each writer loops; --count N instead makes each writer do exactly N rewrites.
  --check  after the run read the file through a fresh mount and assert it is one writer's whole image ('whole'),
           one writer's block ('4k-same') or every writer's block ('4k-disjoint'); exit 1 on a fsync error too.

Three loopback daemons (tests/k33_daemons.py, tests/faults/efsd), two mounts (nodes 1 and 2), the writers alternate
over the mounts. Prints: ops/s, EIO count, longest call, minimum acknowledged writes of any writer.
Run it from a source tree after `make tests/faults/efsd efs-fuse efs-mgmt` (the script uses the tree it lives in).
Needs FUSE; prints NOTRUN without it. K122_KEEP=1 keeps the run dir."""
import os, subprocess, sys, tempfile, threading, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'tests'))
import k33_daemons as k  # noqa: E402

CS, SP = 128 * 1024, 4096


def parse(argv):
    count, a, i = None, [], 0
    while i < len(argv):
        if argv[i] == '--count':
            count, i = int(argv[i + 1]), i + 2
        elif argv[i].startswith('--'):
            i += 1
        else:
            a.append(argv[i])
            i += 1
    assert len(a) == 3 and a[1] in ('whole', '4k-same', '4k-disjoint'), __doc__
    return int(a[0]), a[1], float(a[2]), count, '--check' in argv


def main(argv):
    writers, mode, seconds, count, check = parse(argv)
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
        if mode != 'whole':  # spans need an existing base chunk
            fd = os.open(paths[0], os.O_WRONLY | os.O_CREAT, 0o644)
            os.pwrite(fd, b'0' * CS, 0)
            os.fsync(fd)
            os.close(fd)
        fds = [os.open(paths[w % 2], os.O_WRONLY | os.O_CREAT, 0o644) for w in range(writers)]
        res = [dict(ok=0, eio=0, other=0, longest=0.0) for _ in range(writers)]
        stop = time.monotonic() + seconds

        def loop(w):
            ch = bytes([ord('a') + w])
            data, off = (ch * CS, 0) if mode == 'whole' else (ch * SP, 0 if mode == '4k-same' else SP * w)
            r = res[w]
            while (r['ok'] + r['eio'] + r['other'] < count) if count else time.monotonic() < stop:
                t0 = time.monotonic()
                try:
                    os.pwrite(fds[w], data, off)
                    os.fsync(fds[w])
                    r['ok'] += 1
                except OSError as e:
                    r['eio' if e.errno == 5 else 'other'] += 1
                r['longest'] = max(r['longest'], time.monotonic() - t0)

        t0 = time.monotonic()
        th = [threading.Thread(target=loop, args=(w,)) for w in range(writers)]
        [t.start() for t in th]
        [t.join() for t in th]
        el = time.monotonic() - t0
        for fd in fds:
            os.close(fd)
        oks = sum(r['ok'] for r in res)
        eio = sum(r['eio'] for r in res)
        other = sum(r['other'] for r in res)
        print(f"writers={writers} mode={mode} elapsed={el:.1f}s ops/s={oks / el:.1f} EIO={eio} other_errors={other} "
              f"longest={max(r['longest'] for r in res):.2f}s min_acked={min(r['ok'] for r in res)}", flush=True)
        ok = eio == 0 and other == 0
        if check:
            data = (k.Mount(c, 3, 'fresh').path / 'f').read_bytes()
            wr = [bytes([ord('a') + w]) for w in range(writers)]
            if mode == 'whole':
                good = any(data == b * CS for b in wr)
            elif mode == '4k-same':
                good = data[SP:] == b'0' * (CS - SP) and any(data[:SP] == b * SP for b in wr) and len(data) == CS
            else:
                good = len(data) == CS and all(data[SP * w:SP * (w + 1)] == wr[w] * SP for w in range(writers))
            print(f"final content check: {'PASS' if good else 'FAIL'} ({data[:1]!r}*{len(data)})", flush=True)
            ok = ok and good
    finally:
        c.stop_all()
        if ok and not os.environ.get('K122_KEEP'):
            subprocess.run(['rm', '-rf', str(work)])
        else:
            print(f'kept {work}', flush=True)
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
