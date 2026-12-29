# degraded acknowledgements at unmount and member marks, per log set / arm / round, from the kept client logs
import re, sys, collections
from pathlib import Path
R = Path('/data1/efs/runs/k395cap')
for name in sys.argv[1:]:
    tot = collections.defaultdict(collections.Counter); o = None
    for l in open(R / (name + '.log')):
        if not l.startswith('=='): continue
        w = l.split(); arm, rnd = w[5], w[3]
        o = next(x for x in w if x.startswith(name + '-'))
        c = collections.Counter(); why = collections.Counter()
        for p in (R / o / 'c').glob('*/*.log'):
            if not re.match(r'(w\d+|rd|seed|late)-', p.name): continue
            t = p.read_text(errors='replace'); c['mount_logs'] += 1
            for line in re.findall(r'degraded acknowledgements at unmount:(.*)', t):
                c['unmount_lines'] += 1
                for k, v in re.findall(r'(\S+)=(\d+)', line):
                    why[k] += int(v)
            c['deg_ack_lines'] += len(re.findall(r'degraded acknowledgement ', t))
            c['K395MARK'] += t.count('K395MARK')
            c['marks_down_or_away_printed'] += len(re.findall(r'marks=\d:[A-Z]*[DA]', t))
        c['deg_at_unmount'] = sum(why.values())
        print(name, arm, rnd, dict(c), {k: v for k, v in why.items() if v})
        tot[arm].update(c)
    for a, c in sorted(tot.items()): print(name, 'TOTAL', a, dict(c))
