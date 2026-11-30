#!/usr/bin/env python3
"""K208 rerun, diagnosis after the criterion runs: K209's census with the decision of the RESOLVE a restage followed.
order.py counts a chunk stage written again after any RESOLVE; a new attempt after an abort writes its stage again by
design, so this splits the counts into after-commit (K209's precursor) and after-abort.

    K209_ORDER=census_split.py K209_ORDER_BASE=/path/order.py [K209_KEEP=DIR] census_run.py ...
    (or: census_split.py RAFT_LOG)      K209_KEEP copies each raft.log read into DIR for order.py RAFT_LOG TXID INODE
"""
import collections, contextlib, importlib.util, io, os, shutil, sys, tempfile

spec = importlib.util.spec_from_file_location('order', os.environ['K209_ORDER_BASE'])
o = importlib.util.module_from_spec(spec)
spec.loader.exec_module(o)

log = o.entries(sys.argv[1])
with contextlib.redirect_stdout(io.StringIO()) as base:
    o.census(log)
decided, again, seen, n = {}, collections.defaultdict(dict), set(), collections.Counter()
flagged = []
for (group, index), entry in sorted(log.items()):
    for c in o.commands(entry):
        if c[0] == o.PREPARE and c[1] == o.PUBLISH:
            tx, _, shard, key, _ = o.prepare(c)
            seen.add(tx)
            if key[2] != o.INODE and (group, tx, shard) in decided:
                again[group, tx][shard] = decided[group, tx, shard]
                n['restaged after ' + decided[group, tx, shard]] += 1
        elif c[0] == o.RESOLVE and c[1:17] in seen:
            shard = int.from_bytes(c[17:21], 'big')
            decided[group, c[1:17], shard] = {1: 'commit', 2: 'abort'}.get(c[21], f'decision {c[21]}')
            again[group, c[1:17]].pop(shard, None)
        elif c[0] == o.RETIRE and again.get((group, c[1:17])):
            kind = 'commit' if 'commit' in again[group, c[1:17]].values() else 'abort'
            n['retired after ' + kind] += 1
            if kind == 'commit' and len(flagged) < 3:
                flagged.append(c[1:17].hex())
keep = os.environ.get('K209_KEEP')
if keep:
    fd, to = tempfile.mkstemp(prefix='raft-', suffix='.log', dir=keep)
    os.close(fd)
    shutil.copyfile(sys.argv[1], to)
line = next(x for x in base.getvalue().splitlines() if x.startswith('census:'))
print(f'{line} | split: ' + ', '.join(f'{k} {v}' for k, v in sorted(n.items())) +
      (f' | after-commit txids {flagged}' if flagged else '') + (f' | raft {to}' if keep else ''))
