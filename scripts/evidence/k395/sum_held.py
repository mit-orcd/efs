# per out dir: connections held and in use per mount and member, from the once-a-second K502H lines
import re, sys, glob, collections
from pathlib import Path
for o in sys.argv[1:]:
    v = collections.defaultdict(list); mounts = 0
    for f in glob.glob(o + '/c/*/w*.log'):
        rows = re.findall(r'K502H idx=(\d+) held=(\d+) busy=(\d+)', Path(f).read_text(errors='replace'))
        mounts += bool(rows)
        for i, h, b in rows:
            v[(f, i)].append((int(h), int(b)))
    a = [x for l in v.values() for x in l]
    if not a:
        print(o, 'no samples'); continue
    def q(k):
        s = sorted(x[k] for x in a); return (s[len(s) // 10], s[len(s) // 2], s[len(s) * 9 // 10], s[-1])
    idle = sorted(h - b for h, b in a)
    print(o.split('/')[-1], 'mounts', mounts, 'samples', len(a), 'held p10/p50/p90/max', q(0), 'busy', q(1), 'held-busy p50', idle[len(idle) // 2],
          'sum busy/sum held %.2f' % (sum(b for _, b in a) / sum(h for h, _ in a)))
    # count cell only: what each busy mount held and used at the moment the next mount was refused
    logs = {int(re.search(r'/w(\d+)-', f).group(1)): Path(f).read_text(errors='replace') for f in glob.glob(o + '/c/*/w*.log')}
    last = max(logs)
    if 'CNT CELL' not in Path(o + '.out').read_text() or 'refused_mount_number' not in Path(o + '.out').read_text():
        continue
    T = [l for l in logs[last].split('\n') if l[:4] == '2026'][-1][:24]
    tot_h = tot_b = 0
    for m in sorted(logs):
        if m == last:
            continue
        at = {}
        for l in logs[m].split('\n'):
            r = re.match(r'(\S+) K502H idx=(\d+) held=(\d+) busy=(\d+)', l)
            if r and r.group(1) <= T:
                at[int(r.group(2))] = (r.group(1)[11:19], int(r.group(3)), int(r.group(4)))
        tot_h += sum(x[1] for x in at.values()); tot_b += sum(x[2] for x in at.values())
        print('  at refusal %s mount w%d per member (held,busy):' % (T[11:19], m), [(at[i][1], at[i][2]) for i in sorted(at)])
    print('  at refusal total held', tot_h, 'busy', tot_b)
