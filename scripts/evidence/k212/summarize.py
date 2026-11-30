#!/usr/bin/env python3
"""summarize.py LOG...: one row per (build, file, reader, step, pass) from read_cost.py logs named BUILD-RUN.log.

Times are the range over the runs of each pass's median. Trace columns are means per read() over all runs.
"""
import json, re, sys
from collections import defaultdict
from pathlib import Path

rows = defaultdict(list)
for arg in sys.argv[1:]:
    build = re.sub(r'-[^-]*$', '', Path(arg).stem)
    for line in Path(arg).read_text().splitlines():
        if line.startswith('K212 writer-after-appends '):
            print(f'{Path(arg).stem} {line[5:]}')
        elif line.startswith('K212 {'):
            r = json.loads(line[5:])
            rows[(build, r['file'], r['reader'], r['step'], r['pass_'])].append(r)

print('build file reader step pass runs right median_us(min..max) total_s(min..max) fuse_cpu_s members_cpu_s per_read:'
      'spans gets get_KiB read_us get_us decode_us repaint_cpu_us hits misses node_gets(1/2/3) (jobs_by_span_count)')
for key, runs in rows.items():
    def span(name, fmt='{:g}'):
        v = [r[name] for r in runs]
        return fmt.format(min(v)) + '..' + fmt.format(max(v))
    calls = sum(r['calls'] for r in runs)
    t = defaultdict(int)
    for r in runs:
        for n, v in r.get('trace', {}).items():
            t[n] += v
    out = [*map(str, key), str(len(runs)), str(all(r['bytes_right'] for r in runs)), span('median_us'),
           span('total_s'), '{:.2f}'.format(sum(r['cpu_s']['fuse'] for r in runs) / len(runs)),
           '/'.join('{:.2f}'.format(sum(r['cpu_s'][n] for r in runs) / len(runs)) for n in ('n1', 'n2', 'n3'))]
    if t:
        out += ['{:.2f}'.format(t['spans'] / calls), '{:.2f}'.format(t['gets'] / calls),
                '{:.0f}'.format(t['get_bytes'] / calls / 1024)]
        out += ['{:.0f}'.format(t[n] / calls / 1000) for n in ('read_ns', 'get_ns', 'decode_ns', 'repaint_cpu_ns')]
        out += [str(t['hits']), str(t['misses']), '/'.join(str(t[f'gets_node{i}']) for i in (1, 2, 3))]
        out += ['hits_changed=' + str(t['hits_changed']), 'hits_failed=' + str(t['hits_failed'])]
        out += ['base=' + str(t['base']), 'fetch_us_per_miss={:.0f}'.format(t['fetch_ns'] / max(t['misses'], 1) / 1000),
                'job_minus_repaint_us={:.0f}'.format((t['job_ns'] - t['repaint_ns'] - t['fetch_ns']) / calls / 1000),
                'read_minus_job_us={:.0f}'.format((t['read_ns'] - t['job_ns']) / calls / 1000),
                'get_each_us={:.0f}'.format(t['get_ns'] / max(t['gets'], 1) / 1000),
                'node_get_us=' + '/'.join('{:.0f}'.format(t[f'get_ns_node{i}'] / max(t[f'gets_node{i}'], 1) / 1000)
                                          for i in (1, 2, 3)),
                'jobs_by_spans=' + ','.join(f'{i}:{t[f"jobs_ndelta{i}"] // len(runs)}' for i in range(9)
                                            if t.get(f'jobs_ndelta{i}'))]
    print(' '.join(out))
