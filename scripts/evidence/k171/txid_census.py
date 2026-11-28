#!/usr/bin/env python3
"""K171: did two transactions of a member share one node-issued transaction id?

  python3 scripts/evidence/k171/txid_census.py <member>/mdraft/log/raft.log [--show HEXPREFIX]

Reads the PREPARE commands (alone or inside a TXN_BATCH) of every group in one raft.log. An id is
node-issued when bit 63 of its second word is set (fill_txid: CLOCK_REALTIME ns, node, boot^salt).
It counts as shared when its PREPAREs name two participant sets, or the append cursors of two inodes.
A prune page is one id's eight reservation records of one inode. --show lists one id's commands.
"""
import collections, struct, sys

PREPARE, DECIDE, RESOLVE, BATCH = 5, 6, 7, 88
INODE, CURSOR, RSV = 2, 17, 18


def entries(path):
    """{(group, index): command}; a later record of an index replaces the earlier one."""
    data = open(path, 'rb').read()
    assert data[:4] == b'RFL1', f'{path}: not a raft log this script knows'
    out, o = {}, 8
    while o + 8 <= len(data):
        n = struct.unpack('>I', data[o + 4:o + 8])[0]
        if n < 5 or o + 8 + n > len(data): break
        p = data[o + 8:o + 8 + n]; o += 8 + n
        if p[0] != 2: continue
        group, index, _term, clen = struct.unpack('>IQQI', p[1:25])
        out[group, index] = p[25:25 + clen]
    return out


def commands(entry):
    if entry[:1] == bytes([BATCH]):
        at = 4
        for _ in range(struct.unpack('>H', entry[2:4])[0]):
            n = struct.unpack('>H', entry[at:at + 2])[0]; yield entry[at + 2:at + 2 + n]; at += 2 + n
    elif entry: yield entry


def prepare(c):
    """(txid, participant shards, key shard, key kind, inode)"""
    n = c[18]; off = 19 + 4 * n; klen = struct.unpack('>H', c[off:off + 2])[0]; key = c[off + 2:off + 2 + klen]
    return c[2:18], struct.unpack('>%dI' % n, c[19:off]), struct.unpack('>H', key[:2])[0], key[2], int.from_bytes(key[3:11], 'big')


def main():
    log = entries(sys.argv[1])
    show = bytes.fromhex(sys.argv[3]) if sys.argv[2:3] == ['--show'] else None
    parts, records, cursors, rsv = (collections.defaultdict(set), collections.Counter(),
                                    collections.defaultdict(set), collections.Counter())
    for (group, index), entry in sorted(log.items()):
        for c in commands(entry):
            if show and c[0] in (PREPARE, DECIDE, RESOLVE):
                if c[0] == PREPARE and c[2:18].startswith(show):
                    t, p, shard, kind, ino = prepare(c)
                    print(f'group {group} index {index} PREPARE op={c[1]} parts={p} shard={shard} kind={kind} ino={ino:x}')
                elif c[0] == RESOLVE and c[1:17].startswith(show):
                    print(f'group {group} index {index} RESOLVE shard={int.from_bytes(c[17:21], "big")} decision={c[21]}')
            if c[0] != PREPARE: continue
            t, p, shard, kind, ino = prepare(c)
            if not t[15] & 0x80: continue  # a content-hash (publication) id
            parts[t].add(p); records[t, shard] += 1
            if kind == CURSOR: cursors[t].add(ino)
            if kind == RSV: rsv[t, ino] += 1
    two_sets = {t for t in parts if len(parts[t]) > 1}
    two_inodes = {t for t in cursors if len(cursors[t]) > 1}
    ns = sorted(int.from_bytes(t[:8], 'little') for t in parts)
    gaps = [b - a for a, b in zip(ns, ns[1:])]
    span = {g: (min(i for gg, i in log if gg == g), max(i for gg, i in log if gg == g)) for g in {g for g, _ in log}}
    print(f'txid-census: ids {len(parts)}; shared {len(two_sets | two_inodes)} (two participant sets {len(two_sets)}, '
          f'append cursors of two inodes {len(two_inodes)}); prune pages {sum(v >= 8 for v in rsv.values())}; '
          f'most records under one (id, shard) {max(records.values(), default=0)}; distinct ids under 100 ns apart '
          f'{sum(g < 100 for g in gaps)}, under 1 us {sum(g < 1000 for g in gaps)}; log (first, last) by group {span}')
    for t in sorted(two_sets | two_inodes):
        print(f'txid-census: shared {t.hex()} participant sets {sorted(parts[t])} cursor inodes '
              f'{sorted(f"{i:x}" for i in cursors[t])} records by shard {({s: n for (tt, s), n in records.items() if tt == t})}')


if __name__ == '__main__':
    main()
