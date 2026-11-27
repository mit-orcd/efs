#!/usr/bin/env python3
"""Which threads hold up a full-grant window of tests/test_ao_readdir_live.py.

usage: window_stacks.py CAPTURE STACKS
CAPTURE as for stall_windows.py. STACKS is repeated eu-stack output of the members, each sample headed
"== <UTC time> pid <pid> <command line ending in .../n<k> ...>" (the sampler is on the AO page).
For every member: samples taken inside a window (10 ms clear of both edges), and in how many of them
  pump    a thread under efs_kv_lsm_apply_end waits for an rwlock write lock,
  reader  a thread under red_cb (inside a KV scan) sleeps in host_read_index_admitted,
  both    the two at once,
  queued  another thread waits for an rwlock read lock under lsm_get or lsm_scan_prefix.
"""
import datetime
import re
import sys

capture, stacks = sys.argv[1:3]


def at(text):
    return datetime.datetime.fromisoformat(text + '+00:00').timestamp()


waits = []
for line in open(capture, errors='replace'):
    m = re.search(r':(20\d\d-\S+?)Z .*(?:apply|read)-sleep us=(\d+)', line)
    if m and int(m[2]) >= 380000:
        waits.append((at(m[1]) - int(m[2]) / 1e6, at(m[1])))
windows = []
for a, b in sorted(waits):
    if windows and a <= windows[-1][1]:
        windows[-1][1] = max(windows[-1][1], b)
    else:
        windows.append([a, b])
tally, hit = {}, set()
for sample in re.split(r'^== ', open(stacks, errors='replace').read(), flags=re.M)[1:]:
    head, _, body = sample.partition('\n')
    t = at(head.split()[0])
    inside = [i for i, (a, b) in enumerate(windows) if a + 0.01 < t < b - 0.01]
    if not inside:
        continue
    member = re.search(r'/(n\d)\b', head)
    threads = [set(f.split('@')[0] for f in re.findall(r'^#\d+\s+0x\w+ (\S+)', th, flags=re.M))
               for th in re.split(r'^TID \d+:\n', body, flags=re.M)[1:]]
    pump = any({'efs_kv_lsm_apply_end', 'pthread_rwlock_wrlock'} <= f for f in threads)
    reader = any({'red_cb', 'host_read_index_admitted.constprop.0', 'host_waiter_sleep'} <= f for f in threads)
    queued = any('pthread_rwlock_rdlock' in f and f & {'lsm_get', 'lsm_scan_prefix'} for f in threads)
    row = tally.setdefault(member[1] if member else '?', [0, 0, 0, 0, 0])
    for k, v in enumerate((1, pump, reader, pump and reader, queued)):
        row[k] += bool(v)
    if pump and reader:
        hit.update(inside)
for member, row in sorted(tally.items()):
    print(member, 'samples_inside %d pump %d reader %d both %d queued %d' % tuple(row))
print('windows', len(windows), 'with_a_both_sample', len(hit))
