#!/usr/bin/env python3
"""windows-report.py GATEDIR...: what the disk and the CPU did while each wrapped
unit command of a gate-sampled.sh gate ran, and which pooled cases were sampled
writing. The case list is partial: a process that lives under the 2 s sampling
period is missed, and a parent's counter includes the children it has reaped, so
processes outside a case directory (the runner among them) are left out."""
import datetime, sys

for g in sys.argv[1:]:
    disk, at = [], None  # (epoch, md0 write kB/s, md0 write await ms)
    for line in open(g + '/iostat.txt'):
        f = line.split()
        if f and f[0][:2] == '20' and 'T' in f[0]:
            at = datetime.datetime.strptime(f[0], '%Y-%m-%dT%H:%M:%S%z').timestamp()
        elif f and f[0] == 'md0' and at:
            disk.append((at, float(f[8]), float(f[11])))
    load = [(float(f[0]), float(f[3])) for f in (l.split('\t') for l in open(g + '/mem.tsv'))]
    writes = [l.rstrip('\n').split('\t') for l in open(g + '/writers.tsv')]
    print('== ' + g)
    for line in open(g + '/windows.txt'):
        f = line.split()
        s, wall = float(f[0]), float(f[3])
        name = ' '.join(f[1:])
        name = name[name.index(' test_') + 1:]
        # a sample covers the 2 s before its stamp
        d = [x for x in disk if s < x[0] < s + wall + 2]
        n = [x[1] for x in load if s <= x[0] <= s + wall]
        by = {}
        for w in writes:
            if len(w) >= 5 and w[3].startswith('case-') and s - 3 < float(w[0]) < s + wall + 2:
                key = '%s %s' % (w[3], w[4].split('/')[-1].split(' ')[0])
                by[key] = by.get(key, 0) + int(w[2])
        top = sorted(by.items(), key=lambda kv: -kv[1])[:4]
        print('%s: wall %.2f user %s sys %s | md0 write MB %.0f await mean %.2f max %.2f ms | load %.1f | sampled case writers MB (partial): %s' % (
            name, wall, f[4], f[5], sum(x[1] for x in d) * 2 / 1024,
            sum(x[2] for x in d) / len(d) if d else 0, max([x[2] for x in d] or [0]),
            sum(n) / len(n) if n else 0, ', '.join('%s %d' % (k, v >> 20) for k, v in top)))
    # the two members of the mirror, over the whole gate: samples with a slow write
    slow = {}
    for line in open(g + '/iostat.txt'):
        f = line.split()
        if f and f[0] in ('sda', 'sdb'):
            s = slow.setdefault(f[0], [0, 0, 0.0])
            ms = float(f[11])
            s[0] += 1
            s[1] += ms > 2
            s[2] = max(s[2], ms)
    print('whole gate, 2 s samples with write await over 2 ms: ' +
          ', '.join('%s %d of %d (max %.1f ms)' % (d, s[1], s[0], s[2]) for d, s in sorted(slow.items())))
