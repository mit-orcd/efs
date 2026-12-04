#!/usr/bin/env python3
"""Create-then-delete load for the retire_some K count (commit-roots page,
piece 2). Run it in a tree patched by retire_k_patch.py and built.

Usage: TMPDIR=<dir> python3 scripts/evidence/commitroots/retire_k.py FILES [DEADLINE_S [THREADS]]
Three loopback members, one root each under TMPDIR. One client creates
FILES files of 4 KiB (1000 per directory; THREADS creators, default 1,
each taking every THREADS-th directory), then removes the tree with
shutil.rmtree. Every member journals one reclaim record per dead inode, so
FILES / 16384 segments fill per member. Waits until every member's
reclaim_retired equals its reclaim_accepted and its journal has no record
(efs-mgmt gc-status), or DEADLINE_S (default 420) seconds after the delete.
Prints the phase times, gc-status per member at the end, and the
distribution of `commitroots-k:` lines per member (K = segments one
retire_some call retired, among calls that synced or retired), with rj.mu
hold time (median, max) per K. Cleans its work directory on exit.
"""
import os, re, shutil, statistics, sys, tempfile, threading, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'tests'))
from k33_daemons import Cluster, Mount, mgmt  # noqa: E402

files = int(sys.argv[1])
deadline_s = int(sys.argv[2]) if len(sys.argv) > 2 else 420
threads = int(sys.argv[3]) if len(sys.argv) > 3 else 1
work = Path(tempfile.mkdtemp(prefix='efs-commitroots-retire-', dir=os.environ.get('TMPDIR')))
env = {k: v for k, v in os.environ.items() if not k.startswith('EFS_FAULT')}
c = Cluster(work, 'c', [1, 2, 3], env)
block = os.urandom(4096)


def status(i):
    rc, text = mgmt(env, 'gc-status', c.ep(i))
    assert rc == 0, text
    return {k: int(v) for k, v in re.findall(r'(reclaim_accepted|reclaim_retired|journal_records|journal_segments)=(\d+)', text)}


logs = {}
try:
    c.start(1, quota='8G')
    c.start(2, join=1, quota='8G')
    c.start(3, join=1, quota='8G')
    for i in (1, 2, 3):
        c.wait_log(i, r'raft-host: formed: 3 members', timeout=60)
    m = Mount(c, 1, 'mnt')
    top = m.path / 'load'
    t0 = time.monotonic()
    top.mkdir()
    failed = []

    def creator(t):
        try:
            for d in range(t, (files + 999) // 1000, threads):
                sub = top / f'd{d:04d}'
                sub.mkdir()
                for k in range(min(1000, files - d * 1000)):
                    fd = os.open(str(sub / f'f{k:04d}'), os.O_WRONLY | os.O_CREAT, 0o644)
                    os.write(fd, block)
                    os.close(fd)
        except OSError as e:
            failed.append(e)
    ts = [threading.Thread(target=creator, args=(t,)) for t in range(threads)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    assert not failed, failed
    t1 = time.monotonic()
    shutil.rmtree(top)
    t2 = time.monotonic()
    print(f'files={files} threads={threads} create_s={t1 - t0:.1f} delete_s={t2 - t1:.1f}', flush=True)
    done = False
    while time.monotonic() - t2 < deadline_s:
        st = {i: status(i) for i in (1, 2, 3)}
        if all(s.get('reclaim_accepted', 0) >= files and s.get('reclaim_retired') == s.get('reclaim_accepted')
               and s.get('journal_records') == 0 for s in st.values()):
            done = True
            break
        time.sleep(5)
    t3 = time.monotonic()
    for i in (1, 2, 3):
        print(f'n{i} gc-status: {status(i)}')
    print(f'reclaim_s={t3 - t2:.1f} drained={int(done)}', flush=True)
    m.close()
    for i in (1, 2, 3):
        logs[i] = c.last_run(i)
finally:
    c.stop_all()
    shutil.rmtree(work, ignore_errors=True)
total = {}
for i, text in sorted(logs.items()):
    rows = [(int(k), int(h), int(n)) for k, h, n in
            re.findall(r'commitroots-k: segs=(\d+) synced=\d+ held_us=(\d+) sync_us=\d+ noop_before=(\d+)', text)]
    by = {}
    for k, h, _ in rows:
        by.setdefault(k if k < 3 else 3, []).append(h)
        total.setdefault(k if k < 3 else 3, []).append(h)
    noop = sum(n for _, _, n in rows)
    print(f'n{i}: lines={len(rows)} noop_calls_between={noop} ' + ' '.join(
        f'K{"=" if k < 3 else ">="}{k}:{len(v)} (held_us median {statistics.median(v):.0f} max {max(v)})'
        for k, v in sorted(by.items())))
n = sum(len(v) for v in total.values())
retiring = sum(len(v) for k, v in total.items() if k >= 1)
many = sum(len(v) for k, v in total.items() if k >= 2)
print(f'all: lines={n} K=0:{len(total.get(0, []))} K=1:{len(total.get(1, []))} K=2:{len(total.get(2, []))} '
      f'K>=3:{len(total.get(3, []))} retiring_calls={retiring} K>1_of_retiring={many}/{retiring}')
