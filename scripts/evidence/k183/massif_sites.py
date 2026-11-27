#!/usr/bin/env python3
"""Heap bytes by allocation call chain across massif detailed snapshots.

    massif_sites.py [--frames N] [--top N] SNAPSHOT_FILE...

Files are massif outputs (vgdb `detailed_snapshot` files, in time order, or one
massif.out). A site is the first N frames from the allocator outwards. Prints
one column per detailed snapshot, in KiB, sorted by growth first -> last."""
import collections, re, sys


def snapshots(path, frames):
    """[(time, total bytes, {chain: bytes})] for each detailed snapshot."""
    out, t, chain, sites, total = [], 0, [], None, 0
    for line in open(path):
        if line.startswith('#') or line.startswith('snapshot='):
            if sites is not None:
                out.append((t, total, sites))
                sites = None
        elif line.startswith('time='):
            t = int(line[5:])
        elif line.startswith('mem_heap_B='):
            total = int(line.split('=')[1])
        elif line.startswith(('heap_tree=detailed', 'heap_tree=peak')):
            sites, chain = collections.Counter(), []
        elif sites is not None:
            m = re.match(r'( *)n(\d+): (\d+) (.*)', line)
            if not m:
                continue
            depth, children, size, what = len(m[1]), int(m[2]), int(m[3]), m[4]
            del chain[max(depth - 1, 0):]
            if depth:
                chain.append(re.sub(r'^0x[0-9A-Fa-f]+: ', '', what))
            if depth and not children:
                sites[' <- '.join(chain[:frames])] += size
    if sites is not None:
        out.append((t, total, sites))
    return out


def self_test():
    import tempfile
    text = ('snapshot=0\ntime=5\nmem_heap_B=30\nheap_tree=detailed\nn2: 30 (heap allocation functions)\n'
            ' n2: 25 0x1: a (x.c:1)\n  n0: 20 0x2: b (x.c:2)\n  n0: 5 0x3: c (x.c:3)\n n0: 5 in 1 place, below\n')
    with tempfile.NamedTemporaryFile('w+') as f:
        f.write(text)
        f.flush()
        (t, total, sites), = snapshots(f.name, 2)
    assert (t, total) == (5, 30)
    assert sites == {'a (x.c:1) <- b (x.c:2)': 20, 'a (x.c:1) <- c (x.c:3)': 5, 'in 1 place, below': 5}, sites


def main(argv):
    self_test()
    frames, top = 4, 30
    while argv and argv[0].startswith('--'):
        if argv[0] == '--frames':
            frames = int(argv[1])
        else:
            assert argv[0] == '--top', argv[0]
            top = int(argv[1])
        argv = argv[2:]
    got = [s for path in argv for s in snapshots(path, frames)]
    assert got, 'no detailed snapshot'
    print('snapshot time (ms): ' + ' '.join(str(t) for t, _, _ in got))
    print('total KiB:          ' + ' '.join(f'{n / 1024:.0f}' for _, n, _ in got))
    first, last = got[0][2], got[-1][2]
    keys = sorted(set().union(*[s for _, _, s in got]), key=lambda k: first[k] - last[k])
    for k in keys[:top]:
        print(f'\n+{(last[k] - first[k]) / 1024:.0f} KiB  ' + ' '.join(f'{s[k] / 1024:.0f}' for _, _, s in got))
        print('  ' + k)


if __name__ == '__main__':
    main(sys.argv[1:])
