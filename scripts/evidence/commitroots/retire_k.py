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
hold time (median, max) per K. In a tree also patched by
accept_count_patch.py it prints, per member, the acceptance counters from
the delete start to the drained journal (CLOCK_MONOTONIC, the same clock as
time.monotonic on Linux): calls, overlapping calls, items, append sync time,
segment opens and their time, fence time, retired segments and their I/O
time, rj.mu wait per caller, and the shares of the delete phase's wall time.
The reclaim lag is the time from the end of the delete (the last unlink or
rmdir returned) to every member's journal being empty, polled every 0.5 s.
Cleans its work directory on exit.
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
    t2 = time.monotonic()  # the last unlink()/rmdir() returned
    print(f'files={files} threads={threads} create_s={t1 - t0:.1f} delete_s={t2 - t1:.1f}', flush=True)
    done = False
    while time.monotonic() - t2 < deadline_s:
        st = {i: status(i) for i in (1, 2, 3)}
        if all(s.get('reclaim_accepted', 0) >= files and s.get('reclaim_retired') == s.get('reclaim_accepted')
               and s.get('journal_records') == 0 for s in st.values()):
            done = True
            break
        time.sleep(0.5)
    t3 = time.monotonic()
    for i in (1, 2, 3):
        print(f'n{i} gc-status: {status(i)}')
    print(f'reclaim_lag_s={t3 - t2:.1f} drained={int(done)} (polled every 0.5 s)', flush=True)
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

# Acceptance counters (accept_count_patch.py), delete start to drained.
keys = ('accepts overlap items fsync_us opens open_us fence_us retire_segs retire_io_us wait_accept_us '
        'wait_deleter_us wait_undeleted_us wait_other_us').split()
wall_us = (t2 - t1) * 1e6
for i, text in sorted(logs.items()):
    snaps = [dict(zip(['t_us'] + keys, map(int, m))) for m in re.findall(
        r'commitroots-acc-total: t_us=(\d+) ' + ' '.join(k + r'=(\d+)' for k in keys), text)]
    if not snaps:
        continue
    base = max((x for x in snaps if x['t_us'] <= t1 * 1e6), key=lambda x: x['t_us'], default={k: 0 for k in keys})
    end = min((x for x in snaps if x['t_us'] >= t3 * 1e6), key=lambda x: x['t_us'], default=snaps[-1])
    d = {k: end[k] - base[k] for k in keys}
    calls = [tuple(map(int, m)) for m in re.findall(
        r'commitroots-acc: items=(\d+) segs=\d+ fsync_us=(\d+) opens=\d+ open_us=\d+ fence_us=(\d+) overlap=\d', text)]
    waits = d['wait_accept_us'] + d['wait_deleter_us'] + d['wait_undeleted_us']
    print(f'n{i} acc: calls={d["accepts"]} overlapping={d["overlap"]} items={d["items"]} '
          f'items_per_call_median={statistics.median(c[0] for c in calls) if calls else 0:.0f} '
          f'append_sync_ms={d["fsync_us"] / 1e3:.0f} ({100 * d["fsync_us"] / wall_us:.2f}% of delete wall) '
          f'per_call_median_us={statistics.median(c[1] for c in calls) if calls else 0:.0f} '
          f'opens={d["opens"]} open_ms={d["open_us"] / 1e3:.0f} fence_ms={d["fence_us"] / 1e3:.0f} '
          f'retired_segs={d["retire_segs"]} retire_io_ms={d["retire_io_us"] / 1e3:.0f} '
          f'wait_ms accept={d["wait_accept_us"] / 1e3:.0f} deleter={d["wait_deleter_us"] / 1e3:.0f} '
          f'undeleted={d["wait_undeleted_us"] / 1e3:.0f} other={d["wait_other_us"] / 1e3:.0f} '
          f'waits_vs_delete_wall={100 * waits / wall_us:.2f}%')
print(f'delete_wall_s={wall_us / 1e6:.1f}')
