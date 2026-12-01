#!/usr/bin/env python3
"""report_refusals.py TREE DIR... : K211. Which record refused each publication id that was answered "aborted"?

Each DIR holds member*.log of one append_beside.py run on a tree patched by unit_refusal_hooks.py, made with
EFS_RECEIPT_TRACE=1 K190_KEEP=1 K190_TRACE=DIR. TREE is the unpatched source, to print the refusing line.
For every "aborted" (rc -35) REPORT answer: the unit's transaction, the PREPAREs of it that returned an error (on any
member), the check that refused, and what the transaction holding the intent had prepared. Counted per run, over all
runs, and for each run's longest run of consecutive refused ids on one file.
"""
import collections
import glob
import re
import sys
from pathlib import Path

RECEIPT = re.compile(r' report-receipt id=(\w+)/\S+?:(\d+) ino=(\d+) .*? rc=(-?\d+) ')
START = re.compile(r' k211 unit-start ino=(\d+) seq=(\d+) t=(\w+)')
PREP = re.compile(r' k211 prep t=(\w+) kind=(-?\d+) key=(\d+) ino=(\d+) rc=(-?\d+) why=(\S+) holder=(\w+)')

tree, dirs = Path(sys.argv[1]), sys.argv[2:]
# include/efs/kv_key.h
KINDS = dict((int(v), n.lower()) for n, v in
             re.findall(r'#define\s+EFS_KV_KIND_(\w+)\s+(\d+)', (tree / 'include/efs/kv_key.h').read_text()))
total = collections.Counter()


def source(why):
    if why == '-':
        return 'no check named'
    rel, line = why.rsplit(':', 1)
    rel = rel[rel.index('src/'):] if 'src/' in rel else rel
    return f'{Path(rel).name}:{line} `{(tree / rel).read_text().splitlines()[int(line) - 1].strip()[:70]}`'


for d in dirs:
    receipts, starts, refused, held = [], {}, collections.defaultdict(set), collections.defaultdict(set)
    for f in glob.glob(d + '/member*.log'):
        for line in open(f, errors='replace'):
            if m := PREP.search(line):
                t, kind, key, ino, rc, why, holder = m.groups()
                if int(rc):
                    refused[t].add((int(kind), int(key), int(rc), why, holder))
                else:
                    held[t].add((int(kind), int(key)))
            elif m := START.search(line):
                starts[int(m[1]), int(m[2])] = m[3]
            elif m := RECEIPT.search(line):
                receipts.append((line[:24], m[1], int(m[2]), int(m[3]), int(m[4])))
    receipts.sort()
    own = set(starts.values())

    def name(r):
        kind, key, rc, why, holder = r
        text = f'{KINDS.get(key, key)} PREPARE rc={rc}, {source(why)}'
        if holder.strip('0'):
            had = ', '.join(sorted(f'{KINDS.get(k, k)}/kind{p}' for p, k in held.get(holder, ()))) or 'nothing logged'
            text += f'; intent of {"a publication unit" if holder in own else "another transaction"} that prepared {had}'
        return text

    def reasons(ids):
        out = collections.Counter()
        for ino, seq in ids:
            found = refused.get(starts.get((ino, seq)), ())
            out[' + '.join(sorted({name(r) for r in found})) or 'no refused PREPARE logged'] += 1
        return out

    aborted = [(ino, seq) for _, _, seq, ino, rc in receipts if rc == -35]
    run, best = [], []
    for _, mount, seq, ino, rc in sorted(receipts, key=lambda r: (r[1], r[2], r[0])):
        if rc == -35 and run and (mount, seq - 1, ino) == run[-1]:
            run.append((mount, seq, ino))
        else:
            run = [(mount, seq, ino)] if rc == -35 else []
        if len(run) > len(best):
            best = list(run)
    count = reasons(aborted)
    total.update(count)
    print(f'== {d}: aborted answers {len(aborted)}, longest run of consecutive ids {len(best)}')
    for key, n in reasons((ino, seq) for _, seq, ino in best).most_common():
        print(f'   longest: {n:3}  {key}')
print(f'== all runs: {sum(total.values())} aborted answers')
for key, n in total.most_common():
    print(f'{n:5}  {key}')
