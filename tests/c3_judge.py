"""D166 C3 cells: what must be on each member, computed from the bytes written and the design page's rule
(docs/status/2026-12/c3-fragment-lengths-design-20261224.md, "The rule"). No product function is called for S.
For whole chunks only: a span's L is its end, untrimmed.
Placement is d39_model.place_wide, the Python model of efs_place_fragments.
"""
from collections import Counter
from d39_model import place_wide

CHUNK, STEP = 131072, 4096


def up4k(n):
    return (n + STEP - 1) // STEP * STEP


def stored_slots(image):
    """{slot: S} of one chunk image (bytes, at most 128 KiB; the rest reads as zero). All zero: nothing."""
    L = len(image.rstrip(b'\0'))
    S = up4k(max(L, 1)) if L <= CHUNK // 2 else up4k((L + 1) // 2)
    img = image[:2 * S].ljust(2 * S, b'\0')
    a, b = img[:S], img[S:]
    xor = (int.from_bytes(a, 'big') ^ int.from_bytes(b, 'big')).to_bytes(S, 'big')
    return {i: S for i, s in enumerate((a, b, xor)) if s.strip(b'\0')}


def expected(ino, data, node_ids):
    """Counter of (node, ino, chunk, slot, bytes) for one file written once with `data`."""
    want = Counter()
    for ci in range(up4k(len(data)) // CHUNK + bool(up4k(len(data)) % CHUNK)):
        nodes = place_wide(node_ids, ino, ci)
        for slot, S in stored_slots(data[ci * CHUNK:(ci + 1) * CHUNK]).items():
            want[(nodes[slot], ino, ci, slot, S)] += 1
    return want


def refute(want, got):
    """Empty when the members hold exactly `want`; else one line per difference."""
    return ([f'missing: node {n} ino {i} chunk {c} slot {s} of {b} B (x{k})'
             for (n, i, c, s, b), k in sorted((want - got).items())] +
            [f'not expected: node {n} ino {i} chunk {c} slot {s} of {b} B (x{k})'
             for (n, i, c, s, b), k in sorted((got - want).items())])


def stored(cluster, node_ids, ino):
    """Counter as expected() builds, of the fragment files members 1..n hold for `ino`, and their generations.
    node_ids[i] is the node id of logical member i+1."""
    got, gens = Counter(), {}
    for i, node in enumerate(node_ids, 1):
        for p in (cluster.dir / f'n{i}').resolve().glob('data/exports/**/*'):
            f = p.name.split('.')
            if len(f) != 6 or int(f[1], 16) != ino:
                continue
            try:
                size = p.stat().st_size
            except FileNotFoundError:  # reclaimed while listing
                continue
            key = (node, ino, int(f[2], 16), int(f[3]), size)
            got[key] += 1
            gens.setdefault(key, []).append(f[4])
    return got, gens
