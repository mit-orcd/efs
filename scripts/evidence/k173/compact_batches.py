# K173: per idle compaction batch, from one member's log: output segments, source
# segments read, files moved, and the change between the 30 s segment summaries
# around the batch. `python3 -I - LOG.gz END_HH:MM:SS < compact_batches.py`
# (command on docs/status/2026-11/k173-d4-drain-20261126.md). Read only.
# One "packer: compact" line is one output segment. A source leaves the active
# set in the apply that releases its last record, so with nothing else creating
# segments (the load has ended) sources retired = outputs - change of active.
import gzip, re, sys

log, end = sys.argv[1], sys.argv[2]
outs, sums = [], []
for line in gzip.open(log, 'rt', errors='replace'):
    at = line[:19]
    m = re.search(r' packer: compact group=2 sources=(\d+) moved=(\d+)/', line)
    if m:
        outs.append((at, int(m[1]), int(m[2])))
    m = re.search(r' packer: segments group=2 active=(\d+) total_kib=(\d+) live_kib=(\d+) dead_kib=(\d+) '
                  r'holes=(\d+) small=(\d+) ', line)
    if m:
        sums.append((at, *map(int, m.groups())))


def secs(at):
    return int(at[11:13]) * 3600 + int(at[14:16]) * 60 + int(at[17:19])


batches = []
for at, src, moved in outs:
    if at[11:19] > end:
        break
    if not batches or secs(at) - secs(batches[-1][-1][0]) > 20:
        batches.append([])
    batches[-1].append((at, src, moved))
# pending_kib: records neither live nor dead (total - live - dead), after the batch.
print('batch start outputs sources_read files retired d_holed+small d_active d_dead_kib d_total_kib d_live_kib '
      'd_pending_kib pending_kib')
tot = [0] * 10
for k, b in enumerate(batches):
    before = [s for s in sums if s[0] < b[0][0]][-1]
    nxt = batches[k + 1][0][0] if k + 1 < len(batches) else None
    after = [s for s in sums if s[0] > b[-1][0] and (nxt is None or s[0] < nxt)]
    if not after or (nxt is None and after[0][0][11:19] > end):
        print(k + 1, b[0][0][11:19], len(b), '(no summary after it inside the drain)')
        continue
    a = after[-1] if nxt else after[0]
    d = [a[i] - before[i] for i in range(1, 7)]  # active total live dead holes small
    row = [len(b), sum(x[1] for x in b), sum(x[2] for x in b), len(b) - d[0], d[4] + d[5], d[0], d[3], d[1], d[2],
           d[1] - d[2] - d[3]]
    tot = [x + y for x, y in zip(tot, row)]
    print(k + 1, b[0][0][11:19], *row, a[2] - a[3] - a[4])
print('sum', len(batches), *tot)
