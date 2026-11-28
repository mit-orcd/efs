#!/usr/bin/env python3
"""Classify every ThreadSanitizer report of the k171_append_identity harness: is it explained by an unmodelled unlock
inside the turn wait?  usage: tsan_class.py REPORT..."""
import re, sys, collections
reports = []
for f in sys.argv[1:]:
    for r in re.split(r'^==================\n', open(f).read(), flags=re.M):
        if r.startswith('WARNING: ThreadSanitizer'):
            reports.append((f.rsplit('.', 1)[1], r))
opid_ids = {}
for pid, r in reports:
    m = re.search(r"Mutex (M\d+) \(0x[0-9a-f]+\) created at:(?:\n    #\d.*)*?\n    #1 opid_", r)
    if m:
        opid_ids.setdefault(pid, set()).add(m.group(1))
for pid, r in reports:
    if "global 'opid_mu'" in r:
        opid_ids.setdefault(pid, set()).update(re.findall(r'Mutex (M\d+) ', r))
waiters = collections.defaultdict(set)  # thread names seen inside real_turn_wait, per file
for pid, r in reports:
    for blk in r.split('\n\n'):
        h = re.search(r'(?:by|of size \d+ at \S+ by) (main thread|thread T\d+)', blk)
        if h and 'real_turn_wait' in blk:
            waiters[pid].add(h.group(1))
cnt = collections.Counter(); other = []
for pid, r in reports:
    kind = re.match(r'WARNING: ThreadSanitizer: (.*?) \(pid', r).group(1)
    blocks = [b for b in r.split('\n\n') if re.match(r'(?:WARNING[^\n]*\n)?  (?:Previous )?(?:[Aa]tomic )?(?:[Rr]ead|[Ww]rite) of size', b)]
    if kind == 'data race':
        held = [set(re.findall(r'(M\d+)', (re.search(r'\(mutexes: ([^)]*)\)', b) or [None, ''])[1])) for b in blocks]
        both = len(held) == 2 and all(h & opid_ids.get(pid, set()) for h in held)
        wait = ['real_turn_wait' in b for b in blocks]
        key = ('data race, both sides hold opid_mu' if both else 'data race, other')
        key += ', a side or its history in the turn wait' if any(wait) else ''
    else:
        key = kind + (', global opid_mu' if "global 'opid_mu'" in r else ', other mutex')
        both = "global 'opid_mu'" in r
    cnt[key] += 1
    if not both:
        other.append((pid, r))
print('files', len({p for p, _ in reports}), 'reports', len(reports), 'opid_mu ids', {p: sorted(v) for p, v in opid_ids.items()})
for k, v in sorted(cnt.items()):
    print(f'{v:3d}  {k}')
print('turn-wait threads per file', {p: sorted(v) for p, v in waiters.items()})
print('NOT explained by a common opid_mu:', len(other))
for pid, r in other:
    print('--- file', pid); print(r)
