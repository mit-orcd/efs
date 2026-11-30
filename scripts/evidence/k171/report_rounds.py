#!/usr/bin/env python3
"""report_rounds.py: how many REPORTs one mount sends for a file written in 1 MiB write() calls.

Three loopback members, a writing mount with EFS_DCACHE_TRACE=1 and a second mount that reads. Three files, one after
the other: `stream`, 256 writes back to back; `paced`, 100 writes 50 ms apart; `slow`, 40 writes 50 ms apart while
every member answers a fragment PUT 300 ms late (EFS_FAULT_DEST_FILE, removed before the fsync()). Each file is left
idle until no new REPORT appears for 2 s (30 s bound), then fsync()ed and closed. One JSON line, per file:
`report-irec` lines (one per REPORT that carried the file's size) up to that quiet and in total; the largest size
claimed 0.5 s after the last write() and at the quiet; and, at the quiet, the chunks the writing mount had uploaded, how
many of those the second mount does not read, and the number of 1 MiB writes with every chunk uploaded and one unread.
A slow file left with chunks not uploaded is also named on stderr: which chunks, whether they are still missing 5 s
later, and the mount's trace lines of the first four.

`report_rounds.py N`: instead `stream` and then N `slow` files, and one JSON line counting the slow files with a chunk
not uploaded, with a whole 1 MiB write uploaded and unread, and not quiet.
Needs `make tests/faults/efsd efs-fuse efs-mgmt` and FUSE.
"""
import json, os, re, shutil, sys, tempfile, time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'tests'))
from k33_daemons import Cluster, Mount, fuse_ok  # noqa: E402

if not fuse_ok():
    sys.exit('NOTRUN: needs FUSE')
work = Path(tempfile.mkdtemp(prefix='efs-k171r-', dir=os.environ.get('TMPDIR')))
env = {key: v for key, v in os.environ.items() if not key.startswith('EFS_FAULT_')}
env.update(EFS_TRANSPORT='tcp')
c = Cluster(work, 'k171r', [1, 2, 3], env)
out = {}
try:
    faults = {i: work / f'fault{i}' for i in (1, 2, 3)}
    for i in (1, 2, 3):
        c.start(i, join=None if i == 1 else 1, extra_env={'EFS_FAULT_DEST_FILE': str(faults[i])})
    for i in (1, 2, 3):
        c.wait_log(i, r'raft-host: formed: 3 members')
    A = Mount(c, 1, 'a', env={**env, 'EFS_DCACHE_TRACE': '1'})
    B = Mount(c, 2, 'b', env=env)
    block = os.urandom(1 << 20)
    chunk = 128 << 10
    rounds = [('stream', 256, 0.0, 0), ('paced', 100, 0.05, 0), ('slow', 40, 0.05, 300)]
    if sys.argv[1:]:
        rounds = rounds[:1] + [(f'slow{n}', 40, 0.05, 300) for n in range(int(sys.argv[1]))]
    for name, writes, pause, slow in rounds:
        for f in faults.values() if slow else ():
            f.write_text(f'slow:{slow} put\n')
        fd = os.open(A.path / name, os.O_WRONLY | os.O_CREAT, 0o644)
        ino = os.fstat(fd).st_ino
        mark, began = len(A.text()), time.monotonic()
        for _ in range(writes):
            assert os.write(fd, block) == len(block)
            time.sleep(pause)
        wrote = time.monotonic() - began
        irec = re.compile(rf'report-irec ino={ino} size=(\d+) ')
        time.sleep(0.5)
        early = [int(s) for s in irec.findall(A.text()[mark:])]
        sizes, still, end = early, 0, time.monotonic() + 30
        while still < 4 and time.monotonic() < end:  # quiet: no new REPORT for 2 s
            time.sleep(0.5)
            now = [int(s) for s in irec.findall(A.text()[mark:])]
            still, sizes = still + 1 if len(now) == len(sizes) else 0, now
        # What this mount had uploaded by then, and which of it another mount cannot read before the fsync().
        landed = {int(i) for i in re.findall(rf'dcache ino={ino} ci=(\d+) put-(?:record|SKIP-old)', A.text()[mark:])}
        with open(B.path / name, 'rb', buffering=0) as other:
            unread = [i for i in sorted(landed)
                      if os.pread(other.fileno(), chunk, i * chunk) != block[i * chunk % len(block):][:chunk]]
        missing = sorted(set(range((writes << 20) // chunk)) - landed)
        if slow and missing:
            def lines(i):
                return [l[11:200] for l in A.text()[mark:].splitlines() if re.search(rf'ino={ino} ci={i}\b', l)]
            print(f'{name}: missing at quiet {missing} whole-unread={len({i // 8 for i in unread if set(range(i // 8 * 8, i // 8 * 8 + 8)) <= landed})} size={max(sizes, default=0)}', file=sys.stderr)
            time.sleep(5)
            later = {int(i) for i in re.findall(rf'dcache ino={ino} ci=(\d+) put-(?:record|SKIP-old)', A.text()[mark:])}
            print(f'{name}: still missing 5 s later {sorted(set(missing) - later)}', file=sys.stderr)
            for i in missing[:4]:
                print(f'{name}: ci={i} trace', *(lines(i) or ['(no line)']), sep='\n  ', file=sys.stderr)
        for f in faults.values() if slow else ():
            f.unlink()
        os.fsync(fd)
        os.close(fd)
        out[name] = dict(writes=writes, write_seconds=round(wrote, 2), full_size=writes << 20,
                         size_at_half_second=max(early, default=0), reports_before_fsync=len(sizes),
                         size_before_fsync=max(sizes, default=0), quiet=still >= 4,
                         chunks=(writes << 20) // chunk, uploaded=len(landed), uploaded_unread=len(unread),
                         whole_writes_unread=len({i // 8 for i in unread if set(range(i // 8 * 8, i // 8 * 8 + 8)) <= landed}),
                         reports_total=len(irec.findall(A.text()[mark:])))
    B.close()
    A.close()
finally:
    c.stop_all()
    shutil.rmtree(work, ignore_errors=True)
slows = [v for k, v in out.items() if k.startswith('slow')]
print(json.dumps(out if not sys.argv[1:] else dict(slow_files=len(slows), with_chunk_missing=sum(v['uploaded'] < v['chunks'] for v in slows), with_whole_write_unread=sum(v['whole_writes_unread'] > 0 for v in slows), not_quiet=sum(not v['quiet'] for v in slows))))
