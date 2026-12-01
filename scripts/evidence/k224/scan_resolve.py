#!/usr/bin/env python3
"""scan_resolve.py CHAINS: name the frames of each chain logged by scan_instrument.py (addr2line -i, against the copy of
the binary that logged it, /tmp/efs-k224-bins/<pid>) and print each distinct call chain once."""
import collections, subprocess, sys
chains = sys.argv[1]
cache = {}


def names(binary, off):
    if (binary, off) not in cache:
        # a return address: one byte back is inside the call
        out = subprocess.run(['addr2line', '-e', binary, '-f', '-i', hex(int(off, 16) - 1)], capture_output=True, text=True).stdout.split('\n')
        cache[binary, off] = [(out[i], out[i + 1].split('/')[-1].split(' ')[0]) for i in range(0, len(out) - 1, 2) if out[i] != '??']
    return cache[binary, off]


found = collections.defaultdict(set)
for line in open(chains):
    w = line.split()
    what, test = w[1], w[-2][5:]
    binary = '/tmp/efs-k224-bins/' + w[-1][4:]
    frames = [f for off in w[3:-2] for f in names(binary, off)]
    frames = [f for f in frames if f[0] != 'k224_check']
    found[what, ' < '.join('%s %s' % f for f in frames)].add(test)
for (what, chain), tests in sorted(found.items(), key=lambda x: x[0][1]):
    print(what, '::', chain, '::', ','.join(sorted(tests)))
print(len(found), 'distinct chains')
