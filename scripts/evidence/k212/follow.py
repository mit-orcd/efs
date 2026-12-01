#!/usr/bin/env python3
"""follow.py: what a reader that follows a growing file pays, 4 KiB a read().

Three members, member 1 leading both groups, TCP. A writer mount on member 1 appends 4 KiB records, fsync() after each
(so chunks hold published partial writes), a batch at a time; then a mount on member 2 reads the batch from the one
descriptor it holds, 4 KiB a read(), until it has it. Writer and reader take turns, so nothing is appended while the
reader reads. 64 batches of 1 record and 64 of 16 records, a new file and reader mount each.

Prints one "K212F {json}" line a batch size: read()s that returned data, their median, p90 and summed time, read()s that
returned nothing (the reader asks again until its size is old enough to be asked for), the members' fragment GETs during
the reader's turns, the spans of the chunk the reader's turn starts in (mean over the turns, and the turns that found
any), bytes right; with a client built with trace.patch also its own counts for the reader mount (map pulls, chunk
jobs, cache hits, misses, base decodes, span fetches, span fragment GETs). Run from the root of a built tree.
"""
import json, os, re, struct, sys, tempfile, time
from pathlib import Path

sys.path.insert(0, str(Path.cwd() / 'tests'))
import k33_daemons  # noqa: E402
from k33_daemons import Cluster, Mount, fuse_ok, mgmt, payload, place_leaders  # noqa: E402

k33_daemons.EFSD = k33_daemons.root / 'efsd'  # the production member, not the fault-hook build

ROUNDS, REC = 64, 4096
assert fuse_ok(), 'NOTRUN: FUSE unavailable'
work = Path(tempfile.mkdtemp(prefix='efs-k212f-', dir=os.environ.get('TMPDIR'))).resolve()
env = {k: v for k, v in os.environ.items() if not k.startswith(('EFS_FAULT_', 'EFS_K212'))}
env['EFS_TRANSPORT'] = 'tcp'
c = Cluster(work, 'k212f', [1, 2, 3], env)


def gets():
    total = 0
    for i in (1, 2, 3):
        out = mgmt(env, 'io-stats', c.ep(i))[1]
        total += int(re.search(r'\bget_chunk +ops=(\d+) ', out).group(1))
    return total


def counters(path):
    """Some counts of a client built with trace.patch (indices in the order of its enum), else None."""
    try:
        raw = path.read_bytes()
    except FileNotFoundError:
        return None
    v = struct.unpack(f'<{len(raw) // 8}Q', raw)
    return dict(pulls=v[3], jobs=v[5], hits=v[8], misses=v[11], base_decodes=v[13], span_fetches=v[15], span_gets=v[18])


def spans(path):
    """The live spans of each chunk row of the file, as member 1 holds them (a fold leaves entries with len=0)."""
    out = mgmt(dict(env, EFS_MGMT_CHUNKS='64'), 'raft-getchunks', c.ep(1), str(os.stat(path).st_ino))[1]
    return {int(re.match(r' +ci=(\d+)', row).group(1)): len(re.findall(r'span off=\d+ len=[1-9]', row))
            for row in re.split(r'\n(?= +ci=)', out)[1:]}


try:
    for i in (1, 2, 3):
        c.start(i, join=None if i == 1 else 1)
    c.wait_members([1, 2, 3], 3)
    c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
    place_leaders(c, 1)
    w = Mount(c, 1, 'w')
    bad = []
    for batch in (1, 16):
        name = f'log{batch}'
        out = os.open(w.path / name, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o644)
        trace = work / f'trace-{batch}'
        r = Mount(c, 2, f'r{batch}', env=dict(env, EFS_K212_TRACE=str(trace)))
        fd = os.open(r.path / name, os.O_RDONLY)
        took, empty, asked, at, right, n, found = [], 0, 0, 0, True, 0, []
        for _ in range(ROUNDS):
            want = b''
            for _ in range(batch):
                data = payload(f'{name}-{n}', REC)
                n += 1
                assert os.write(out, data) == REC
                os.fsync(out)
                want += data
            found.append(spans(w.path / name).get(at >> 17, 0))
            before, got, end = gets(), b'', time.monotonic() + 30
            while len(got) < len(want):
                t = time.monotonic_ns()
                b = os.pread(fd, REC, at + len(got))
                t = time.monotonic_ns() - t
                if b:
                    took.append(t)
                    got += b
                else:
                    empty += 1
                    assert time.monotonic() < end, f'{name}: nothing at {at + len(got)} for 30 s'
            asked += gets() - before
            right = right and got == want
            at += len(want)
        mine = counters(trace)  # the reader mount did nothing but these turns
        os.close(fd)
        os.close(out)
        r.close()
        took.sort()
        if not right:
            bad.append(name)
        print('K212F ' + json.dumps(dict(batch=batch, reads=len(took), median_us=round(took[len(took) // 2] / 1000, 1),
              p90_us=round(took[len(took) * 9 // 10] / 1000, 1), data_read_s=round(sum(took) / 1e9, 3),
              empty_reads=empty, gets=asked, mean_spans=round(sum(found) / len(found), 2),
              turns_with_spans=sum(1 for s in found if s), bytes_right=right,
              reader=mine)), flush=True)
    assert not bad, bad
    print('K212 follow done')
finally:
    c.stop_all()
