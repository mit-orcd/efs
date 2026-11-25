#!/usr/bin/env python3
"""K167: read the member logs (n1..n3.log) and the writer mount log (mntB.log) of one scripts/evidence/k126/rename_open.py run
on a tree patched by trace_patch.py, and print one JSON line:
  opens: every open of a victim inode, counted before / after the successful pin of its rename, by result (rc0, rc-116 = ESTALE);
  eio_inodes: inodes whose writer flush ended in `dcache-inode-gone` (R2GONE), and for each the lease-held value the rename read
  before its pin (R2XPUT) and whether a lease OPEN edge landed between that read and the pin (R2LEASE flags 1 on the leader n3);
  merge_base: the rc of the flush's GETCHUNKS (R2MB) and of the pipeline steal (R2PIPE).
usage: analyze.py RUN_DIR   (the directory holding n1.log n2.log n3.log mntB.log)"""
import collections, glob, json, re, sys

d = sys.argv[1]


def kv(l):
    return dict(re.findall(r'(\w+)=(-?\w+)', l))


gone, ops, pend, mb, pipe = {}, collections.defaultdict(list), collections.defaultdict(list), collections.Counter(), collections.Counter()
for l in open(d + '/mntB.log', errors='replace'):
    k = kv(l)
    if 'R2GONE' in l:
        gone[k['ino']] = int(k['t'])
    elif 'R2OPENEND' in l:
        s = pend[k['ino']].pop(0) if pend[k['ino']] else None
        ops[k['ino']].append((s, int(k['t']), int(k['rc'])))
    elif 'R2OPEN ' in l:
        pend[k['ino']].append(int(k['t']))
    elif 'R2MB' in l:
        mb[int(k['rc'])] += 1
    elif 'R2PIPE' in l:
        pipe[int(k['rc'])] += 1
xput, pin, lease = collections.defaultdict(list), {}, collections.defaultdict(list)
for f in sorted(glob.glob(d + '/n3.log')):  # the leader of the inode's group applied the rename and the lease edges
    for l in open(f, errors='replace'):
        k = kv(l)
        if 'R2XPUT' in l:
            xput[k['ino']].append((int(k['t']), int(k['held'])))
        elif 'R1REN pin' in l and int(k['rc']) == 0:
            pin[k['ino']] = int(k['t'])
        elif 'R2LEASE' in l and int(k['verdict']) == 0:
            lease[k['ino']].append((int(k['t']), int(k['flags'])))
opens = collections.Counter()
for i, pt in pin.items():
    for s, e, rc in ops.get(i, []):
        if s is not None:
            opens['%s/rc%d' % ('before_pin' if s < pt else 'after_pin', rc)] += 1
cls = collections.Counter()
for i in gone:
    if i not in pin:
        cls['no successful pin seen'] += 1
        continue
    xs = [x for x in xput[i] if x[0] <= pin[i]]
    tx, h = xs[-1] if xs else (None, None)
    between = [t for t, f in lease[i] if f & 1 and tx and tx < t <= pin[i]]
    cls['held=%s at the read; %s' % (h, 'OPEN edge between the read and the pin' if between else 'no OPEN edge between')] += 1
print(json.dumps(dict(victims=len(pin), opens=dict(opens), eio_inodes=len(gone), eio_classes=dict(cls),
                      merge_base_rc=dict(mb), pipeline_steal_rc=dict(pipe))))
