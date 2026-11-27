#!/usr/bin/env python3
"""The most frequent waiting stacks of an observed K175 run. usage: stacks.py EFSD CAPTURE...
EFSD is the binary the run used (the observed tree's tests/faults/efsd). For each kind (scan, wr, rd) prints how many
k175-bt lines there are and the two most frequent stacks, frames resolved with addr2line."""
import collections
import re
import subprocess
import sys

binary, seen = sys.argv[1], collections.defaultdict(collections.Counter)
for path in sys.argv[2:]:
    for line in open(path, errors='replace'):
        m = re.search(r' k175-bt kind=(\w+) (.*)', line)
        if m:
            frames = tuple(re.findall(r'efsd\(\) \[(0x[0-9a-f]+)\]', m[2]))  # the binary is not position-independent
            assert frames, line
            seen[m[1]][frames] += 1
for kind, stacks in sorted(seen.items()):
    print(f'## {kind}: {sum(stacks.values())} stacks, {len(stacks)} distinct')
    for frames, n in stacks.most_common(2):
        # a return address points after its call: look up the byte before it
        out = subprocess.run(['addr2line', '-f', '-i', '-s', '-e', binary] + [hex(int(a, 16) - 1) for a in frames],
                             capture_output=True, text=True, check=True).stdout.split('\n')
        print(f'  {n}x: ' + ' < '.join(f'{fn} ({loc})' for fn, loc in zip(out[0::2], out[1::2]) if fn and fn != '??'))
