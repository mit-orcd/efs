#!/usr/bin/env python3
"""K211: join the logs of one stuck run of append_beside.py on a tree patched by trace_hooks.py and hooks.py.

join.py DIR (a K190_TRACE directory: member1..3.log, mountA/B.log). The stuck file is the one of the last reservation
opened. Prints that reservation; the chunks and size claims whose committed stage could not be applied; from the
reservation on, the refusals that name its bound, the chunk lookups refused for a staged chunk and what ended the
state; and the mounts' failed flushes. A DIR with no such stage (another failure) prints an empty chunk list.
"""
import collections
import re
import sys

d = sys.argv[1]
lines = []
for name in ('member1', 'member2', 'member3', 'mountA', 'mountB'):
    for n, x in enumerate(open(f'{d}/{name}.log', errors='replace')):
        lines.append((x[:24], name, n, x[25:].rstrip()))
lines.sort()  # time stamp first: one host, one clock


def num(key, text):
    return int(re.search(rf'\b{key}=(\d+)', text).group(1))


opened = [x for x in lines if x[3].startswith('k211 rsv-open')]
when, _, _, last = opened[-1]
ino, off, bound = num('ino', last), num('off', last), num('watermark', last)
mine = [x for x in lines if re.search(rf'\bino={ino}\b', x[3])]
after = [x for x in mine if x[0] >= when]
print(f'ino {ino}; last reservation {when}: [{off}, {bound}), in chunk {off // 131072}')
stuck = [x[3] for x in after if x[3].startswith('k190busy stage-commit')]
print('committed stages that could not be applied: chunks', sorted({num('ci', s) for s in stuck}),
      'claims', sorted({num('size', s) for s in stuck}), 'refusals', len(stuck))
count, first, final = collections.Counter(), {}, {}
for t, who, _, s in after:
    g = re.match(r'k190busy (open-append|append-bar)', s)
    if g and re.search(rf'(watermark|bar)={bound}\b', s):
        key = f'refused by the reservation bound {bound} ({g.group(1)})'
    elif s.startswith(('k211 gc-staged', 'k211 gc-reply', 'k211 base-fail', 'k211 put-fail')):
        key = who[:6] + ' ' + re.sub(r' ino=\d+| t=[\d.]+', '', s)
    elif s.startswith(('k211 rsv-', 'k211 close-', 'k211 stage-applied', 'dcache-flush-fail', 'report-sync-fail')):
        key = who[:6] + ' ' + re.sub(r' ino=\d+| t=[\d.]+| ci=\d+| size=\d+| total_ms=.*', '', s)
    else:
        continue
    count[key] += 1
    first.setdefault(key, t)
    final[key] = t
for key in sorted(count, key=lambda k: first[k]):
    print(f'  {count[key]:6} {first[key][11:]} .. {final[key][11:]}  {key}')
