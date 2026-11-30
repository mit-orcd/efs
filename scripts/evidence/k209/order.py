#!/usr/bin/env python3
"""K209: the order of publication commands in a member's raft.log (<member>/mdraft/log/raft.log).

order.py RAFT_LOG                         census over every publication transaction, in its coordinator's group
order.py RAFT_LOG TXID_HEX INODE          every command of that transaction and every shrink of that inode, in order

Census counts: `restaged` = a chunk stage PREPARE for (txid, shard) after a RESOLVE of that (txid, shard) in the log;
`retired over a restage` = a TXN_RETIRE of the txid while such a shard has had no later RESOLVE. The log does not hold
apply verdicts: a PREPARE after a RESOLVE that was refused counts as restaged although the stage never left.
"""
import collections, struct, sys

PREPARE, DECIDE, RESOLVE, TRUNCATE, RETIRE, BATCH, PUBLISH, INODE = 5, 6, 7, 15, 83, 88, 11, 2


def entries(path):
    """{(group, index): command}; a later record of an index replaces the earlier one."""
    data = open(path, 'rb').read()
    assert data[:4] == b'RFL1', f'{path}: not a raft log this script knows'
    out, o = {}, 8
    while o + 8 <= len(data):
        n = struct.unpack('>I', data[o + 4:o + 8])[0]
        if n < 5 or o + 8 + n > len(data):
            break
        p = data[o + 8:o + 8 + n]
        o += 8 + n
        if p[0] == 2:
            group, index, _term, clen = struct.unpack('>IQQI', p[1:25])
            out[group, index] = p[25:25 + clen]
    return out


def commands(entry):
    if entry[:1] == bytes([BATCH]):
        at = 4
        for _ in range(struct.unpack('>H', entry[2:4])[0]):
            n = struct.unpack('>H', entry[at:at + 2])[0]
            yield entry[at + 2:at + 2 + n]
            at += 2 + n
    elif entry:
        yield entry


def prepare(c):
    """(txid, participants, key shard, key, payload) of a PREPARE"""
    n = c[18]
    off = 19 + 4 * n
    klen = struct.unpack('>H', c[off:off + 2])[0]
    key = c[off + 2:off + 2 + klen]
    return c[2:18], struct.unpack('>%dI' % n, c[19:off]), struct.unpack('>H', key[:2])[0], key, c[off + 2 + klen:]


def one(log, tx, ino):
    # shrinks are logged by the inode's group (the one with the mark); elsewhere the byte pattern is something else
    home = {g for (g, _), e in log.items() for c in commands(e)
            if c[0] == PREPARE and c[2:18] == tx and prepare(c)[3][2] == INODE}
    for (group, index), entry in sorted(log.items()):
        out = []
        for c in commands(entry):
            if c[0] == PREPARE and c[2:18] == tx:
                _, parts, shard, key, pay = prepare(c)
                if key[2] == INODE:
                    out.append(f'PREPARE mark shard {shard} parts {parts} epoch {int.from_bytes(pay[9:17], "big")}')
                else:
                    ci = int.from_bytes(key[-4:], 'big')
                    out.append(f'PREPARE stage shard {shard} ci {ci} parts {len(parts)}')
            elif c[0] in (DECIDE, RESOLVE, RETIRE) and c[1:17] == tx:
                name = {DECIDE: 'DECIDE', RESOLVE: 'RESOLVE', RETIRE: 'TXN_RETIRE'}[c[0]]
                tail = f' decision {c[21]}' if c[0] != RETIRE else ''
                out.append(f'{name} shard {int.from_bytes(c[17:21], "big")}{tail}')
            elif group in home:  # [15][1 = shrink][ino:8][gen:8][expected epoch:8], alone or inside a guarded entry
                at = c.find(bytes([TRUNCATE, 1]) + ino.to_bytes(8, 'big'))
                if at >= 0:
                    out.append(f'SHRINK from epoch {int.from_bytes(c[at + 18:at + 26], "big")}')
        if out:
            print(f'group {group} index {index}: ' + '; '.join(dict.fromkeys(out)))


def census(log):
    resolved, open_again = set(), collections.defaultdict(set)
    seen, count = set(), collections.Counter()
    for (group, index), entry in sorted(log.items()):
        for c in commands(entry):
            if c[0] == PREPARE and c[1] == PUBLISH:
                tx, _, shard, key, _ = prepare(c)
                seen.add(tx)
                if key[2] != INODE and (group, tx, shard) in resolved:
                    count['restaged'] += 1
                    open_again[group, tx].add(shard)
            elif c[0] == RESOLVE and c[1:17] in seen:
                shard = int.from_bytes(c[17:21], 'big')
                resolved.add((group, c[1:17], shard))
                open_again[group, c[1:17]].discard(shard)
            elif c[0] == RETIRE and open_again.get((group, c[1:17])):
                count['retired over a restage'] += 1
                print(f'  retired over a restage: group {group} index {index} tx {c[1:17].hex()} shards '
                      f'{sorted(open_again[group, c[1:17]])}')
    first = {g: min(i for gg, i in log if gg == g) for g in sorted({g for g, _ in log})}
    print(f'census: {len(seen)} publication txids, restaged {count["restaged"]}, retired over a restage '
          f'{count["retired over a restage"]}; first retained index by group {first}')


if __name__ == '__main__':
    if len(sys.argv) == 4:
        one(entries(sys.argv[1]), bytes.fromhex(sys.argv[2]), int(sys.argv[3]))
    else:
        census(entries(sys.argv[1]))
