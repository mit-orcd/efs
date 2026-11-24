#!/usr/bin/env python3
"""K150: every place that builds the key of a receipt window (OPID, WAIT_WINDOW, LEASE_EDGE) is listed in
tests/k150_window_sites.tsv with how it treats the acknowledgement floor. A new site changes the count and
fails here until its floor treatment is decided and written down. Not a proof of coverage: the replay
tests in tests/test_session.c and tests/test_txn.c execute the readers."""
import hashlib, os, re, sys
root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# Key builders and kinds, the three window readers' helpers, and every caller of the shared probes. The
# digest covers the text of the matching lines, so a swap inside a listed file changes it as well.
pat = re.compile(r'efs_kv_key_opid\(|efs_kv_key_wait_window\(|EFS_KV_KIND_OPID\b|EFS_KV_KIND_WAIT_WINDOW\b|'
                 r'EFS_KV_KIND_LEASE_EDGE\b|\bopid_get\(|\bedge_window_key\(|efs_meta_apply_opid_probe(_wait)?\(')
listed = {}
for line in open(os.path.join(root, 'tests/k150_window_sites.tsv')):
    if line.startswith('#') or not line.strip():
        continue
    f = line.rstrip('\n').split('\t')
    assert len(f) == 4 and f[3], 'row needs file, count, digest, treatment: %r' % line
    listed[f[0]] = (int(f[1]), f[2])
found = {}
for top in ('src', 'include'):
  for d, _, files in os.walk(os.path.join(root, top)):
    for n in files:
        if not n.endswith(('.c', '.h')):
            continue
        p = os.path.join(d, n)
        rel = os.path.relpath(p, root)
        if rel == 'src/kv/kv_key.c':
            continue
        lines = [l.strip() for l in open(p, errors='replace') if pat.search(l)]
        if lines:
            found[rel] = (len(lines), hashlib.sha256('\n'.join(lines).encode()).hexdigest()[:12])
bad = [(f, found.get(f), listed.get(f)) for f in sorted(set(found) | set(listed)) if found.get(f) != listed.get(f)]
if bad:
    for f, a, b in bad:
        print('K150 window site mismatch: %s source=%s listed=%s' % (f, a, b))
    sys.exit(1)
# Every buffer that holds a session local row (28 bytes) in session.c is filled by local_pack alone.
ss = open(os.path.join(root, 'src/meta/session.c')).read()
for name in set(re.findall(r'\b(\w+)\[EFS_SESS_LOCAL_VAL\]', ss)):
    if name != 'out' and ('local_pack(%s,' % name) not in ss:
        print('K150: session.c buffer %s of EFS_SESS_LOCAL_VAL is not filled by local_pack' % name)
        sys.exit(1)
lp = ss[ss.index('static void local_pack('):]
lp = lp[:lp.index('\n}\n')]
if ss.count('efs_store_be32(') < lp.count('efs_store_be32(') or 'efs_store_be32(out' not in lp.replace(' ', ''):
    print('K150: local_pack no longer writes the row'); sys.exit(1)
print('k150 reader guard: %d files, %d sites listed PASS' % (len(listed), sum(v[0] for v in listed.values())))
