#!/usr/bin/env python3
"""report_smallfiles.py [files]: what small files cost in REPORTs and Raft entries.

Three loopback members and one mount with EFS_DCACHE_TRACE=1. `files` (default 300) files, 8 threads: open, write()
4 KiB, close(). Prints one JSON line: wall seconds; close() latency (median and 99th percentile, ms); the REPORTs that
carried a file's size (`report-irec` lines), split into those a caller waited for (sync=1) and background ones
(sync=0), counted 3 s after the last close(); the commit index growth of all Raft groups over that time, less the idle
growth of the same length measured before; and per file the sequence of its REPORTs in the order their replies were
logged, as `bg` or `sync` with the number of chunk records each carried (the commonest six sequences).
With REPORT_LOG=<file> it also writes the mount's log of the run there.
Needs `make tests/faults/efsd efs-fuse efs-mgmt` and FUSE.
"""
import json, os, re, shutil, sys, tempfile, time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'tests'))
from k33_daemons import Cluster, Mount, fuse_ok, mgmt  # noqa: E402

if not fuse_ok():
    sys.exit('NOTRUN: needs FUSE')
files = int(sys.argv[1]) if len(sys.argv) > 1 else 300
work = Path(tempfile.mkdtemp(prefix='efs-k171s-', dir=os.environ.get('TMPDIR')))
env = {key: v for key, v in os.environ.items() if not key.startswith('EFS_FAULT_')}
env.update(EFS_TRANSPORT='tcp')
c = Cluster(work, 'k171s', [1, 2, 3], env)
try:
    for i in (1, 2, 3):
        c.start(i, join=None if i == 1 else 1)
    for i in (1, 2, 3):
        c.wait_log(i, r'raft-host: formed: 3 members')
    A = Mount(c, 1, 'a', env={**env, 'EFS_DCACHE_TRACE': '1'})
    block = os.urandom(4096)

    def committed():
        rc, out = mgmt(env, 'raft-status', c.ep(1))
        got = [int(m) for m in re.findall(r'group \d+ hosted=1 .*? commit=(\d+)', out)]
        assert rc == 0 and got, out[-2000:]
        return sum(got)

    inos, closes = {}, []

    def one(n):
        f = open(A.path / f'f{n}', 'xb', buffering=0)
        inos[os.fstat(f.fileno()).st_ino] = n
        assert f.write(block) == len(block)
        t = time.monotonic()
        f.close()
        closes.append((time.monotonic() - t) * 1000)

    time.sleep(3)
    i0, t0 = committed(), time.monotonic()
    time.sleep(8)
    idle = (committed() - i0) / (time.monotonic() - t0)
    mark, start, began = len(A.text()), committed(), time.monotonic()
    with ThreadPoolExecutor(8) as pool:
        list(pool.map(one, range(files)))
    wall = time.monotonic() - began
    time.sleep(3)  # let background REPORTs run
    entries = committed() - start - idle * (time.monotonic() - began)
    log = A.text()[mark:]
    chunks, seen = Counter(), {}
    for line in log.splitlines():
        m = re.search(r' report ino=(\d+) ci=\d+ only=\d+ sync=(\d)', line)
        if m:
            chunks[m.groups()] += 1
            continue
        m = re.search(r'report-irec ino=(\d+) size=\d+ only=\d+ sync=(\d)', line)
        if m and int(m.group(1)) in inos:
            kind = 'sync' if m.group(2) == '1' else 'bg'
            seen.setdefault(int(m.group(1)), []).append(f'{kind}({chunks.pop(m.groups(), 0)})')
    sync = re.findall(r'report-irec ino=\d+ size=\d+ only=\d+ sync=(\d)', log)
    closes.sort()
    out = dict(files=files, seconds=round(wall, 2), close_ms_p50=round(closes[len(closes) // 2], 1),
               close_ms_p99=round(closes[len(closes) * 99 // 100], 1), reports_sync=sync.count('1'),
               reports_background=sync.count('0'), raft_entries=round(entries), idle_per_s=round(idle, 1),
               sequences=Counter(' '.join(v) for v in seen.values()).most_common(6))
    if os.environ.get('REPORT_LOG'):  # for report_trace_sum.py
        Path(os.environ['REPORT_LOG']).write_text(log + ''.join(f'k171a-file ino={i}\n' for i in inos))
    A.close()
finally:
    c.stop_all()
    shutil.rmtree(work, ignore_errors=True)
print(json.dumps(out))
