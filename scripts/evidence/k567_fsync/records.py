#!/usr/bin/env python3
"""records.py SYNCED_raft.log WRITTEN_raft.log: the records the written log has past what was synced (read only)."""
import struct, sys


def records(path):
    b, off, out = open(path, 'rb').read(), 8, []
    assert b[:4] == b'RFL1', path
    while off + 8 <= len(b):
        n = struct.unpack('>I', b[off + 4:off + 8])[0]
        if n < 5 or off + 8 + n > len(b):
            break
        r = b[off + 8:off + 8 + n]
        kind, group = r[0], struct.unpack('>I', r[1:5])[0]
        if kind == 2:
            index, term, clen = struct.unpack('>QQI', r[5:25])
            out.append((off, f'entry group={group} index={index} term={term} bytes={clen} cmd={r[25] if clen else "none"}'))
        else:
            out.append((off, f'type={kind} group={group}'))
        off += 8 + n
    return out


synced, written = records(sys.argv[1]), records(sys.argv[2])
print(len(synced), 'records synced,', len(written), 'written')
for _, r in written[len(synced):]:
    print('  unsynced', r)
