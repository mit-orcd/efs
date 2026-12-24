# usage: leaders.py RT_DIR... : leader changes (member logs) from 3 s before member 3's second start until 92 s after it
import datetime, glob, sys
def t(l):
    try: return datetime.datetime.strptime(l[:23], '%Y-%m-%dT%H:%M:%S.%f').timestamp()
    except ValueError: return None
for rt in sys.argv[1:]:
    logs = glob.glob(rt + '/c/*/n[123].log')
    starts = [t(l) for f in logs if f.endswith('n3.log') for l in open(f, errors='replace') if ' storage-inventory:' in l]
    if len(starts) != 2: print(rt, 'member 3 starts seen:', len(starts)); continue
    a, b = starts[1] - 3, starts[1] + 92
    lines = [l for f in logs for l in open(f, errors='replace') if (x := t(l)) and a <= x <= b]
    print(rt.split('/')[-2], 'became_leader=%d' % sum(' raft: group=' in l and ' became leader term=' in l for l in lines),
          'handed=%d' % sum('leadership handed to member' in l for l in lines))
