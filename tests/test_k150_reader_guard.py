#!/usr/bin/env python3
"""K150: every place that builds the key of a receipt window (OPID, WAIT_WINDOW, LEASE_EDGE) is listed in
tests/k150_window_sites.tsv with how it treats the acknowledgement floor. A new site changes the count and
fails here until its floor treatment is decided and written down. Not a proof of coverage: the replay
tests in tests/test_session.c and tests/test_txn.c execute the readers."""
import os, re, sys
root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
pat = re.compile(r'efs_kv_key_opid\(|efs_kv_key_wait_window\(|EFS_KV_KIND_OPID\b|EFS_KV_KIND_WAIT_WINDOW\b|EFS_KV_KIND_LEASE_EDGE\b')
listed = {}
for line in open(os.path.join(root, 'tests/k150_window_sites.tsv')):
    if line.startswith('#') or not line.strip():
        continue
    f = line.rstrip('\n').split('\t')
    assert len(f) == 3 and f[2], 'row needs file, count, treatment: %r' % line
    listed[f[0]] = int(f[1])
found = {}
for d, _, files in os.walk(os.path.join(root, 'src')):
    for n in files:
        if not n.endswith('.c'):
            continue
        p = os.path.join(d, n)
        rel = os.path.relpath(p, root)
        if rel == 'src/kv/kv_key.c':
            continue
        c = sum(1 for l in open(p, errors='replace') if pat.search(l))
        if c:
            found[rel] = c
bad = [(f, found.get(f), listed.get(f)) for f in sorted(set(found) | set(listed)) if found.get(f) != listed.get(f)]
if bad:
    for f, a, b in bad:
        print('K150 window site mismatch: %s source=%s listed=%s' % (f, a, b))
    sys.exit(1)
print('k150 reader guard: %d files, %d sites listed PASS' % (len(listed), sum(listed.values())))
