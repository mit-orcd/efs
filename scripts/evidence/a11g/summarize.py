#!/usr/bin/env python3
"""usage: summarize.py results.jsonl ... — one table row per (shape, size): means over the undisturbed trials."""
import json, sys

for name in sys.argv[1:]:
    rows = [json.loads(line) for line in open(name) if line.strip()]
    good = [r for r in rows if not r['foreign_s']]
    print(name, 'trials', len(rows), 'discarded', len(rows) - len(good))
    for key in dict.fromkeys((r['shape'], r['size_mib']) for r in good):
        g = [r for r in good if (r['shape'], r['size_mib']) == key]
        total = {k: sum(r[k] for r in g) for k in ('writes', 'puts', 'spans', 'fold_full', 'logical', 'stored',
                                                  'projected', 'device', 'efsd_write_bytes', 'span_bytes',
                                                  'new_chunk_puts', 'chunks_touched')}
        why, hist = {}, {}
        for r in g:
            for d, src in ((why, r['why']), (hist, r['L_hist'])):
                for k, v in src.items():
                    d[k] = d.get(k, 0) + v
        red = [100 * (r['stored'] - r['projected']) / r['device'] for r in g]
        dev = [r['device'] / r['logical'] for r in g]
        n, log = len(g), total['logical']
        print('%s %d MiB n=%d writes=%d puts=%d eligible=%.1f%% logical-eligible=%.1f%% fold/write=%.3f' % (
            key[0], key[1], n, total['writes'] // n, total['puts'] // n, 100 * total['spans'] / total['puts'],
            100 * total['span_bytes'] / log, total['fold_full'] / total['writes']))
        print('   device/logical %s  payload+tails %.1f  efsd-other %.1f  filesystem %.1f  payload-share %.1f%%' % (
            ' '.join('%.1f' % x for x in dev), total['stored'] / log,
            (total['efsd_write_bytes'] - total['stored']) / log,
            (total['device'] - total['efsd_write_bytes']) / log, 100 * total['stored'] / total['device']))
        print('   projected reduction %s %%  stored/put 204 KiB -> %.1f KiB  writes/chunk %.1f' % (
            ' '.join('%.1f' % x for x in red), total['projected'] / total['puts'] / 1024,
            total['puts'] / total['chunks_touched']))
        print('   why', why, ' L', hist, ' new-chunk', total['new_chunk_puts'])
        print('   seconds', [r['seconds'] for r in g], 'window', [r['window_s'] for r in g],
              'idle B/s', [r['idle_per_s'] for r in g], 'drain last 10 s B', [r['drain_last10'] for r in g])
