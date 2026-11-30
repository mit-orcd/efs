#!/usr/bin/env python3
"""python3 utimens_summary.py <log>...: one line per forced_prepare.py utimens() run: verdict, the measured call, the
batches member 2 cut, the second mount's calls (count, errnos, longest) and, after-abort, the recovery line."""
import json, sys

for name in sys.argv[1:]:
    said = [x for x in open(name, errors='replace') if x.startswith('K205 forced ')]
    if not said:
        print(name, 'NO RESULT')
        continue
    r = json.loads(said[-1][len('K205 forced '):])
    first = r.get('first', {})
    line = [name, r['verdict'], 'first utimens=%s errno=%s %.2fs' % (first.get('utimens'), first.get('errno'),
                                                                    first.get('seconds', -1)),
            'cuts=%d' % len(r.get('cuts', []))]
    s = r.get('samples')
    if s:
        failed = sorted({str(x['errno']) for x in s if 'errno' in x})
        line.append('second calls=%d errnos=%s longest=%.2fs' % (len(s), failed or 'none',
                                                                 max(x.get('seconds', 0) for x in s)))
    if 'abort' in r:
        line.append('second=%.2fs abort=[%s]' % (r['second'].get('seconds', -1), str(r['abort'])[-110:]))
    if r['bad']:
        line.append('bad=%s' % str(r['bad'])[:160])
    print(' | '.join(line))
