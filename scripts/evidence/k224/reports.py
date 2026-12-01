#!/usr/bin/env python3
"""python3 reports.py <mount log or sanitizer log> ...

Groups the AddressSanitizer and ThreadSanitizer reports in witness.py's logs by their stacks: for each side of a report
the first source line and the first client entry points above it; counts identical reports. Files without a report are
named."""
import collections, re, sys

kinds, total = collections.Counter(), 0
for path in sys.argv[1:]:
    text = open(path, errors='replace').read()
    found = re.split(r'ERROR: AddressSanitizer: |WARNING: ThreadSanitizer: ', text)[1:]
    if not found:
        print('no report: %s' % path)
    for rep in found:
        total += 1
        sides = []
        for part in rep.split('\n\n')[:2]:  # the two accesses; for ASan the use and the free
            frames = re.findall(r'#\d+ (?:0x\S+ in )?(\S+) \S*?src/\S+?:(\d+)', part)
            if frames:
                entry = [f for f, _ in frames if f.startswith(('efs_client_', 'adopt_', 'efs_fuse_'))][:2]
                sides.append('%s:%s  [%s]' % (frames[0][0], frames[0][1], ' < '.join(entry)))
        kinds[(rep.split()[0] + (' race' if rep.startswith('data') else ''), tuple(sides))] += 1
print('reports: %d' % total)
for (kind, sides), n in kinds.most_common():
    print(n, kind)
    for side in sides:
        print('    ' + side)
