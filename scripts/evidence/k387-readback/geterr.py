# usage: geterr.py RUNDIR... : each member's first and last "get errors" (iostats lifetime count) per life, per run
import glob, re, sys
for D in sys.argv[1:]:
    out = []
    for f in sorted(glob.glob(D + '/rt/c/*/n[123].log')):
        lives = [[]]
        for l in open(f, errors='replace'):
            if ' storage-inventory:' in l and lives[-1]: lives.append([])
            if ' iostats: get ops=' in l: lives[-1].append(l)
        for k, v in enumerate(x for x in lives if x):
            a, b = (re.search(r'^(\S{11})?.*?get ops=(\d+) bytes=\d+ errors=(\d+)', l) for l in (v[0], v[-1]))
            out.append('%s%s first %s@%s last %s@%s (of %s ops)' % (f[-6:-4], '' if len(lives) < 2 else '.%d' % (k + 1), a.group(3), v[0][11:19], b.group(3), v[-1][11:19], b.group(2)))
    print(D.rsplit('/', 1)[1], '|', ' | '.join(out))
