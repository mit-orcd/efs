#!/usr/bin/env python3
"""python3 mounted_summary.py <witness.py out dir> ... : one line per series from result.json and the logs: rounds, died,
rounds in which the table moved under running truncates, chunk-growth lock holds, lock-check and UBSan lines. Sanitizer
reports are counted by reports.py."""
import json, sys
from pathlib import Path

for out in map(Path, sys.argv[1:]):
    r = json.loads((out / 'result.json').read_text())['rounds']
    log = ''.join(p.read_text(errors='replace') for p in (out / 'logs').glob('*mnt*.log'))
    print('%s: rounds %d, died %d, stuck %d, truncates %d, opened %d; rounds with a move and truncates %d (grows %d, moved %d); '
          'chunkgrow holds %d in %d rounds; dirtied %d; lock-check %d, runtime-error %d' %
          (out.name, len(r), sum(x['died'] for x in r), sum(x['stuck'] for x in r), sum(x['truncate'] for x in r),
           sum(x['opened'] for x in r), sum(bool(x.get('moved')) and x['truncate'] > 0 for x in r),
           sum(x.get('grows', 0) for x in r), sum(x.get('moved', 0) for x in r),
           sum(x.get('chunkgrow_holds', 0) for x in r), sum(bool(x.get('chunkgrow_holds')) for x in r),
           sum(x.get('dirtied', 0) for x in r), log.count('table used without its lock'), log.count('runtime error:')))
