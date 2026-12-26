#!/usr/bin/env python3
"""PUT ticket admissions during the measured write, from member 1's kept raft log. argv: run_dir name...
run_dir holds pr/<name>.log (rate.py output) and s/<name>/c-*/n1. Per group: single ADMIT entries (tag 39), ADMIT_BATCH
entries (tag 90) and the tickets in them, and all entries."""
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
        if p[0] == 2:  # ENTRY: group, index, term, clen, cmd
            g, i, _, cl = struct.unpack_from('>IQQI', p, 1)
            ent[g, i] = p[25:25 + cl]
    out = {'run': name, 'write': run['write_fsync'], 'second': run['second']}
    for g in (0, 2):
        lo = run['before'][str(g)]
        got = [ent[g, i] for i in range(lo + 1, lo + run['delta'][str(g)] + 1)]  # KeyError: rotated away
        sizes = [(len(x) - 3) // 152 for x in got if x[:1] == bytes([90])]
        out[f'g{g}'] = {'entries': len(got), 'single': sum(x[:1] == bytes([39]) for x in got),
                        'batches': len(sizes), 'batched': sum(sizes)}
    print(json.dumps(out))
