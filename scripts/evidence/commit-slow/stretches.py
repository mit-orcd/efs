#!/usr/bin/env python3
"""The longest run of consecutive single ADMIT entries (tag 39) in the measured write, and the chunk indexes in it.
argv: run_dir name... (as singles.py). Ticket chunk index: u32 at byte 44 of the 152-byte wire ticket."""
import glob, json, re, struct, sys

R = sys.argv[1]
for name in sys.argv[2:]:
    run = json.loads(re.search(r'^RUN (.*)$', open(f'{R}/pr/{name}.log').read(), re.M)[1])
    b = open(glob.glob(f'{R}/s/{name}/c-*/n1/mdraft/log/raft.log')[0], 'rb').read()
    at, ent = 8, {}
    while at + 8 <= len(b):
        n = struct.unpack_from('>I', b, at + 4)[0]
        if not n or at + 8 + n > len(b):
            break
        p = b[at + 8:at + 8 + n]
        at += 8 + n
        if p[0] == 2:
            g, i, _, cl = struct.unpack_from('>IQQI', p, 1)
            ent[g, i] = p[25:25 + cl]
    for g in (0, 2):
        lo = run['before'][str(g)]
        best, cur, seen = [], [], 0  # seen: tickets admitted before the current entry
        best_at = 0
        for i in range(lo + 1, lo + run['delta'][str(g)] + 1):
            x = ent[g, i]
            if x[:1] == bytes([39]):
                cur.append(struct.unpack_from('>I', x, 45)[0])
                seen += 1
                if len(cur) > len(best):
                    best, best_at = list(cur), seen - len(cur)
            elif x[:1] == bytes([90]):
                seen += (len(x) - 3) // 152
                cur = []
        up = sum(b > a for a, b in zip(best, best[1:]))
        print(f'{name} g{g} write={run["write_fsync"]} tickets={seen} longest={len(best)} after={best_at} '
              f'ci={min(best)}..{max(best)} ascending_steps={up}/{len(best) - 1}')
