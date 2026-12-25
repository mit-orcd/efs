#!/usr/bin/env python3
"""K102 join red 4: a block that fails validation on its first read must stop what damaged_row stops.

Three loopback efsd; member 1 leads group A, member 3 leads group B and is the one damaged. A file in A is made, then
enough others that member 3 has its inode row in a segment. Member 3 is stopped, the data block holding that row is
overwritten, it starts again and takes B's lead back. A chmod of the file through member 1 makes member 3's apply read
the block: group A halts there ("unreadable KV block").
PASS: then, as with a stored row that does not decode (run with the argument "row" for that control):
  (1) member 3 no longer serves group B as its leader (a CREATE sent to it is refused, or it does not lead B), and
  (2) member 3's reclaim deleter keeps a segment file it has accepted for deletion.
At b626d8c634 damaged_row is not set for an unreadable block, so host_store_failed() is false: member 3 goes on leading
B and the file is deleted. The "row" control passes there. No mount. NOTRUN states exit 2.
"""
import struct, subprocess, sys, time
import k102_cluster as h
from k102_cluster import ask, GCSEG

ROW = sys.argv[1:] == ['row']
BOUND_S = 10.0
env = {'EFS_FAULT_MEMTABLE_BYTES': str(1 << 20)}   # segments after a few thousand files
MAX_FILES = 20000


def key_places(key):
    """(segment path, block offset, block length) of each data block, not a segment's first, that holds the row's key.

    A segment ends with its index, [klen u32][first key][offset u64][length u32] per block, and a 32-byte footer whose
    first word is the index's offset (as tests/test_k507_damaged_member.py reads it)."""
    for s in sorted((t.c.dir / 'n3').rglob('*.sst')):
        try:
            data = s.read_bytes()
        except FileNotFoundError:   # compaction removed it under the scan (member 3 is still up)
            continue
        index_at = struct.unpack('<Q', data[-32:-24])[0]
        at = data.find(key)
        if not 0 <= at < index_at:
            continue
        pos, end = index_at, 0
        while pos < len(data) - 32:
            klen = struct.unpack('<I', data[pos:pos + 4])[0]
            off, length = struct.unpack('<QI', data[pos + 4 + klen:pos + 16 + klen])
            if off != end:
                break
            end = off + length
            if off and off <= at < end:
                yield s, off, length
            pos += 16 + klen


t = h.Three('k102d', extra_env=env)
try:
    h.k.place_leaders(t.c, 1)
    dirs = t.one_per_group()
    a, b = 0, 2
    d, dirb = dirs[a], dirs[b]
    f = t.make(1, d, 'f')
    assert t.group(f) == a
    key = bytes.fromhex(subprocess.check_output([t.tool, 'key', str(f)], text=True).strip())
    print(f'file ino={f} key={key.hex()}')
    h.k.place_leaders(t.c, 1, groups=(a,))
    if not ROW:
        n = 0
        while not list(key_places(key)):
            if n >= MAX_FILES:
                print(f'NOTRUN: {n} files and no segment of member 3 holds the row'); sys.exit(2)
            for _ in range(200):
                t.make(1, d, f'p{n}')
                n += 1
        print(f'{n} files made before the row was in a segment')
    while t.applied(3)[a][1] < t.applied(1)[a][0]:
        time.sleep(0.2)
    t.c.stop(3)
    if ROW:
        t.damage('garble', 3, f)
    else:
        places = list(key_places(key))
        for s, off, length in places:
            with open(s, 'r+b') as out:
                out.seek(off)
                out.write(b'\xff' * length)
        print(f'overwrote the row\'s data block in {len(places)} segment(s): {[(x.name, o, n) for x, o, n in places]}')
    t.restart(3, extra_env=env)
    t.c.wait_voters([1, 2, 3], lambda i, v: v == {0: (1, 7), 2: (1, 7)})
    h.k.place_leaders(t.c, 3, groups=(b,))
    h.k.place_leaders(t.c, 1, groups=(a,))
    end = time.monotonic() + 30 * h.k.SLOW
    while t.call(3, 'create', dirb, f'w{time.monotonic_ns()}', 0o100644)[0] != 0:
        if time.monotonic() > end:
            print('NOTRUN: member 3 did not serve group B before the block was read'); sys.exit(2)
        time.sleep(0.2)
    if t.c.leader_placement(1)[b] != t.c.node_id(3):
        print('NOTRUN: member 3 does not lead group B before the block is read'); sys.exit(2)
    end = time.monotonic() + 30 * h.k.SLOW
    while True:
        st, _, out = t.call(1, 'setattr', f, 1, 0o100600)
        if st == 0 or time.monotonic() > end:
            break
        time.sleep(0.2)
    print(f'chmod through member 1: status={st}; member 3 group A (commit, applied)={t.applied(3)[a]}')
    want = rf'group={a} INCOMPATIBLE'
    try:
        t.c.wait_log(3, want if ROW else r'INCOMPATIBLE entry index=\d+ .*unreadable block', timeout=30)
    except AssertionError:
        print('NOTRUN: group A did not halt on member 3'); sys.exit(2)
    for line in t.c.last_run(3).splitlines():
        if 'INCOMPATIBLE' in line or 'does not validate' in line:
            print(line[:200])
            break

    ident, gen = 0x104001, 1
    seg = t.c.dir / 'n3' / 'data' / 'segments' / f'g{b}' / f'{ident & 0xfff:03x}' / f'{ident:016x}.{gen:x}.0'
    seg.parent.mkdir(parents=True, exist_ok=True)
    seg.write_bytes(bytes(8192))

    t0, served = time.monotonic(), True
    n = 0
    while served and time.monotonic() - t0 < BOUND_S * h.k.SLOW:
        n += 1
        st, primary, _ = t.call(3, 'create', dirb, f'z{n}', 0o100644)
        leads = t.c.leader_placement(1)[b] == t.c.node_id(3)
        served = leads and st == 0
        time.sleep(0.2)
    print(f'member 3, CREATE in group B after A halted: status={st} primary={primary}; member 3 leads B: {leads}')

    kind, body = ask(t.c.ports[3], GCSEG, struct.pack('>BBBBIQQ', b, 0, 0, 0, 1, ident, gen))
    print(f'delete accepted by member 3: reply type {kind} {body[:12].hex()}')
    time.sleep(5)
    print(f'segment file still there 5 s after the delete: {seg.exists()}')
    fails = ([] if not served else ['member 3 still serves group B']) + \
            ([] if seg.exists() else ['the deleter removed the file'])
    print('PASS' if not fails else f'FAIL {fails}', 'test_k102_join_bad_block', 'row' if ROW else 'bad-block')
    sys.exit(1 if fails else 0)
finally:
    t.stop()
