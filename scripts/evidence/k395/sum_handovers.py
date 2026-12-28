import re, collections
from pathlib import Path
R = Path('/data1/efs/runs/k395cap'); o = None; T = collections.defaultdict(collections.Counter)
for l in open(R / 'restart5.log'):
    if not l.startswith('=='): continue
    o, arm = l.split()[6], l.split()[5]
    c = T[arm]
    for p in (R / o / 'c').glob('*/n?.log'):
        since = None; handed = False
        for x in p.read_text(errors='replace').splitlines():
            m = re.search(r'K395ST t=([\d.]+) (set|cleared)', x)
            if m:
                t = float(m[1])
                if m[2] == 'set' and since is None: since, handed = t, False
                elif m[2] == 'cleared' and since is not None:
                    c['episodes'] += 1; c['starved_s'] += t - since; c['episodes_with_hand'] += handed
                    c['episodes_over_100ms'] += t - since > 0.1; since = None
                continue
            m = re.search(r'K395HAND t=([\d.]+)', x)
            if m:
                c['hand'] += 1
                if since is not None:
                    c['hand_in_episode'] += 1
                    if not handed: c['set_to_first_hand_ms_sum'] += (float(m[1]) - since) * 1000
                    handed = True
            elif 'accept-starved ended: stayed leader' in x: c['stayed'] += 1
            elif 'K395DIALFAIL' in x: c['member_dial_fail'] += 1
for a, c in sorted(T.items()):
    c = dict(c); c['mean_episode_ms'] = round(1000 * c.pop('starved_s') / c['episodes'], 1); c['mean_set_to_first_hand_ms'] = round(c.pop('set_to_first_hand_ms_sum') / c['episodes_with_hand'], 1)
    print(a, c)
