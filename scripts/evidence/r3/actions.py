"""usage: actions.py OUT...  each single-action case: A's value before and after the one action, and B's end state."""
import json, sys
for path in sys.argv[1:]:
    print('==', path)
    for l in open(path):
        if not l.startswith('R3C {'): continue
        r = json.loads(l[4:]); f = r['want'][0]; a = r.get('A_action')
        g = lambda v: v.get(f) if v else None
        print(r['state'], r['op'], r['action'], 'want', r['want'][1], '| A', {h: g(v) for h, v in r['A_first'].items()},
              '|', None if not a else (a['rc'], {k: g(v) for k, v in a.items() if k != 'rc'}),
              '| B end', g(r['B_end']), 'len', r['B_len_end'], r['B_data_end'])
